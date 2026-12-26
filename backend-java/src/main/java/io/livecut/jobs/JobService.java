package io.livecut.jobs;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.ArrayList;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;

import io.livecut.dispatch.StageWakeups;
import io.livecut.jobs.JobModels.*;
import io.livecut.exports.ExportService;
import io.livecut.clips.ClipRequestService;
import io.livecut.clips.DeferredRoughCutService;
import io.livecut.clips.DeferredRoughCutService.CurrentRequest;
import io.livecut.clips.DeferredRoughCutService.StartupBrief;
import io.livecut.agent.AgentService;
import io.livecut.captions.CaptionRenderSpec;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.scheduling.annotation.EnableScheduling;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** Stage lifecycle and fenced execution; READY notifications commit with state. Parent locks precede stages. */
@Service
@EnableScheduling
public class JobService {
    private static final List<String> FLOW = List.of("MEDIA", "ASR", "SEGMENT", "TIMELINE");
    private static final Set<String> CONFIG_FIELDS = Set.of("asr_model", "text_model", "text_fallback_models", "visual_provider", "max_text_calls", "max_asr_submissions", "ocr_sampling", "ocr_max_frames", "analysis_mode", ChunkedAsr.CONFIG_KEY, TranscriptIndex.CONFIG_KEY);
    private static final Set<String> TOPIC_PROGRESS_FIELDS = Set.of("attempt", "run_token", "completed_windows", "total_windows");
    private static final int MAX_TOPIC_WINDOWS = 40;
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final RowMapper<StageRow> STAGE = (row, index) -> new StageRow(
            row.getString("id"), row.getString("job_id"), row.getString("stage_type"), row.getString("shard_key"),
            row.getString("status"), row.getInt("attempt"), row.getString("run_token"), row.getString("worker_id"),
            instant(row, "lease_until"), instant(row, "hard_deadline_at"), instant(row, "next_run_at"),
            row.getString("input_hash"), row.getString("checkpoint_key"), row.getString("checkpoint_hash"),
            row.getString("manifest_key"), row.getString("manifest_hash"), row.getString("error_code"),
            row.getString("owner_type"), row.getString("owner_id"),
            StageDiagnostics.read(row.getString("diagnostic_json"), row.getString("error_code"), row.getInt("attempt")),TextExecutionPolicy.readProgress(row.getString("text_progress_json")),row.getInt("required_worker_protocol"),
            row.getObject("asr_completed_chunks") == null ? null : new AsrChunkProgress(row.getInt("asr_completed_chunks"), row.getInt("asr_total_chunks")),
            row.getObject("topic_completed_windows") == null ? null : new TopicWindowProgress(row.getInt("topic_completed_windows"), row.getInt("topic_total_windows")));
    private final StageWakeups wakeups;
    private final JdbcTemplate jdbc;
    private final TransactionTemplate transaction;
    private final ArtifactVerifier artifactVerifier;
    private final ExportService exports;
    private final WorkerCapacityService workers;
    private final ClipRequestService clips;
    private final DeferredRoughCutService deferredRoughCuts;
    private final AgentService agents;
    private final int leaseSeconds;
    private final int hardDeadlineSeconds;
    private final int localWhisperHardDeadlineSeconds;
    private final int maxAttempts;
    private final int retryDelaySeconds;
    private final boolean scanEnabled;
    @Value("${LIVECUT_TEXT_MODEL:qwen-plus}")
    private String defaultTextModel;
    @Value("${LIVECUT_TEXT_FALLBACK_MODELS:}")
    private String defaultFallbackModels;

    public JobService(JdbcTemplate jdbc, PlatformTransactionManager manager,
                      @Value("${livecut.jobs.lease-seconds:30}") int leaseSeconds,
                      @Value("${livecut.jobs.hard-deadline-seconds:1800}") int hardDeadlineSeconds,
                      @Value("${livecut.jobs.local-whisper-hard-deadline-seconds:7200}") int localWhisperHardDeadlineSeconds,
                      @Value("${livecut.jobs.max-attempts:3}") int maxAttempts,
                      @Value("${livecut.jobs.retry-delay-seconds:2}") int retryDelaySeconds,
                      @Value("${livecut.jobs.scan-enabled:true}") boolean scanEnabled,
                      ArtifactVerifier artifactVerifier, ExportService exports, WorkerCapacityService workers,
                      ClipRequestService clips, AgentService agents, StageWakeups wakeups, DeferredRoughCutService deferredRoughCuts) {
        if (leaseSeconds < 1 || leaseSeconds > 3600 || hardDeadlineSeconds < 1 || hardDeadlineSeconds > 86400
                || localWhisperHardDeadlineSeconds < 1 || localWhisperHardDeadlineSeconds > 86400
                || maxAttempts < 1 || maxAttempts > 10 || retryDelaySeconds < 0 || retryDelaySeconds > 3600) {
            throw new IllegalArgumentException("Invalid scheduler lease, deadline, attempt or retry settings");
        }
        this.wakeups = wakeups;
        this.jdbc = jdbc;
        this.artifactVerifier = artifactVerifier;
        this.exports = exports;
        this.workers = workers;
        this.clips = clips;
        this.deferredRoughCuts = deferredRoughCuts;
        this.agents = agents;
        this.transaction = new TransactionTemplate(manager);
        this.transaction.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
        this.leaseSeconds = leaseSeconds;
        this.hardDeadlineSeconds = hardDeadlineSeconds;
        this.localWhisperHardDeadlineSeconds = localWhisperHardDeadlineSeconds;
        this.maxAttempts = maxAttempts;
        this.retryDelaySeconds = retryDelaySeconds;
        this.scanEnabled = scanEnabled;
    }

    public JobSnapshot create(CreateJobRequest request, String idempotencyKey) {
        return create(request, idempotencyKey, null);
    }

    public JobSnapshot createWithRoughCut(CreateJobRequest request, JsonNode roughCut, String idempotencyKey) {
        return create(request, idempotencyKey, DeferredRoughCutService.startupBrief(roughCut));
    }

    private JobSnapshot create(CreateJobRequest request, String idempotencyKey, StartupBrief roughCut) {
        if (request == null) { throw bad("INVALID_ARGUMENT", "A job request is required"); }
        String videoId = uuid(request.videoId(), "INVALID_VIDEO_ID");
        String key = identifier(idempotencyKey, "idempotency key");
        Map<String, Object> config = config(request.config());
        boolean quickCut = TranscriptIndex.enabled(config);
        if (quickCut && roughCut == null) throw bad("INVALID_ARGUMENT", "The transcript index requires a rough-cut brief");
        UploadedSubtitles subtitles = request.subtitleSrt() == null ? null : UploadedSubtitles.parse(request.subtitleSrt());
        boolean chunkedAsr = ChunkedAsr.STRATEGY.equals(config.get(ChunkedAsr.CONFIG_KEY));
        boolean localWhisper = LocalWhisperAsr.enabled(config);
        if (!localWhisper && LocalWhisperAsr.MODEL.equals(config.get("asr_model"))) {
            throw bad("INVALID_ARGUMENT", "Local Whisper requires its explicit transcription strategy");
        }
        if (subtitles != null) {
            if (chunkedAsr || localWhisper) throw bad("INVALID_ARGUMENT", "A speech transcription strategy cannot be combined with uploaded subtitles");
            config.put("asr_model", UploadedSubtitles.MODEL);
            config.put("max_asr_submissions", 0);
            config.put("transcript_source", UploadedSubtitles.SOURCE);
            config.put("subtitle_sha256", subtitles.sha256());
        }
        String configJson = JSON.writeValueAsString(config);
        String configHash = sha256(configJson);
        String requestHash = createRequestHash(videoId, configHash, roughCut);
        Set<String> suppliedFields = request.config() == null ? Set.of() : Set.copyOf(request.config().keySet());
        try {
            return transaction.execute(status -> {
                List<Map<String, Object>> videos = jdbc.queryForList("SELECT id, content_hash FROM video_asset WHERE id=? FOR UPDATE", videoId);
                if (videos.isEmpty()) { throw missing("VIDEO_NOT_FOUND", "Video was not found"); }
                List<String> existing = jdbc.queryForList("SELECT id FROM analysis_job WHERE idempotency_key=?", String.class, key);
                if (!existing.isEmpty()) { return existingCreate(existing.getFirst(), videoId, config, suppliedFields, requestHash, roughCut); }
                int localProtocol = localWhisper ? workers.availableLocalWhisperProtocol() : 0;
                if (quickCut && !workers.transcriptIndexAvailable()) {
                    throw conflict("QUICK_CUT_UNAVAILABLE", "No unscoped transcript index worker is online");
                }
                if (localWhisper && localProtocol == 0) {
                    throw conflict("LOCAL_WHISPER_UNAVAILABLE", "No unscoped local Whisper worker is online");
                }
                int generation = jdbc.queryForObject("SELECT COALESCE(MAX(generation),0)+1 FROM analysis_job WHERE video_id=?", Integer.class, videoId);
                String id = UUID.randomUUID().toString();
                jdbc.update("INSERT INTO analysis_job (id,video_id,generation,idempotency_key,request_hash,config_hash,config_json,status,max_text_calls,max_asr_submissions) VALUES (?,?,?,?,?,?,?,'QUEUED',?,?)",
                        id, videoId, generation, key, requestHash, configHash, configJson, config.get("max_text_calls"), config.get("max_asr_submissions"));
                String sourceHash = String.valueOf(videos.getFirst().get("content_hash"));
                if (subtitles != null) {
                    jdbc.update("INSERT INTO analysis_subtitle_input (job_id,source_hash,subtitle_sha256,cues_json) VALUES (?,?,?,?)",
                            id, sourceHash, subtitles.sha256(), JSON.writeValueAsString(subtitles.cues()));
                }
                for (String type : FLOW) {
                    int protocol = analysisProtocol(type, subtitles != null, chunkedAsr, localProtocol);
                    if (quickCut && Set.of("SEGMENT", "TIMELINE").contains(type)) protocol = TranscriptIndex.PROTOCOL;
                    jdbc.update("INSERT INTO job_stage (id,job_id,owner_id,stage_type,shard_key,status,input_hash,required_worker_protocol) VALUES (?,?,?,?,'0',?,?,?)",
                            UUID.randomUUID().toString(), id, id, type, type.equals("MEDIA") ? "READY" : "BLOCKED",
                            sha256(sourceHash + "\n" + configHash + "\n" + type + "\n0"), protocol);
                }
                if (roughCut != null) {
                    var reservation = deferredRoughCuts.armInitial(id, videoId, sourceHash, generation, roughCut);
                    jdbc.update("UPDATE analysis_job SET initial_rough_cut_id=? WHERE id=?", reservation.id(), id);
                }
                wakeups.readyForJob(id);
                return snapshot(job(id, true));
            });
        } catch (DuplicateKeyException concurrentCreate) {
            // A cross-video idempotency-key race can lose its INSERT. The whole
            // losing transaction rolls back before this fresh lookup.
            return transaction.execute(status -> {
                List<String> existing = jdbc.queryForList("SELECT id FROM analysis_job WHERE idempotency_key=?", String.class, key);
                if (existing.isEmpty()) { throw concurrentCreate; }
                return existingCreate(existing.getFirst(), videoId, config, suppliedFields, requestHash, roughCut);
            });
        }
    }

