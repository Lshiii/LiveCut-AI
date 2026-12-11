package io.livecut.jobs;

import static io.livecut.jobs.ModelCallModels.*;

import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.TreeMap;
import java.util.UUID;
import java.util.regex.Pattern;

import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.RowMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

import io.livecut.clips.ClipVisualReview;
import io.livecut.jobs.JobModels.StageRow;
import io.livecut.video.VideoApiException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/** Durable request-count reservations, not a currency estimate or provider bill. */
@Service
public class ModelCallService {
    private static final Set<String> STATES = Set.of("DISPATCHING", "SUBMITTED", "SUCCEEDED", "FAILED", "UNKNOWN_OUTCOME");
    private static final Pattern CHUNK_OPERATION = Pattern.compile(ChunkedAsr.OPERATION_PREFIX + "([0-9])-([01])-([a-f0-9]{64})");
    private static final Map<String, Set<String>> TRANSITIONS = Map.of(
            "RESERVED", Set.of("DISPATCHING", "FAILED"),
            "DISPATCHING", Set.of("SUBMITTED", "SUCCEEDED", "FAILED", "UNKNOWN_OUTCOME"),
            "SUBMITTED", Set.of("SUCCEEDED", "FAILED", "UNKNOWN_OUTCOME"),
            "UNKNOWN_OUTCOME", Set.of("SUBMITTED", "SUCCEEDED", "FAILED"),
            "SUCCEEDED", Set.of(), "FAILED", Set.of());
    private final JdbcTemplate jdbc;
    private final TransactionTemplate transactions;
    private final JobService jobs;
    private final ObjectMapper json;
    private final ArtifactVerifier artifactVerifier;

    private record CallRow(String requestId, String jobId, String stageId, String operationKey,
                           String inputHash, String modelId, String kind, String status,
                           int originAttempt, String originTokenHash, Integer dispatchAttempt,
                           String dispatchTokenHash, String providerTaskId, String usageJson,
                           String responseKey, String responseHash) {}

    private static final RowMapper<CallRow> ROW = (row, index) -> new CallRow(
            row.getString("request_id"), row.getString("job_id"), row.getString("stage_id"),
            row.getString("operation_key"), row.getString("input_hash"), row.getString("model_id"),
            row.getString("kind"), row.getString("status"), row.getInt("origin_attempt"),
            row.getString("origin_token_hash"), row.getObject("dispatch_attempt", Integer.class),
            row.getString("dispatch_token_hash"), row.getString("provider_task_id"), row.getString("usage_json"),
            row.getString("response_key"), row.getString("response_hash"));

    public ModelCallService(JdbcTemplate jdbc, PlatformTransactionManager manager, JobService jobs, ObjectMapper json,
                            ArtifactVerifier artifactVerifier) {
        this.jdbc = jdbc;
        this.transactions = new TransactionTemplate(manager);
        this.transactions.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
        this.jobs = jobs;
        this.json = json;
        this.artifactVerifier = artifactVerifier;
    }

