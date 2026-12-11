package io.livecut.clips;

import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;
import io.livecut.jobs.JobException;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.util.Set;
import java.util.UUID;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.JsonNode;

@Service
public class DeferredRoughCutService {
    private static final Logger LOG = LoggerFactory.getLogger(DeferredRoughCutService.class);
    private static final Set<String> REQUEST_FIELDS =
            Set.of("video_id", "video_sha256", "generation", "instruction", "max_text_calls");
    private static final Set<String> STARTUP_FIELDS = Set.of("instruction", "max_text_calls");
    private static final Set<String> ARMABLE = Set.of("QUEUED", "RUNNING", "REVIEW_READY");
    private static final Set<String> TRANSIENT_ARTIFACT_ERRORS = Set.of("ARTIFACT_NOT_FOUND", "ARTIFACT_UNREADABLE");
    private static final int[] RETRY_DELAY_SECONDS = {5, 15, 30, 60};
    private static final int DISPATCH_BATCH_SIZE = 20;

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record Reservation(String id, @JsonProperty("job_id") String jobId,
            @JsonProperty("video_id") String videoId, @JsonProperty("video_sha256") String videoSha256,
            int generation, String instruction, @JsonProperty("max_text_calls") int maxTextCalls,
            String status, @JsonProperty("clip_request_id") String clipRequestId,
            @JsonProperty("error_code") String errorCode) {}

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record CurrentRequest(Reservation request) {}

    @JsonInclude(JsonInclude.Include.ALWAYS)
    public record VideoRequest(Reservation request, @JsonProperty("analysis_status") String analysisStatus) {}

    public record StartupBrief(String instruction, int maxTextCalls) {}

    private record Brief(String video, String hash, int generation, String instruction, int budget) {}
    private record Analysis(String video, String hash, int generation, String status, String mode) {}
    private record Stored(Reservation reservation, String clipKey, int dispatchFailures) {}
    private record Candidate(String jobId, String reservationId) {}

    private final JdbcTemplate jdbc;
    private final ClipRequestService clips;
    private final TransactionTemplate tx;
    private final boolean scanEnabled;

    public DeferredRoughCutService(JdbcTemplate jdbc, ClipRequestService clips,
            PlatformTransactionManager manager,
            @Value("${livecut.deferred-rough-cut.scan-enabled:${livecut.jobs.scan-enabled:true}}") boolean scanEnabled) {
        this.jdbc = jdbc;
        this.clips = clips;
        this.scanEnabled = scanEnabled;
        this.tx = new TransactionTemplate(manager);
        this.tx.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
    }

    public CurrentRequest current(String jobId) {
        String job = ClipRequestService.uuid(jobId);
        var rows = jdbc.query("""
                SELECT r.*
                FROM analysis_job j
                LEFT JOIN deferred_rough_cut r ON r.reservation_order = (
                    SELECT reservation_order FROM deferred_rough_cut
                    WHERE job_id = j.id ORDER BY reservation_order DESC LIMIT 1
                )
                WHERE j.id = ?
                """, (rs, row) -> new CurrentRequest(rs.getString("id") == null ? null : reservation(rs)), job);
        if (rows.isEmpty()) throw missingJob();
        return rows.getFirst();
    }