    private static int analysisProtocol(String type, boolean subtitles, boolean chunkedAsr, int localProtocol) {
        if ("ASR".equals(type)) {
            if (subtitles) return UploadedSubtitles.PROTOCOL;
            if (localProtocol > 0) return localProtocol;
            if (chunkedAsr) return ChunkedAsr.PROTOCOL;
        }
        return subtitles && "MEDIA".equals(type) ? UploadedSubtitles.SILENT_MEDIA_PROTOCOL : 1;
    }

    /** A new text budget and generation, backed by immutable completed preparation. */
    public JobSnapshot resumeFromAsr(String sourceJobId, ResumeFromAsrRequest request, String idempotencyKey) {
        String sourceId = uuid(sourceJobId, "INVALID_JOB_ID");
        String key = identifier(idempotencyKey, "idempotency key");
        int budget = request == null || request.maxTextCalls() == null ? 12 : quota(request.maxTextCalls(), 100);
        return resumeFromAsr(sourceId, budget, key, null);
    }

    public JobSnapshot resumeFromAsrWithRoughCut(String sourceJobId, JsonNode request, String idempotencyKey) {
        if (request == null || !request.isObject() || !Set.of("max_text_calls", "reservation_id").equals(request.propertyNames())) {
            throw invalidRoughCutResume();
        }
        JsonNode budget = request.path("max_text_calls"), reservationId = request.path("reservation_id");
        if (!budget.isIntegralNumber() || !budget.canConvertToInt() || budget.intValue() < 1 || budget.intValue() > 100
                || !reservationId.isString() || !reservationId.asText().matches("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")) {
            throw invalidRoughCutResume();
        }
        String sourceId = uuid(sourceJobId, "INVALID_JOB_ID");
        String key = identifier(idempotencyKey, "idempotency key");
        return resumeFromAsr(sourceId, budget.intValue(), key, reservationId.asText());
    }

    private static JobException invalidRoughCutResume() {
        return bad("INVALID_RESUME_ROUGH_CUT", "An analysis text request limit and the original rough-cut reservation ID are required");
    }

    private JobSnapshot resumeFromAsr(String sourceId, int budget, String key, String reservationId) {
        String resumeInput = "resume-from-asr\n" + sourceId + "\n" + budget;
        String requestHash = sha256(reservationId == null ? resumeInput : resumeInput + "\nwith-rough-cut\n" + reservationId);
        // Only an unlocked routing hint is read first. Never acquire the source
        // parent before its video: create serializes generations video -> job.
        String videoId = String.valueOf(job(sourceId, false).get("video_id"));
        try {
            return transaction.execute(status -> {
                List<Map<String, Object>> videos = jdbc.queryForList("SELECT id,content_hash FROM video_asset WHERE id=? FOR UPDATE", videoId);
                if (videos.isEmpty()) throw missing("VIDEO_NOT_FOUND", "Video was not found");
                JobSnapshot replay = existingResume(key, requestHash);
                if (replay != null) return replay;
                Map<String, Object> source = job(sourceId, true);
                if (!videoId.equals(source.get("video_id"))) throw conflict("PREPARATION_SOURCE_INVALID", "Source video identity changed");
                String sourceStatus = String.valueOf(source.get("status"));
                if (reservationId != null && !"FAILED".equals(sourceStatus)) {
                    throw conflict("DEFERRED_ROUGH_CUT_NOT_WAITING", "Only a failed analysis can transfer its waiting rough-cut reservation");
                }
                List<StageRow> sourceStages = stages(sourceId, true);
                Map<String, Object> sourceConfig = readConfig(source);
                String blocked = AnalysisRecoveryPolicy.resumeBlockReason(sourceStatus, sourceConfig, sourceStages);
                if (blocked != null) throw conflict(blocked, "Completed media and ASR from a terminal topic analysis are required");
                String sourceHash = String.valueOf(videos.getFirst().get("content_hash"));
                Map<String, Object> preparation = new TreeMap<>();
                preparation.put("schema_version", 1);
                preparation.put("source_job_id", sourceId);
                preparation.put("video_id", videoId);
                preparation.put("source_generation", ((Number) source.get("generation")).intValue());
                preparation.put("source_hash", sourceHash);
                preparation.put("asr_model", sourceConfig.get("asr_model"));
                boolean silentPreparation = false;
                for (String type : List.of("MEDIA", "ASR")) {
                    StageRow stage = sourceStages.stream().filter(row -> type.equals(row.stageType())).findFirst().orElseThrow();
                    // Verifies manifest identity and all pinned audio/media-info/
                    // transcript bytes. The original video is deliberately not
                    // opened here; the worker verifies it before execution.
                    var verified = verifyAnalysisManifest(stage, artifactIdentity(stage, source), stage.manifestKey(), stage.manifestHash());
                    if ("MEDIA".equals(type)) {
                        silentPreparation = !hasAudio(verified);
                        if (silentPreparation && !UploadedSubtitles.SOURCE.equals(sourceConfig.get("transcript_source"))) {
                            throw conflict("PREPARATION_SOURCE_INVALID", "Only an uploaded subtitle analysis can reuse silent media");
                        }
                    }
                    preparation.put(type.toLowerCase(java.util.Locale.ROOT), Map.of("id", stage.id(), "attempt", stage.attempt(),
                            "manifest_key", stage.manifestKey(), "manifest_hash", stage.manifestHash()));
                }
                Map<String, Object> defaults = config(null);
                Map<String, Object> nextConfig = new TreeMap<>(sourceConfig);
                nextConfig.put("text_model", defaults.get("text_model"));
                nextConfig.put("text_fallback_models", defaults.get("text_fallback_models"));
                nextConfig.put("max_text_calls", budget);
                nextConfig.put("max_asr_submissions", 0);
                nextConfig.remove(ChunkedAsr.CONFIG_KEY);
                // A new text budget is an explicit upgrade from excerpts to semantic chapters.
                nextConfig.remove(TranscriptIndex.CONFIG_KEY);
                // Preserve published transcript identity when the new attempt copies preparation.
                Object transcriptSource = nextConfig.remove("transcript_source");
                Object subtitleHash = nextConfig.remove("subtitle_sha256");
                // Missing historical OCR settings had prefix/16 semantics.
                nextConfig.putIfAbsent("ocr_sampling", "prefix");
                nextConfig.putIfAbsent("ocr_max_frames", 16);
                nextConfig = config(nextConfig);
                if (UploadedSubtitles.SOURCE.equals(transcriptSource)) {
                    nextConfig.put("transcript_source", transcriptSource);
                    nextConfig.put("subtitle_sha256", subtitleHash);
                }
                String configJson = JSON.writeValueAsString(nextConfig), configHash = sha256(configJson);
                String preparationJson = JSON.writeValueAsString(preparation);
                int generation = jdbc.queryForObject("SELECT COALESCE(MAX(generation),0)+1 FROM analysis_job WHERE video_id=?", Integer.class, videoId);
                String id = UUID.randomUUID().toString();
                jdbc.update("INSERT INTO analysis_job (id,video_id,generation,idempotency_key,request_hash,config_hash,config_json,status,max_text_calls,max_asr_submissions,resumed_from_job_id,preparation_source_json) VALUES (?,?,?,?,?,?,?,'QUEUED',?,0,?,?)",
                        id, videoId, generation, key, requestHash, configHash, configJson, budget, sourceId, preparationJson);
                for (String type : FLOW) {
                    int protocol = silentPreparation && Set.of("MEDIA", "ASR").contains(type) ? UploadedSubtitles.SILENT_MEDIA_PROTOCOL : 1;
                    jdbc.update("INSERT INTO job_stage (id,job_id,owner_id,stage_type,shard_key,status,input_hash,required_worker_protocol) VALUES (?,?,?,?,'0',?,?,?)",
                            UUID.randomUUID().toString(), id, id, type, "MEDIA".equals(type) ? "READY" : "BLOCKED",
                            sha256(sourceHash + "\n" + configHash + "\n" + sha256(preparationJson) + "\n" + type + "\n0"), protocol);
                }
                if (reservationId != null) {
                    var reservation = deferredRoughCuts.transferToResumedAnalysis(reservationId, sourceId,
                            ((Number) source.get("generation")).intValue(), id, generation, videoId, sourceHash);
                    jdbc.update("UPDATE analysis_job SET initial_rough_cut_id=? WHERE id=?", reservation.id(), id);
                }
                wakeups.readyForJob(id);
                return snapshot(job(id, true));
            });
        } catch (DuplicateKeyException collision) {
            return transaction.execute(status -> {
                JobSnapshot replay = existingResume(key, requestHash);
                if (replay == null) throw collision;
                return replay;
            });
        }
    }

    private JobSnapshot existingResume(String key, String requestHash) {
        List<Map<String, Object>> receipts = jdbc.queryForList("SELECT id,request_hash FROM analysis_job WHERE idempotency_key=?", key);
        if (receipts.isEmpty()) return null;
        // Reject a foreign receipt without locking an unrelated video's job.
        if (!requestHash.equals(receipts.getFirst().get("request_hash"))) throw conflict("IDEMPOTENCY_CONFLICT", "Idempotency key belongs to different job input");
        return snapshot(job(String.valueOf(receipts.getFirst().get("id")), true));
    }

    public JobPage list(int limit, int offset) {
        if (limit < 1 || limit > 100 || offset < 0) { throw bad("INVALID_ARGUMENT", "limit must be 1..100 and offset nonnegative"); }
        return transaction.execute(status -> {
            List<String> ids = jdbc.queryForList("SELECT id FROM analysis_job ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?", String.class, limit, offset);
            // Match detail reads: a stage cannot change between reading the
            // parent's state_version and computing the public action policy.
            return new JobPage(ids.stream().map(id -> snapshot(job(id, true))).toList(), limit, offset);
        });
    }

    public JobSnapshot get(String jobId) {
        String id = uuid(jobId, "INVALID_JOB_ID");
        return transaction.execute(status -> snapshot(job(id, true)));
    }

    public JobSnapshot submission(String idempotencyKey) {
        String key = identifier(idempotencyKey, "idempotency key");
        return transaction.execute(status -> {
            List<String> ids = jdbc.queryForList("SELECT id FROM analysis_job WHERE idempotency_key=?", String.class, key);
            if (ids.isEmpty()) throw missing("JOB_SUBMISSION_NOT_FOUND", "Analysis submission was not found");
            return snapshot(job(ids.getFirst(), true));
        });
    }