    public CallResponse reserve(ReserveRequest request) {
        validateReserve(request);
        return transactions.execute(transaction -> {
            // The same parent lock serializes every reservation and stage write.
            var active = jobs.lockActiveStage(request.stageId(), new JobModels.Credential(request.attempt(), request.runToken()));
            if("AGENT_TURN".equals(active.stage().ownerType())&&jdbc.queryForObject("SELECT replay_source_turn_id IS NOT NULL FROM agent_turn WHERE id=?",Boolean.class,active.stage().ownerId()))throw error(HttpStatus.CONFLICT,"MODEL_CALL_FORBIDDEN","Cached answer recovery cannot reserve a model request");
            boolean clipRequest="CLIP_REQUEST".equals(active.stage().ownerType());
            boolean agentTurn="AGENT_TURN".equals(active.stage().ownerType()),ownedText=clipRequest||agentTurn;
            String textTable=clipRequest?"clip_request":"agent_turn";
            if (!"ANALYSIS".equals(active.stage().ownerType())&&!ownedText) {
                throw error(HttpStatus.CONFLICT, "MODEL_KIND_CONFLICT", "Export stages do not permit provider requests");
            }
            String expectedStage = "TEXT".equals(request.kind()) ? "SEGMENT" : "ASR";
            if(ownedText&&!"TEXT".equals(request.kind()))throw error(HttpStatus.CONFLICT,"MODEL_KIND_CONFLICT","Independent text operations cannot submit new ASR");
            boolean captionText=agentTurn&&"TEXT".equals(request.kind())&&Set.of("CAPTION_PROOFREAD","AGENT_VISUAL","AGENT_VISUAL_FOCUS","AGENT_EVIDENCE").contains(active.stage().stageType());
            boolean anchorText=clipRequest&&"TEXT".equals(request.kind())&&"ANCHOR_CLIP".equals(active.stage().stageType());
            boolean visualStage=clipRequest&&ClipVisualReview.STAGE.equals(active.stage().stageType());
            boolean visualCall=clipVisualOperation(active.stage(),request.operationKey());
            if (!expectedStage.equals(active.stage().stageType())&&!captionText&&!anchorText&&!visualStage) {
                throw error(HttpStatus.CONFLICT, "MODEL_KIND_CONFLICT", "Model operation is not allowed in this stage");
            }
            var config = json.readTree(jdbc.queryForObject("SELECT config_json FROM analysis_job WHERE id = ?", String.class, active.jobId()));
            boolean chunkedAsr = active.stage().requiredWorkerProtocol() == ChunkedAsr.PROTOCOL;
            if (chunkedAsr) requireLiveAsrLease(active);
            if ("ASR".equals(request.kind())) forbidLocalWhisperProvider(active.stage(), config);
            if ("ASR".equals(request.kind()) && (UploadedSubtitles.SOURCE.equals(config.path("transcript_source").asText())
                    || chunkedAsr && Boolean.TRUE.equals(jdbc.queryForObject("SELECT preparation_source_json IS NOT NULL FROM analysis_job WHERE id=?", Boolean.class, active.jobId())))) {
                throw error(HttpStatus.CONFLICT, "MODEL_CALL_FORBIDDEN", "This analysis uses existing transcript evidence");
            }
            AsrChunkOperation chunk = validateAsrOperation(request, chunkedAsr, config.path(ChunkedAsr.CONFIG_KEY).asText(), false);
            String modelField = "TEXT".equals(request.kind()) ? "text_model" : "asr_model";
            String expectedModel=ownedText?jdbc.queryForObject("SELECT text_model_id FROM "+textTable+" WHERE id=?",String.class,active.stage().ownerId()):config.path(modelField).asText();
            List<String> fallbackModels=List.of();
            if("TEXT".equals(request.kind())){
                if(ownedText)fallbackModels=TextExecutionPolicy.storedFallbacks(jdbc.queryForObject("SELECT text_fallback_models_json FROM "+textTable+" WHERE id=?",String.class,active.stage().ownerId()));
                else {var configured=config.path("text_fallback_models");if(configured.isArray())fallbackModels=TextExecutionPolicy.fallbackModels(json.readValue(configured.toString(),List.class));}
            }
            if(Set.of("AGENT_VISUAL","AGENT_VISUAL_FOCUS","AGENT_EVIDENCE").contains(active.stage().stageType())&&(!agentTurn||!fallbackModels.isEmpty()
                    ||!active.stage().stageType().equals(io.livecut.agent.AgentFocus.stage(jdbc.queryForMap("SELECT visual_mode,focus_timestamp_ms,evidence_mode FROM agent_turn WHERE id=?",active.stage().ownerId())))
                    ||active.stage().requiredWorkerProtocol()!=io.livecut.agent.AgentSpeechLookup.requiredProtocol(jdbc.queryForMap("SELECT visual_mode,evidence_mode,evidence_policy FROM agent_turn WHERE id=?",active.stage().ownerId())))){
                throw error(HttpStatus.CONFLICT,"MODEL_CONFIG_CONFLICT","Visual stages require their frozen planner without text fallback");
            }
            String reviewer = clipRequest ? jdbc.queryForObject(
                "SELECT review_model_id FROM clip_request WHERE id=?",String.class,active.stage().ownerId()) : null;
            if (clipRequest && (reviewer != null) != (active.stage().requiredWorkerProtocol() == 9)) {
                throw error(HttpStatus.CONFLICT, "MODEL_CONFIG_CONFLICT", "Clip review must match its immutable stage protocol");
            }
            String visualModel=clipRequest?jdbc.queryForObject("SELECT visual_model_id FROM clip_request WHERE id=?",String.class,active.stage().ownerId()):null;
            if(visualStage!=(visualModel!=null)||visualStage!=ClipVisualReview.supportsProtocol(active.stage().requiredWorkerProtocol()))
                throw error(HttpStatus.CONFLICT,"MODEL_CONFIG_CONFLICT","Visual rough cut must match the immutable stage protocol");
            boolean independentReview = reviewer != null && reviewer.equals(request.modelId());
            if (visualCall?!request.modelId().equals(visualModel)
                    :!independentReview&&!request.modelId().equals(expectedModel)&&!fallbackModels.contains(request.modelId())) {
                throw error(HttpStatus.CONFLICT, "MODEL_CONFIG_CONFLICT", "Model must match the immutable job configuration");
            }
            List<CallRow> byId = find("request_id = ?", request.requestId());
            if (!byId.isEmpty()) {
                checkSameInput(byId.getFirst(), request);
                return new CallResponse("EXISTING", view(byId.getFirst()));
            }
            List<CallRow> byOperation = find("stage_id = ? AND operation_key = ?", request.stageId(), request.operationKey());
            if (!byOperation.isEmpty()) {
                checkSameInput(byOperation.getFirst(), request);
                return new CallResponse("EXISTING", view(byOperation.getFirst()));
            }
            if (chunk != null) requireNewAsrChunk(active.stage(), chunk, request);
            boolean visualReserved=visualStage&&Boolean.TRUE.equals(jdbc.queryForObject(
                "SELECT EXISTS(SELECT 1 FROM model_call WHERE stage_id=? AND operation_key LIKE 'clip-vision-%')",
                Boolean.class,active.stage().id()));
            if(visualCall&&visualReserved)
                throw error(HttpStatus.CONFLICT,"MODEL_BUDGET_EXHAUSTED","The visual rough-cut operation is already reserved");
            String used = "TEXT".equals(request.kind()) ? "text_calls_reserved" : "asr_calls_reserved";
            String limit = "TEXT".equals(request.kind()) ? "max_text_calls" : "max_asr_submissions";
            if (reviewer != null && !independentReview || visualStage&&!visualCall&&!visualReserved) limit += " - 1";
            String table=ownedText?textTable:"analysis_job", owner=ownedText?active.stage().ownerId():active.jobId();
            int changed = jdbc.update("UPDATE "+table+" SET " + used + " = " + used
                    + " + 1, state_version = state_version + 1, updated_at = CURRENT_TIMESTAMP(6) WHERE id = ? AND " + used + " < " + limit, owner);
            if (changed != 1) {
                throw error(HttpStatus.CONFLICT, "MODEL_BUDGET_EXHAUSTED", "This job has no remaining model request reservations");
            }
            jdbc.update("INSERT INTO model_call (request_id, job_id, stage_id, operation_key, input_hash, model_id, kind, status, origin_attempt, origin_token_hash, usage_json,owner_type,owner_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'RESERVED', ?, ?, '{}',?,?)",
                    request.requestId(), active.jobId(), request.stageId(), request.operationKey(), request.inputHash(),
                    request.modelId(), request.kind(), request.attempt(), tokenHash(request.runToken()),active.stage().ownerType(),owner);
            return new CallResponse("RESERVED", view(find("request_id = ?", request.requestId()).getFirst()));
        });
    }