    public VideoRequest latestForVideo(String videoId) {
        String video;
        try {
            video = UUID.fromString(videoId).toString();
            if (!video.equalsIgnoreCase(videoId)) throw new IllegalArgumentException();
        } catch (IllegalArgumentException failure) {
            throw new JobException(HttpStatus.BAD_REQUEST, "INVALID_VIDEO_ID", "Video ID must be a UUID");
        }
        var rows = jdbc.query("""
                SELECT r.*, j.status AS analysis_status
                FROM video_asset v
                LEFT JOIN deferred_rough_cut r ON r.reservation_order = (
                    SELECT candidate.reservation_order
                    FROM analysis_job source
                    JOIN deferred_rough_cut candidate ON candidate.job_id = source.id
                        AND candidate.video_id = source.video_id AND candidate.generation = source.generation
                    WHERE source.video_id = v.id AND candidate.video_sha256 = v.content_hash
                        AND candidate.status <> 'CANCELLED'
                    ORDER BY source.generation DESC, candidate.reservation_order DESC
                    LIMIT 1
                )
                LEFT JOIN analysis_job j ON j.id = r.job_id
                WHERE v.id = ?
                """, (rs, row) -> rs.getString("id") == null
                    ? new VideoRequest(null, null)
                    : new VideoRequest(reservation(rs), rs.getString("analysis_status")), video);
        if (rows.isEmpty()) {
            throw new JobException(HttpStatus.NOT_FOUND, "VIDEO_NOT_FOUND", "Video was not found");
        }
        return rows.getFirst();
    }

    public CurrentRequest initialSubmission(String key) {
        var rows = jdbc.query("""
                SELECT j.initial_rough_cut_id, r.*
                FROM analysis_job j
                LEFT JOIN deferred_rough_cut r ON r.id = j.initial_rough_cut_id AND r.job_id = j.id
                WHERE j.idempotency_key = ?
                """, (rs, row) -> {
                    if (rs.getString("initial_rough_cut_id") == null) return new CurrentRequest(null);
                    if (rs.getString("id") == null) {
                        throw conflict("DEFERRED_ROUGH_CUT_NOT_FOUND", "The original rough-cut reservation could not be verified");
                    }
                    return new CurrentRequest(reservation(rs));
                }, key);
        if (rows.isEmpty()) {
            throw new JobException(HttpStatus.NOT_FOUND, "JOB_SUBMISSION_NOT_FOUND", "Analysis submission was not found");
        }
        return rows.getFirst();
    }

    public static StartupBrief startupBrief(JsonNode body) {
        if (body == null || !body.isObject() || !STARTUP_FIELDS.equals(body.propertyNames())) throw invalid();
        return validateBrief(body.path("instruction"), body.path("max_text_calls"));
    }