    public CurrentRequest roughCutSubmission(String idempotencyKey) {
        return deferredRoughCuts.initialSubmission(identifier(idempotencyKey, "idempotency key"));
    }

    public JobSnapshot cancel(String jobId) {
        String id = uuid(jobId, "INVALID_JOB_ID");
        return transaction.execute(status -> {
            Map<String, Object> job = job(id, true);
            if ("CANCELLED".equals(job.get("status"))) { return snapshot(job); }
            if (!actions(job, stages(id, true)).canCancel()) { throw conflict("JOB_NOT_CANCELLABLE", "A completed job cannot be cancelled"); }
            jdbc.update("UPDATE job_stage SET status='CANCELLED',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,updated_at=CURRENT_TIMESTAMP(6) WHERE job_id=? AND owner_type='ANALYSIS' AND status NOT IN ('SUCCEEDED','SKIPPED')", id);
            touch(id, "CANCELLED");
            jdbc.update("UPDATE deferred_rough_cut SET status='CANCELLED' WHERE active_job_id=? AND status='WAITING'", id);
            wakeups.releasedForOwner("ANALYSIS", id);
            return snapshot(job(id, true));
        });
    }

    public JobSnapshot retry(String jobId) {
        String id = uuid(jobId, "INVALID_JOB_ID");
        return transaction.execute(status -> {
            Map<String, Object> job = job(id, true);
            JobActions actions = actions(job, stages(id, true));
            if (!actions.canRetry()) {
                String message = "ATTEMPTS_EXHAUSTED".equals(actions.retryBlockReason())
                        ? "Execution attempts are exhausted; create a new analysis job"
                        : "TEXT_RECOVERY_EXHAUSTED".equals(actions.retryBlockReason())
                        ? "This text recovery round is exhausted; continue from completed ASR with a new text budget"
                        : "Only failed jobs with failed stages can be retried";
                throw conflict(actions.retryBlockReason(), message);
            }
            jdbc.update("UPDATE job_stage SET status='READY',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,next_run_at=CURRENT_TIMESTAMP(6),error_code=NULL,diagnostic_json=NULL,asr_replacement_authorized_attempt=CASE WHEN required_worker_protocol=? THEN attempt+1 ELSE NULL END,updated_at=CURRENT_TIMESTAMP(6) WHERE job_id=? AND owner_type='ANALYSIS' AND status='FAILED'", ChunkedAsr.PROTOCOL, id);
            touch(id, "RUNNING");
            wakeups.readyForJob(id);
            return snapshot(job(id, true));
        });
    }

    public List<ReadyStage> ready(String stageType, int limit) {
        return ready(stageType, limit, null);
    }

    public List<ReadyStage> ready(String stageType, int limit, String jobId) {
        return ready(stageType,limit,jobId,null,null);
    }
    public List<ReadyStage> ready(String stageType,int limit,String jobId,String workerId,String sessionId){
        if (limit < 1 || limit > 100) { throw bad("INVALID_ARGUMENT", "limit must be 1..100"); }
        if (stageType != null && !FLOW.contains(stageType) && !Set.of("EXPORT_CLIP","CAPTION_PROOFREAD","ANCHOR_CLIP","AGENT_VISUAL","AGENT_VISUAL_FOCUS","AGENT_EVIDENCE","VISUAL_ROUGH_CUT").contains(stageType)) { throw bad("INVALID_ARGUMENT", "Unknown stage type"); }
        String targetJob = jobId == null ? null : uuid(jobId, "INVALID_JOB_ID");
        if((workerId==null)!=(sessionId==null))throw bad("INVALID_ARGUMENT","Worker and session are required together");
        WorkerCapacityService.ReadyCapabilities capabilities=workerId==null?null:workers.readyCapabilities(workerId,sessionId,targetJob);
        if(capabilities!=null&&(capabilities.types().isEmpty()||stageType!=null&&!capabilities.types().contains(stageType)))return List.of();
        if(capabilities!=null&&targetJob==null)targetJob=capabilities.target();
        String predicate = stageType == null ? "" : " AND s.stage_type=?";
        List<Object> parameters = new ArrayList<>();
        if (stageType != null) { parameters.add(stageType); }
        if (targetJob != null) { predicate += " AND s.job_id=?"; parameters.add(targetJob); }
        List<Integer> protocols=capabilities==null?List.of(1):capabilities.protocols();
        predicate+=" AND s.required_worker_protocol IN ("+String.join(",",java.util.Collections.nCopies(protocols.size(),"?"))+")";parameters.addAll(protocols);
        if(capabilities!=null){predicate+=" AND s.stage_type IN ("+String.join(",",java.util.Collections.nCopies(capabilities.types().size(),"?"))+")";parameters.addAll(capabilities.types());}
        parameters.add(limit);
        return jdbc.query("SELECT s.* FROM job_stage s JOIN analysis_job j ON j.id=s.job_id LEFT JOIN export_job e ON s.owner_type='EXPORT' AND e.id=s.owner_id AND e.job_id=s.job_id LEFT JOIN clip_request c ON s.owner_type='CLIP_REQUEST' AND c.id=s.owner_id AND c.job_id=s.job_id LEFT JOIN agent_turn a ON s.owner_type='AGENT_TURN' AND a.id=s.owner_id AND a.job_id=s.job_id WHERE s.status='READY' AND s.next_run_at<=CURRENT_TIMESTAMP(6) AND ((s.owner_type='ANALYSIS' AND j.status IN ('QUEUED','RUNNING')) OR (s.owner_type='EXPORT' AND j.status='REVIEW_READY' AND e.status IN ('QUEUED','RUNNING')) OR (s.owner_type='CLIP_REQUEST' AND j.status='REVIEW_READY' AND c.status IN ('QUEUED','RUNNING')) OR (s.owner_type='AGENT_TURN' AND j.status='REVIEW_READY' AND a.status IN ('QUEUED','RUNNING')))" + predicate + " ORDER BY s.next_run_at,s.id LIMIT ?",
                (row, index) -> new ReadyStage(row.getString("id"), row.getString("job_id"), row.getString("stage_type"), row.getString("shard_key"), instant(row, "next_run_at"),row.getInt("required_worker_protocol")==1?null:row.getInt("required_worker_protocol")), parameters.toArray());
    }

    public ClaimResult claim(ClaimRequest request) {
        if (request == null) { throw bad("INVALID_ARGUMENT", "A claim request is required"); }
        String stageId = uuid(request.stageId(), "INVALID_STAGE_ID");
        String worker = identifier(request.workerId(), "worker_id");
        String claimId = identifier(request.claimRequestId(), "claim_request_id");
        String targetJob = request.jobId() == null ? null : uuid(request.jobId(), "INVALID_JOB_ID");
        String session = request.sessionId() == null ? null : WorkerCapacityService.uuid(request.sessionId());
        // Preserve existing unscoped receipt identities. A scoped claim adds
        // its target so a lost response cannot resume under different inputs.
        String requestHash = sha256(stageId + "\n" + worker + (targetJob == null ? "" : "\n" + targetJob));
        return transaction.execute(status -> {
            StageParent parent = lockParent(stageId);
            Map<String, Object> job = parent.analysis();
            String jobId = String.valueOf(job.get("id"));
            if (targetJob != null && !targetJob.equals(jobId)) {
                throw conflict("CLAIM_TARGET_CHANGED", "Stage does not belong to the requested analysis job");
            }
            StageRow stage = parent.stage();
            Instant now = dbNow();
            int inserted = jdbc.update("INSERT IGNORE INTO stage_claim_request (worker_id,claim_request_id,request_hash,stage_id,worker_session_id,outcome) VALUES (?,?,?,?,?,'PENDING')", worker, claimId, requestHash, stageId, session);
            Map<String, Object> receipt = jdbc.queryForMap("SELECT * FROM stage_claim_request WHERE worker_id=? AND claim_request_id=? FOR UPDATE", worker, claimId);
            if (!requestHash.equals(receipt.get("request_hash"))) { throw conflict("IDEMPOTENCY_CONFLICT", "Claim request ID belongs to a different request"); }
            if (inserted == 0) {
                if (!java.util.Objects.equals(session, receipt.get("worker_session_id"))) { return noClaim("EXPIRED", stageId); }
                workers.admit(worker, session, stage.stageType(), jobId, false,stage.requiredWorkerProtocol());
                if (!"CLAIMED".equals(receipt.get("outcome"))) {
                    return noClaim("EXPIRED".equals(receipt.get("outcome")) ? "EXPIRED" : "NO_CAPACITY".equals(receipt.get("outcome")) ? "NO_CAPACITY" : "NO_WORK", stageId);
                }
                boolean valid = stage.status().equals("RUNNING") && activeParent(parent)
                        && stage.attempt() == ((Number) receipt.get("attempt")).intValue()
                        && sameToken(stage.runToken(), String.valueOf(receipt.get("run_token")))
                        && stage.leaseUntil().isAfter(now) && stage.hardDeadlineAt().isAfter(now);
                if (!valid) {
                    jdbc.update("UPDATE stage_claim_request SET outcome='EXPIRED' WHERE worker_id=? AND claim_request_id=?", worker, claimId);
                    return noClaim("EXPIRED", stageId);
                }
                return claimed("ALREADY_CLAIMED", stage, job);
            }
            if(stage.requiredWorkerProtocol()!=1)workers.admit(worker,session,stage.stageType(),jobId,false,stage.requiredWorkerProtocol());
            if (!activeParent(parent) || !stage.status().equals("READY") || stage.nextRunAt().isAfter(now)) {
                jdbc.update("UPDATE stage_claim_request SET outcome='NO_WORK' WHERE worker_id=? AND claim_request_id=?", worker, claimId);
                return noClaim("NO_WORK", stageId);
            }
            if (stage.attempt() >= maxAttempts) {
                terminalFailure(stage, "ATTEMPTS_EXHAUSTED");
                jdbc.update("UPDATE stage_claim_request SET outcome='NO_WORK' WHERE worker_id=? AND claim_request_id=?", worker, claimId);
                return noClaim("NO_WORK", stageId);
            }
            if (!workers.admit(worker, session, stage.stageType(), jobId, true,stage.requiredWorkerProtocol())) {
                jdbc.update("UPDATE stage_claim_request SET outcome='NO_CAPACITY' WHERE worker_id=? AND claim_request_id=?", worker, claimId);
                return noClaim("NO_CAPACITY", stageId);
            }
            String token = UUID.randomUUID().toString();
            int seconds = LocalWhisperAsr.protocol(stage.requiredWorkerProtocol())
                    ? localWhisperHardDeadlineSeconds : hardDeadlineSeconds;
            Instant deadline = now.plusSeconds(seconds);
            Instant lease = minimum(now.plusSeconds(leaseSeconds), deadline);
            jdbc.update("UPDATE job_stage SET status='RUNNING',attempt=attempt+1,run_token=?,worker_id=?,worker_session_id=?,lease_until=?,hard_deadline_at=?,error_code=NULL,diagnostic_json=NULL,text_progress_json=NULL,render_progress_json=NULL,topic_completed_windows=NULL,topic_total_windows=NULL,oss_prepared_manifest_hash=NULL,oss_prepared_clip_hash=NULL,oss_prepared_clip_bytes=NULL,updated_at=CURRENT_TIMESTAMP(6) WHERE id=? AND status='READY'",
                    token, worker, session, timestamp(lease), timestamp(deadline), stageId);
            StageRow current = stage(stageId, true);
            jdbc.update("UPDATE stage_claim_request SET outcome='CLAIMED',attempt=?,run_token=? WHERE worker_id=? AND claim_request_id=?", current.attempt(), token, worker, claimId);
            touchParent(current, "RUNNING");
            return claimed("CLAIMED", current, job(jobId, true));
        });
    }