    private static boolean clipVisualOperation(StageRow stage,String key){
        if(!key.startsWith(ClipVisualReview.OPERATION_PREFIX))return false;
        if(!"CLIP_REQUEST".equals(stage.ownerType())||!ClipVisualReview.STAGE.equals(stage.stageType())
                ||!ClipVisualReview.supportsProtocol(stage.requiredWorkerProtocol())||!key.matches("clip-vision-[a-f0-9]{64}"))
            throw error(HttpStatus.CONFLICT,"MODEL_KIND_CONFLICT","Visual rough-cut operations require their frozen stage and operation identity");
        return true;
    }

    /** Recovery can inspect old responses after its time budget without reserving another call. */
    public CallResponse lookup(ReserveRequest request) {
        validateReserve(request);
        return transactions.execute(transaction -> {
            var active=jobs.lockActiveStage(request.stageId(),new JobModels.Credential(request.attempt(),request.runToken()));
            if("AGENT_TURN".equals(active.stage().ownerType())&&jdbc.queryForObject("SELECT replay_source_turn_id IS NOT NULL FROM agent_turn WHERE id=?",Boolean.class,active.stage().ownerId()))throw error(HttpStatus.CONFLICT,"MODEL_CALL_FORBIDDEN","Recovery cannot look up ordinary model operations");
            clipVisualOperation(active.stage(),request.operationKey());
            boolean clipText="CLIP_REQUEST".equals(active.stage().ownerType())&&Set.of("ANCHOR_CLIP",ClipVisualReview.STAGE).contains(active.stage().stageType());
            if(!Set.of("ANALYSIS","CLIP_REQUEST","AGENT_TURN").contains(active.stage().ownerType())
                    || !("SEGMENT".equals(active.stage().stageType())||"AGENT_TURN".equals(active.stage().ownerType())&&Set.of("CAPTION_PROOFREAD","AGENT_VISUAL","AGENT_VISUAL_FOCUS","AGENT_EVIDENCE").contains(active.stage().stageType())||clipText) || !"TEXT".equals(request.kind())) {
                throw error(HttpStatus.CONFLICT,"MODEL_KIND_CONFLICT","Only active text stages may recover text responses");
            }
            List<CallRow> rows=find("request_id = ?",request.requestId());
            if(rows.isEmpty())return new CallResponse("NOT_FOUND",null);
            checkSameInput(rows.getFirst(),request);
            return new CallResponse("EXISTING",view(rows.getFirst()));
        });
    }