    /** Called only within analysis creation. Its receipt has a separate server-generated key. */
    public Reservation armInitial(String jobId, String videoId, String videoHash, int generation, StartupBrief request) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("The initial rough-cut reservation requires an analysis creation transaction");
        }
        var brief = new Brief(videoId, videoHash, generation, request.instruction(), request.maxTextCalls());
        return armLocked(jobId, lockAnalysis(jobId), brief, UUID.randomUUID().toString());
    }

    /** The caller holds the failed parent lock and created the resumed analysis in the same transaction. */
    public Reservation transferToResumedAnalysis(String id, String sourceJobId, int sourceGeneration,
            String resumedJobId, int resumedGeneration, String videoId, String videoHash) {
        if (!TransactionSynchronizationManager.isActualTransactionActive()) {
            throw new IllegalStateException("A rough-cut transfer requires an analysis recovery transaction");
        }
        Stored stored = find("SELECT * FROM deferred_rough_cut WHERE id = ? AND job_id = ? FOR UPDATE", id, sourceJobId);
        if (stored == null || !"WAITING".equals(stored.reservation().status())) {
            throw conflict("DEFERRED_ROUGH_CUT_NOT_WAITING", "The original rough-cut reservation is no longer waiting");
        }
        Reservation source = stored.reservation();
        if (!videoId.equals(source.videoId()) || !videoHash.equals(source.videoSha256()) || sourceGeneration != source.generation()) {
            throw scopeChanged();
        }
        Reservation resumed = armInitial(resumedJobId, videoId, videoHash, resumedGeneration,
                new StartupBrief(source.instruction(), source.maxTextCalls()));
        cancelPending(id);
        return resumed;
    }

    public Reservation arm(String jobId, JsonNode body, String idempotencyKey) {
        String job = ClipRequestService.uuid(jobId);
        String key = inputUuid(idempotencyKey);
        Brief brief = validate(body);
        try {
            return tx.execute(status -> {
                Analysis analysis = lockAnalysis(job);
                Stored existing = byReceipt(key);
                if (existing != null) return replay(existing, job, brief);
                return armLocked(job, analysis, brief, key);
            });
        } catch (DuplicateKeyException collision) {
            // The same receipt key can race across different analysis rows.
            Stored existing = byReceipt(key);
            if (existing == null) throw collision;
            return replay(existing, job, brief);
        }
    }

    private Reservation armLocked(String job, Analysis analysis, Brief brief, String key) {
        if (!matches(analysis, brief)) throw scopeChanged();
        if (!ARMABLE.contains(analysis.status())) {
            throw conflict("DEFERRED_ROUGH_CUT_ANALYSIS_UNAVAILABLE", "This analysis cannot take a rough-cut reservation");
        }
        if (Boolean.TRUE.equals(jdbc.queryForObject(
                "SELECT EXISTS(SELECT 1 FROM deferred_rough_cut WHERE active_job_id = ?)", Boolean.class, job))) {
            throw conflict("DEFERRED_ROUGH_CUT_ACTIVE", "This analysis already has a rough-cut reservation");
        }
        String id = UUID.randomUUID().toString();
        jdbc.update("""
                INSERT INTO deferred_rough_cut (id, job_id, idempotency_key, clip_idempotency_key, video_id,
                    video_sha256, generation, instruction, max_text_calls, status, next_check_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'WAITING',
                    CASE WHEN ? = 'REVIEW_READY' THEN CURRENT_TIMESTAMP(6) END)
                """, id, job, key, UUID.randomUUID().toString(), brief.video(), brief.hash(), brief.generation(),
                brief.instruction(), brief.budget(), analysis.status());
        return new Reservation(id, job, brief.video(), brief.hash(), brief.generation(), brief.instruction(),
                brief.budget(), "WAITING", null, null);
    }

    public Reservation cancel(String jobId, String reservationId) {
        String job = ClipRequestService.uuid(jobId);
        String id = ClipRequestService.uuid(reservationId);
        return tx.execute(status -> {
            lockAnalysis(job);
            Stored stored = find("SELECT * FROM deferred_rough_cut WHERE id = ? AND job_id = ? FOR UPDATE", id, job);
            if (stored == null) {
                throw new JobException(HttpStatus.NOT_FOUND, "DEFERRED_ROUGH_CUT_NOT_FOUND", "Rough-cut reservation not found");
            }
            Reservation reservation = stored.reservation();
            if ("CANCELLED".equals(reservation.status())) return reservation;
            if (!"WAITING".equals(reservation.status())) {
                throw conflict("DEFERRED_ROUGH_CUT_NOT_WAITING", "This rough-cut reservation is no longer waiting");
            }
            cancelPending(id);
            return new Reservation(id, job, reservation.videoId(), reservation.videoSha256(), reservation.generation(),
                    reservation.instruction(), reservation.maxTextCalls(), "CANCELLED", null, null);
        });
    }

    @Scheduled(fixedDelayString = "${livecut.deferred-rough-cut.scan-delay-ms:2000}", scheduler = "deferredRoughCutScheduler")
    void runScheduledScan() {
        if (scanEnabled) dispatchReady();
    }

    public int dispatchReady() {
        var candidates = jdbc.query("""
                SELECT job_id, id FROM deferred_rough_cut
                WHERE status = 'WAITING' AND next_check_at <= CURRENT_TIMESTAMP(6)
                ORDER BY next_check_at, reservation_order
                LIMIT ?
                """, (rs, row) -> new Candidate(rs.getString("job_id"), rs.getString("id")), DISPATCH_BATCH_SIZE);
        int changed = 0;
        for (Candidate candidate : candidates) {
            try {
                if (Boolean.TRUE.equals(tx.execute(status -> dispatch(candidate)))) changed++;
            } catch (RuntimeException failure) {
                // The ordinary clip and its outbox must roll back before a retry or failure is recorded.
                try {
                    if (Boolean.TRUE.equals(tx.execute(status -> recordFailure(candidate, failure)))) changed++;
                } catch (RuntimeException updateFailure) {
                    LOG.warn("Could not record rough-cut reservation failure for {} ({})",
                            candidate.reservationId(), updateFailure.getClass().getSimpleName());
                }
            }
        }
        return changed;
    }

    private boolean dispatch(Candidate candidate) {
        Analysis analysis = findAnalysisForUpdate(candidate.jobId());
        if (analysis == null) return false;
        Stored stored = due(candidate);
        if (stored == null) return false;
        String id = candidate.reservationId();
        if ("CANCELLED".equals(analysis.status())) {
            cancelPending(id);
            return true;
        }
        if (!"REVIEW_READY".equals(analysis.status())) return false;
        Reservation reservation = stored.reservation();
        if (!matches(analysis, brief(reservation))) {
            fail(id, "DEFERRED_ROUGH_CUT_SCOPE_CHANGED");
            return true;
        }
        var clip = clips.create(candidate.jobId(), new ClipRequestModels.CreateRequest(
                reservation.instruction(), reservation.maxTextCalls(), null, null, ClipOutputPolicy.WHOLE_VIDEO),
                "deferred-" + stored.clipKey());
        jdbc.update("UPDATE deferred_rough_cut SET status = 'SUBMITTED', clip_request_id = ? WHERE id = ?", clip.id(), id);
        return true;
    }

    private boolean recordFailure(Candidate candidate, RuntimeException failure) {
        Analysis analysis = findAnalysisForUpdate(candidate.jobId());
        if (analysis == null || !"REVIEW_READY".equals(analysis.status())) return false;
        Stored stored = due(candidate);
        if (stored == null) return false;
        String code = failure instanceof JobException problem ? problem.getCode() : "DEFERRED_ROUGH_CUT_DISPATCH_FAILED";
        String id = candidate.reservationId();
        int attempt = stored.dispatchFailures();
        if ((failure instanceof JobException problem && problem.getStatus().is4xxClientError()
                && !TRANSIENT_ARTIFACT_ERRORS.contains(code)) || attempt >= RETRY_DELAY_SECONDS.length) {
            fail(id, code);
            LOG.warn("Rough-cut reservation {} failed ({})", id, code);
            return true;
        }
        jdbc.update("""
                UPDATE deferred_rough_cut
                SET dispatch_failures = dispatch_failures + 1, next_check_at = TIMESTAMPADD(SECOND, ?, CURRENT_TIMESTAMP(6))
                WHERE id = ?
                """, RETRY_DELAY_SECONDS[attempt], id);
        return false;
    }

    private Stored due(Candidate candidate) {
        return find("""
                SELECT * FROM deferred_rough_cut
                WHERE id = ? AND job_id = ? AND status = 'WAITING' AND next_check_at <= CURRENT_TIMESTAMP(6)
                FOR UPDATE
                """, candidate.reservationId(), candidate.jobId());
    }

    private void cancelPending(String id) {
        jdbc.update("UPDATE deferred_rough_cut SET status = 'CANCELLED' WHERE id = ?", id);
    }

    private void fail(String id, String code) {
        jdbc.update("UPDATE deferred_rough_cut SET status = 'FAILED', error_code = ? WHERE id = ?", code, id);
    }

    private Analysis lockAnalysis(String id) {
        Analysis analysis = findAnalysisForUpdate(id);
        if (analysis == null) throw missingJob();
        return analysis;
    }

    private Analysis findAnalysisForUpdate(String id) {
        return jdbc.query("""
                SELECT j.video_id, (SELECT content_hash FROM video_asset WHERE id = j.video_id) AS video_hash,
                    j.generation, j.status, JSON_UNQUOTE(JSON_EXTRACT(j.config_json, '$.analysis_mode')) AS analysis_mode
                FROM analysis_job j WHERE j.id = ? FOR UPDATE
                """, (rs, row) -> new Analysis(rs.getString("video_id"), rs.getString("video_hash"),
                rs.getInt("generation"), rs.getString("status"), rs.getString("analysis_mode")), id)
                .stream().findFirst().orElse(null);
    }

    private Stored byReceipt(String key) {
        return find("SELECT * FROM deferred_rough_cut WHERE idempotency_key = ?", key);
    }

    private Stored find(String sql, Object... args) {
        return jdbc.query(sql, (rs, row) -> new Stored(reservation(rs), rs.getString("clip_idempotency_key"),
                rs.getInt("dispatch_failures")), args).stream().findFirst().orElse(null);
    }

    private static Reservation reservation(ResultSet rs) throws SQLException {
        return new Reservation(rs.getString("id"), rs.getString("job_id"), rs.getString("video_id"),
                rs.getString("video_sha256"), rs.getInt("generation"), rs.getString("instruction"),
                rs.getInt("max_text_calls"), rs.getString("status"), rs.getString("clip_request_id"),
                rs.getString("error_code"));
    }

    private static Reservation replay(Stored stored, String job, Brief brief) {
        Reservation previous = stored.reservation();
        if (!job.equals(previous.jobId()) || !brief.equals(brief(previous))) {
            throw conflict("DEFERRED_ROUGH_CUT_IDEMPOTENCY_CONFLICT", "Key belongs to a different rough-cut reservation");
        }
        return previous;
    }

    private static Brief brief(Reservation reservation) {
        return new Brief(reservation.videoId(), reservation.videoSha256(), reservation.generation(),
                reservation.instruction(), reservation.maxTextCalls());
    }

    private static boolean matches(Analysis analysis, Brief brief) {
        return "topics".equals(analysis.mode()) && brief.video().equals(analysis.video())
                && brief.hash().equals(analysis.hash()) && brief.generation() == analysis.generation();
    }

    private static Brief validate(JsonNode body) {
        if (body == null || !body.isObject() || !REQUEST_FIELDS.equals(body.propertyNames())) throw invalid();
        JsonNode video = body.path("video_id"), hash = body.path("video_sha256"), instruction = body.path("instruction");
        JsonNode generation = body.path("generation"), budget = body.path("max_text_calls");
        if (!video.isString() || !hash.isString() || !hash.asText().matches("[0-9a-f]{64}")
                || !generation.isIntegralNumber() || !generation.canConvertToInt() || generation.intValue() < 1) throw invalid();
        var validated = validateBrief(instruction, budget);
        return new Brief(inputUuid(video.asText()), hash.asText(), generation.intValue(),
                validated.instruction(), validated.maxTextCalls());
    }

    private static StartupBrief validateBrief(JsonNode instruction, JsonNode budget) {
        if (!instruction.isString() || !budget.isIntegralNumber() || !budget.canConvertToInt()) throw invalid();
        int limit = ClipRequestService.validateBrief(instruction.asText(), budget.intValue());
        ClipRequestService.validateExplicitPolicy(ClipOutputPolicy.WHOLE_VIDEO, null, null, limit);
        return new StartupBrief(instruction.asText(), limit);
    }

    private static String inputUuid(String value) {
        try {
            String canonical = UUID.fromString(value).toString();
            if (canonical.equals(value)) return canonical;
        } catch (IllegalArgumentException | NullPointerException ignored) {
            // Report malformed command input consistently, including a missing receipt key.
        }
        throw invalid();
    }

    private static JobException missingJob() {
        return new JobException(HttpStatus.NOT_FOUND, "JOB_NOT_FOUND", "Analysis job not found");
    }

    private static JobException invalid() {
        return new JobException(HttpStatus.BAD_REQUEST, "INVALID_DEFERRED_ROUGH_CUT", "Exact source and a reservation key are required");
    }

    private static JobException scopeChanged() {
        return conflict("DEFERRED_ROUGH_CUT_SCOPE_CHANGED", "This rough-cut reservation no longer matches the video analysis");
    }

    private static JobException conflict(String code, String message) {
        return new JobException(HttpStatus.CONFLICT, code, message);
    }
}