    public StageActionResult heartbeat(String stageId, Credential credential) {
        return transaction.execute(status -> {
            LockedStage locked = lockActiveStage(stageId, credential);
            if (!locked.stage().hardDeadlineAt().isAfter(locked.dbNow())) { throw stale(); }
            Instant lease = minimum(locked.dbNow().plusSeconds(leaseSeconds), locked.stage().hardDeadlineAt());
            jdbc.update("UPDATE job_stage SET lease_until=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", timestamp(lease), locked.stage().id());
            touchParent(locked.stage(), null);
            return action("ACCEPTED", locked.stage().id());
        });
    }

    public StageActionResult checkpoint(String stageId, CheckpointRequest request) {
        if (request == null) { throw bad("INVALID_ARGUMENT", "A checkpoint request is required"); }
        return transaction.execute(status -> {
            LockedStage locked = lockActiveStage(stageId, request.credential());
            StageRow stage = locked.stage();
            if (stage.requiredWorkerProtocol() == LocalWhisperAsr.PROTOCOL) {
                throw conflict("CHECKPOINT_NOT_SUPPORTED", "Local Whisper retries use a new execution attempt");
            }
            boolean chunkedAsr = stage.requiredWorkerProtocol() == ChunkedAsr.PROTOCOL;
            boolean checkpointedWhisper = stage.requiredWorkerProtocol() == LocalWhisperAsr.CHECKPOINT_PROTOCOL;
            if (chunkedAsr && !stage.leaseUntil().isAfter(locked.dbNow())) throw stale();
            artifactKey(stage, request.checkpointKey(), false);
            hash(request.checkpointHash(), "INVALID_MANIFEST_HASH");
            var parent = job(locked.jobId(), false);
            var identity = artifactIdentity(stage, parent);
            LocalWhisperCheckpoint localCheckpoint = null;
            if (checkpointedWhisper) {
                requireLocalWhisperContext(stage, readConfig(parent), parent.get("preparation_source_json"));
                var source = whisperMedia(stage, parent, true);
                localCheckpoint = new LocalWhisperCheckpoint(artifactVerifier, identity, stage,
                        LocalWhisperAsr.readSource(artifactVerifier, source.identity(), source.manifest()));
            }
            if (request.checkpointKey().equals(stage.checkpointKey())) {
                if (!request.checkpointHash().equals(stage.checkpointHash())) { throw conflict("CHECKPOINT_CONFLICT", "An immutable checkpoint has a different hash"); }
                if (localCheckpoint == null) artifactVerifier.verifyCheckpoint(request.checkpointKey(), request.checkpointHash(), identity);
                else {
                    localCheckpoint.verifyReplay();
                    requireLiveDeadline(stage, dbNow());
                }
                return action("ALREADY_APPLIED", stage.id());
            }
            if (chunkedAsr || localCheckpoint != null) {
                AsrChunkProgress progress = localCheckpoint != null
                        ? localCheckpoint.append(request.checkpointKey(), request.checkpointHash())
                        : artifactVerifier.verifyAsrChunkCheckpoint(request.checkpointKey(), request.checkpointHash(),
                        identity, stage.inputHash(), stage.checkpointKey(), stage.checkpointHash());
                if (checkpointedWhisper) requireLiveDeadline(stage, dbNow());
                jdbc.update("UPDATE job_stage SET checkpoint_key=?,checkpoint_hash=?,asr_completed_chunks=?,asr_total_chunks=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",
                        request.checkpointKey(), request.checkpointHash(), progress.completedChunks(), progress.totalChunks(), stage.id());
            } else {
                artifactVerifier.verifyCheckpoint(request.checkpointKey(), request.checkpointHash(), identity);
                jdbc.update("UPDATE job_stage SET checkpoint_key=?,checkpoint_hash=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", request.checkpointKey(), request.checkpointHash(), stage.id());
            }
            touchParent(stage, null);
            return action("ACCEPTED", stage.id());
        });
    }
    public StageActionResult textProgress(String stageId,TextProgressRequest request){
        if(request==null)throw bad("INVALID_ARGUMENT","Text progress is required");
        Map<String,Object> progress=TextExecutionPolicy.progress(request.progress());
        return transaction.execute(status->{
            LockedStage locked=lockActiveStage(stageId,request.credential());
            if(!Set.of("SEGMENT","CAPTION_PROOFREAD","ANCHOR_CLIP","AGENT_VISUAL","AGENT_VISUAL_FOCUS","AGENT_EVIDENCE","VISUAL_ROUGH_CUT").contains(locked.stage().stageType())||isExport(locked.stage()))throw conflict("MODEL_KIND_CONFLICT","Only text stages can publish recovery progress");
            String serialized=TextExecutionPolicy.serialize(progress);
            String existing=jdbc.queryForObject("SELECT text_progress_json FROM job_stage WHERE id=?",String.class,locked.stage().id());
            if(existing!=null&&progress.equals(TextExecutionPolicy.readProgress(existing)))return action("ALREADY_APPLIED",locked.stage().id());
            jdbc.update("UPDATE job_stage SET text_progress_json=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",serialized,locked.stage().id());
            touchParent(locked.stage(),null);
            return action("ACCEPTED",locked.stage().id());
        });
    }

    public StageActionResult renderProgress(String stageId,tools.jackson.databind.JsonNode request){
        final List<String> phases=List.of("PREPARING","ENCODING","VALIDATING","PUBLISHING");
        final Credential execution;final long sequence,processed,total;final String phase;
        try{
            CaptionRenderSpec.fields(request,Set.of("attempt","run_token","sequence","phase","processed_ms","total_ms"));
            execution=new Credential((int)CaptionRenderSpec.number(request,"attempt",1,Integer.MAX_VALUE),CaptionRenderSpec.text(request,"run_token"));
            sequence=CaptionRenderSpec.number(request,"sequence",1,CaptionRenderSpec.MAX_SAFE);phase=CaptionRenderSpec.text(request,"phase");
            processed=CaptionRenderSpec.number(request,"processed_ms",0,CaptionRenderSpec.MAX_SAFE);total=CaptionRenderSpec.number(request,"total_ms",1,CaptionRenderSpec.MAX_SAFE);
            if(!phases.contains(phase)||processed>total)throw new IllegalArgumentException();
        }catch(RuntimeException invalid){throw bad("INVALID_RENDER_PROGRESS","Invalid render progress payload");}
        return transaction.execute(status->{
            LockedStage locked=lockActiveStage(stageId,execution);
            if(!isExport(locked.stage())||!"EXPORT_CLIP".equals(locked.stage().stageType()))throw conflict("RENDER_PROGRESS_NOT_SUPPORTED","Only captioned exports may publish render progress");
            Map<String,Object> owner=exports.lockOwner(locked.stage().ownerId(),locked.jobId());
            if(!"CAPTIONED".equals(owner.get("render_mode")))throw conflict("RENDER_PROGRESS_NOT_SUPPORTED","Only captioned exports may publish render progress");
            var spec=exports.captionRenderFrozen(owner).path("caption_render");
            if(total!=spec.path("input_media").path("duration_ms").longValue())throw bad("INVALID_RENDER_PROGRESS","Render duration does not match the frozen input");
            String previous=jdbc.queryForObject("SELECT render_progress_json FROM job_stage WHERE id=?",String.class,locked.stage().id());
            if(previous!=null){var old=JSON.readTree(previous);
                if(sequence<=old.path("sequence").longValue())return action("ALREADY_APPLIED",locked.stage().id());
                if(phases.indexOf(phase)<phases.indexOf(old.path("phase").asText())||processed<old.path("processed_ms").longValue())throw bad("INVALID_RENDER_PROGRESS","Render progress cannot move backwards");}
            Map<String,Object> progress=new TreeMap<>();progress.put("sequence",sequence);progress.put("phase",phase);progress.put("processed_ms",processed);progress.put("total_ms",total);progress.put("updated_at",locked.dbNow().toString());
            jdbc.update("UPDATE job_stage SET render_progress_json=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",JSON.writeValueAsString(progress),locked.stage().id());
            touchParent(locked.stage(),null);return action("ACCEPTED",locked.stage().id());
        });
    }

    public StageActionResult topicWindowProgress(String stageId, JsonNode request) {
        if (request == null || !request.isObject() || !request.propertyNames().equals(TOPIC_PROGRESS_FIELDS)
                || !request.path("attempt").isIntegralNumber() || !request.path("attempt").canConvertToInt()
                || !request.path("run_token").isTextual()
                || !request.path("completed_windows").isIntegralNumber() || !request.path("completed_windows").canConvertToInt()
                || !request.path("total_windows").isIntegralNumber() || !request.path("total_windows").canConvertToInt()) {
            throw invalidTopicProgress();
        }
        var credential = new Credential(request.path("attempt").intValue(), request.path("run_token").textValue());
        int completed = request.path("completed_windows").intValue();
        int total = request.path("total_windows").intValue();
        if (total < 1 || total > MAX_TOPIC_WINDOWS || completed < 0 || completed > total) throw invalidTopicProgress();

        return transaction.execute(status -> {
            var locked = lockActiveStage(stageId, credential);
            var stage = locked.stage();
            if (!stage.leaseUntil().isAfter(locked.dbNow())) throw stale();
            if (!"ANALYSIS".equals(stage.ownerType()) || !"SEGMENT".equals(stage.stageType())
                    || !"topics".equals(readConfig(job(locked.jobId(), false)).get("analysis_mode"))) {
                throw conflict("TOPIC_WINDOW_PROGRESS_NOT_SUPPORTED", "Only topic analysis stages can publish topic window progress");
            }
            var previous = stage.topicWindowProgress();
            if (previous != null && total != previous.totalWindows()) throw invalidTopicProgress();
            if (previous != null && completed <= previous.completedWindows()) return action("ALREADY_APPLIED", stage.id());
            jdbc.update("UPDATE job_stage SET topic_completed_windows=?,topic_total_windows=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",
                    completed, total, stage.id());
            touchParent(stage, null);
            return action("ACCEPTED", stage.id());
        });
    }