    /** Look up the exact ASR dispatch identity before uploading a temporary WAV. */
    public CallResponse lookupAsr(ReserveRequest request) {
        validateReserve(request);
        if (!"ASR".equals(request.kind())) {
            throw error(HttpStatus.CONFLICT, "MODEL_KIND_CONFLICT", "Only ASR calls may use ASR recovery");
        }
        return transactions.execute(transaction -> {
            JobModels.LockedStage active;
            try {
                active = jobs.lockActiveStage(request.stageId(), new JobModels.Credential(request.attempt(), request.runToken()));
            } catch (JobException failure) {
                if (failure.getStatus() != HttpStatus.NOT_FOUND) throw failure;
                // Only an absent HTTP route, not an absent stage, allows an old-server fallback.
                throw error(HttpStatus.CONFLICT, "STALE_ATTEMPT", "ASR recovery requires an active stage");
            }
            requireLiveAsrLease(active);
            if (!"ANALYSIS".equals(active.stage().ownerType()) || !"ASR".equals(active.stage().stageType())) {
                throw error(HttpStatus.CONFLICT, "MODEL_KIND_CONFLICT", "Only active analysis ASR stages may recover ASR tasks");
            }
            var job = jdbc.queryForMap("SELECT config_json, preparation_source_json FROM analysis_job WHERE id = ?", active.jobId());
            var config = json.readTree((String) job.get("config_json"));
            forbidLocalWhisperProvider(active.stage(), config);
            if (UploadedSubtitles.SOURCE.equals(config.path("transcript_source").asText()) || job.get("preparation_source_json") != null) {
                throw error(HttpStatus.CONFLICT, "MODEL_CALL_FORBIDDEN", "This analysis uses existing transcript evidence");
            }
            validateAsrOperation(request, active.stage().requiredWorkerProtocol() == ChunkedAsr.PROTOCOL,
                    config.path(ChunkedAsr.CONFIG_KEY).asText(), true);
            if (!request.modelId().equals(config.path("asr_model").asText())) {
                throw error(HttpStatus.CONFLICT, "MODEL_CONFIG_CONFLICT", "Model must match the immutable job configuration");
            }
            List<CallRow> rows = find("stage_id = ? AND operation_key = ?", request.stageId(), request.operationKey());
            if (rows.isEmpty()) return new CallResponse("NOT_FOUND", null);
            CallRow row = rows.getFirst();
            checkSameInput(row, request);
            if (!row.requestId().equals(request.requestId())) {
                throw error(HttpStatus.CONFLICT, "MODEL_CALL_INPUT_CONFLICT", "ASR recovery requires the original request identity");
            }
            return new CallResponse("EXISTING", view(row));
        });
    }