    private static JobException invalidTopicProgress() {
        return bad("INVALID_TOPIC_WINDOW_PROGRESS", "Invalid topic window progress payload");
    }

    /** Publish bytes while the Worker keeps its lease alive. No DB lock spans the OSS request. */
    public Map<String, String> prepareExport(String stageId, CompleteRequest request) {
        if (request == null) throw bad("INVALID_ARGUMENT", "An export publication request is required");
        if (!exports.requiresOssPublication()) throw conflict("OSS_EXPORT_NOT_ENABLED", "OSS export publication is disabled");
        String id = uuid(stageId, "INVALID_STAGE_ID");
        credential(request.credential());
        record Admission(StageRow stage, Map<String, Object> job, boolean prepared) {}
        Admission admitted = transaction.execute(status -> {
            StageParent parent = lockParent(id);
            StageRow stage = parent.stage();
            if (!matches(stage, request.credential())) throw stale();
            requireExportPublication(stage, request);
            if ("SUCCEEDED".equals(stage.status())) {
                if (!request.manifestHash().equals(stage.manifestHash()) || !request.manifestKey().equals(stage.manifestKey())) {
                    throw conflict("RESULT_CONFLICT", "This completed attempt already has a different immutable result");
                }
                if (!request.manifestHash().equals(preparedManifest(id))) throw conflict("OSS_EXPORT_NOT_PREPARED", "Export was not prepared in OSS");
                return new Admission(stage, parent.analysis(), true);
            }
            requirePublicationLease(parent, request.credential());
            String previous = preparedManifest(id);
            if (previous != null && !previous.equals(request.manifestHash())) {
                throw conflict("RESULT_CONFLICT", "This attempt already prepared a different immutable export");
            }
            return new Admission(stage, parent.analysis(), previous != null);
        });
        if (admitted.prepared()) return Map.of("outcome", "ALREADY_APPLIED");

        var publication = exports.preparePublication(admitted.stage(), admitted.job(), request.manifestKey(), request.manifestHash());
        exports.uploadPublication(publication);

        return transaction.execute(status -> {
            StageParent parent = lockParent(id);
            StageRow stage = parent.stage();
            String previous = preparedManifest(id);
            if (previous != null && previous.equals(request.manifestHash()) && matches(stage, request.credential())
                    && "SUCCEEDED".equals(stage.status())) return Map.of("outcome", "ALREADY_APPLIED");
            requirePublicationLease(parent, request.credential());
            if (previous != null && !previous.equals(request.manifestHash())) {
                throw conflict("RESULT_CONFLICT", "This attempt already prepared a different immutable export");
            }
            if (previous != null) return Map.of("outcome", "ALREADY_APPLIED");
            jdbc.update("UPDATE job_stage SET oss_prepared_manifest_hash=?,oss_prepared_clip_hash=?,oss_prepared_clip_bytes=? WHERE id=?",
                    request.manifestHash(), publication.hash(), publication.sizeBytes(), id);
            return Map.of("outcome", "ACCEPTED");
        });
    }

    private void requireExportPublication(StageRow stage, CompleteRequest request) {
        if (!isExport(stage) || !"EXPORT_CLIP".equals(stage.stageType())) {
            throw conflict("OSS_EXPORT_NOT_SUPPORTED", "Only export stages can prepare OSS publication");
        }
        artifactKey(stage, request.manifestKey(), true);
        hash(request.manifestHash(), "INVALID_MANIFEST_HASH");
    }

    private void requirePublicationLease(StageParent parent, Credential execution) {
        requireActive(parent, execution);
        Instant now = dbNow();
        if (!parent.stage().hardDeadlineAt().isAfter(now) || !parent.stage().leaseUntil().isAfter(now)) throw stale();
    }

    private String preparedManifest(String id) {
        return jdbc.queryForObject("SELECT oss_prepared_manifest_hash FROM job_stage WHERE id=?", String.class, id);
    }

    public StageActionResult complete(String stageId, CompleteRequest request) {
        if (request == null) { throw bad("INVALID_ARGUMENT", "A completion request is required"); }
        String id = uuid(stageId, "INVALID_STAGE_ID");
        credential(request.credential());
        return transaction.execute(status -> {
            StageParent parent = lockParent(id);
            Map<String, Object> job = parent.analysis();
            String jobId = String.valueOf(job.get("id"));
            StageRow stage = parent.stage();
            if (!isExport(stage) && "CANCELLED".equals(job.get("status"))) { throw stale(); }
            if (stage.status().equals("SUCCEEDED") && matches(stage, request.credential())) {
                artifactKey(stage, request.manifestKey(), true);
                hash(request.manifestHash(), "INVALID_MANIFEST_HASH");
                if (!request.manifestHash().equals(stage.manifestHash()) || !request.manifestKey().equals(stage.manifestKey())) {
                    throw conflict("RESULT_CONFLICT", "This completed attempt already has a different immutable result");
                }
                if (isExport(stage)) exports.verifyAppliedResult(stage, job);
                else verifyResult(stage, job, request);
                return new StageActionResult("ALREADY_APPLIED", stageSnapshot(stage, false));
            }
            requireActive(parent, request.credential());
            requireLiveDeadline(stage, dbNow());
            artifactKey(stage, request.manifestKey(), true);
            hash(request.manifestHash(), "INVALID_MANIFEST_HASH");
            ArtifactVerifier.VerifiedManifest manifest;
            boolean publishedInOss = false;
            if (isExport(stage)) {
                var preparation = jdbc.queryForMap("SELECT oss_prepared_manifest_hash,oss_prepared_clip_hash,oss_prepared_clip_bytes FROM job_stage WHERE id=?", id);
                String previous = (String) preparation.get("oss_prepared_manifest_hash");
                if ((previous != null || exports.requiresOssPublication()) && !request.manifestHash().equals(previous)) {
                    throw conflict("OSS_EXPORT_NOT_PREPARED", "Prepare this exact export in OSS before completing it");
                }
                publishedInOss = previous != null;
                manifest = publishedInOss
                        ? exports.verifyPreparedResult(stage, job, request.manifestKey(), request.manifestHash(),
                            (String) preparation.get("oss_prepared_clip_hash"), ((Number) preparation.get("oss_prepared_clip_bytes")).longValue())
                        : verifyResult(stage, job, request);
            } else {
                manifest = verifyResult(stage, job, request);
            }
            if (stage.requiredWorkerProtocol() == LocalWhisperAsr.CHECKPOINT_PROTOCOL) requireLiveDeadline(stage, dbNow());
            jdbc.update("UPDATE job_stage SET status='SUCCEEDED',lease_until=NULL,manifest_key=?,manifest_hash=?,error_code=NULL,diagnostic_json=NULL,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", request.manifestKey(), request.manifestHash(), id);
            if (isExport(stage)) { exports.recordSuccess(stage, manifest, publishedInOss); }
            else if (isClipRequest(stage)) { clips.recordSuccess(stage,job,manifest); }
            else if (isAgentTurn(stage)) { agents.recordSuccess(stage,job,manifest); }
            else { advance(jobId, stage.stageType()); }
            touchParent(stage, null);
            wakeups.released(id);
            return action("ACCEPTED", id);
        });
    }

    public StageActionResult fail(String stageId, FailRequest request) {
        if (request == null || request.errorCode() == null || !request.errorCode().matches("[A-Z0-9_]{1,64}")) {
            throw bad("INVALID_ARGUMENT", "A safe error_code is required");
        }
        return transaction.execute(status -> {
            LockedStage locked = lockActiveStage(stageId, request.credential());
            Map<String, Object> diagnostic = StageDiagnostics.create(request.diagnostic(), request.errorCode(), locked.stage().attempt());
            boolean fixedCaptionInput=isExport(locked.stage())&&CaptionRenderSpec.requiresNewRender(request.errorCode())
                    &&"CAPTIONED".equals(jdbc.queryForObject("SELECT render_mode FROM export_job WHERE id=?",String.class,locked.stage().ownerId()));
            if (request.retryable() && !fixedCaptionInput && locked.stage().attempt() < maxAttempts) {
                retryWait(locked.stage(), request.errorCode(), locked.dbNow(), diagnostic);
                touchParent(locked.stage(), null);
            } else { terminalFailure(locked.stage(), request.errorCode(), diagnostic); }
            return action("ACCEPTED", locked.stage().id());
        });
    }