    private record AsrChunkOperation(String index, String round) {
        String prefix(String selectedRound) {
            return ChunkedAsr.OPERATION_PREFIX + index + "-" + selectedRound + "-";
        }
    }

    private static AsrChunkOperation validateAsrOperation(ReserveRequest request, boolean chunked,
                                                           String configuredStrategy, boolean lookup) {
        if (!chunked && !lookup && !request.operationKey().startsWith(ChunkedAsr.OPERATION_PREFIX)) return null;
        var operation = CHUNK_OPERATION.matcher(request.operationKey());
        boolean exact = tokenHash(request.stageId() + ":" + request.operationKey()).equals(request.requestId());
        if (chunked && "ASR".equals(request.kind()) && ChunkedAsr.STRATEGY.equals(configuredStrategy)
                && exact && operation.matches() && request.inputHash().equals(operation.group(3))) {
            return new AsrChunkOperation(operation.group(1), operation.group(2));
        }
        if (!chunked && lookup && exact && request.operationKey().equals("asr-" + request.inputHash())) return null;
        throw error(HttpStatus.CONFLICT, "MODEL_CALL_INPUT_CONFLICT", "ASR requires its exact operation identity");
    }

    private void requireNewAsrChunk(StageRow stage, AsrChunkOperation chunk, ReserveRequest request) {
        if (!find("stage_id = ? AND operation_key LIKE ?", stage.id(), chunk.prefix(chunk.round()) + "%").isEmpty()) {
            throw error(HttpStatus.CONFLICT, "MODEL_CALL_INPUT_CONFLICT", "ASR chunk input cannot change within the same rotation");
        }
        if ("0".equals(chunk.round())) return;
        Integer authorized = jdbc.queryForObject("SELECT asr_replacement_authorized_attempt FROM job_stage WHERE id=?", Integer.class, stage.id());
        if (authorized == null || authorized != stage.attempt()) throw replacementNotAllowed();
        List<CallRow> prior = find("stage_id = ? AND operation_key = ?", stage.id(), chunk.prefix("0") + request.inputHash());
        if (prior.isEmpty()) throw replacementNotAllowed();
        CallRow first = prior.getFirst();
        if (!"ASR".equals(first.kind()) || !request.inputHash().equals(first.inputHash()) || !request.modelId().equals(first.modelId())
                || !"FAILED".equals(first.status()) || first.providerTaskId() == null || first.dispatchAttempt() == null
                || first.originAttempt() >= stage.attempt() || first.dispatchAttempt() >= stage.attempt()) {
            throw replacementNotAllowed();
        }
    }

    private static VideoApiException replacementNotAllowed() {
        return error(HttpStatus.CONFLICT, "ASR_REPLACEMENT_NOT_ALLOWED", "A replacement requires an explicit retry and its exact failed task from an earlier ASR attempt");
    }

    private static void forbidLocalWhisperProvider(StageRow stage, JsonNode config) {
        if (stage.requiredWorkerProtocol() == LocalWhisperAsr.PROTOCOL
                || LocalWhisperAsr.STRATEGY.equals(config.path(ChunkedAsr.CONFIG_KEY).asText())
                || LocalWhisperAsr.MODEL.equals(config.path("asr_model").asText())) {
            throw error(HttpStatus.CONFLICT, "MODEL_CALL_FORBIDDEN", "Local Whisper cannot use a provider ASR request");
        }
    }

    private static void requireLiveAsrLease(JobModels.LockedStage active) {
        if (!active.stage().leaseUntil().isAfter(active.dbNow())) {
            throw error(HttpStatus.CONFLICT, "STALE_ATTEMPT", "ASR recovery requires an active stage");
        }
    }

    public CallResponse update(String requestId, UpdateRequest request) {
        validateUpdate(requestId, request);
        return transactions.execute(transaction -> {
            List<CallRow> initial = jdbc.query("SELECT * FROM model_call WHERE request_id = ?", ROW, requestId);
            if (initial.isEmpty()) { throw error(HttpStatus.NOT_FOUND, "MODEL_CALL_NOT_FOUND", "Model request was not found"); }
            CallRow hint = initial.getFirst();
            if (!hint.stageId().equals(request.stageId())) {
                throw error(HttpStatus.CONFLICT, "MODEL_CALL_INPUT_CONFLICT", "Model request belongs to a different stage");
            }
            String ownerType = jdbc.queryForObject("SELECT owner_type FROM job_stage WHERE id=?", String.class, hint.stageId());
            if (!Set.of("ANALYSIS","CLIP_REQUEST","AGENT_TURN").contains(ownerType)) { throw error(HttpStatus.CONFLICT, "MODEL_KIND_CONFLICT", "Export stages do not permit provider requests"); }
            // Accounting callbacks may arrive after a stage has been reclaimed.
            // Lock in the same job -> stage -> call order without granting stage ownership.
            jdbc.queryForObject("SELECT id FROM analysis_job WHERE id = ? FOR UPDATE", String.class, hint.jobId());
            if(Set.of("CLIP_REQUEST","AGENT_TURN").contains(ownerType)){
                String owner=jdbc.queryForObject("SELECT owner_id FROM job_stage WHERE id=?",String.class,hint.stageId());
                String ownerTable="CLIP_REQUEST".equals(ownerType)?"clip_request":"agent_turn";
                jdbc.queryForObject("SELECT id FROM "+ownerTable+" WHERE id=? FOR UPDATE",String.class,owner);
            }
            Map<String, Object> stage = jdbc.queryForMap("SELECT status, attempt, run_token, required_worker_protocol FROM job_stage WHERE id = ? FOR UPDATE", hint.stageId());
            CallRow current = find("request_id = ?", requestId).getFirst();
            boolean chunkedAsr = ((Number) stage.get("required_worker_protocol")).intValue() == ChunkedAsr.PROTOCOL;
            boolean dispatchedOwner = current.dispatchAttempt() != null
                    && current.dispatchAttempt().equals(request.attempt())
                    && constantEquals(current.dispatchTokenHash(), tokenHash(request.runToken()));
            boolean currentOwner = "RUNNING".equals(stage.get("status"))
                    && ((Number) stage.get("attempt")).intValue() == request.attempt()
                    && constantEquals((String) stage.get("run_token"), request.runToken());
            if (!dispatchedOwner && !currentOwner) {
                throw error(HttpStatus.CONFLICT, "STALE_ATTEMPT", "Model accounting credentials are stale");
            }
            if ("DISPATCHING".equals(request.status())) {
                // An expired attempt may settle its own bill, never initiate a new call.
                var active = jobs.lockActiveStage(request.stageId(), new JobModels.Credential(request.attempt(), request.runToken()));
                if (chunkedAsr) requireLiveAsrLease(active);
                if ("DISPATCHING".equals(current.status())) {
                    // Only RESERVED -> DISPATCHING grants network permission.
                    // Metadata must never turn a duplicate acknowledgement into a new grant.
                    return new CallResponse("ALREADY_APPLIED", view(current));
                }
            }
            if (!current.status().equals(request.status())
                    && !TRANSITIONS.get(current.status()).contains(request.status())) {
                throw error(HttpStatus.CONFLICT, "MODEL_CALL_STATE_CONFLICT", "Model request cannot move to that state");
            }
            if (chunkedAsr && "FAILED".equals(request.status()) && current.providerTaskId() == null
                    && request.providerTaskId() != null) {
                throw error(HttpStatus.CONFLICT, "MODEL_TASK_CONFLICT", "Failed ASR must reference a previously recorded provider task");
            }
            String providerId = mergeProviderId(current.providerTaskId(), request.providerTaskId());
            String responseKey = current.responseKey();
            String responseHash = current.responseHash();
            if (request.responseKey() != null) {
                String prefix = "jobs/" + current.jobId() + "/stages/" + current.stageId()
                        + "/attempts/" + request.attempt() + "/" + request.runToken() + "/provider-responses/";
                if (!request.responseKey().equals(prefix + requestId + ".json")) {
                    throw error(HttpStatus.BAD_REQUEST, "INVALID_RESPONSE_REFERENCE", "Provider response must belong to its current attempt directory");
                }
                if (responseKey != null && (!responseKey.equals(request.responseKey()) || !responseHash.equals(request.responseHash()))) {
                    throw error(HttpStatus.CONFLICT, "MODEL_RESPONSE_CONFLICT", "Recorded provider response is immutable");
                }
                artifactVerifier.verifyProviderResponse(request.responseKey(), request.responseHash(),
                        prefix.substring(0, prefix.length() - "provider-responses/".length()));
                responseKey = request.responseKey();
                responseHash = request.responseHash();
            }
            if ("SUBMITTED".equals(request.status()) && (!"ASR".equals(current.kind()) || providerId == null)) {
                throw error(HttpStatus.BAD_REQUEST, "INVALID_MODEL_CALL", "ASR submission requires its provider task ID");
            }
            if ("ASR".equals(current.kind()) && "SUCCEEDED".equals(request.status()) && providerId == null) {
                throw error(HttpStatus.BAD_REQUEST, "INVALID_MODEL_CALL", "Completed ASR requires its provider task ID");
            }
            Map<String, Long> before = readUsage(current.usageJson());
            Map<String, Long> usage = new TreeMap<>(before);
            for (var entry : validateUsage(request.usage()).entrySet()) {
                Long old = usage.putIfAbsent(entry.getKey(), entry.getValue());
                if (old != null && !old.equals(entry.getValue())) {
                    throw error(HttpStatus.CONFLICT, "MODEL_USAGE_CONFLICT", "Previously recorded usage cannot be overwritten");
                }
            }
            boolean noChange = current.status().equals(request.status())
                    && java.util.Objects.equals(providerId, current.providerTaskId()) && before.equals(usage)
                    && java.util.Objects.equals(responseKey, current.responseKey()) && java.util.Objects.equals(responseHash, current.responseHash());
            if (noChange) { return new CallResponse("ALREADY_APPLIED", view(current)); }
            Integer dispatchAttempt = current.dispatchAttempt();
            String dispatchToken = current.dispatchTokenHash();
            if ("DISPATCHING".equals(request.status()) && dispatchAttempt == null) {
                dispatchAttempt = request.attempt();
                dispatchToken = tokenHash(request.runToken());
            }
            jdbc.update("UPDATE model_call SET status = ?, provider_task_id = ?, usage_json = ?, dispatch_attempt = ?, dispatch_token_hash = ?, response_key = ?, response_hash = ?, updated_at = CURRENT_TIMESTAMP(6) WHERE request_id = ?",
                    request.status(), providerId, json.writeValueAsString(usage), dispatchAttempt, dispatchToken, responseKey, responseHash, requestId);
            return new CallResponse("UPDATED", view(find("request_id = ?", requestId).getFirst()));
        });
    }