    /** Caller owns the transaction; returned locks live until that transaction ends. */
    public LockedStage lockActiveStage(String stageId, Credential execution) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("lockActiveStage requires an existing database transaction");
        }
        String id = uuid(stageId, "INVALID_STAGE_ID");
        credential(execution);
        StageParent parent = lockParent(id);
        StageRow row = parent.stage();
        requireActive(parent, execution);
        Instant now = dbNow();
        requireLiveDeadline(row, now);
        return new LockedStage(row.jobId(), row, now);
    }

    private static void requireLiveDeadline(StageRow stage, Instant now) {
        if (!stage.hardDeadlineAt().isAfter(now)
                || LocalWhisperAsr.protocol(stage.requiredWorkerProtocol()) && !stage.leaseUntil().isAfter(now)) {
            throw stale();
        }
    }

    @Scheduled(fixedDelayString = "${livecut.jobs.scan-delay-ms:1000}")
    public void scheduledRecovery() { if (scanEnabled) { recoverExpired(); } }

    public int recoverExpired() {
        List<String> ids = jdbc.queryForList("SELECT id FROM job_stage WHERE (status='RUNNING' AND (lease_until<=CURRENT_TIMESTAMP(6) OR hard_deadline_at<=CURRENT_TIMESTAMP(6))) OR (status='RETRY_WAIT' AND next_run_at<=CURRENT_TIMESTAMP(6)) ORDER BY next_run_at,id LIMIT 100", String.class);
        int changed = 0;
        for (String id : ids) {
            Integer count = transaction.execute(status -> {
                StageParent parent = lockParent(id);
                if (!activeParent(parent)) { return 0; }
                StageRow stage = parent.stage();
                Instant now = dbNow();
                int mutations = 0;
                if (stage.status().equals("RUNNING") && (!stage.leaseUntil().isAfter(now) || !stage.hardDeadlineAt().isAfter(now))) {
                    if (stage.attempt() >= maxAttempts) { terminalFailure(stage, "LEASE_EXPIRED"); return 1; }
                    retryWait(stage, "LEASE_EXPIRED", now);
                    mutations++;
                }
                mutations += jdbc.update("UPDATE job_stage SET status='READY',updated_at=CURRENT_TIMESTAMP(6) WHERE id=? AND status='RETRY_WAIT' AND next_run_at<=?", id, timestamp(now));
                if (mutations > 0) {
                    touchParent(stage, null);
                    if (jdbc.queryForObject("SELECT status FROM job_stage WHERE id=?", String.class, id).equals("READY")) wakeups.ready(id);
                }
                return mutations;
            });
            changed += count == null ? 0 : count;
        }
        return changed;
    }

    private void retryWait(StageRow stage, String code, Instant now) {
        retryWait(stage, code, now, StageDiagnostics.create(null, code, stage.attempt()));
    }

    private void retryWait(StageRow stage, String code, Instant now, Map<String, Object> diagnostic) {
        wakeups.released(stage.id());
        jdbc.update("UPDATE job_stage SET status='RETRY_WAIT',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,next_run_at=?,error_code=?,diagnostic_json=?,last_retryable=TRUE,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", timestamp(now.plusSeconds(retryDelaySeconds)), code, StageDiagnostics.json(diagnostic), stage.id());
    }

    private void terminalFailure(StageRow stage, String code) {
        terminalFailure(stage, code, StageDiagnostics.create(null, code, stage.attempt()));
    }

    private void terminalFailure(StageRow stage, String code, Map<String, Object> diagnostic) {
        List<StageRow> siblings = isExport(stage)||isClipRequest(stage)||isAgentTurn(stage) ? List.of() : stages(stage.jobId(), true);
        jdbc.update("UPDATE job_stage SET status='FAILED',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,error_code=?,diagnostic_json=?,last_retryable=FALSE,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", code, StageDiagnostics.json(diagnostic), stage.id());
        wakeups.released(stage.id());
        if (isExport(stage)) { exports.refreshLocked(stage.ownerId()); return; }
        if (isClipRequest(stage)) { clips.refreshLocked(stage.ownerId()); return; }
        if (isAgentTurn(stage)) { agents.refreshLocked(stage.ownerId()); return; }
        // Fence sibling work when the parent is terminal; manual retry only
        // revives explicit FAILED rows, never a still-live previous token.
        for (StageRow sibling : siblings) {
            if (!sibling.id().equals(stage.id()) && Set.of("RUNNING", "READY", "RETRY_WAIT").contains(sibling.status())) {
                jdbc.update("UPDATE job_stage SET status='FAILED',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,error_code='PARENT_STAGE_FAILED',diagnostic_json=?,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",
                        StageDiagnostics.json(StageDiagnostics.create(null, "PARENT_STAGE_FAILED", sibling.attempt())), sibling.id());
            }
        }
        touch(stage.jobId(), "FAILED");
    }

    private void advance(String jobId, String completedType) {
        List<StageRow> rows = stages(jobId, true);
        if (rows.stream().filter(row -> row.stageType().equals(completedType)).anyMatch(row -> !Set.of("SUCCEEDED", "SKIPPED").contains(row.status()))) { return; }
        int index = FLOW.indexOf(completedType);
        if (index == FLOW.size() - 1) {
            touch(jobId, "REVIEW_READY");
            jdbc.update("UPDATE deferred_rough_cut SET next_check_at=CURRENT_TIMESTAMP(6) WHERE active_job_id=? AND status='WAITING'", jobId);
            return;
        }
        String next = FLOW.get(index + 1);
        String dependencies = rows.stream().filter(row -> row.stageType().equals(completedType))
                .sorted(java.util.Comparator.comparing(StageRow::shardKey))
                .map(row -> row.id() + ":" + row.manifestHash()).reduce("", (left, right) -> left + "\n" + right);
        for (StageRow row : rows) {
            if (row.stageType().equals(next) && row.status().equals("BLOCKED")) {
                jdbc.update("UPDATE job_stage SET status='READY',input_hash=?,next_run_at=CURRENT_TIMESTAMP(6),updated_at=CURRENT_TIMESTAMP(6) WHERE id=? AND status='BLOCKED'", sha256(row.inputHash() + dependencies), row.id());
                    wakeups.ready(row.id());
            }
        }
    }

    private JobSnapshot existingCreate(String id, String videoId, Map<String, Object> normalized,
                                       Set<String> suppliedFields, String requestHash, StartupBrief roughCut) {
        // Validate immutable receipt input before locking its parent. A key
        // collision may refer to another video's recovery job.
        Map<String, Object> row = job(id, false);
        if (!requestHash.equals(row.get("request_hash"))) {
            // Only omitted fields absent from this immutable historical receipt may
            // use their old shape. Never backfill stored config or reinterpret an
            // explicit policy/frame budget, including duplicate-key recovery.
            Map<String, Object> historicalShape = new TreeMap<>(normalized);
            Map<String, Object> frozen = readConfig(row);
            for (String field : List.of("ocr_sampling", "ocr_max_frames", "analysis_mode", "text_fallback_models")) {
                if (!suppliedFields.contains(field) && !frozen.containsKey(field)) { historicalShape.remove(field); }
            }
            String historicalRequestHash = createRequestHash(videoId, sha256(JSON.writeValueAsString(historicalShape)), roughCut);
            if (!historicalRequestHash.equals(row.get("request_hash"))) {
                throw conflict("IDEMPOTENCY_CONFLICT", "Idempotency key belongs to different job input");
            }
        }
        return snapshot(job(id, true));
    }

    private static String createRequestHash(String videoId, String configHash, StartupBrief roughCut) {
        String analysisInput = videoId + "\n" + configHash;
        return roughCut == null ? sha256(analysisInput)
                : sha256(analysisInput + "\nwith-rough-cut\n" + roughCut.maxTextCalls() + "\n" + roughCut.instruction());
    }

    private Map<String, Object> job(String id, boolean lock) {
        List<Map<String, Object>> rows = jdbc.queryForList("SELECT * FROM analysis_job WHERE id=?" + (lock ? " FOR UPDATE" : ""), id);
        if (rows.isEmpty()) { throw missing("JOB_NOT_FOUND", "Analysis job was not found"); }
        return rows.getFirst();
    }

    private String stageJob(String id) {
        List<String> ids = jdbc.queryForList("SELECT job_id FROM job_stage WHERE id=?", String.class, id);
        if (ids.isEmpty()) { throw missing("STAGE_NOT_FOUND", "Stage was not found"); }
        return ids.getFirst();
    }

    private StageRow stage(String id, boolean lock) {
        List<StageRow> rows = jdbc.query("SELECT * FROM job_stage WHERE id=?" + (lock ? " FOR UPDATE" : ""), STAGE, id);
        if (rows.isEmpty()) { throw missing("STAGE_NOT_FOUND", "Stage was not found"); }
        return rows.getFirst();
    }

    private List<StageRow> stages(String jobId, boolean lock) {
        // A PRIMARY scan chosen for ORDER BY id may wait on another job's row
        // before MySQL filters job_id. Claim already holds the capacity lock,
        // while that other job may be waiting for it: always narrow locked
        // scans by the job-leading index before acquiring sibling stage locks.
        return jdbc.query("SELECT * FROM job_stage" + (lock ? " FORCE INDEX (uk_stage_identity)" : "") + " WHERE job_id=? AND owner_type='ANALYSIS' ORDER BY id" + (lock ? " FOR UPDATE" : ""), STAGE, jobId);
    }

    private JobSnapshot snapshot(Map<String, Object> row) {
        String id = String.valueOf(row.get("id"));
        List<StageRow> rows = stages(id, false);
        List<StageSnapshot> stages = rows.stream().map(stage -> stageSnapshot(stage, true)).toList();
        return new JobSnapshot(id, String.valueOf(row.get("video_id")), ((Number) row.get("generation")).intValue(),
                String.valueOf(row.get("status")), String.valueOf(row.get("config_hash")), readConfig(row),
                ((Number) row.get("state_version")).longValue(), stages,
                new BudgetSnapshot(((Number) row.get("max_text_calls")).intValue(),
                        ((Number) row.get("text_calls_reserved")).intValue(),
                        ((Number) row.get("max_asr_submissions")).intValue(),
                        ((Number) row.get("asr_calls_reserved")).intValue()), actions(row, rows),
                valueInstant(row.get("created_at")), valueInstant(row.get("updated_at")), (String) row.get("resumed_from_job_id"));
    }

    /** Advisory snapshot and mutation endpoints share the exact same policy.
     * Budgets are deliberately separate: a legal stage retry may use cached
     * artifacts, and never reserves or grants another provider request here.
     */
    private JobActions actions(Map<String, Object> job, List<StageRow> rows) {
        String status = String.valueOf(job.get("status"));
        boolean canCancel = !Set.of("CANCELLED", "REVIEW_READY").contains(status);
        String blocked = AnalysisRecoveryPolicy.retryBlockReason(status, rows, maxAttempts);
        String resumeBlocked = AnalysisRecoveryPolicy.resumeBlockReason(status, readConfig(job), rows);
        return new JobActions(canCancel, blocked == null, blocked, maxAttempts, resumeBlocked == null, resumeBlocked);
    }

    private static StageSnapshot stageSnapshot(StageRow row, boolean publicView) {
        return new StageSnapshot(row.id(), row.stageType(), row.shardKey(), row.status(), row.attempt(),
                row.leaseUntil(), row.hardDeadlineAt(), row.nextRunAt(), row.inputHash(),
                publicView ? null : row.checkpointKey(), publicView ? null : row.manifestKey(), row.manifestHash(), row.errorCode(), row.diagnostic(),
                row.textProgress(), row.asrChunkProgress(), row.topicWindowProgress());
    }

    private StageActionResult action(String outcome, String stageId) { return new StageActionResult(outcome, stageSnapshot(stage(stageId, true), false)); }

    private ArtifactVerifier.ManifestIdentity artifactIdentity(StageRow stage, Map<String, Object> job) {
        if (isExport(stage)) { return exports.manifestIdentity(stage, job); }
        String sourceHash = jdbc.queryForObject("SELECT content_hash FROM video_asset WHERE id=?", String.class, job.get("video_id"));
        return new ArtifactVerifier.ManifestIdentity(stage.jobId(), String.valueOf(job.get("video_id")),
                ((Number) job.get("generation")).intValue(), stage.id(), stage.stageType(),
                stage.attempt(), stage.runToken(), sourceHash);
    }

    private ClaimResult claimed(String outcome, StageRow stage, Map<String, Object> job) {
        Map<String, Object> video = jdbc.queryForMap("SELECT source_key,content_hash FROM video_asset WHERE id=?", job.get("video_id"));
        List<ArtifactRef> artifacts = isExport(stage) ? List.of() : stages(stage.jobId(), true).stream().filter(row -> row.status().equals("SUCCEEDED"))
                .map(row -> new ArtifactRef(row.id(), row.stageType(), row.shardKey(), row.manifestKey(), row.manifestHash())).toList();
        return new ClaimResult(outcome, stage.id(), stage.attempt(), stage.runToken(), stage.leaseUntil(), stage.hardDeadlineAt(),
                stage.jobId(), stage.stageType(), stage.shardKey(), String.valueOf(video.get("source_key")),
                isExport(stage) ? exports.manifestIdentity(stage, job).sourceHash() : String.valueOf(video.get("content_hash")),
                isExport(stage) ? exports.claimConfig(stage) : isClipRequest(stage) ? clips.claimConfig(stage) : isAgentTurn(stage) ? agents.claimConfig(stage)
                        : analysisClaimConfig(stage, job, String.valueOf(video.get("content_hash"))), artifacts,
                stage.checkpointKey(), stage.checkpointHash(), stage.inputHash(),
                String.valueOf(job.get("video_id")), ((Number) job.get("generation")).intValue(),stage.requiredWorkerProtocol()==1?null:stage.requiredWorkerProtocol());
    }

    private Map<String, Object> analysisClaimConfig(StageRow stage, Map<String, Object> job, String sourceHash) {
        Map<String, Object> config = new TreeMap<>(readConfig(job));
        TranscriptIndex.checkStage(config, stage.stageType(), stage.requiredWorkerProtocol());
        Object preparation = job.get("preparation_source_json");
        requireSilentMediaContext(stage, config, preparation);
        if (LocalWhisperAsr.protocol(stage.requiredWorkerProtocol())) {
            requireLocalWhisperContext(stage, config, preparation);
        } else if (LocalWhisperAsr.enabled(config)) {
            if ("ASR".equals(stage.stageType())) throw LocalWhisperAsr.invalidSource();
            // Protocol-1 workers can still do the shared MEDIA, SEGMENT and TIMELINE stages.
            config.remove(ChunkedAsr.CONFIG_KEY);
        }
        if (preparation != null) config.put("preparation_reuse", JSON.readValue(String.valueOf(preparation), new TypeReference<Map<String, Object>>() {}));
        if (stage.requiredWorkerProtocol() == UploadedSubtitles.PROTOCOL) {
            config.put("imported_subtitle_cues", JSON.readTree(importedCues(stage.jobId(), sourceHash, config)));
        }
        return config;
    }

    private static void requireLocalWhisperContext(StageRow stage, Map<String, Object> config, Object preparation) {
        if (!"ASR".equals(stage.stageType()) || !"ANALYSIS".equals(stage.ownerType()) || preparation != null
                || !LocalWhisperAsr.enabled(config) || !LocalWhisperAsr.MODEL.equals(config.get("asr_model"))
                || !"topics".equals(config.get("analysis_mode")) || !Integer.valueOf(0).equals(config.get("max_asr_submissions"))
                || config.containsKey("transcript_source") || config.containsKey("subtitle_sha256")) {
            throw LocalWhisperAsr.invalidSource();
        }
    }

    private static void requireSilentMediaContext(StageRow stage, Map<String, Object> config, Object preparation) {
        if (stage.requiredWorkerProtocol() == UploadedSubtitles.SILENT_MEDIA_PROTOCOL
                && (!UploadedSubtitles.SOURCE.equals(config.get("transcript_source"))
                    || ("ASR".equals(stage.stageType()) && preparation == null))) {
            throw conflict("PREPARATION_SOURCE_INVALID", "Silent media requires an uploaded subtitle analysis");
        }
    }

    private String importedCues(String jobId, String sourceHash, Map<String, Object> config) {
        List<String> rows = List.of();
        if (UploadedSubtitles.SOURCE.equals(config.get("transcript_source"))) {
            rows = jdbc.queryForList("SELECT cues_json FROM analysis_subtitle_input WHERE job_id=? AND source_hash=? AND subtitle_sha256=?",
                    String.class, jobId, sourceHash, config.get("subtitle_sha256"));
        }
        if (rows.size() != 1) throw conflict("SUBTITLE_INPUT_NOT_AVAILABLE", "The frozen subtitle input could not be verified");
        return rows.getFirst();
    }

    private static ClaimResult noClaim(String outcome, String stageId) { return new ClaimResult(outcome, stageId, null, null, null, null, null, null, null, null, null, null, List.of(), null, null, null, null, 0,null); }

    private void touch(String id, String status) {
        if (status == null) { jdbc.update("UPDATE analysis_job SET state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", id); }
        else { jdbc.update("UPDATE analysis_job SET status=?,state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?", status, id); }
    }

    private Instant dbNow() { return jdbc.queryForObject("SELECT CURRENT_TIMESTAMP(6)", Timestamp.class).toInstant(); }
    private static boolean activeJob(Map<String, Object> job) { return Set.of("QUEUED", "RUNNING").contains(job.get("status")); }
    private static boolean matches(StageRow stage, Credential credential) { return stage.attempt() == credential.attempt() && sameToken(stage.runToken(), credential.runToken()); }
    private static boolean sameToken(String left, String right) { return left != null && right != null && MessageDigest.isEqual(left.getBytes(StandardCharsets.US_ASCII), right.getBytes(StandardCharsets.US_ASCII)); }
    private record StageParent(Map<String, Object> analysis, Map<String, Object> owner, StageRow stage) {}
    private StageParent lockParent(String id) {
        StageRow hint = stage(id, false);
        Map<String, Object> analysis = job(hint.jobId(), true);
        Map<String, Object> owner = isExport(hint) ? exports.lockOwner(hint.ownerId(), hint.jobId()) : isClipRequest(hint) ? clips.lockOwner(hint.ownerId(),hint.jobId()) : isAgentTurn(hint) ? agents.lockOwner(hint.ownerId(),hint.jobId()) : analysis;
        return new StageParent(analysis, owner, stage(id, true));
    }
    private boolean activeParent(StageParent parent) {
        if(isClipRequest(parent.stage()))return "REVIEW_READY".equals(parent.analysis().get("status"))&&clips.active(parent.owner());
        if(isAgentTurn(parent.stage()))return "REVIEW_READY".equals(parent.analysis().get("status"))&&agents.active(parent.owner());
        return isExport(parent.stage()) ? "REVIEW_READY".equals(parent.analysis().get("status")) && exports.active(parent.owner()) : activeJob(parent.analysis());
    }
    private void requireActive(StageParent parent, Credential credential) {
        if (!activeParent(parent) || !parent.stage().status().equals("RUNNING") || !matches(parent.stage(), credential)) { throw stale(); }
    }
    private static boolean isExport(StageRow stage) { return "EXPORT".equals(stage.ownerType()); }
    private static boolean isClipRequest(StageRow stage) { return "CLIP_REQUEST".equals(stage.ownerType()); }
    private static boolean isAgentTurn(StageRow stage) { return "AGENT_TURN".equals(stage.ownerType()); }
    private void touchParent(StageRow stage, String analysisStatus) {
        if (isExport(stage)) { exports.refreshLocked(stage.ownerId()); }
        else if(isClipRequest(stage)) { clips.refreshLocked(stage.ownerId()); }
        else if(isAgentTurn(stage)) { agents.refreshLocked(stage.ownerId()); }
        else { touch(stage.jobId(), analysisStatus); }
    }
    private ArtifactVerifier.VerifiedManifest verifyResult(StageRow stage, Map<String, Object> job, CompleteRequest request) {
        if (isExport(stage)) return exports.verifyResult(stage, job, request.manifestKey(), request.manifestHash());
        if (isClipRequest(stage)) return clips.verifyResult(stage, job, request.manifestKey(), request.manifestHash());
        if (isAgentTurn(stage)) return agents.verifyResult(stage, job, request.manifestKey(), request.manifestHash());
        var identity = artifactIdentity(stage, job);
        var manifest = verifyAnalysisManifest(stage, identity, request.manifestKey(), request.manifestHash());
        var config = readConfig(job);
        TranscriptIndex.checkStage(config, stage.stageType(), stage.requiredWorkerProtocol());
        if (stage.requiredWorkerProtocol() == TranscriptIndex.PROTOCOL) {
            if (manifest.artifacts().size() != 1) throw TranscriptIndex.invalid();
            var artifact = manifest.artifacts().getFirst();
            var prior = stages(stage.jobId(), true);
            if ("TIMELINE".equals(stage.stageType())) {
                var source = predecessorArtifact(prior, job, "SEGMENT", "analysis_result");
                if (!artifact.sha256().equals(source.sha256())) throw TranscriptIndex.invalid();
            } else {
                var transcript = predecessorJson(prior, job, "ASR", "transcript");
                var duration = predecessorJson(prior, job, "MEDIA", "media_info").path("duration_ms");
                TranscriptIndex.verify(artifactVerifier.readJsonArtifact(artifact, identity), identity,
                        (String)config.get("asr_model"), transcript, duration);
            }
        }
        if (LocalWhisperAsr.protocol(stage.requiredWorkerProtocol())) {
            requireLocalWhisperContext(stage, readConfig(job), job.get("preparation_source_json"));
            var source = whisperMedia(stage, job, false);
            var publication = LocalWhisperAsr.verify(artifactVerifier, identity, manifest, source.identity(), source.manifest());
            if (stage.requiredWorkerProtocol() == LocalWhisperAsr.CHECKPOINT_PROTOCOL) {
                new LocalWhisperCheckpoint(artifactVerifier, identity, stage,
                        LocalWhisperAsr.readSource(artifactVerifier, source.identity(), source.manifest())).verifyPublication(publication);
            }
        }
        if (stage.requiredWorkerProtocol() == UploadedSubtitles.SILENT_MEDIA_PROTOCOL) {
            Object preparation = job.get("preparation_source_json");
            requireSilentMediaContext(stage, readConfig(job), preparation);
            if ("MEDIA".equals(stage.stageType()) && preparation != null && hasAudio(manifest)) {
                throw conflict("PREPARATION_SOURCE_INVALID", "Copied silent media must remain video-only");
            }
        }
        if (stage.requiredWorkerProtocol() == UploadedSubtitles.PROTOCOL) {
            var expected = JSON.readTree(importedCues(stage.jobId(), identity.sourceHash(), readConfig(job)));
            if (manifest.artifacts().size() != 1 || !artifactVerifier.readJsonArtifact(manifest.artifacts().getFirst(), identity).equals(expected)) {
                throw conflict("SUBTITLE_TRANSCRIPT_MISMATCH", "Transcript does not match the uploaded subtitles");
            }
            StageRow media = stages(stage.jobId(), true).stream()
                    .filter(row -> "MEDIA".equals(row.stageType()) && "SUCCEEDED".equals(row.status())).findFirst().orElseThrow();
            var mediaIdentity = artifactIdentity(media, job);
            var mediaManifest = verifyAnalysisManifest(media, mediaIdentity, media.manifestKey(), media.manifestHash());
            var mediaInfo = mediaManifest.artifacts().stream().filter(artifact -> "media_info".equals(artifact.kind())).findFirst().orElseThrow();
            var duration = artifactVerifier.readJsonArtifact(mediaInfo, mediaIdentity).path("duration_ms");
            if (!duration.isIntegralNumber() || !duration.canConvertToLong()
                    || expected.get(expected.size() - 1).path("end_ms").asLong() > duration.asLong()) {
                throw conflict("SUBTITLE_OUTSIDE_SOURCE_DURATION", "The subtitle timestamps exceed the verified video duration");
            }
        }
        return manifest;
    }

    private static StageRow predecessor(List<StageRow> stages, String type) {
        return stages.stream().filter(s -> type.equals(s.stageType()) && "SUCCEEDED".equals(s.status())
                        && "ANALYSIS".equals(s.ownerType()) && "0".equals(s.shardKey()))
                .findFirst().orElseThrow(TranscriptIndex::invalid);
    }

    private ArtifactVerifier.VerifiedArtifact predecessorArtifact(List<StageRow> stages, Map<String, Object> job,
                                                                  String type, String kind) {
        var stage = predecessor(stages, type);
        var manifest = verifyAnalysisManifest(stage, artifactIdentity(stage, job), stage.manifestKey(), stage.manifestHash());
        return manifest.artifacts().stream().filter(a -> kind.equals(a.kind())).findFirst().orElseThrow(TranscriptIndex::invalid);
    }

    private JsonNode predecessorJson(List<StageRow> stages, Map<String, Object> job, String type, String kind) {
        return artifactVerifier.readJsonArtifact(predecessorArtifact(stages, job, type, kind), artifactIdentity(predecessor(stages, type), job));
    }

    private ArtifactVerifier.VerifiedManifest verifyAnalysisManifest(StageRow stage, ArtifactVerifier.ManifestIdentity identity,
                                                                    String key, String hash) {
        return "MEDIA".equals(stage.stageType())
                ? artifactVerifier.verifyMediaManifest(key, hash, identity, stage.requiredWorkerProtocol())
                : artifactVerifier.verifyManifest(key, hash, identity);
    }

    private record WhisperMedia(ArtifactVerifier.ManifestIdentity identity, ArtifactVerifier.VerifiedManifest manifest) {}

    private WhisperMedia whisperMedia(StageRow stage, Map<String, Object> job, boolean trustAcceptedAudio) {
        StageRow media = stages(stage.jobId(), true).stream()
                .filter(row -> "MEDIA".equals(row.stageType()) && "SUCCEEDED".equals(row.status())).findFirst()
                .orElseThrow(LocalWhisperAsr::invalidSource);
        var identity = artifactIdentity(media, job);
        var manifest = trustAcceptedAudio
                ? artifactVerifier.readAcceptedMediaManifest(media.manifestKey(), media.manifestHash(), identity)
                : verifyAnalysisManifest(media, identity, media.manifestKey(), media.manifestHash());
        return new WhisperMedia(identity, manifest);
    }

    private static boolean hasAudio(ArtifactVerifier.VerifiedManifest manifest) {
        return manifest.artifacts().stream().anyMatch(item -> "audio".equals(item.kind()));
    }
    private static void credential(Credential value) { if (value == null || value.attempt() < 1 || value.runToken() == null || !value.runToken().matches("[A-Za-z0-9_-]{16,64}")) { throw stale(); } }

    private static void artifactKey(StageRow stage, String key, boolean manifest) {
        String prefix = "jobs/" + stage.jobId() + "/stages/" + stage.id() + "/attempts/" + stage.attempt() + "/" + stage.runToken() + "/";
        if (key == null || key.length() > 512 || !key.startsWith(prefix) || !key.matches("[A-Za-z0-9_./-]+")) { throw bad("INVALID_MANIFEST_KEY", "Artifact must be a relative reference inside the current attempt directory"); }
        String suffix = key.substring(prefix.length());
        if (suffix.isEmpty() || (manifest && !suffix.equals("manifest.json"))) { throw bad("INVALID_MANIFEST_KEY", "Invalid attempt manifest reference"); }
        for (String part : suffix.split("/", -1)) { if (part.isEmpty() || part.equals(".") || part.equals("..")) { throw bad("INVALID_MANIFEST_KEY", "Artifact reference contains an invalid path component"); } }
    }

    private Map<String, Object> config(Map<String, Object> supplied) {
        Map<String, Object> result = new TreeMap<>();
        result.put("asr_model", "paraformer-v2"); result.put("text_model", defaultTextModel);
        result.put("text_fallback_models",TextExecutionPolicy.configuredFallbacks(defaultFallbackModels));
        result.put("visual_provider", "ocr"); result.put("max_text_calls", 12); result.put("max_asr_submissions", 1);
        result.put("ocr_sampling", "uniform");
        result.put("ocr_max_frames", 120);
        result.put("analysis_mode", "topics");
        if (supplied != null) {
            if (supplied.keySet().stream().anyMatch(key -> key == null || !CONFIG_FIELDS.contains(key))) { throw bad("INVALID_ARGUMENT", "Unknown analysis configuration field"); }
            result.putAll(supplied);
        }
        boolean localWhisper = LocalWhisperAsr.enabled(result);
        if (localWhisper) {
            if (supplied.containsKey("asr_model")
                    || supplied.containsKey("max_asr_submissions") && quota(supplied.get("max_asr_submissions"), 10) != 0) {
                throw bad("INVALID_ARGUMENT", "Local Whisper uses its fixed model and zero provider submissions");
            }
            result.put("asr_model", LocalWhisperAsr.MODEL);
            result.put("max_asr_submissions", 0);
        }
        for (String field : List.of("asr_model", "text_model")) {
            if (!(result.get(field) instanceof String model) || !model.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")) { throw bad("INVALID_ARGUMENT", "Invalid model identifier"); }
        }
        result.put("text_fallback_models",TextExecutionPolicy.fallbackModels(result.get("text_fallback_models")));
        if (!(result.get("visual_provider") instanceof String provider) || !Set.of("ocr", "none").contains(provider)) { throw bad("INVALID_ARGUMENT", "visual_provider must be ocr or none"); }
        if (!(result.get("analysis_mode") instanceof String mode) || !Set.of("topics", "commerce").contains(mode)) { throw bad("INVALID_ARGUMENT", "analysis_mode must be topics or commerce"); }
        if (!(result.get("ocr_sampling") instanceof String sampling) || !Set.of("prefix", "uniform").contains(sampling)) { throw bad("INVALID_ARGUMENT", "ocr_sampling must be prefix or uniform"); }
        Object frames = result.get("ocr_max_frames");
        if (!(frames instanceof Integer || frames instanceof Long) || ((Number) frames).longValue() < 1 || ((Number) frames).longValue() > 120) { throw bad("INVALID_ARGUMENT", "ocr_max_frames must be an integer from 1 to 120"); }
        result.put("ocr_max_frames", ((Number) frames).intValue());
        result.put("max_text_calls", quota(result.get("max_text_calls"), 100));
        if (result.containsKey(TranscriptIndex.CONFIG_KEY) && (!TranscriptIndex.enabled(result)
                || !"topics".equals(mode) || !"none".equals(provider) || !Integer.valueOf(0).equals(result.get("max_text_calls")))) {
            throw bad("INVALID_ARGUMENT", "The transcript index requires topics mode, no OCR and zero analysis text calls");
        }
        result.put("max_asr_submissions", quota(result.get("max_asr_submissions"), 10));
        if (result.containsKey(ChunkedAsr.CONFIG_KEY)) {
            if (localWhisper && !"topics".equals(mode)) {
                throw bad("INVALID_ARGUMENT", "Local Whisper requires topics mode");
            }
            if (!localWhisper && (!ChunkedAsr.STRATEGY.equals(result.get(ChunkedAsr.CONFIG_KEY)) || !"topics".equals(mode)
                    || !Integer.valueOf(ChunkedAsr.MAX_SUBMISSIONS).equals(result.get("max_asr_submissions")))) {
                throw bad("INVALID_ARGUMENT", "Chunked ASR requires the fixed 15-minute strategy, topics mode, and an ASR submission limit of 10");
            }
        }
        return Map.copyOf(result).entrySet().stream().collect(java.util.stream.Collectors.toMap(Map.Entry::getKey, Map.Entry::getValue, (a, b) -> a, TreeMap::new));
    }

    private static int quota(Object value, int max) {
        if (!(value instanceof Integer || value instanceof Long) || ((Number) value).longValue() < 0 || ((Number) value).longValue() > max) { throw bad("INVALID_ARGUMENT", "Model call limit is out of range"); }
        return ((Number) value).intValue();
    }
    private static Map<String, Object> readConfig(Map<String, Object> row) { return JSON.readValue(String.valueOf(row.get("config_json")), new TypeReference<Map<String, Object>>() {}); }
    private static String uuid(String value, String code) { try { String id = UUID.fromString(value).toString(); if (!id.equalsIgnoreCase(value)) { throw new IllegalArgumentException(); } return id; } catch (IllegalArgumentException | NullPointerException invalid) { throw bad(code, "Identifier must be a UUID"); } }
    private static String identifier(String value, String name) { if (value == null || !value.matches("[A-Za-z0-9_.:-]{1,128}")) { throw bad("INVALID_ARGUMENT", "Invalid " + name); } return value; }
    private static void hash(String value, String code) { if (value == null || !value.matches("[0-9a-f]{64}")) { throw bad(code, "Expected a lowercase SHA256 hash"); } }
    private static String sha256(String value) { try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8))); } catch (NoSuchAlgorithmException unavailable) { throw new IllegalStateException(unavailable); } }
    private static Instant instant(ResultSet row, String field) throws SQLException { Timestamp value = row.getTimestamp(field); return value == null ? null : value.toInstant(); }
    private static Instant valueInstant(Object value) { if (value instanceof Timestamp timestamp) { return timestamp.toInstant(); } if (value instanceof java.time.LocalDateTime local) { return local.toInstant(java.time.ZoneOffset.UTC); } throw new IllegalStateException("Unsupported JDBC timestamp type"); }
    private static Timestamp timestamp(Instant value) { return Timestamp.from(value); }
    private static Instant minimum(Instant first, Instant second) { return first.isBefore(second) ? first : second; }
    private static JobException stale() { return conflict("STALE_ATTEMPT", "Execution credentials are no longer current"); }
    private static JobException bad(String code, String message) { return new JobException(HttpStatus.BAD_REQUEST, code, message); }
    private static JobException missing(String code, String message) { return new JobException(HttpStatus.NOT_FOUND, code, message); }
    private static JobException conflict(String code, String message) { return new JobException(HttpStatus.CONFLICT, code, message); }
}