    private List<CallRow> find(String condition, Object... values) {
        return jdbc.query("SELECT * FROM model_call WHERE " + condition + " FOR UPDATE", ROW, values);
    }

    private void checkSameInput(CallRow row, ReserveRequest request) {
        if (!row.stageId().equals(request.stageId()) || !row.operationKey().equals(request.operationKey())
                || !row.inputHash().equals(request.inputHash()) || !row.modelId().equals(request.modelId()) || !row.kind().equals(request.kind())) {
            throw error(HttpStatus.CONFLICT, "MODEL_CALL_INPUT_CONFLICT", "Model request identity is bound to different input");
        }
    }

    private CallView view(CallRow row) {
        return new CallView(row.requestId(), row.stageId(), row.operationKey(), row.inputHash(), row.modelId(),
                row.kind(), row.status(), row.providerTaskId(), Map.copyOf(readUsage(row.usageJson())), row.responseKey(), row.responseHash());
    }

    private Map<String, Long> readUsage(String value) {
        @SuppressWarnings("unchecked")
        Map<String, Object> parsed = json.readValue(value, Map.class);
        return validateUsage(parsed);
    }

    private static void validateReserve(ReserveRequest request) {
        if (request == null) { throw invalid(); }
        credential(request.stageId(), request.attempt(), request.runToken());
        if (!matches(request.requestId(), "[A-Za-z0-9_-]{1,128}")
                || !matches(request.operationKey(), "[A-Za-z0-9][A-Za-z0-9:._/-]{0,199}")
                || !matches(request.inputHash(), "[0-9a-f]{64}")
                || !matches(request.modelId(), "[A-Za-z0-9._:/-]{1,128}")
                || !Set.of("TEXT", "ASR").contains(request.kind() == null ? "" : request.kind())) { throw invalid(); }
    }

    private static void validateUpdate(String requestId, UpdateRequest request) {
        if (request == null || !matches(requestId, "[A-Za-z0-9_-]{1,128}")) { throw invalid(); }
        credential(request.stageId(), request.attempt(), request.runToken());
        if (!STATES.contains(request.status() == null ? "" : request.status())
                || (request.providerTaskId() != null && !matches(request.providerTaskId(), "[A-Za-z0-9_-]{1,256}"))) { throw invalid(); }
        if ((request.responseKey() == null) != (request.responseHash() == null)
                || (request.responseHash() != null && !matches(request.responseHash(), "[0-9a-f]{64}"))) { throw invalid(); }
        if ("DISPATCHING".equals(request.status()) && (request.providerTaskId() != null
                || request.responseKey() != null || (request.usage() != null && !request.usage().isEmpty()))) { throw invalid(); }
        validateUsage(request.usage());
    }

    private static void credential(String stageId, Integer attempt, String runToken) {
        try {
            if (!UUID.fromString(stageId).toString().equals(stageId) || attempt == null || attempt < 1
                    || !matches(runToken, "[A-Za-z0-9_-]{16,64}")) { throw invalid(); }
        } catch (IllegalArgumentException | NullPointerException failure) { throw invalid(); }
    }

    private static Map<String, Long> validateUsage(Map<String, Object> input) {
        Map<String, Long> result = new TreeMap<>();
        if (input == null) { return result; }
        if (input.size() > 32) { throw invalid(); }
        for (var entry : input.entrySet()) {
            Object value = entry.getValue();
            if (!matches(entry.getKey(), "[a-z][a-z0-9_]{0,63}")
                    || !(value instanceof Byte || value instanceof Short || value instanceof Integer || value instanceof Long || value instanceof BigInteger)) { throw invalid(); }
            BigInteger number = new BigInteger(value.toString());
            if (number.signum() < 0 || number.bitLength() > 63) { throw invalid(); }
            result.put(entry.getKey(), number.longValueExact());
        }
        return result;
    }

    private static String mergeProviderId(String old, String supplied) {
        if (old != null && supplied != null && !old.equals(supplied)) {
            throw error(HttpStatus.CONFLICT, "MODEL_TASK_CONFLICT", "Provider task ID cannot be replaced");
        }
        return old == null ? supplied : old;
    }

    private static String tokenHash(String token) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(token.getBytes(StandardCharsets.UTF_8))); }
        catch (NoSuchAlgorithmException failure) { throw new IllegalStateException(failure); }
    }

    private static boolean constantEquals(String left, String right) {
        return left != null && right != null && MessageDigest.isEqual(left.getBytes(StandardCharsets.UTF_8), right.getBytes(StandardCharsets.UTF_8));
    }

    private static boolean matches(String value, String regex) { return value != null && value.matches(regex); }
    private static VideoApiException invalid() { return error(HttpStatus.BAD_REQUEST, "INVALID_MODEL_CALL", "Model call fields or usage are invalid"); }
    private static VideoApiException error(HttpStatus status, String code, String message) { return new VideoApiException(status, code, message); }
}
