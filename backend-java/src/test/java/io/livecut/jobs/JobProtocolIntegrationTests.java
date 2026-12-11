package io.livecut.jobs;

import static org.junit.jupiter.api.Assertions.*;

import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.LinkedHashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.function.Supplier;

import io.livecut.LivecutBackendApplication;
import io.livecut.clips.DeferredRoughCutService;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.TestInstance;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

/**
 * Real MySQL + real HTTP tests of the execution protocol. FakeWorker manifests
 * contain real hashed synthetic files, not proof of media/model output quality.
 * Cleanup deletes this class's UUID rows only, never truncates a shared table.
 */
@EnabledIfEnvironmentVariable(named = "LIVECUT_DB_URL", matches = "jdbc:mysql:.*")
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class JobProtocolIntegrationTests {
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final String WORKER_KEY = "protocol-test-only-worker-key";
    private static final String HASH = "a".repeat(64);
    private static final String OTHER_HASH = "b".repeat(64);
    @TempDir
    static Path storageRoot;
    private final HttpClient http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build();
    private final Set<String> jobs = new LinkedHashSet<>();
    private final Set<String> registeredWorkers = new LinkedHashSet<>();
    private ConfigurableApplicationContext context;
    private URI base;
    private String videoId;

    @BeforeAll
    void start() throws Exception {
        assertTrue(System.getenv("LIVECUT_DB_URL").matches("jdbc:mysql://[^/]+/livecut_test(?:_topics)?(?:\\?.*)?"),
                "Protocol recovery tests require the dedicated livecut_test database");
        startContext();
        // A header-only synthetic source registers the MEDIA work to be done;
        // this fixture deliberately has no real decodable video/model output.
        byte[] header = ByteBuffer.allocate(48).putInt(24).put("ftyp".getBytes(StandardCharsets.US_ASCII))
                .put("isom".getBytes(StandardCharsets.US_ASCII)).putInt(0)
                .put("isomiso2".getBytes(StandardCharsets.US_ASCII)).putInt(24)
                .put("free".getBytes(StandardCharsets.US_ASCII)).array();
        String boundary = "JobProtocol" + UUID.randomUUID();
        var body = new java.io.ByteArrayOutputStream();
        body.write(("--" + boundary + "\r\nContent-Disposition: form-data; name=\"file\"; filename=\"protocol.mp4\"\r\n"
                + "Content-Type: video/mp4\r\n\r\n").getBytes(StandardCharsets.US_ASCII));
        body.write(header);
        body.write(("\r\n--" + boundary + "--\r\n").getBytes(StandardCharsets.US_ASCII));
        var uploaded = http.send(HttpRequest.newBuilder(base.resolve("/api/videos"))
                .header("Content-Type", "multipart/form-data; boundary=" + boundary)
                .POST(HttpRequest.BodyPublishers.ofByteArray(body.toByteArray())).build(), HttpResponse.BodyHandlers.ofByteArray());
        assertEquals(201, uploaded.statusCode(), text(uploaded));
        videoId = json(uploaded).path("id").asText();
    }

    @AfterEach
    void cleanupOwnJobs() {
        if (context != null && context.isActive()) {
            for (String id : jobs) { jdbc().update("DELETE FROM analysis_job WHERE id = ?", id); }
            for (String id : registeredWorkers) { jdbc().update("DELETE FROM worker_instance WHERE worker_id = ?", id); }
        }
        jobs.clear();
        registeredWorkers.clear();
    }

    @AfterAll
    void stop() {
        if (context != null && context.isActive()) {
            cleanupOwnJobs();
            if (videoId != null) { jdbc().update("DELETE FROM video_asset WHERE id = ?", videoId); }
            context.close();
        }
    }

    @Test
    void jobCreationIsPersistentAndIdempotentWhileConflictingInputIsRejected() {
        String key = "job-test-" + UUID.randomUUID();
        JsonNode first = create(key, Map.of());
        JsonNode same = create(key, Map.of());
        assertEquals(first.path("id").asText(), same.path("id").asText());
        assertEquals(first.path("generation"), same.path("generation"));
        assertEquals(4, first.path("stages").size());
        assertEquals("READY", stage(first, "MEDIA").path("status").asText());
        assertEquals("BLOCKED", stage(first, "ASR").path("status").asText());
        assertActions(first, true, false, "JOB_NOT_RETRYABLE", 3);
        error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", Map.of("max_text_calls", 13)), key, null), 409, "IDEMPOTENCY_CONFLICT");
        JsonNode list = json(send("GET", "/api/jobs?limit=1&offset=0", null, null, null));
        assertEquals(1, list.path("limit").asInt());
        assertEquals(1, list.path("items").size());
        assertEquals(first.path("id").asText(), list.path("items").get(0).path("id").asText());
        assertEquals(get(first.path("id").asText()).path("actions"), list.path("items").get(0).path("actions"));
        error(send("GET", "/api/jobs?limit=101", null, null, null), 400, "INVALID_ARGUMENT");
    }

    @Test
    void resumeFromAsrCreatesPrivateFreshTextBudgetAndDoesNotRewriteSource() {
        JobService service = context.getBean(JobService.class);
        Object oldDefault = org.springframework.test.util.ReflectionTestUtils.getField(service, "defaultTextModel");
        Object oldFallbacks = org.springframework.test.util.ReflectionTestUtils.getField(service, "defaultFallbackModels");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(service, "defaultTextModel", "recovery-current-text");
            org.springframework.test.util.ReflectionTestUtils.setField(service, "defaultFallbackModels", "recovery-backup");
            JsonNode source = preparedFailure("TEXT_RETRIES_EXHAUSTED", Map.of("asr_model", "source-asr", "text_model", "source-text",
                    "text_fallback_models", List.of("source-backup"), "max_asr_submissions", 2, "max_text_calls", 7,
                    "visual_provider", "none", "ocr_sampling", "prefix", "ocr_max_frames", 31));
            String sourceId = source.path("id").asText();
            JsonNode before = get(sourceId);
            List<Map<String, Object>> oldCalls = jdbc().queryForList("SELECT * FROM model_call WHERE job_id=?", sourceId);
            String key = "resume-test-" + UUID.randomUUID();
            JsonNode next = resumed(sourceId, Map.of("max_text_calls", 9), key);
            String nextId = next.path("id").asText();
            assertNotEquals(sourceId, nextId);
            assertEquals(sourceId, next.path("resumed_from_job_id").asText());
            assertTrue(next.path("generation").asInt() > before.path("generation").asInt());
            assertEquals("QUEUED", next.path("status").asText());
            assertEquals("READY", stage(next, "MEDIA").path("status").asText());
            for (String type : List.of("ASR", "SEGMENT", "TIMELINE")) assertEquals("BLOCKED", stage(next, type).path("status").asText());
            assertEquals(0, next.path("budget").path("max_asr_submissions").asInt());
            assertEquals(0, next.path("budget").path("asr_calls_reserved").asInt());
            assertEquals(9, next.path("budget").path("max_text_calls").asInt());
            assertEquals(0, next.path("budget").path("text_calls_reserved").asInt());
            assertEquals("source-asr", next.path("config").path("asr_model").asText());
            assertEquals("recovery-current-text", next.path("config").path("text_model").asText());
            assertEquals(JSON.valueToTree(List.of("recovery-backup")), next.path("config").path("text_fallback_models"));
            for (String field : List.of("visual_provider", "ocr_sampling", "ocr_max_frames", "analysis_mode")) assertEquals(before.path("config").path(field), next.path("config").path(field));
            assertEquals(nextId, resumed(sourceId, Map.of("max_text_calls", 9), key).path("id").asText());
            String publicJson = get(nextId).toString();
            assertFalse(publicJson.contains("preparation_reuse"));
            assertFalse(publicJson.contains("preparation_source_json"));
            assertFalse(publicJson.contains("jobs/"));
            assertFalse(jdbc().queryForObject("SELECT config_json FROM analysis_job WHERE id=?", String.class, nextId).contains("preparation_reuse"));
            JsonNode media = claim(stage(next, "MEDIA").path("id").asText(), "resume-media-worker", UUID.randomUUID().toString());
            JsonNode preparation = media.path("config").path("preparation_reuse");
            assertEquals(Set.of("schema_version", "source_job_id", "video_id", "source_generation", "source_hash", "asr_model", "media", "asr"), preparation.propertyNames());
            assertEquals(sourceId, preparation.path("source_job_id").asText());
            assertEquals(videoId, preparation.path("video_id").asText());
            assertEquals(before.path("generation").asInt(), preparation.path("source_generation").asInt());
            assertEquals("source-asr", preparation.path("asr_model").asText());
            for (String type : List.of("MEDIA", "ASR")) {
                Map<String, Object> row = jdbc().queryForMap("SELECT id,attempt,manifest_key,manifest_hash FROM job_stage WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type=?", sourceId, type);
                assertEquals(JSON.valueToTree(row), preparation.path(type.toLowerCase(java.util.Locale.ROOT)));
            }
            assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media)).statusCode());
            JsonNode asr = claim(stage(get(nextId), "ASR").path("id").asText(), "resume-asr-worker", UUID.randomUUID().toString());
            error(worker("POST", "/internal/model-calls/reserve", reservation(asr, "ASR", "source-asr")), 409, "MODEL_BUDGET_EXHAUSTED");
            assertEquals(200, worker("POST", stagePath(asr, "complete"), completion(asr)).statusCode());
            JsonNode segment = claim(stage(get(nextId), "SEGMENT").path("id").asText(), "resume-text-worker", UUID.randomUUID().toString());
            for (JsonNode artifact : segment.path("artifacts")) assertFalse(artifact.path("manifest_key").asText().startsWith("jobs/" + sourceId + "/"));
            assertEquals(200, worker("POST", "/internal/model-calls/reserve", reservation(segment, "TEXT", "recovery-current-text")).statusCode());
            assertEquals(1, get(nextId).path("budget").path("text_calls_reserved").asInt());
            assertEquals(0, get(nextId).path("budget").path("asr_calls_reserved").asInt());
            assertEquals(before, get(sourceId));
            assertEquals(oldCalls, jdbc().queryForList("SELECT * FROM model_call WHERE job_id=?", sourceId));
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(service, "defaultTextModel", oldDefault);
            org.springframework.test.util.ReflectionTestUtils.setField(service, "defaultFallbackModels", oldFallbacks);
        }
    }

    @Test
    void exhaustedTextRetryIsRejectedWhileOtherFailuresKeepCachedStageRecovery() {
        for (String code : List.of("TEXT_RETRIES_EXHAUSTED", "TEXT_RETRY_DEADLINE_EXCEEDED")) {
            JsonNode source = preparedFailure(code, Map.of());
            String sourceId = source.path("id").asText();
            assertFalse(source.path("actions").path("can_retry").asBoolean());
            assertEquals("TEXT_RECOVERY_EXHAUSTED", source.path("actions").path("retry_block_reason").asText());
            assertTrue(source.path("actions").path("can_resume_from_asr").asBoolean());
            assertTrue(source.path("actions").path("resume_from_asr_block_reason").isNull());
            error(send("POST", "/api/jobs/" + sourceId + "/retry", null, null, null), 409, "TEXT_RECOVERY_EXHAUSTED");
            assertEquals(source, get(sourceId));
        }
        JsonNode cached = preparedFailure("MODEL_BUDGET_EXHAUSTED", Map.of());
        assertTrue(cached.path("actions").path("can_retry").asBoolean());
        var recovered = send("POST", "/api/jobs/" + cached.path("id").asText() + "/retry", null, null, null);
        assertEquals(200, recovered.statusCode(), text(recovered));
        assertEquals("READY", stage(json(recovered), "SEGMENT").path("status").asText());
    }

    @Test
    void resumesFailedAnalysisAndTransfersExactlyOneWaitingRoughCutThroughToDispatch() throws Exception {
        String firstKey = UUID.randomUUID().toString();
        var transcript = List.of(Map.<String, Object>of("utterance_id", "u1", "source_chunk_id", "c0", "start_ms", 0,
                "end_ms", 1000, "text", "Keep this complete explanation."));
        var source = preparedRoughCutFailure(firstKey, transcript);
        String sourceId = source.path("id").asText();
        var oldReservation = roughCutReceipt(firstKey);
        String oldId = oldReservation.path("id").asText();
        var sourceCalls = jdbc().queryForList("SELECT * FROM model_call WHERE job_id=?", sourceId);
        String path = "/api/jobs/" + sourceId + "/resume-from-asr/with-rough-cut";
        var input = Map.of("max_text_calls", 7, "reservation_id", oldId);
        String key = UUID.randomUUID().toString();

        var concurrent = concurrently(() -> send("POST", path, input, key, null), () -> send("POST", path, input, key, null));
        for (var response : concurrent) assertEquals(201, response.statusCode(), text(response));
        var child = json(concurrent.getFirst());
        String childId = child.path("id").asText();
        jobs.add(childId);
        assertEquals(childId, json(concurrent.getLast()).path("id").asText());
        assertEquals("/api/jobs/" + childId, concurrent.getFirst().headers().firstValue("Location").orElseThrow());
        assertEquals(childId, json(send("GET", "/api/jobs/submissions/" + key, null, null, null)).path("id").asText());
        assertEquals(sourceId, child.path("resumed_from_job_id").asText());
        assertEquals(source.path("generation").asInt() + 1, child.path("generation").asInt());
        assertEquals(7, child.at("/budget/max_text_calls").asInt());
        assertEquals(0, child.at("/budget/max_asr_submissions").asInt());
        assertEquals(0, child.at("/budget/asr_calls_reserved").asInt());
        assertEquals(source, get(sourceId));
        assertEquals(sourceCalls, jdbc().queryForList("SELECT * FROM model_call WHERE job_id=?", sourceId));

        var retired = roughCutReceipt(firstKey);
        assertEquals(oldReservation.deepCopy().asObject().put("status", "CANCELLED"), retired);
        var reservation = roughCutReceipt(key);
        assertNotEquals(oldId, reservation.path("id").asText());
        assertEquals("WAITING", reservation.path("status").asText());
        assertEquals(childId, reservation.path("job_id").asText());
        assertEquals(videoId, reservation.path("video_id").asText());
        assertEquals(oldReservation.path("video_sha256"), reservation.path("video_sha256"));
        assertEquals(child.path("generation"), reservation.path("generation"));
        assertEquals(oldReservation.path("instruction"), reservation.path("instruction"));
        assertEquals(oldReservation.path("max_text_calls"), reservation.path("max_text_calls"));
        var videoReceipt = json(send("GET", "/api/videos/" + videoId + "/deferred-rough-cut", null, null, null));
        assertEquals(reservation, videoReceipt.path("request"));
        assertEquals("QUEUED", videoReceipt.path("analysis_status").asText());
        error(send("POST", path, input, UUID.randomUUID().toString(), null), 409, "DEFERRED_ROUGH_CUT_NOT_WAITING");
        error(send("POST", path, Map.of("max_text_calls", 8, "reservation_id", oldId), key, null), 409, "IDEMPOTENCY_CONFLICT");
        error(send("POST", path, Map.of("max_text_calls", 7, "reservation_id", UUID.randomUUID().toString()), key, null),
                409, "IDEMPOTENCY_CONFLICT");
        error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of("max_text_calls", 7), key, null), 409, "IDEMPOTENCY_CONFLICT");
        assertEquals(2, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
        assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM deferred_rough_cut WHERE job_id=?", Integer.class, childId));

        var dispatcher = context.getBean(DeferredRoughCutService.class);
        assertEquals(0, dispatcher.dispatchReady());
        var copiedMedia = claim(stage(child, "MEDIA").path("id").asText(), "continued-media", UUID.randomUUID().toString());
        assertEquals(sourceId, copiedMedia.at("/config/preparation_reuse/source_job_id").asText());
        assertEquals(200, worker("POST", stagePath(copiedMedia, "complete"), completion(copiedMedia)).statusCode());
        var copiedAsr = claim(stage(get(childId), "ASR").path("id").asText(), "continued-asr", UUID.randomUUID().toString());
        assertEquals(sourceId, copiedAsr.at("/config/preparation_reuse/source_job_id").asText());
        error(worker("POST", "/internal/model-calls/reserve", reservation(copiedAsr, "ASR", "paraformer-v2")),
                409, "MODEL_BUDGET_EXHAUSTED");
        var completedAsr = worker("POST", stagePath(copiedAsr, "complete"), completion(copiedAsr, Map.of("transcript", transcript)));
        assertEquals(200, completedAsr.statusCode(), text(completedAsr));
        var segment = claim(stage(get(childId), "SEGMENT").path("id").asText(), "continued-segment", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(segment, "complete"), completion(segment)).statusCode());
        assertEquals(0, dispatcher.dispatchReady());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id IN (?,?)", Integer.class, sourceId, childId));

        var timeline = claim(stage(get(childId), "TIMELINE").path("id").asText(), "continued-timeline", UUID.randomUUID().toString());
        var timelineResult = Map.of("analysis_mode", "topics", "job_id", childId, "video_id", videoId,
                "analysis_generation", child.path("generation").intValue(), "duration_ms", 1000, "utterances", transcript,
                "segments", List.of(Map.of("segment_id", "t1", "start_utterance_id", "u1", "end_utterance_id", "u1",
                        "start_ms", 0, "end_ms", 1000, "title", "The full example", "summary", "One complete synthetic utterance.")));
        var completed = worker("POST", stagePath(timeline, "complete"), completion(timeline, Map.of("analysis_result", timelineResult)));
        assertEquals(200, completed.statusCode(), text(completed));
        assertEquals(1, dispatcher.dispatchReady());
        assertEquals(0, dispatcher.dispatchReady());
        var submitted = roughCutReceipt(key);
        assertEquals(reservation.path("id"), submitted.path("id"));
        assertEquals("SUBMITTED", submitted.path("status").asText());
        var clip = json(send("GET", "/api/clip-requests/" + submitted.path("clip_request_id").asText(), null, null, null));
        assertEquals(childId, clip.path("job_id").asText());
        assertEquals(reservation.path("instruction"), clip.path("instruction"));
        assertEquals(reservation.path("max_text_calls"), clip.at("/budget/max_text_calls"));
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=? AND kind='ASR'", Integer.class, childId));
        assertEquals(retired, roughCutReceipt(firstKey));
    }

    @Test
    void validatesRoughCutTransferBeforeChangingEitherAnalysisOrReservation() throws Exception {
        String firstKey = UUID.randomUUID().toString();
        var source = preparedRoughCutFailure(firstKey, List.of());
        String sourceId = source.path("id").asText();
        String base = "/api/jobs/" + sourceId;
        String path = base + "/resume-from-asr/with-rough-cut";
        var waiting = roughCutReceipt(firstKey);
        String oldId = waiting.path("id").asText();
        var input = Map.of("max_text_calls", 7, "reservation_id", oldId);
        for (var invalid : List.of(Map.of(), Map.of("reservation_id", oldId), Map.of("max_text_calls", 8, "reservation_id", "bad"),
                Map.of("max_text_calls", 7.0, "reservation_id", oldId), Map.of("max_text_calls", 0, "reservation_id", oldId),
                Map.of("max_text_calls", 7, "reservation_id", oldId, "instruction", "changed"))) {
            error(send("POST", path, invalid, UUID.randomUUID().toString(), null), 400, "INVALID_RESUME_ROUGH_CUT");
        }
        var ordinary = resumed(sourceId, Map.of("max_text_calls", 7), UUID.randomUUID().toString());
        assertEquals(waiting, roughCutReceipt(firstKey));
        assertTrue(json(send("GET", "/api/jobs/" + ordinary.path("id").asText() + "/deferred-rough-cut", null, null, null)).path("request").isNull());
        String otherKey = UUID.randomUUID().toString();
        createWithRoughCut(otherKey);
        var otherWaiting = roughCutReceipt(otherKey);
        error(send("POST", path, Map.of("max_text_calls", 7, "reservation_id", otherWaiting.path("id").asText()),
                UUID.randomUUID().toString(), null), 409, "DEFERRED_ROUGH_CUT_NOT_WAITING");
        assertEquals(otherWaiting, roughCutReceipt(otherKey));

        String asrId = stage(source, "ASR").path("id").asText();
        String manifestHash = jdbc().queryForObject("SELECT manifest_hash FROM job_stage WHERE id=?", String.class, asrId);
        try {
            jdbc().update("UPDATE job_stage SET manifest_hash=? WHERE id=?", OTHER_HASH, asrId);
            error(send("POST", path, input, UUID.randomUUID().toString(), null), 409, "ARTIFACT_HASH_MISMATCH");
        } finally { jdbc().update("UPDATE job_stage SET manifest_hash=? WHERE id=?", manifestHash, asrId); }
        assertEquals(waiting, roughCutReceipt(firstKey));
        try {
            jdbc().update("UPDATE deferred_rough_cut SET video_sha256=? WHERE id=?", OTHER_HASH, oldId);
            error(send("POST", path, input, UUID.randomUUID().toString(), null), 409, "DEFERRED_ROUGH_CUT_SCOPE_CHANGED");
        } finally { jdbc().update("UPDATE deferred_rough_cut SET video_sha256=? WHERE id=?", waiting.path("video_sha256").asText(), oldId); }
        assertEquals(waiting, roughCutReceipt(firstKey));
        error(send("POST", path, Map.of("max_text_calls", 7, "reservation_id", UUID.randomUUID().toString()),
                UUID.randomUUID().toString(), null), 409, "DEFERRED_ROUGH_CUT_NOT_WAITING");

        var cancelled = send("POST", base + "/deferred-rough-cut/" + oldId + "/cancel", null, null, null);
        assertEquals(200, cancelled.statusCode(), text(cancelled));
        String missingKey = UUID.randomUUID().toString();
        error(send("POST", path, input, missingKey, null), 409, "DEFERRED_ROUGH_CUT_NOT_WAITING");
        error(send("GET", "/api/jobs/submissions/" + missingKey + "/rough-cut", null, null, null),
                404, "JOB_SUBMISSION_NOT_FOUND");
        assertEquals("CANCELLED", roughCutReceipt(firstKey).path("status").asText());
        assertEquals(3, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
        assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM deferred_rough_cut WHERE job_id=?", Integer.class, sourceId));
    }

    @Test
    void cancellingAndTransferringOneReservationCannotBothChangeItsOutcome() throws Exception {
        String firstKey = UUID.randomUUID().toString(), nextKey = UUID.randomUUID().toString();
        String sourceId = preparedRoughCutFailure(firstKey, List.of()).path("id").asText();
        String oldId = roughCutReceipt(firstKey).path("id").asText();
        String base = "/api/jobs/" + sourceId;
        var responses = concurrently(
                () -> send("POST", base + "/deferred-rough-cut/" + oldId + "/cancel", null, null, null),
                () -> send("POST", base + "/resume-from-asr/with-rough-cut",
                        Map.of("max_text_calls", 7, "reservation_id", oldId), nextKey, null));
        assertEquals(200, responses.getFirst().statusCode(), text(responses.getFirst()));
        assertEquals("CANCELLED", roughCutReceipt(firstKey).path("status").asText());
        var transfer = responses.getLast();
        if (transfer.statusCode() == 201) {
            String nextId = json(transfer).path("id").asText();
            jobs.add(nextId);
            var reservation = roughCutReceipt(nextKey);
            assertEquals(nextId, reservation.path("job_id").asText());
            assertEquals("WAITING", reservation.path("status").asText());
            assertEquals(2, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
        } else {
            error(transfer, 409, "DEFERRED_ROUGH_CUT_NOT_WAITING");
            error(send("GET", "/api/jobs/submissions/" + nextKey + "/rough-cut", null, null, null),
                    404, "JOB_SUBMISSION_NOT_FOUND");
            assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
        }
    }

    @Test
    void topicWindowsPublishMonotonicProgressForTheCurrentAttemptOnly() {
        JsonNode topicJob = create();
        String jobId = topicJob.path("id").asText();
        JsonNode media = claim(stage(topicJob, "MEDIA").path("id").asText(), "topic-media", UUID.randomUUID().toString());
        error(worker("POST", stagePath(media, "topic-window-progress"),
                withCredential(media, "completed_windows", 0, "total_windows", 3)), 409, "TOPIC_WINDOW_PROGRESS_NOT_SUPPORTED");
        assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media)).statusCode());
        JsonNode asr = claim(stage(get(jobId), "ASR").path("id").asText(), "topic-asr", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(asr, "complete"), completion(asr)).statusCode());
        String stageId = stage(get(jobId), "SEGMENT").path("id").asText();
        JsonNode first = claim(stageId, "topic-segment", UUID.randomUUID().toString());
        String route = stagePath(first, "topic-window-progress");
        assertFalse(stage(get(jobId), "SEGMENT").has("topic_window_progress"));
        var initial = withCredential(first, "completed_windows", 0, "total_windows", 3);
        var completeTwo = withCredential(first, "completed_windows", 2, "total_windows", 3);
        long before = get(jobId).path("state_version").asLong();
        var accepted = worker("POST", route, initial);
        assertEquals(200, accepted.statusCode(), text(accepted));
        assertEquals("ACCEPTED", json(accepted).path("outcome").asText());
        assertEquals(before + 1, get(jobId).path("state_version").asLong());
        assertEquals(200, worker("POST", route, completeTwo).statusCode());
        JsonNode live = get(jobId);
        JsonNode progress = JSON.valueToTree(Map.of("completed_windows", 2, "total_windows", 3));
        assertEquals(progress, stage(live, "SEGMENT").path("topic_window_progress"));
        assertTrue(live.path("stages").valueStream()
                .filter(row -> !"SEGMENT".equals(row.path("stage_type").asText())).noneMatch(row -> row.has("topic_window_progress")));
        for (var duplicateOrStale : List.of(initial, completeTwo)) {
            assertEquals("ALREADY_APPLIED", json(worker("POST", route, duplicateOrStale)).path("outcome").asText());
        }
        for (var invalid : List.of(
                withCredential(first, "completed_windows", 3, "total_windows", 4),
                withCredential(first, "completed_windows", 0, "total_windows", 0),
                withCredential(first, "completed_windows", 0, "total_windows", 41),
                withCredential(first, "completed_windows", 4, "total_windows", 3),
                withCredential(first, "completed_windows", -1, "total_windows", 3),
                withCredential(first, "completed_windows", "2", "total_windows", 3))) {
            error(worker("POST", route, invalid), 400, "INVALID_TOPIC_WINDOW_PROGRESS");
        }
        var malformed = new java.util.HashMap<String, Object>(initial);
        malformed.put("retry", true);
        error(worker("POST", route, malformed), 400, "INVALID_TOPIC_WINDOW_PROGRESS");
        assertEquals(live, get(jobId));

        jdbc().update("UPDATE job_stage SET lease_until=DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id=?", stageId);
        error(worker("POST", route, completeTwo), 409, "STALE_ATTEMPT");
        expireAndRecover(stageId);
        assertEquals(progress, stage(get(jobId), "SEGMENT").path("topic_window_progress"));
        JsonNode second = claim(stageId, "topic-segment", UUID.randomUUID().toString());
        assertEquals(2, second.path("attempt").asInt());
        assertFalse(stage(get(jobId), "SEGMENT").has("topic_window_progress"));
        error(worker("POST", route, completeTwo), 409, "STALE_ATTEMPT");
        assertEquals(200, worker("POST", route, withCredential(second, "completed_windows", 1, "total_windows", 3)).statusCode());
        assertEquals(200, send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null).statusCode());
        assertEquals(1, stage(get(jobId), "SEGMENT").path("topic_window_progress").path("completed_windows").asInt());
        error(worker("POST", route, withCredential(second, "completed_windows", 2, "total_windows", 3)), 409, "STALE_ATTEMPT");
    }

    @Test
    void localWhisperRequiresAnOnlineUnscopedWorkerAndPreservesAReplayAfterItStops() {
        String localKey = UUID.randomUUID().toString();
        var config = Map.<String, Object>of("asr_strategy", "local_whisper_v1", "visual_provider", "none");
        var body = Map.of("video_id", videoId, "config", config);
        var initial = send("GET", "/api/job-capabilities/local-whisper", null, null, null);
        assertEquals("no-store", initial.headers().firstValue("cache-control").orElseThrow());
        assertEquals(JSON.valueToTree(Map.of("local_whisper_supported", true, "worker_protocol", 32, "worker_available", false)), json(initial));
        error(send("POST", "/api/jobs", body, localKey, null), 409, "LOCAL_WHISPER_UNAVAILABLE");
        error(send("GET", "/api/jobs/submissions/" + localKey, null, null, null), 404, "JOB_SUBMISSION_NOT_FOUND");

        String ordinaryJob = create().path("id").asText();
        workerClaim(get(ordinaryJob), "ASR", List.of(32));
        registerLocalWorker(List.of("MEDIA"), List.of(1, 32));
        registerLocalWorker(List.of("ASR"), List.of(1, 31));
        assertFalse(json(send("GET", "/api/job-capabilities/local-whisper", null, null, null)).path("worker_available").asBoolean());

        var localWorker = registerLocalWorker(List.of("ASR"), List.of(32));
        assertTrue(json(send("GET", "/api/job-capabilities/local-whisper", null, null, null)).path("worker_available").asBoolean());
        for (var invalid : List.of(
                Map.of("asr_model", "whisper.cpp"),
                Map.of("asr_strategy", "local_whisper_v1", "asr_model", "paraformer-v2"),
                Map.of("asr_strategy", "local_whisper_v1", "asr_model", "whisper.cpp"),
                Map.of("asr_strategy", "local_whisper_v1", "analysis_mode", "commerce"),
                Map.of("asr_strategy", "local_whisper_v1", "max_asr_submissions", 1),
                Map.of("asr_strategy", "local_whisper_v1", "max_asr_submissions", "0"),
                Map.of("asr_strategy", "local_whisper_v1", "transcript_source", "uploaded_srt_v1"))) {
            error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", invalid), UUID.randomUUID().toString(), null),
                    400, "INVALID_ARGUMENT");
        }
        error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", config,
                "subtitle_srt", "1\n00:00:00,000 --> 00:00:01,000\nText"), UUID.randomUUID().toString(), null),
                400, "INVALID_ARGUMENT");

        JsonNode local = create(localKey, config);
        String id = local.path("id").asText();
        assertEquals("whisper.cpp", local.at("/config/asr_model").asText());
        assertEquals(0, local.at("/config/max_asr_submissions").intValue());
        assertEquals(0, local.at("/budget/max_asr_submissions").intValue());
        assertEquals(0, local.at("/budget/asr_calls_reserved").intValue());
        assertFalse(local.path("config").has("transcript_source"));
        assertEquals(200, worker("POST", "/internal/workers/unregister", localWorker).statusCode());
        assertFalse(json(send("GET", "/api/job-capabilities/local-whisper", null, null, null)).path("worker_available").asBoolean());
        var explicitZero = Map.of("asr_strategy", "local_whisper_v1", "visual_provider", "none", "max_asr_submissions", 0);
        var replay = send("POST", "/api/jobs", Map.of("video_id", videoId, "config", explicitZero), localKey, null);
        assertEquals(id, json(replay).path("id").asText());
        assertEquals(id, json(send("GET", "/api/jobs/submissions/" + localKey, null, null, null)).path("id").asText());
        error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", Map.of()), localKey, null), 409, "IDEMPOTENCY_CONFLICT");
    }

    @Test
    void localWhisperFencesProviderOperationsAndVerifiesPublicationBeforeReusingIt() throws Exception {
        registerLocalWorker(List.of("ASR"), List.of(32));
        JsonNode source = create(UUID.randomUUID().toString(), Map.of("asr_strategy", "local_whisper_v1"));
        String jobId = source.path("id").asText();
        JsonNode media = claim(stage(source, "MEDIA").path("id").asText(), "legacy-local-media", UUID.randomUUID().toString());
        assertFalse(media.has("required_worker_protocol"));
        assertFalse(media.path("config").has("asr_strategy"));
        assertEquals(1770, initialDeadlineGap(media));
        assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media, Map.of(
                "media_info", Map.of("duration_ms", 2500, "audio_codec", "aac")))).statusCode());
        JsonNode next = get(jobId);
        assertTrue(json(worker("GET", "/internal/stages/ready?stage_type=ASR&job_id=" + jobId, null)).path("items").isEmpty());
        error(worker("POST", "/internal/stages/claim", workerClaim(next, "ASR", List.of(1, 31))), 409, "WORKER_PROTOCOL_MISMATCH");
        JsonNode first = claimRegistered(next, "ASR", 32);
        assertEquals(32, first.path("required_worker_protocol").intValue());
        assertEquals(7170, initialDeadlineGap(first));
        assertEquals("local_whisper_v1", first.at("/config/asr_strategy").asText());
        assertEquals("whisper.cpp", first.at("/config/asr_model").asText());
        assertFalse(first.path("config").has("preparation_reuse"));
        error(worker("POST", "/internal/model-calls/reserve", reservation(first, "ASR", "whisper.cpp")), 409, "MODEL_CALL_FORBIDDEN");
        error(worker("POST", "/internal/model-calls/asr-lookup", reservation(first, "ASR", "whisper.cpp")), 409, "MODEL_CALL_FORBIDDEN");
        error(worker("POST", stagePath(first, "checkpoint"), checkpoint(first, "asr/local.json")), 409, "CHECKPOINT_NOT_SUPPORTED");

        var transcript = JSON.valueToTree(List.of(Map.of("utterance_id", "whisper_u000001", "source_chunk_id",
                "local_whisper_c001", "start_ms", 250, "end_ms", 1500, "text", "Local test cue.")));
        var wrong = completion(first, Map.of("transcript", transcript, "asr_runtime",
                localRuntime(transcript, "a".repeat(64))));
        error(worker("POST", stagePath(first, "complete"), wrong), 409, "INVALID_LOCAL_WHISPER_RESULT");
        assertEquals("BLOCKED", stage(get(jobId), "SEGMENT").path("status").asText());
        jdbc().update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6),INTERVAL 1 SECOND) WHERE id=?",
                first.path("stage_id").asText());
        error(worker("POST", stagePath(first, "heartbeat"), credentials(first)), 409, "STALE_ATTEMPT");
        error(worker("POST", stagePath(first, "complete"), wrong), 409, "STALE_ATTEMPT");
        jdbc().update("UPDATE job_stage SET lease_until=DATE_ADD(CURRENT_TIMESTAMP(6),INTERVAL 30 SECOND) WHERE id=?",
                first.path("stage_id").asText());
        assertEquals(200, worker("POST", stagePath(first, "fail"), withCredential(first,
                "error_code", "LOCAL_WHISPER_EXECUTION_FAILED", "retryable", false)).statusCode());
        var retry = send("POST", "/api/jobs/" + jobId + "/retry", null, null, null);
        assertEquals("local_whisper_v1", json(retry).at("/config/asr_strategy").asText());
        JsonNode active = claimRegistered(get(jobId), "ASR", 32);
        assertEquals(2, active.path("attempt").intValue());
        error(worker("POST", stagePath(first, "complete"), wrong), 409, "STALE_ATTEMPT");

        String audio = fileHash(storageRoot.resolve(attemptPrefix(media) + "synthetic-audio.bin"));
        var correct = completion(active, Map.of("transcript", transcript, "asr_runtime", localRuntime(transcript, audio)));
        assertEquals("ACCEPTED", json(worker("POST", stagePath(active, "complete"), correct)).path("outcome").asText());
        assertEquals("ALREADY_APPLIED", json(worker("POST", stagePath(active, "complete"), correct)).path("outcome").asText());
        var segment = claim(stage(get(jobId), "SEGMENT").path("id").asText(), "legacy-local-segment", UUID.randomUUID().toString());
        assertFalse(segment.path("config").has("asr_strategy"));
        assertEquals(200, send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null).statusCode());

        JsonNode child = resumed(jobId, Map.of("max_text_calls", 3), UUID.randomUUID().toString());
        String childId = child.path("id").asText();
        assertFalse(child.path("config").has("asr_strategy"));
        assertEquals("whisper.cpp", child.at("/config/asr_model").asText());
        assertEquals(0, child.at("/budget/max_asr_submissions").intValue());
        var mediaCopy = claim(stage(child, "MEDIA").path("id").asText(), "legacy-local-media-copy", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(mediaCopy, "complete"), completion(mediaCopy)).statusCode());
        var asrCopy = claim(stage(get(childId), "ASR").path("id").asText(), "legacy-local-asr-copy", UUID.randomUUID().toString());
        assertFalse(asrCopy.has("required_worker_protocol"));
        assertEquals(jobId, asrCopy.at("/config/preparation_reuse/source_job_id").asText());
        error(worker("POST", "/internal/model-calls/reserve", reservation(asrCopy, "ASR", "whisper.cpp")), 409, "MODEL_CALL_FORBIDDEN");
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?,?)", Integer.class, jobId, childId));
    }

    private Map<String, Object> registerLocalWorker(List<String> stages, List<Integer> protocols) {
        String workerId = "local-whisper-fixture-" + UUID.randomUUID();
        registeredWorkers.add(workerId);
        var identity = Map.<String, Object>of("worker_id", workerId, "session_id", UUID.randomUUID().toString());
        var registration = new java.util.LinkedHashMap<>(identity);
        registration.putAll(Map.of("stage_types", stages, "slots", 1, "supported_protocol_versions", protocols));
        var response = worker("POST", "/internal/workers/register", registration);
        assertEquals(200, response.statusCode(), text(response));
        return identity;
    }

    private static Map<String, Object> localRuntime(JsonNode transcript, String audio) throws Exception {
        String hash = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(JSON.writeValueAsBytes(transcript)));
        return Map.of("schema_version", "1.0", "backend", "whisper.cpp", "binary_sha256", OTHER_HASH,
                "model_sha256", "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe",
                "model_size_bytes", 147951465, "audio_sha256", audio, "language", "en", "chunk_seconds", 900,
                "transcript_sha256", hash);
    }

    private static long initialDeadlineGap(JsonNode claim) {
        return Duration.between(Instant.parse(claim.path("lease_until").asText()),
                Instant.parse(claim.path("hard_deadline_at").asText())).getSeconds();
    }

    @Test
    void localWhisperCheckpointsSurviveRestartAndFenceImmutableChunksAcrossAttempts() throws Exception {
        var support = send("GET", "/api/job-capabilities/local-whisper-checkpoint", null, null, null);
        assertEquals(JSON.valueToTree(Map.of("local_whisper_checkpoint_supported", true, "worker_protocol", 33)), json(support));
        registerLocalWorker(List.of("ASR"), List.of(32));
        registerLocalWorker(List.of("ASR"), List.of(33));
        assertTrue(json(send("GET", "/api/job-capabilities/local-whisper", null, null, null)).path("worker_available").asBoolean());
        var source = create(UUID.randomUUID().toString(), Map.of("asr_strategy", "local_whisper_v1"));
        String jobId = source.path("id").asText();
        var media = claim(stage(source, "MEDIA").path("id").asText(), "whisper-media", UUID.randomUUID().toString());
        int duration = 900_500;
        assertEquals(200, worker("POST", stagePath(media, "complete"),
                completion(media, Map.of("media_info", Map.of("duration_ms", duration, "audio_codec", "aac")))).statusCode());
        String audio = fileHash(storageRoot.resolve(attemptPrefix(media) + "synthetic-audio.bin"));
        var ready = get(jobId);
        assertFalse(stage(ready, "ASR").has("asr_chunk_progress"));
        error(worker("POST", "/internal/stages/claim", workerClaim(ready, "ASR", List.of(32))), 409, "WORKER_PROTOCOL_MISMATCH");
        var first = claimRegistered(ready, "ASR", 33);
        assertEquals(33, first.path("required_worker_protocol").intValue());
        assertEquals(7170, initialDeadlineGap(first));
        assertTrue(first.path("checkpoint_key").isMissingNode() || first.path("checkpoint_key").isNull());
        error(worker("POST", "/internal/model-calls/reserve", reservation(first, "ASR", "whisper.cpp")), 409, "MODEL_CALL_FORBIDDEN");

        var cue = Map.of("utterance_id", "whisper_u000001", "source_chunk_id", "local_whisper_c001",
                "start_ms", 250, "end_ms", 1500, "text", "First retained local chunk.");
        var firstRef = localChunk(first, 0, List.of(cue));
        var firstDoc = localCheckpointData(first, audio, duration, List.of(firstRef));
        var firstCheckpoint = localCheckpoint(first, firstDoc);
        var wrongAudio = new java.util.LinkedHashMap<>(firstDoc);
        wrongAudio.put("audio_sha256", HASH);
        error(worker("POST", stagePath(first, "checkpoint"), localCheckpoint(first, wrongAudio)),
                409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        assertFalse(stage(get(jobId), "ASR").has("asr_chunk_progress"));
        assertEquals("ACCEPTED", json(worker("POST", stagePath(first, "checkpoint"), firstCheckpoint)).path("outcome").asText());
        assertEquals("ALREADY_APPLIED", json(worker("POST", stagePath(first, "checkpoint"), firstCheckpoint)).path("outcome").asText());
        var progress = JSON.valueToTree(Map.of("completed_chunks", 1, "total_chunks", 2));
        assertEquals(progress, stage(get(jobId), "ASR").path("asr_chunk_progress"));
        assertTrue(stage(get(jobId), "ASR").path("checkpoint_key").isNull());

        String stageId = first.path("stage_id").asText();
        context.close();
        startContext();
        expireAndRecover(stageId);
        assertEquals(progress, stage(get(jobId), "ASR").path("asr_chunk_progress"));
        var next = claimRegistered(get(jobId), "ASR", 33);
        assertEquals(2, next.path("attempt").intValue());
        assertEquals(firstCheckpoint.get("checkpoint_key"), next.path("checkpoint_key").asText());
        assertEquals(firstCheckpoint.get("checkpoint_hash"), next.path("checkpoint_hash").asText());
        error(worker("POST", stagePath(first, "checkpoint"), firstCheckpoint), 409, "STALE_ATTEMPT");

        var wrongCue = JSON.valueToTree(List.of(Map.of("utterance_id", "whisper_u000001", "source_chunk_id", "local_whisper_c001",
                "start_ms", 250, "end_ms", 1500, "text", "A different line with plausible clock.")));
        var goodCue = JSON.valueToTree(List.of(cue));
        var early = completion(next, Map.of("transcript", wrongCue, "asr_runtime", localRuntime(wrongCue, audio)));
        error(worker("POST", stagePath(next, "complete"), early), 409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        var lastRef = localChunk(next, 1, List.of()); // An accepted silent chunk is still completed.
        var wrongOldRef = localChunk(next, 0, List.of(cue));
        error(worker("POST", stagePath(next, "checkpoint"), localCheckpoint(next,
                localCheckpointData(next, audio, duration, List.of(wrongOldRef, lastRef)))), 409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        var wrongLanguage = localCheckpointData(next, audio, duration, List.of(firstRef, lastRef));
        wrongLanguage.put("language", "zh");
        error(worker("POST", stagePath(next, "checkpoint"), localCheckpoint(next, wrongLanguage)),
                409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        var wrongBinary = localCheckpointData(next, audio, duration, List.of(firstRef, lastRef));
        wrongBinary.put("binary_sha256", HASH);
        error(worker("POST", stagePath(next, "checkpoint"), localCheckpoint(next, wrongBinary)),
                409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        assertEquals(progress, stage(get(jobId), "ASR").path("asr_chunk_progress"));

        var correct = localCheckpoint(next, localCheckpointData(next, audio, duration, List.of(firstRef, lastRef)));
        assertEquals("ACCEPTED", json(worker("POST", stagePath(next, "checkpoint"), correct)).path("outcome").asText());
        assertEquals(2, stage(get(jobId), "ASR").at("/asr_chunk_progress/completed_chunks").intValue());
        error(worker("POST", stagePath(next, "complete"), early), 409, "INVALID_LOCAL_WHISPER_CHECKPOINT");
        Path rejectedManifest = storageRoot.resolve(String.valueOf(early.get("manifest_key")));
        Files.delete(rejectedManifest);
        var correctFinal = completion(next, Map.of("transcript", goodCue, "asr_runtime", localRuntime(goodCue, audio)));
        assertEquals("ACCEPTED", json(worker("POST", stagePath(next, "complete"), correctFinal)).path("outcome").asText());
        assertEquals("ALREADY_APPLIED", json(worker("POST", stagePath(next, "complete"), correctFinal)).path("outcome").asText());
        assertEquals("READY", stage(get(jobId), "SEGMENT").path("status").asText());
        assertEquals(0, get(jobId).at("/budget/asr_calls_reserved").intValue());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?", Integer.class, jobId));
    }

    private static Map<String, Object> localChunk(JsonNode claim, int index, Object rows) throws Exception {
        String key = attemptPrefix(claim) + "asr-local/" + String.format(java.util.Locale.ROOT, "c%03d/", index + 1)
                + "completed-" + UUID.randomUUID().toString().replace("-", "") + ".json";
        Path file = storageRoot.resolve(key);
        Files.createDirectories(file.getParent());
        Files.write(file, JSON.writeValueAsBytes(rows));
        return Map.of("index", index, "key", key, "sha256", fileHash(file));
    }

    private static Map<String, Object> localCheckpointData(JsonNode claim, String audio, int duration,
            List<Map<String, Object>> chunks) {
        return new java.util.LinkedHashMap<>(Map.ofEntries(
                Map.entry("schema_version", "1.0"), Map.entry("strategy", "local_whisper_checkpoint_v1"),
                Map.entry("video_sha256", claim.path("source_hash").asText()), Map.entry("audio_sha256", audio),
                Map.entry("stage_input_hash", claim.path("input_hash").asText()), Map.entry("binary_sha256", OTHER_HASH),
                Map.entry("model_sha256", LocalWhisperAsr.MODEL_SHA256), Map.entry("duration_ms", duration),
                Map.entry("language", "en"), Map.entry("frame_count", duration * 16), Map.entry("chunk_seconds", 900),
                Map.entry("chunk_count", 2), Map.entry("completed", chunks)));
    }

    private static Map<String, Object> localCheckpoint(JsonNode claim, Map<String, Object> payload) throws Exception {
        String key = attemptPrefix(claim) + "asr-local/checkpoint-" + UUID.randomUUID().toString().replace("-", "") + ".json";
        Path file = storageRoot.resolve(key);
        Files.createDirectories(file.getParent());
        Files.write(file, JSON.writeValueAsBytes(payload));
        return withCredential(claim, "checkpoint_key", key, "checkpoint_hash", fileHash(file));
    }

    @Test
    void chunkedAsrUsesProtocol31AndCanBeReusedWithoutAnyNewAsrCalls() {
        var capability = send("GET", "/api/job-capabilities/chunked-asr", null, null, null);
        assertEquals(200, capability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("chunked_asr_supported", true, "worker_protocol", 31)), json(capability));
        JsonNode chunked = create("chunked-asr-" + UUID.randomUUID(), Map.of("asr_strategy", "fixed_15min_v1", "max_asr_submissions", 10));
        String sourceId = chunked.path("id").asText();
        JsonNode media = claim(stage(chunked, "MEDIA").path("id").asText(), "chunked-media", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media)).statusCode());
        JsonNode ready = get(sourceId);
        error(worker("POST", "/internal/stages/claim", workerClaim(ready, "ASR", List.of(1, 30))), 409, "WORKER_PROTOCOL_MISMATCH");
        JsonNode asr = claimRegistered(ready, "ASR", 31);
        assertEquals(31, asr.path("required_worker_protocol").asInt());
        assertEquals("fixed_15min_v1", asr.path("config").path("asr_strategy").asText());
        assertEquals(200, worker("POST", stagePath(asr, "complete"), completion(asr)).statusCode());
        assertEquals(200, send("POST", "/api/jobs/" + sourceId + "/cancel", null, null, null).statusCode());

        JsonNode resumed = resumed(sourceId, Map.of("max_text_calls", 3), UUID.randomUUID().toString());
        assertFalse(resumed.path("config").has("asr_strategy"));
        assertEquals(0, resumed.path("budget").path("max_asr_submissions").asInt());
        JsonNode copied = claim(stage(resumed, "MEDIA").path("id").asText(), "chunked-copy", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(copied, "complete"), completion(copied)).statusCode());
        JsonNode copiedAsr = claim(stage(get(resumed.path("id").asText()), "ASR").path("id").asText(), "chunked-copy", UUID.randomUUID().toString());
        assertFalse(copiedAsr.has("required_worker_protocol"));
        assertEquals(sourceId, copiedAsr.path("config").path("preparation_reuse").path("source_job_id").asText());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?,?)", Integer.class, sourceId, resumed.path("id").asText()));
    }

    @Test
    void chunkedAsrProgressExposesOnlyAcceptedCountsAndSurvivesRetry() throws Exception {
        JsonNode job = create("asr-progress-" + UUID.randomUUID(), Map.of("asr_strategy", "fixed_15min_v1", "max_asr_submissions", 10));
        String jobId = job.path("id").asText();
        JsonNode media = claim(stage(job, "MEDIA").path("id").asText(), "progress-media", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media)).statusCode());
        JsonNode first = claimRegistered(get(jobId), "ASR", 31);
        JsonNode initial = get(jobId);
        assertFalse(stage(initial, "ASR").has("asr_chunk_progress"));
        var firstReference = chunkReference(first, 0);
        var firstCheckpoint = chunkProgressCheckpoint(first, List.of(firstReference), 2);
        var accepted = worker("POST", stagePath(first, "checkpoint"), firstCheckpoint);
        assertEquals(200, accepted.statusCode(), text(accepted));
        assertEquals("ACCEPTED", json(accepted).path("outcome").asText());
        JsonNode saved = get(jobId);
        assertEquals(initial.path("state_version").asLong() + 1, saved.path("state_version").asLong());
        assertEquals(JSON.valueToTree(Map.of("completed_chunks", 1, "total_chunks", 2)), stage(saved, "ASR").path("asr_chunk_progress"));
        assertTrue(stage(saved, "ASR").path("checkpoint_key").isNull());
        assertFalse(saved.toString().contains("asr-chunks/"));
        var replay = worker("POST", stagePath(first, "checkpoint"), firstCheckpoint);
        assertEquals(200, replay.statusCode(), text(replay));
        assertEquals("ALREADY_APPLIED", json(replay).path("outcome").asText());
        assertEquals(saved, get(jobId));

        var rewritten = chunkProgressCheckpoint(first, List.of(chunkReference(first, 0)), 2);
        error(worker("POST", stagePath(first, "checkpoint"), rewritten), 409, "INVALID_ASR_CHUNK_CHECKPOINT");
        var changedTotal = chunkProgressCheckpoint(first, List.of(firstReference, chunkReference(first, 1)), 3);
        error(worker("POST", stagePath(first, "checkpoint"), changedTotal), 409, "INVALID_ASR_CHUNK_CHECKPOINT");
        assertEquals(saved, get(jobId));

        assertEquals(200, worker("POST", stagePath(first, "fail"), withCredential(first, "error_code", "TASK_FAILED", "retryable", false)).statusCode());
        var retry = send("POST", "/api/jobs/" + jobId + "/retry", null, null, null);
        assertEquals(200, retry.statusCode(), text(retry));
        assertEquals(stage(saved, "ASR").path("asr_chunk_progress"), stage(json(retry), "ASR").path("asr_chunk_progress"));
        JsonNode next = claimRegistered(get(jobId), "ASR", 31);
        assertEquals(firstCheckpoint.get("checkpoint_key"), next.path("checkpoint_key").asText());
        var secondReference = chunkReference(next, 1);
        Files.delete(storageRoot.resolve((String) secondReference.get("key")));
        var missing = chunkProgressCheckpoint(next, List.of(firstReference, secondReference), 2);
        error(worker("POST", stagePath(next, "checkpoint"), missing), 409, "ARTIFACT_NOT_FOUND");
        var secondCheckpoint = chunkProgressCheckpoint(next, List.of(firstReference, chunkReference(next, 1)), 2);
        var advanced = worker("POST", stagePath(next, "checkpoint"), secondCheckpoint);
        assertEquals(200, advanced.statusCode(), text(advanced));
        var latest = stage(get(jobId), "ASR");
        assertEquals(JSON.valueToTree(Map.of("completed_chunks", 2, "total_chunks", 2)), latest.path("asr_chunk_progress"));
        assertEquals("RUNNING", latest.path("status").asText());
        assertEquals("BLOCKED", stage(get(jobId), "SEGMENT").path("status").asText());
        assertEquals(0, get(jobId).path("budget").path("asr_calls_reserved").asInt());
    }

    private Map<String, Object> chunkReference(JsonNode claim, int index) throws Exception {
        String key = attemptPrefix(claim) + "asr-chunks/c_00" + (index + 1) + "/completed-" + UUID.randomUUID().toString().replace("-", "") + ".json";
        Path path = storageRoot.resolve(key);
        Files.createDirectories(path.getParent());
        Files.writeString(path, "{\"rows\":[]}");
        return Map.of("index", index, "round", 0, "key", key, "sha256", fileHash(path));
    }

    private Map<String, Object> chunkProgressCheckpoint(JsonNode claim, List<Map<String, Object>> references, int total) throws Exception {
        String key = attemptPrefix(claim) + "asr-chunks/checkpoint-" + UUID.randomUUID().toString().replace("-", "") + ".json";
        Path path = storageRoot.resolve(key);
        Files.createDirectories(path.getParent());
        long duration = (total - 1) * 900_000L + 2000;
        Files.write(path, JSON.writeValueAsBytes(Map.of("strategy", "fixed_15min_v1", "video_sha256", claim.path("source_hash").asText(),
                "audio_sha256", "0".repeat(64), "stage_input_hash", claim.path("input_hash").asText(), "duration_ms", duration,
                "frame_count", duration * 16, "chunk_count", total, "completed", references)));
        return withCredential(claim, "checkpoint_key", key, "checkpoint_hash", fileHash(path));
    }

    @Test
    void resumeEligibilityIsMetadataOnlyButEveryNewRoundReverifiesPreparationFiles() throws Exception {
        JsonNode source = preparedFailure("TEXT_RETRIES_EXHAUSTED", Map.of());
        String sourceId = source.path("id").asText();
        int initialCount = jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId);
        for (String type : List.of("MEDIA", "ASR")) {
            Map<String, Object> row = jdbc().queryForMap("SELECT manifest_key,manifest_hash FROM job_stage WHERE job_id=? AND stage_type=? AND owner_type='ANALYSIS'", sourceId, type);
            Path manifestFile = storageRoot.resolve((String) row.get("manifest_key"));
            byte[] manifestBytes = Files.readAllBytes(manifestFile);
            JsonNode manifest = JSON.readTree(manifestBytes);
            for (JsonNode artifact : manifest.path("artifacts")) {
                Path file = storageRoot.resolve(artifact.path("key").asText());
                byte[] original = Files.readAllBytes(file);
                try {
                    Files.writeString(file, "tampered preparation fixture");
                    assertTrue(get(sourceId).path("actions").path("can_resume_from_asr").asBoolean());
                    error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of(), "resume-invalid-" + UUID.randomUUID(), null), 409, "ARTIFACT_HASH_MISMATCH");
                } finally { Files.write(file, original); }
            }
            try {
                var wrong = (tools.jackson.databind.node.ObjectNode) manifest.deepCopy();
                wrong.put("job_id", UUID.randomUUID().toString());
                Files.write(manifestFile, JSON.writeValueAsBytes(wrong));
                jdbc().update("UPDATE job_stage SET manifest_hash=? WHERE job_id=? AND stage_type=?", fileHash(manifestFile), sourceId, type);
                error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of(), "resume-identity-" + UUID.randomUUID(), null), 409, "ARTIFACT_IDENTITY_MISMATCH");
            } finally {
                Files.write(manifestFile, manifestBytes);
                jdbc().update("UPDATE job_stage SET manifest_hash=? WHERE job_id=? AND stage_type=?", row.get("manifest_hash"), sourceId, type);
            }
        }
        assertEquals(initialCount, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
        assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?", Integer.class, sourceId));
        resumed(sourceId, Map.of(), "resume-valid-" + UUID.randomUUID());
    }

    @Test
    void resumeRequiresTerminalTopicPreparationAndPreservesHistoricalOcrSemantics() {
        JsonNode incomplete = create();
        assertEquals("JOB_NOT_RESUMABLE", incomplete.path("actions").path("resume_from_asr_block_reason").asText());
        String incompleteId = incomplete.path("id").asText();
        send("POST", "/api/jobs/" + incompleteId + "/cancel", null, null, null);
        error(send("POST", "/api/jobs/" + incompleteId + "/resume-from-asr", Map.of(), "resume-incomplete-" + UUID.randomUUID(), null), 409, "PREPARATION_NOT_READY");
        JsonNode commerce = preparedFailure("TEXT_RETRIES_EXHAUSTED", Map.of("analysis_mode", "commerce"));
        error(send("POST", "/api/jobs/" + commerce.path("id").asText() + "/resume-from-asr", Map.of(), "resume-commerce-" + UUID.randomUUID(), null), 409, "RESUME_REQUIRES_TOPICS");
        JsonNode source = preparedFailure("TEXT_RETRIES_EXHAUSTED", Map.of());
        String sourceId = source.path("id").asText();
        var historical = new java.util.TreeMap<String, Object>(JSON.convertValue(source.path("config"), Map.class));
        historical.remove("ocr_sampling"); historical.remove("ocr_max_frames");
        jdbc().update("UPDATE analysis_job SET config_json=? WHERE id=?", JSON.writeValueAsString(historical), sourceId);
        JsonNode recovery = resumed(sourceId, Map.of(), "resume-historical-" + UUID.randomUUID());
        assertEquals(12, recovery.path("budget").path("max_text_calls").asInt());
        assertEquals("prefix", recovery.path("config").path("ocr_sampling").asText());
        assertEquals(16, recovery.path("config").path("ocr_max_frames").asInt());
        for (String status : List.of("CANCELLED", "REVIEW_READY")) {
            jdbc().update("UPDATE analysis_job SET status=? WHERE id=?", status, sourceId);
            assertTrue(get(sourceId).path("actions").path("can_resume_from_asr").asBoolean());
            resumed(sourceId, Map.of(), "resume-terminal-" + UUID.randomUUID());
        }
        for (int invalid : List.of(-1, 101)) error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of("max_text_calls", invalid), "resume-bounds-" + UUID.randomUUID(), null), 400, "INVALID_ARGUMENT");
        error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of(), null, null), 400, "INVALID_ARGUMENT");
    }

    @Test
    void resumeIdempotencyAndGenerationAllocationSurviveConcurrentNormalCreation() throws Exception {
        JsonNode source = preparedFailure("TEXT_RETRIES_EXHAUSTED", Map.of());
        String sourceId = source.path("id").asText(), key = "resume-race-" + UUID.randomUUID(), ordinaryKey = "normal-race-" + UUID.randomUUID();
        CountDownLatch gate = new CountDownLatch(1);
        Supplier<HttpResponse<byte[]>> resume = () -> { try { assertTrue(gate.await(5, TimeUnit.SECONDS)); } catch (InterruptedException error) { throw new RuntimeException(error); }
            return send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of("max_text_calls", 8), key, null); };
        var first = CompletableFuture.supplyAsync(resume);
        var second = CompletableFuture.supplyAsync(resume);
        var ordinary = CompletableFuture.supplyAsync(() -> { try { assertTrue(gate.await(5, TimeUnit.SECONDS)); } catch (InterruptedException error) { throw new RuntimeException(error); }
            return send("POST", "/api/jobs", Map.of("video_id", videoId, "config", Map.of()), ordinaryKey, null); });
        gate.countDown();
        List<JsonNode> results = new ArrayList<>();
        for (var future : List.of(first, second, ordinary)) {
            var response = future.get(15, TimeUnit.SECONDS);
            assertEquals(201, response.statusCode(), text(response));
            JsonNode value = json(response); jobs.add(value.path("id").asText()); results.add(value);
        }
        assertEquals(results.get(0).path("id"), results.get(1).path("id"));
        assertNotEquals(results.get(0).path("generation"), results.get(2).path("generation"));
        error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of("max_text_calls", 9), key, null), 409, "IDEMPOTENCY_CONFLICT");
        error(send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", Map.of(), ordinaryKey, null), 409, "IDEMPOTENCY_CONFLICT");
        error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", Map.of()), key, null), 409, "IDEMPOTENCY_CONFLICT");
        assertEquals(3, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, videoId));
    }

    private JsonNode preparedFailure(String error, Map<String, Object> config) {
        JsonNode source = create("prepared-source-" + UUID.randomUUID(), config);
        return finishPreparationAndFail(source, error, Map.of());
    }

    private JsonNode preparedRoughCutFailure(String key, List<Map<String, Object>> transcript) {
        return finishPreparationAndFail(createWithRoughCut(key), "TEXT_RETRIES_EXHAUSTED", Map.of("transcript", transcript));
    }

    private JsonNode createWithRoughCut(String key) {
        var response = send("POST", "/api/jobs/with-rough-cut", Map.of("video_id", videoId,
                "config", Map.of("visual_provider", "none"), "rough_cut", Map.of("instruction", "Keep the complete explanation", "max_text_calls", 3)), key, null);
        assertEquals(201, response.statusCode(), text(response));
        var source = json(response);
        jobs.add(source.path("id").asText());
        return source;
    }

    private JsonNode roughCutReceipt(String key) {
        var response = send("GET", "/api/jobs/submissions/" + key + "/rough-cut", null, null, null);
        assertEquals(200, response.statusCode(), text(response));
        assertEquals("no-store", response.headers().firstValue("Cache-Control").orElseThrow());
        return json(response).path("request");
    }

    private JsonNode finishPreparationAndFail(JsonNode source, String error, Map<String, Object> asrContent) {
        String id = source.path("id").asText();
        for (String type : List.of("MEDIA", "ASR")) {
            JsonNode claimed = claim(stage(get(id), type).path("id").asText(), "prepared-fixture-worker", UUID.randomUUID().toString());
            var completed = worker("POST", stagePath(claimed, "complete"), completion(claimed, "ASR".equals(type) ? asrContent : Map.of()));
            assertEquals(200, completed.statusCode(), text(completed));
        }
        JsonNode segment = claim(stage(get(id), "SEGMENT").path("id").asText(), "prepared-fixture-worker", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", "/internal/model-calls/reserve", reservation(segment, "TEXT", source.path("config").path("text_model").asText())).statusCode());
        var failed = worker("POST", stagePath(segment, "fail"), withCredential(segment, "error_code", error, "retryable", false));
        assertEquals(200, failed.statusCode(), text(failed));
        return get(id);
    }

    @Test
    void publishes120OcrFramesThroughTheNormalFencedCompleteProtocolWithoutModelReservations() throws Exception {
        JsonNode created = create("ocr-publication-" + UUID.randomUUID(), Map.of("visual_provider", "ocr", "ocr_sampling", "uniform", "ocr_max_frames", 120, "max_text_calls", 0, "max_asr_submissions", 0));
        String jobId = created.path("id").asText();
        for (String type : List.of("MEDIA", "ASR")) {
            JsonNode lease = claim(stage(get(jobId), type).path("id").asText(), "ocr-publication-fixture", UUID.randomUUID().toString());
            var completed = worker("POST", stagePath(lease, "complete"), completion(lease)); assertEquals(200, completed.statusCode(), text(completed));
        }
        JsonNode lease = claim(stage(get(jobId), "SEGMENT").path("id").asText(), "ocr-publication-fixture", UUID.randomUUID().toString());
        Map<String,Object> completion = largeOcrCompletion(lease);
        String lastKey = attemptPrefix(lease) + "ocr/frames/ocr_000120.jpg"; byte[] lastFrame = Files.readAllBytes(storageRoot.resolve(lastKey));
        Files.writeString(storageRoot.resolve(lastKey), "tampered synthetic last frame");
        error(worker("POST", stagePath(lease, "complete"), completion), 409, "ARTIFACT_HASH_MISMATCH");
        assertEquals("RUNNING", stage(get(jobId), "SEGMENT").path("status").asText()); assertEquals("BLOCKED", stage(get(jobId), "TIMELINE").path("status").asText());
        Files.write(storageRoot.resolve(lastKey), lastFrame);
        var completed = worker("POST", stagePath(lease, "complete"), completion); assertEquals(200, completed.statusCode(), text(completed));
        var replay = worker("POST", stagePath(lease, "complete"), completion); assertEquals(200, replay.statusCode(), text(replay));
        JsonNode after = get(jobId); assertEquals("SUCCEEDED", stage(after, "SEGMENT").path("status").asText()); assertEquals("READY", stage(after, "TIMELINE").path("status").asText());
        assertEquals(0, after.path("budget").path("text_calls_reserved").intValue()); assertEquals(0, after.path("budget").path("asr_calls_reserved").intValue());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?", Integer.class, jobId));
    }

    /** Same published paths as the real Worker; marker bytes deliberately do not claim OCR or image quality. */
    private static Map<String,Object> largeOcrCompletion(JsonNode lease) throws Exception {
        completion(lease); String prefix = attemptPrefix(lease); Path manifestPath = storageRoot.resolve(prefix + "manifest.json");
        var manifest = (tools.jackson.databind.node.ObjectNode) JSON.readTree(Files.readAllBytes(manifestPath)); var artifacts = manifest.putArray("artifacts");
        var files = new java.util.LinkedHashMap<String,String>();
        files.put("analysis_result", "analysis-result.json"); files.put("ocr_cache_provenance", "ocr/cache-provenance.json"); files.put("ocr_observations", "ocr/observations.json"); files.put("ocr_frames", "ocr/frames.json"); files.put("ocr_state", "ocr/ocr-state.json");
        for (int number = 1; number <= 120; number++) { String digits = String.format(java.util.Locale.ROOT, "%06d", number); files.put("ocr_frame_" + digits, "ocr/frames/ocr_" + digits + ".jpg"); }
        files.put("text_execution_trace", "text-execution-trace.json");
        for (var item : files.entrySet()) {
            String key = prefix + item.getValue(); Path path = storageRoot.resolve(key); Files.createDirectories(path.getParent()); Files.writeString(path, "synthetic-artifact:" + item.getKey());
            artifacts.addObject().put("kind", item.getKey()).put("key", key).put("sha256", fileHash(path));
        }
        assertEquals(126, artifacts.size()); Files.write(manifestPath, JSON.writeValueAsBytes(manifest)); return completion(lease, fileHash(manifestPath));
    }

    private static Map<String, Object> reservation(JsonNode claim, String kind, String model) {
        return Map.of("stage_id", claim.path("stage_id").asText(), "attempt", claim.path("attempt").asInt(), "run_token", claim.path("run_token").asText(),
                "request_id", UUID.randomUUID().toString(), "input_hash", HASH, "operation_key", "recovery-fixture-" + UUID.randomUUID(), "model_id", model, "kind", kind);
    }

    private JsonNode resumed(String sourceId, Object input, String key) {
        var response = send("POST", "/api/jobs/" + sourceId + "/resume-from-asr", input, key, null);
        assertEquals(201, response.statusCode(), text(response));
        JsonNode result = json(response); jobs.add(result.path("id").asText()); return result;
    }

    @Test
    void workerRoutesAreAuthenticatedAndPublicSnapshotsNeverContainExecutionCredentials() {
        String jobId = create().path("id").asText();
        String stageId = stage(get(jobId), "MEDIA").path("id").asText();
        error(send("GET", "/internal/stages/ready", null, null, null), 401, "WORKER_UNAUTHORIZED");
        error(send("GET", "/%69nternal/stages/ready", null, null, null), 401, "WORKER_UNAUTHORIZED");
        error(send("GET", "/internal;version=1/stages/ready", null, null, null), 401, "WORKER_UNAUTHORIZED");
        error(send("GET", "/internal/stages/ready", null, null, "wrong-key"), 401, "WORKER_UNAUTHORIZED");
        error(send("GET", "/internal/model-calls/not-an-endpoint", null, null, null), 401, "WORKER_UNAUTHORIZED");
        var ready = send("GET", "/internal/stages/ready?stage_type=MEDIA&limit=100", null, null, WORKER_KEY);
        assertEquals(200, ready.statusCode());
        assertEquals("no-store", ready.headers().firstValue("cache-control").orElseThrow());
        assertTrue(json(ready).path("items").size() >= 1);
        JsonNode claim = claim(stageId, "auth-worker", UUID.randomUUID().toString());
        String token = claim.path("run_token").asText();
        assertFalse(token.isBlank());
        assertEquals(200, worker("POST", stagePath(claim, "checkpoint"), checkpoint(claim, "checkpoint.json")).statusCode());
        var snapshot = send("GET", "/api/jobs/" + jobId, null, null, null);
        assertFalse(text(snapshot).contains(token));
        assertFalse(text(snapshot).contains(WORKER_KEY));
        assertFalse(text(snapshot).contains("run_token"));
        assertTrue(stage(json(snapshot), "MEDIA").path("checkpoint_key").isNull());
    }

    @Test
    void readyCanTargetOneJobWithoutChangingLegacyDiscovery() {
        JsonNode first = create();
        JsonNode target = create();
        String jobId = target.path("id").asText();
        var filtered = worker("GET", "/internal/stages/ready?stage_type=MEDIA&limit=1&job_id=" + jobId, null);
        assertEquals(200, filtered.statusCode(), text(filtered));
        assertEquals(1, json(filtered).path("items").size());
        JsonNode item = json(filtered).path("items").get(0);
        assertEquals(jobId, item.path("job_id").asText());
        assertEquals(stage(target, "MEDIA").path("id"), item.path("id"));
        var unfiltered = worker("GET", "/internal/stages/ready?stage_type=MEDIA&limit=100", null);
        List<String> discovered = new ArrayList<>();
        json(unfiltered).path("items").forEach(value -> discovered.add(value.path("job_id").asText()));
        assertTrue(discovered.containsAll(List.of(first.path("id").asText(), jobId)));
        error(worker("GET", "/internal/stages/ready?job_id=not-a-uuid", null), 400, "INVALID_JOB_ID");
        error(worker("GET", "/internal/stages/ready?job_id=", null), 400, "INVALID_JOB_ID");
        assertEquals(0, json(worker("GET", "/internal/stages/ready?job_id=" + UUID.randomUUID(), null)).path("items").size());
        assertEquals(0, stage(get(jobId), "MEDIA").path("attempt").asInt());
    }

    @Test
    void targetedClaimRejectsForeignWorkBeforeAnyReceiptOrAttemptAndBindsReplay() {
        JsonNode foreign = create();
        JsonNode target = create();
        String targetId = target.path("id").asText();
        String foreignStage = stage(foreign, "MEDIA").path("id").asText();
        String stageId = stage(target, "MEDIA").path("id").asText();
        String workerId = "targeted-worker", requestId = UUID.randomUUID().toString();
        Map<String, Object> wrong = Map.of("stage_id", foreignStage, "worker_id", workerId,
                "claim_request_id", requestId, "job_id", targetId);
        error(worker("POST", "/internal/stages/claim", wrong), 409, "CLAIM_TARGET_CHANGED");
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM stage_claim_request WHERE worker_id=? AND claim_request_id=?", Integer.class, workerId, requestId));
        assertEquals(0, stage(get(foreign.path("id").asText()), "MEDIA").path("attempt").asInt());
        assertEquals("READY", stage(get(foreign.path("id").asText()), "MEDIA").path("status").asText());
        Map<String, Object> body = Map.of("stage_id", stageId, "worker_id", workerId,
                "claim_request_id", requestId, "job_id", targetId);
        JsonNode claimed = json(worker("POST", "/internal/stages/claim", body));
        assertEquals("CLAIMED", claimed.path("outcome").asText());
        assertEquals(targetId, claimed.path("job_id").asText());
        JsonNode replay = json(worker("POST", "/internal/stages/claim", body));
        assertEquals("ALREADY_CLAIMED", replay.path("outcome").asText());
        assertEquals(claimed.path("run_token"), replay.path("run_token"));
        error(worker("POST", "/internal/stages/claim", claimBody(stageId, workerId, requestId)), 409, "IDEMPOTENCY_CONFLICT");
        assertEquals(1, stage(get(targetId), "MEDIA").path("attempt").asInt());
        Map<String, Object> malformed = Map.of("stage_id", stageId, "worker_id", workerId,
                "claim_request_id", UUID.randomUUID().toString(), "job_id", "bad-id");
        error(worker("POST", "/internal/stages/claim", malformed), 400, "INVALID_JOB_ID");
        assertEquals(0, get(targetId).path("budget").path("text_calls_reserved").asInt());
        assertEquals(0, get(targetId).path("budget").path("asr_calls_reserved").asInt());
    }

    @Test
    void twoWorkersRaceForOneStageAndLostClaimResponseRecoversTheSameCredential() throws Exception {
        JsonNode job = create();
        String stageId = stage(job, "MEDIA").path("id").asText();
        String firstRequest = UUID.randomUUID().toString();
        String secondRequest = UUID.randomUUID().toString();
        var responses = concurrently(
                () -> worker("POST", "/internal/stages/claim", claimBody(stageId, "race-a", firstRequest)),
                () -> worker("POST", "/internal/stages/claim", claimBody(stageId, "race-b", secondRequest)));
        assertEquals(List.of(200, 200), responses.stream().map(HttpResponse::statusCode).toList());
        long winners = responses.stream().map(JobProtocolIntegrationTests::json)
                .filter(result -> "CLAIMED".equals(result.path("outcome").asText())).count();
        assertEquals(1, winners);
        int winningIndex = "CLAIMED".equals(json(responses.get(0)).path("outcome").asText()) ? 0 : 1;
        JsonNode won = json(responses.get(winningIndex));
        String winningWorker = winningIndex == 0 ? "race-a" : "race-b";
        String winningRequest = winningIndex == 0 ? firstRequest : secondRequest;
        JsonNode restored = claim(stageId, winningWorker, winningRequest);
        assertEquals("ALREADY_CLAIMED", restored.path("outcome").asText());
        assertEquals(won.path("run_token"), restored.path("run_token"));
        assertEquals(won.path("attempt"), restored.path("attempt"));
        assertEquals(1, jdbc().queryForObject("SELECT attempt FROM job_stage WHERE id = ?", Integer.class, stageId));
    }

    @Test
    void reclaimedStageRejectsOldClaimRequestAndExposesTheExistingCheckpointToANewAttempt() {
        JsonNode job = create();
        String id = stage(job, "MEDIA").path("id").asText();
        String request = UUID.randomUUID().toString();
        JsonNode old = claim(id, "resume-worker", request);
        String checkpointKey = attemptPrefix(old) + "asr/checkpoint.json";
        Map<String, Object> checkpoint = checkpoint(old, "asr/checkpoint.json");
        assertEquals(200, worker("POST", stagePath(old, "checkpoint"), checkpoint).statusCode());
        expireAndRecover(id);
        JsonNode staleRequest = claim(id, "resume-worker", request);
        assertEquals("EXPIRED", staleRequest.path("outcome").asText());
        assertTrue(staleRequest.path("run_token").isNull());
        assertEquals(1, jdbc().queryForObject("SELECT attempt FROM job_stage WHERE id = ?", Integer.class, id));
        JsonNode next = claim(id, "resume-worker", UUID.randomUUID().toString());
        assertEquals("CLAIMED", next.path("outcome").asText());
        assertEquals(2, next.path("attempt").asInt());
        assertNotEquals(old.path("run_token"), next.path("run_token"));
        assertEquals(checkpointKey, next.path("checkpoint_key").asText());
        assertEquals(checkpoint.get("checkpoint_hash"), next.path("checkpoint_hash").asText());
        error(worker("POST", stagePath(old, "heartbeat"), credentials(old)), 409, "STALE_ATTEMPT");
        error(worker("POST", stagePath(old, "complete"), completion(old)), 409, "STALE_ATTEMPT");
    }

    @Test
    void heartbeatsPreserveTokenAndCannotExtendPastHardDeadline() {
        JsonNode job = create();
        JsonNode claimed = claim(stage(job, "MEDIA").path("id").asText(), "heartbeat-worker", UUID.randomUUID().toString());
        String stageId = claimed.path("stage_id").asText();
        var beat = worker("POST", stagePath(claimed, "heartbeat"), credentials(claimed));
        assertEquals(200, beat.statusCode());
        assertEquals(claimed.path("run_token").asText(), jdbc().queryForObject("SELECT run_token FROM job_stage WHERE id = ?", String.class, stageId));
        Instant lease = Instant.parse(json(beat).path("stage").path("lease_until").asText());
        Instant hard = Instant.parse(claimed.path("hard_deadline_at").asText());
        assertFalse(lease.isAfter(hard));
        jdbc().update("UPDATE job_stage SET hard_deadline_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id = ?", stageId);
        error(worker("POST", stagePath(claimed, "heartbeat"), credentials(claimed)), 409, "STALE_ATTEMPT");
        context.getBean(JobService.class).recoverExpired();
        assertNotEquals("RUNNING", jdbc().queryForObject("SELECT status FROM job_stage WHERE id = ?", String.class, stageId));
    }

    @Test
    void completionAndCheckpointAreIdempotentButDifferentHashesCannotOverwrite() throws Exception {
        JsonNode job = create();
        JsonNode claimed = claim(stage(job, "MEDIA").path("id").asText(), "complete-worker", UUID.randomUUID().toString());
        Map<String, Object> checkpoint = checkpoint(claimed, "checkpoint.json");
        assertEquals("ACCEPTED", json(worker("POST", stagePath(claimed, "checkpoint"), checkpoint)).path("outcome").asText());
        assertEquals("ALREADY_APPLIED", json(worker("POST", stagePath(claimed, "checkpoint"), checkpoint)).path("outcome").asText());
        Path checkpointPath = storageRoot.resolve((String) checkpoint.get("checkpoint_key"));
        byte[] savedCheckpoint = Files.readAllBytes(checkpointPath);
        Files.writeString(checkpointPath, "tampered synthetic checkpoint", StandardCharsets.UTF_8);
        error(worker("POST", stagePath(claimed, "checkpoint"), checkpoint), 409, "ARTIFACT_HASH_MISMATCH");
        Files.write(checkpointPath, savedCheckpoint);
        error(worker("POST", stagePath(claimed, "checkpoint"), withCredential(claimed,
                "checkpoint_key", attemptPrefix(claimed) + "checkpoint.json", "checkpoint_hash", OTHER_HASH)), 409, "CHECKPOINT_CONFLICT");
        error(worker("POST", stagePath(claimed, "complete"), withCredential(claimed,
                "manifest_key", "../../outside.json", "manifest_hash", HASH)), 400, "INVALID_MANIFEST_KEY");
        error(worker("POST", stagePath(claimed, "complete"), completion(claimed, "not-a-hash")), 400, "INVALID_MANIFEST_HASH");
        Map<String, Object> complete = completion(claimed);
        assertEquals("ACCEPTED", json(worker("POST", stagePath(claimed, "complete"), complete)).path("outcome").asText());
        Path manifestPath = storageRoot.resolve((String) complete.get("manifest_key"));
        byte[] savedManifest = Files.readAllBytes(manifestPath);
        Files.writeString(manifestPath, "tampered synthetic manifest", StandardCharsets.UTF_8);
        error(worker("POST", stagePath(claimed, "complete"), complete), 409, "ARTIFACT_HASH_MISMATCH");
        Files.write(manifestPath, savedManifest);
        assertEquals("ALREADY_APPLIED", json(worker("POST", stagePath(claimed, "complete"), complete)).path("outcome").asText());
        error(worker("POST", stagePath(claimed, "complete"), completion(claimed, OTHER_HASH)), 409, "RESULT_CONFLICT");
        JsonNode snapshot = get(job.path("id").asText());
        assertEquals("SUCCEEDED", stage(snapshot, "MEDIA").path("status").asText());
        assertEquals("READY", stage(snapshot, "ASR").path("status").asText());
        assertFalse(snapshot.toString().contains(claimed.path("run_token").asText()));
        assertTrue(stage(snapshot, "MEDIA").path("manifest_key").isNull());
    }

    @Test
    void cancelRevokesTokensAndManualRetryPreservesAttemptLimits() {
        JsonNode canceled = create();
        String canceledId = canceled.path("id").asText();
        JsonNode canceledClaim = claim(stage(canceled, "MEDIA").path("id").asText(), "cancel-worker", UUID.randomUUID().toString());
        assertActions(get(canceledId), true, false, "JOB_NOT_RETRYABLE", 3);
        JsonNode canceledSnapshot = json(send("POST", "/api/jobs/" + canceledId + "/cancel", null, null, null));
        assertEquals("CANCELLED", canceledSnapshot.path("status").asText());
        assertActions(canceledSnapshot, false, false, "JOB_NOT_RETRYABLE", 3);
        JsonNode canceledAgain = json(send("POST", "/api/jobs/" + canceledId + "/cancel", null, null, null));
        assertEquals(canceledSnapshot.path("state_version"), canceledAgain.path("state_version"));
        assertActions(canceledAgain, false, false, "JOB_NOT_RETRYABLE", 3);
        error(worker("POST", stagePath(canceledClaim, "heartbeat"), credentials(canceledClaim)), 409, "STALE_ATTEMPT");
        error(send("POST", "/api/jobs/" + canceledId + "/retry", null, null, null), 409, "JOB_NOT_RETRYABLE");

        JsonNode retried = create();
        String jobId = retried.path("id").asText();
        String stageId = stage(retried, "MEDIA").path("id").asText();
        for (int attempt = 1; attempt <= 3; attempt++) {
            JsonNode current = claim(stageId, "retry-worker", UUID.randomUUID().toString());
            assertEquals(attempt, current.path("attempt").asInt());
            assertEquals(200, worker("POST", stagePath(current, "fail"), withCredential(current,
                    "error_code", "FIXTURE_FAILURE", "retryable", false)).statusCode());
            JsonNode failed = get(jobId);
            assertEquals("FAILED", failed.path("status").asText());
            // Automatic retryability is false above. Manual recovery remains
            // available until the execution-attempt limit is actually reached.
            assertActions(failed, true, attempt < 3, attempt < 3 ? null : "ATTEMPTS_EXHAUSTED", 3);
            assertEquals(failed.path("actions"), listed(jobId).path("actions"));
            var retry = send("POST", "/api/jobs/" + jobId + "/retry", null, null, null);
            if (attempt < 3) {
                assertEquals(200, retry.statusCode(), text(retry));
                assertEquals("READY", stage(json(retry), "MEDIA").path("status").asText());
                assertEquals(attempt, stage(json(retry), "MEDIA").path("attempt").asInt());
                assertActions(json(retry), true, false, "JOB_NOT_RETRYABLE", 3);
                // A browser holding the preceding can_retry=true snapshot does
                // not acquire permission for a second transition.
                error(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null), 409, "JOB_NOT_RETRYABLE");
                assertEquals(attempt, stage(get(jobId), "MEDIA").path("attempt").asInt());
            } else {
                error(retry, 409, "ATTEMPTS_EXHAUSTED");
            }
        }
    }

    @Test
    void actionCapabilitiesIgnoreExportFailuresAndStalePermissionCannotReviveCancelledWork() {
        JsonNode created = create();
        String jobId = created.path("id").asText();
        String mediaId = stage(created, "MEDIA").path("id").asText();
        String exportStageId = UUID.randomUUID().toString();
        // Fault injection stays within this test's job. A failed EXPORT row
        // must neither supply a missing ANALYSIS failure nor exhaust its limit.
        jdbc().update("INSERT INTO job_stage (id,job_id,owner_type,owner_id,stage_type,shard_key,status,attempt,input_hash) VALUES (?,?,'EXPORT',?,'EXPORT_CLIP',?,'FAILED',99,?)",
                exportStageId, jobId, UUID.randomUUID().toString(), UUID.randomUUID().toString(), HASH);
        jdbc().update("UPDATE analysis_job SET status='FAILED' WHERE id=?", jobId);
        JsonNode withoutAnalysisFailure = get(jobId);
        assertActions(withoutAnalysisFailure, true, false, "JOB_NOT_RETRYABLE", 3);
        assertEquals(4, withoutAnalysisFailure.path("stages").size());
        error(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null), 409, "JOB_NOT_RETRYABLE");

        jdbc().update("UPDATE job_stage SET status='FAILED',attempt=1,last_retryable=FALSE,error_code='FIXTURE_FAILURE' WHERE id=?", mediaId);
        JsonNode allowed = get(jobId);
        assertActions(allowed, true, true, null, 3);
        assertEquals(allowed.path("actions"), listed(jobId).path("actions"));
        jdbc().update("UPDATE job_stage SET status='FAILED',attempt=3 WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='ASR'", jobId);
        assertActions(get(jobId), true, false, "ATTEMPTS_EXHAUSTED", 3);
        error(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null), 409, "ATTEMPTS_EXHAUSTED");
        assertEquals(1, stage(get(jobId), "MEDIA").path("attempt").asInt());
        // Restore only the injected sibling, leaving the original failed MEDIA
        // state intact before testing its legitimate recovery below.
        jdbc().update("UPDATE job_stage SET status='BLOCKED',attempt=0 WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='ASR'", jobId);
        JsonNode retried = json(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null));
        assertEquals("READY", stage(retried, "MEDIA").path("status").asText());
        assertEquals("FAILED", jdbc().queryForObject("SELECT status FROM job_stage WHERE id=?", String.class, exportStageId));
        assertEquals(99, jdbc().queryForObject("SELECT attempt FROM job_stage WHERE id=?", Integer.class, exportStageId));

        JsonNode current = claim(mediaId, "stale-action-worker", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(current, "fail"), withCredential(current,
                "error_code", "FIXTURE_FAILURE", "retryable", false)).statusCode());
        assertActions(get(jobId), true, true, null, 3);
        // The user may abandon a failed task. The old capability is an
        // observation only; the endpoint must lock and recompute it.
        JsonNode abandoned = json(send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null));
        assertActions(abandoned, false, false, "JOB_NOT_RETRYABLE", 3);
        error(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null), 409, "JOB_NOT_RETRYABLE");
        assertEquals(2, stage(get(jobId), "MEDIA").path("attempt").asInt());
        assertEquals("FAILED", jdbc().queryForObject("SELECT status FROM job_stage WHERE id=?", String.class, exportStageId));
    }

    @Test
    void capabilitiesAreRecomputedFromPersistedWorkAndConfiguredLimitAfterRestart() {
        String jobId = create().path("id").asText();
        String stageId = stage(get(jobId), "MEDIA").path("id").asText();
        for (int attempt = 1; attempt <= 2; attempt++) {
            JsonNode current = claim(stageId, "configured-limit-worker", UUID.randomUUID().toString());
            assertEquals(attempt, current.path("attempt").asInt());
            assertEquals(200, worker("POST", stagePath(current, "fail"), withCredential(current,
                    "error_code", "FIXTURE_FAILURE", "retryable", false)).statusCode());
            assertActions(get(jobId), true, true, null, 3);
            if (attempt == 1) {
                assertEquals(200, send("POST", "/api/jobs/" + jobId + "/retry", null, null, null).statusCode());
            }
        }
        context.close();
        try {
            startContext(2);
            JsonNode restored = get(jobId);
            assertEquals("FAILED", restored.path("status").asText());
            assertActions(restored, true, false, "ATTEMPTS_EXHAUSTED", 2);
            assertEquals(restored.path("actions"), listed(jobId).path("actions"));
            error(send("POST", "/api/jobs/" + jobId + "/retry", null, null, null), 409, "ATTEMPTS_EXHAUSTED");
            assertEquals(2, stage(get(jobId), "MEDIA").path("attempt").asInt());
        } finally {
            if (context != null && context.isActive()) { context.close(); }
            startContext();
        }
    }

    @Test
    void completionRejectsMissingTamperedOrWrongIdentityFilesWithoutAdvancingState() throws Exception {
        JsonNode job = create();
        String jobId = job.path("id").asText();
        JsonNode claimed = claim(stage(job, "MEDIA").path("id").asText(), "integrity-worker", UUID.randomUUID().toString());
        String manifestKey = attemptPrefix(claimed) + "manifest.json";
        error(worker("POST", stagePath(claimed, "complete"), completion(claimed, HASH)), 409, "ARTIFACT_NOT_FOUND");

        Map<String, Object> payload = completion(claimed);
        Path manifestPath = storageRoot.resolve(manifestKey);
        byte[] originalManifest = Files.readAllBytes(manifestPath);
        JsonNode parsed = JSON.readTree(originalManifest);
        Path artifact = storageRoot.resolve(parsed.path("artifacts").get(0).path("key").asText());
        byte[] originalArtifact = Files.readAllBytes(artifact);
        Files.writeString(artifact, "tampered synthetic artifact", StandardCharsets.UTF_8);
        error(worker("POST", stagePath(claimed, "complete"), payload), 409, "ARTIFACT_HASH_MISMATCH");
        Files.write(artifact, originalArtifact);

        var wrongIdentity = (tools.jackson.databind.node.ObjectNode) JSON.readTree(originalManifest);
        wrongIdentity.put("analysis_generation", claimed.path("generation").asInt() + 1);
        Files.write(manifestPath, JSON.writeValueAsBytes(wrongIdentity));
        error(worker("POST", stagePath(claimed, "complete"), completion(claimed, fileHash(manifestPath))),
                409, "ARTIFACT_IDENTITY_MISMATCH");

        String missingCheckpoint = attemptPrefix(claimed) + "missing-checkpoint.bin";
        error(worker("POST", stagePath(claimed, "checkpoint"), withCredential(claimed,
                "checkpoint_key", missingCheckpoint, "checkpoint_hash", HASH)), 409, "ARTIFACT_NOT_FOUND");
        var checkpoint = checkpoint(claimed, "checkpoint.bin");
        error(worker("POST", stagePath(claimed, "checkpoint"), withCredential(claimed,
                "checkpoint_key", checkpoint.get("checkpoint_key"), "checkpoint_hash", OTHER_HASH)), 409, "ARTIFACT_HASH_MISMATCH");

        JsonNode afterFailures = get(jobId);
        assertEquals("RUNNING", stage(afterFailures, "MEDIA").path("status").asText());
        assertEquals("BLOCKED", stage(afterFailures, "ASR").path("status").asText());
        assertTrue(stage(afterFailures, "MEDIA").path("manifest_hash").isNull());
        assertNull(jdbc().queryForObject("SELECT checkpoint_key FROM job_stage WHERE id=?", String.class,
                claimed.path("stage_id").asText()));
        Files.write(manifestPath, originalManifest);
        assertEquals(200, worker("POST", stagePath(claimed, "complete"), payload).statusCode());
    }

    @Test
    void completionAndLeaseReaperRaceCannotProduceAnOldSuccessOrDuplicateActivation() throws Exception {
        for (int index = 0; index < 4; index++) {
            JsonNode job = create();
            String jobId = job.path("id").asText();
            JsonNode claimed = claim(stage(job, "MEDIA").path("id").asText(), "reaper-race", UUID.randomUUID().toString());
            String id = claimed.path("stage_id").asText();
            jdbc().update("UPDATE job_stage SET lease_until = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id = ?", id);
            var results = concurrently(
                    () -> worker("POST", stagePath(claimed, "complete"), completion(claimed)),
                    () -> { context.getBean(JobService.class).recoverExpired(); return send("GET", "/api/jobs/" + jobId, null, null, null); });
            int completeStatus = results.get(0).statusCode();
            assertTrue(completeStatus == 200 || completeStatus == 409, text(results.get(0)));
            JsonNode snapshot = get(jobId);
            String finalStatus = stage(snapshot, "MEDIA").path("status").asText();
            if (completeStatus == 200) {
                assertEquals("SUCCEEDED", finalStatus);
                assertEquals("READY", stage(snapshot, "ASR").path("status").asText());
            } else {
                assertTrue(Set.of("RETRY_WAIT", "READY").contains(finalStatus));
                assertEquals("BLOCKED", stage(snapshot, "ASR").path("status").asText());
                error(worker("POST", stagePath(claimed, "complete"), completion(claimed)), 409, "STALE_ATTEMPT");
            }
            assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM job_stage WHERE job_id = ? AND stage_type = 'ASR'", Integer.class, jobId));
        }
    }

    @Test
    void lastTwoAsrShardsCompleteConcurrentlyAndActivateExactlyOneNextStage() throws Exception {
        JsonNode job = create();
        String jobId = job.path("id").asText();
        JsonNode media = claim(stage(job, "MEDIA").path("id").asText(), "fan-in-media", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(media, "complete"), completion(media)).statusCode());
        String firstId = stage(get(jobId), "ASR").path("id").asText();
        String secondId = UUID.randomUUID().toString();
        // Inject only this test job's second shard to exercise the fan-in gate;
        // production M0 creation still uses one ASR shard by default.
        jdbc().update("INSERT INTO job_stage (id, job_id, owner_type, owner_id, stage_type, shard_key, status, attempt, next_run_at, input_hash) "
                + "SELECT ?, job_id, owner_type, owner_id, stage_type, '1', 'READY', 0, UTC_TIMESTAMP(6), input_hash FROM job_stage WHERE id = ? AND job_id = ?",
                secondId, firstId, jobId);
        JsonNode first = claim(firstId, "fan-in-first", UUID.randomUUID().toString());
        JsonNode second = claim(secondId, "fan-in-second", UUID.randomUUID().toString());
        assertEquals("CLAIMED", first.path("outcome").asText());
        assertEquals("CLAIMED", second.path("outcome").asText());
        var responses = concurrently(
                () -> worker("POST", stagePath(first, "complete"), completion(first)),
                () -> worker("POST", stagePath(second, "complete"), completion(second)));
        assertEquals(List.of(200, 200), responses.stream().map(HttpResponse::statusCode).toList());
        assertEquals(2, jdbc().queryForObject("SELECT COUNT(*) FROM job_stage WHERE job_id = ? AND stage_type = 'ASR' AND status = 'SUCCEEDED'", Integer.class, jobId));
        assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM job_stage WHERE job_id = ? AND stage_type = 'SEGMENT' AND status = 'READY'", Integer.class, jobId));
        assertEquals(1, jdbc().queryForObject("SELECT COUNT(*) FROM job_stage WHERE job_id = ? AND stage_type = 'SEGMENT'", Integer.class, jobId));
        JsonNode segment = claim(stage(get(jobId), "SEGMENT").path("id").asText(), "fan-in-segment", UUID.randomUUID().toString());
        int asrArtifacts = 0;
        for (JsonNode artifact : segment.path("artifacts")) {
            if ("ASR".equals(artifact.path("stage_type").asText())) { asrArtifacts++; }
        }
        assertEquals(2, asrArtifacts, "Both ASR shard outputs must be supplied to the next worker");
        assertEquals(200, worker("POST", stagePath(segment, "complete"), completion(segment)).statusCode());
        JsonNode timeline = claim(stage(get(jobId), "TIMELINE").path("id").asText(), "fan-in-timeline", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(timeline, "complete"), completion(timeline)).statusCode());
        JsonNode completed = get(jobId);
        assertEquals("REVIEW_READY", completed.path("status").asText());
        assertActions(completed, false, false, "JOB_NOT_RETRYABLE", 3);
        assertEquals(completed.path("actions"), listed(jobId).path("actions"));
        // The creation snapshot advertised cancellation, but completion has
        // revoked it by the time this delayed browser action reaches Java.
        error(send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null), 409, "JOB_NOT_CANCELLABLE");
        assertEquals(completed.path("state_version"), get(jobId).path("state_version"));
    }

    @Test
    void sameClaimAndCheckpointSurviveApplicationRestart() {
        JsonNode job = create();
        String jobId = job.path("id").asText();
        String stageId = stage(job, "MEDIA").path("id").asText();
        String request = UUID.randomUUID().toString();
        JsonNode claimed = claim(stageId, "restart-worker", request);
        String checkpoint = attemptPrefix(claimed) + "checkpoint.json";
        assertEquals(200, worker("POST", stagePath(claimed, "checkpoint"), checkpoint(claimed, "checkpoint.json")).statusCode());
        context.close();
        startContext();
        JsonNode restored = claim(stageId, "restart-worker", request);
        assertEquals("ALREADY_CLAIMED", restored.path("outcome").asText());
        assertEquals(claimed.path("run_token"), restored.path("run_token"));
        assertEquals(claimed.path("hard_deadline_at"), restored.path("hard_deadline_at"));
        assertEquals(checkpoint, restored.path("checkpoint_key").asText());
        assertEquals("RUNNING", stage(get(jobId), "MEDIA").path("status").asText());
        assertActions(get(jobId), true, false, "JOB_NOT_RETRYABLE", 3);
        assertEquals(200, worker("POST", stagePath(restored, "complete"), completion(restored)).statusCode());
    }

    @Test
    void malformedJsonAndUnsupportedMethodsHaveStableClientErrors() {
        try {
            var response = http.send(HttpRequest.newBuilder(base.resolve("/api/jobs")).header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString("{bad-json")).build(), HttpResponse.BodyHandlers.ofByteArray());
            error(response, 400, "INVALID_JSON");
        } catch (Exception exception) { throw new RuntimeException(exception); }
        error(send("PUT", "/api/jobs", Map.of(), null, null), 405, "METHOD_NOT_ALLOWED");
        JsonNode job = create();
        JsonNode claimed = claim(stage(job, "MEDIA").path("id").asText(), "json-worker", UUID.randomUUID().toString());
        error(worker("POST", stagePath(claimed, "heartbeat"), Map.of("attempt", 1.5, "run_token", claimed.path("run_token").asText())), 400, "INVALID_JSON");
    }

    private void startContext() {
        startContext(3);
    }

    private void startContext(int maximumAttempts) {
        context = new SpringApplicationBuilder(LivecutBackendApplication.class).run(
                "--server.port=0", "--server.address=127.0.0.1", "--livecut.storage.root=" + storageRoot.toAbsolutePath(),
                "--livecut.worker.api-key=" + WORKER_KEY, "--livecut.jobs.scan-enabled=false", "--livecut.workers.require-registration=false", "--livecut.jobs.lease-seconds=30",
                "--livecut.jobs.hard-deadline-seconds=1800", "--livecut.jobs.max-attempts=" + maximumAttempts, "--livecut.jobs.retry-delay-seconds=2");
        base = URI.create("http://127.0.0.1:" + context.getEnvironment().getRequiredProperty("local.server.port"));
    }

    private JdbcTemplate jdbc() { return context.getBean(JdbcTemplate.class); }

    private JsonNode create() { return create("job-test-" + UUID.randomUUID(), Map.of()); }

    private JsonNode create(String key, Map<String, Object> config) {
        var response = send("POST", "/api/jobs", Map.of("video_id", videoId, "config", config), key, null);
        assertEquals(201, response.statusCode(), text(response));
        JsonNode job = json(response);
        jobs.add(job.path("id").asText());
        return job;
    }

    @Test
    void uploadedSubtitlesUseOneFencedSourceAndNeverPermitCloudAsr() throws Exception {
        String key = "subtitle-" + UUID.randomUUID();
        String srt = "\uFEFF9\r\n00:00:00,250 --> 00:00:01,000\r\n原始字幕\r\n第二行\r\n\r\n10\r\n00:00:01,000 --> 00:00:02,500\r\nEnd.\r\n";
        var capability = send("GET", "/api/job-capabilities/srt-transcript", null, null, null);
        assertEquals(200, capability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("srt_transcript_supported", true, "worker_protocol", 12)), json(capability));
        error(send("GET", "/api/jobs/submissions/" + key, null, null, null), 404, "JOB_SUBMISSION_NOT_FOUND");
        var body = Map.of("video_id", videoId, "subtitle_srt", srt, "config", Map.of("max_asr_submissions", 2, "visual_provider", "none"));
        var accepted = send("POST", "/api/jobs", body, key, null);
        assertEquals(201, accepted.statusCode(), text(accepted));
        JsonNode job = json(accepted);
        String jobId = job.path("id").asText();
        jobs.add(jobId);
        assertFalse(text(accepted).contains("原始字幕"));
        assertEquals("uploaded_srt_v1", job.path("config").path("transcript_source").asText());
        assertEquals("uploaded-srt-v1", job.path("config").path("asr_model").asText());
        assertEquals(0, job.path("config").path("max_asr_submissions").asInt());
        assertEquals(HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(srt.getBytes(StandardCharsets.UTF_8))),
                job.path("config").path("subtitle_sha256").asText());
        assertEquals(jobId, json(send("GET", "/api/jobs/submissions/" + key, null, null, null)).path("id").asText());
        assertEquals(jobId, json(send("POST", "/api/jobs", body, key, null)).path("id").asText());
        var changed = Map.of("video_id", videoId, "subtitle_srt", srt.replace("\r\n", "\n"), "config", body.get("config"));
        error(send("POST", "/api/jobs", changed, key, null), 409, "IDEMPOTENCY_CONFLICT");
        error(send("POST", "/api/jobs", Map.of("video_id", videoId, "config", Map.of("transcript_source", "uploaded_srt_v1")),
                UUID.randomUUID().toString(), null), 400, "INVALID_ARGUMENT");

        JsonNode media = claimRegistered(job, "MEDIA", 13);
        assertFalse(media.path("config").has("imported_subtitle_cues"));
        assertEquals(200, worker("POST", stagePath(media, "complete"),
                completion(media, Map.of("media_info", Map.of("duration_ms", 2500, "audio_codec", "aac")))).statusCode());
        String asrId = stage(get(jobId), "ASR").path("id").asText();
        String oldWorker = "subtitle-legacy-" + UUID.randomUUID();
        registeredWorkers.add(oldWorker);
        String oldSession = UUID.randomUUID().toString();
        assertEquals(200, worker("POST", "/internal/workers/register", Map.of("worker_id", oldWorker, "session_id", oldSession,
                "stage_types", List.of("ASR"), "slots", 1, "target_job_id", jobId, "supported_protocol_versions", List.of(1, 11))).statusCode());
        String ready = "/internal/stages/ready?stage_type=ASR&job_id=" + jobId;
        assertTrue(json(worker("GET", ready + "&worker_id=" + oldWorker + "&session_id=" + oldSession, null)).path("items").isEmpty());
        error(worker("POST", "/internal/stages/claim", Map.of("stage_id", asrId, "worker_id", oldWorker, "session_id", oldSession,
                "job_id", jobId, "claim_request_id", UUID.randomUUID().toString())), 409, "WORKER_PROTOCOL_MISMATCH");
        String currentWorker = "subtitle-import-" + UUID.randomUUID();
        registeredWorkers.add(currentWorker);
        String currentSession = UUID.randomUUID().toString();
        assertEquals(200, worker("POST", "/internal/workers/register", Map.of("worker_id", currentWorker, "session_id", currentSession,
                "stage_types", List.of("ASR"), "slots", 1, "target_job_id", jobId, "supported_protocol_versions", List.of(1, 12))).statusCode());
        assertEquals(12, json(worker("GET", ready + "&worker_id=" + currentWorker + "&session_id=" + currentSession, null))
                .path("items").get(0).path("required_worker_protocol").asInt());
        var claimResponse = worker("POST", "/internal/stages/claim", Map.of("stage_id", asrId, "worker_id", currentWorker,
                "session_id", currentSession, "job_id", jobId, "claim_request_id", UUID.randomUUID().toString()));
        assertEquals(200, claimResponse.statusCode(), text(claimResponse));
        JsonNode asr = json(claimResponse);
        assertEquals(12, asr.path("required_worker_protocol").asInt());
        var cues = asr.path("config").path("imported_subtitle_cues");
        assertEquals(JSON.readTree("""
                [
                  {"utterance_id":"srt_u000001","start_ms":250,"end_ms":1000,"text":"原始字幕\\n第二行","source_chunk_id":"uploaded_srt"},
                  {"utterance_id":"srt_u000002","start_ms":1000,"end_ms":2500,"text":"End.","source_chunk_id":"uploaded_srt"}
                ]
                """), cues);
        error(worker("POST", "/internal/model-calls/reserve", reservation(asr, "ASR", "uploaded-srt-v1")), 409, "MODEL_CALL_FORBIDDEN");
        var wrong = completion(asr, Map.of("transcript", List.of()));
        error(worker("POST", stagePath(asr, "complete"), wrong), 409, "SUBTITLE_TRANSCRIPT_MISMATCH");
        Files.delete(storageRoot.resolve(attemptPrefix(asr) + "manifest.json"));
        var completed = worker("POST", stagePath(asr, "complete"), completion(asr, Map.of("transcript", cues)));
        assertEquals(200, completed.statusCode(), text(completed));
        JsonNode updated = get(jobId);
        assertEquals("READY", stage(updated, "SEGMENT").path("status").asText());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?", Integer.class, jobId));
        JsonNode segment = claim(stage(updated, "SEGMENT").path("id").asText(), "subtitle-segment", UUID.randomUUID().toString());
        assertFalse(segment.path("config").has("imported_subtitle_cues"));

        assertEquals(200, send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null).statusCode());
        var resume = send("POST", "/api/jobs/" + jobId + "/resume-from-asr", Map.of("max_text_calls", 5), UUID.randomUUID().toString(), null);
        assertEquals(201, resume.statusCode(), text(resume));
        JsonNode resumed = json(resume);
        String resumedId = resumed.path("id").asText();
        jobs.add(resumedId);
        assertEquals(jobId, resumed.path("resumed_from_job_id").asText());
        assertEquals(job.path("config").path("subtitle_sha256"), resumed.path("config").path("subtitle_sha256"));
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM analysis_subtitle_input WHERE job_id=?", Integer.class, resumedId));
        JsonNode resumedMedia = claim(stage(resumed, "MEDIA").path("id").asText(), "subtitle-copy-media", UUID.randomUUID().toString());
        assertEquals(200, worker("POST", stagePath(resumedMedia, "complete"), completion(resumedMedia, Map.of("media_info", Map.of("duration_ms", 2500)))).statusCode());
        JsonNode resumedAsr = claim(stage(get(resumedId), "ASR").path("id").asText(), "subtitle-copy-asr", UUID.randomUUID().toString());
        assertFalse(resumedAsr.has("required_worker_protocol"));
        assertFalse(resumedAsr.path("config").has("imported_subtitle_cues"));
        assertEquals(jobId, resumedAsr.path("config").path("preparation_reuse").path("source_job_id").asText());
        error(worker("POST", "/internal/model-calls/reserve", reservation(resumedAsr, "ASR", "uploaded-srt-v1")), 409, "MODEL_CALL_FORBIDDEN");
    }

    @Test
    void silentMediaFencesBothFreshAndCopiedPreparationWithoutChangingOldReceipts() throws Exception {
        var capability = send("GET", "/api/job-capabilities/silent-srt-transcript", null, null, null);
        assertEquals(200, capability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("silent_srt_transcript_supported", true, "worker_protocol", 13)), json(capability));
        String srt = "1\n00:00:00,250 --> 00:00:02,000\nScreen recording";
        var body = Map.of("video_id", videoId, "subtitle_srt", srt, "config", Map.of("visual_provider", "none"));
        String oldKey = UUID.randomUUID().toString();
        var oldAccepted = send("POST", "/api/jobs", body, oldKey, null);
        assertEquals(201, oldAccepted.statusCode(), text(oldAccepted));
        var old = json(oldAccepted);
        String oldId = old.path("id").asText();
        jobs.add(oldId);
        // Model a receipt created before protocol 13 without changing its submitted input.
        jdbc().update("UPDATE job_stage SET required_worker_protocol=1 WHERE job_id=? AND stage_type='MEDIA'", oldId);
        assertEquals(oldId, json(send("POST", "/api/jobs", body, oldKey, null)).path("id").asText());
        JsonNode legacy = claim(stage(old,"MEDIA").path("id").asText(), "old-media-worker", UUID.randomUUID().toString());
        assertFalse(legacy.has("required_worker_protocol"));
        Map<String, Object> videoOnly = Map.of("media_info", JSON.createObjectNode().put("duration_ms", 2000).putNull("audio_codec"));
        error(worker("POST", stagePath(legacy, "complete"), completion(legacy, videoOnly, Set.of("audio"))), 400, "INVALID_MANIFEST");
        assertEquals(200, send("POST", "/api/jobs/" + oldId + "/cancel", null, null, null).statusCode());

        var submitted = send("POST", "/api/jobs", body, UUID.randomUUID().toString(), null);
        assertEquals(201, submitted.statusCode(), text(submitted));
        JsonNode job = json(submitted);
        String jobId = job.path("id").asText();
        jobs.add(jobId);
        var olderWorker = workerClaim(job, "MEDIA", List.of(1, 12));
        error(worker("POST", "/internal/stages/claim", olderWorker), 409, "WORKER_PROTOCOL_MISMATCH");
        var media = claimRegistered(job, "MEDIA", 13);
        assertEquals(13, media.path("required_worker_protocol").asInt());
        var completeMedia = worker("POST", stagePath(media, "complete"), completion(media, videoOnly, Set.of("audio")));
        assertEquals(200, completeMedia.statusCode(), text(completeMedia));
        var asr = claimRegistered(get(jobId), "ASR", 12);
        var transcript = asr.path("config").path("imported_subtitle_cues");
        var completeAsr = worker("POST", stagePath(asr, "complete"), completion(asr, Map.of("transcript", transcript)));
        assertEquals(200, completeAsr.statusCode(), text(completeAsr));
        assertEquals("READY", stage(get(jobId), "SEGMENT").path("status").asText());
        assertEquals(200, send("POST", "/api/jobs/" + jobId + "/cancel", null, null, null).statusCode());

        var resume = send("POST", "/api/jobs/" + jobId + "/resume-from-asr", Map.of("max_text_calls", 5), UUID.randomUUID().toString(), null);
        assertEquals(201, resume.statusCode(), text(resume));
        JsonNode resumed = json(resume);
        String resumedId = resumed.path("id").asText();
        jobs.add(resumedId);
        assertEquals(job.path("config").path("subtitle_sha256"), resumed.path("config").path("subtitle_sha256"));
        var copiedMedia = claimRegistered(resumed, "MEDIA", 13);
        assertEquals(13, copiedMedia.path("required_worker_protocol").asInt());
        var copyCompleted = worker("POST", stagePath(copiedMedia, "complete"), completion(copiedMedia, videoOnly, Set.of("audio")));
        assertEquals(200, copyCompleted.statusCode(), text(copyCompleted));
        var copiedAsr = claimRegistered(get(resumedId), "ASR", 13);
        assertEquals(13, copiedAsr.path("required_worker_protocol").asInt());
        assertEquals(jobId, copiedAsr.path("config").path("preparation_reuse").path("source_job_id").asText());
        assertFalse(copiedAsr.path("config").has("imported_subtitle_cues"));
        var copiedComplete = worker("POST", stagePath(copiedAsr, "complete"), completion(copiedAsr, Map.of("transcript", transcript)));
        assertEquals(200, copiedComplete.statusCode(), text(copiedComplete));
        assertEquals("READY", stage(get(resumedId), "SEGMENT").path("status").asText());
        assertEquals(0, jdbc().queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?,?)", Integer.class, jobId, resumedId));
    }

    private Map<String, Object> workerClaim(JsonNode job, String stageType, List<Integer> protocols) {
        String jobId = job.path("id").asText();
        String workerId = "registered-protocol-test-" + UUID.randomUUID();
        registeredWorkers.add(workerId);
        String session = UUID.randomUUID().toString();
        var registration = worker("POST", "/internal/workers/register", Map.of("worker_id", workerId, "session_id", session,
                "stage_types", List.of(stageType), "slots", 1, "target_job_id", jobId, "supported_protocol_versions", protocols));
        assertEquals(200, registration.statusCode(), text(registration));
        return Map.of("stage_id", stage(job, stageType).path("id").asText(), "worker_id", workerId, "session_id", session,
                "job_id", jobId, "claim_request_id", UUID.randomUUID().toString());
    }

    private JsonNode claimRegistered(JsonNode job, String stageType, int protocol) {
        var claim = worker("POST", "/internal/stages/claim", workerClaim(job, stageType, List.of(1, protocol)));
        assertEquals(200, claim.statusCode(), text(claim));
        return json(claim);
    }

    private JsonNode get(String id) {
        var response = send("GET", "/api/jobs/" + id, null, null, null);
        assertEquals(200, response.statusCode(), text(response));
        return json(response);
    }

    private JsonNode listed(String jobId) {
        var response = send("GET", "/api/jobs?limit=100&offset=0", null, null, null);
        assertEquals(200, response.statusCode(), text(response));
        for (JsonNode job : json(response).path("items")) {
            if (jobId.equals(job.path("id").asText())) { return job; }
        }
        throw new AssertionError("Expected this test job in the public list");
    }

    private static void assertActions(JsonNode job, boolean canCancel, boolean canRetry,
                                      String retryBlockReason, int maximumAttempts) {
        JsonNode actions = job.path("actions");
        assertTrue(actions.isObject(), "Every public job snapshot must include explicit action capabilities");
        assertTrue(actions.path("can_cancel").isBoolean());
        assertTrue(actions.path("can_retry").isBoolean());
        assertEquals(canCancel, actions.path("can_cancel").asBoolean());
        assertEquals(canRetry, actions.path("can_retry").asBoolean());
        assertTrue(actions.path("max_attempts").isIntegralNumber());
        assertEquals(maximumAttempts, actions.path("max_attempts").asInt());
        if (retryBlockReason == null) { assertTrue(actions.path("retry_block_reason").isNull()); }
        else { assertEquals(retryBlockReason, actions.path("retry_block_reason").asText()); }
    }

    private JsonNode claim(String stageId, String worker, String request) {
        var response = worker("POST", "/internal/stages/claim", claimBody(stageId, worker, request));
        assertEquals(200, response.statusCode(), text(response));
        return json(response);
    }

    private static Map<String, Object> claimBody(String stage, String worker, String request) {
        return Map.of("stage_id", stage, "worker_id", worker, "claim_request_id", request);
    }

    private static JsonNode stage(JsonNode job, String type) {
        for (JsonNode stage : job.path("stages")) {
            if (type.equals(stage.path("stage_type").asText())) { return stage; }
        }
        throw new AssertionError("Missing stage type " + type);
    }

    private void expireAndRecover(String stageId) {
        jdbc().update("UPDATE job_stage SET lease_until = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id = ?", stageId);
        context.getBean(JobService.class).recoverExpired();
        jdbc().update("UPDATE job_stage SET next_run_at = DATE_SUB(UTC_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id = ?", stageId);
        context.getBean(JobService.class).recoverExpired();
    }

    private static Map<String, Object> credentials(JsonNode claim) {
        return Map.of("attempt", claim.path("attempt").asInt(), "run_token", claim.path("run_token").asText());
    }

    private static Map<String, Object> withCredential(JsonNode claim, String firstKey, Object firstValue, String secondKey, Object secondValue) {
        var values = new java.util.LinkedHashMap<String, Object>(credentials(claim));
        values.put(firstKey, firstValue);
        values.put(secondKey, secondValue);
        return values;
    }

    private static String attemptPrefix(JsonNode claim) {
        return "jobs/" + claim.path("job_id").asText() + "/stages/" + claim.path("stage_id").asText()
                + "/attempts/" + claim.path("attempt").asInt() + "/" + claim.path("run_token").asText() + "/";
    }

    private static Map<String, Object> completion(JsonNode claim, String hash) {
        return withCredential(claim, "manifest_key", attemptPrefix(claim) + "manifest.json", "manifest_hash", hash);
    }

    private static Map<String, Object> checkpoint(JsonNode claim, String suffix) {
        try {
            String key = attemptPrefix(claim) + suffix;
            Path path = storageRoot.resolve(key);
            Files.createDirectories(path.getParent());
            if (!Files.exists(path)) { Files.writeString(path, "{\"synthetic_fixture\":true}", StandardCharsets.UTF_8); }
            return withCredential(claim, "checkpoint_key", key, "checkpoint_hash", fileHash(path));
        } catch (Exception failure) { throw new RuntimeException(failure); }
    }

    /** Real local bytes for protocol integrity only; these do not simulate model accuracy. */
    private static Map<String, Object> completion(JsonNode claim) {
        return completion(claim, Map.of());
    }

    private static Map<String, Object> completion(JsonNode claim, Map<String, Object> content) {
        return completion(claim, content, Set.of());
    }

    private static Map<String, Object> completion(JsonNode claim, Map<String, Object> content, Set<String> omittedKinds) {
        try {
            String prefix = attemptPrefix(claim);
            Path manifestPath = storageRoot.resolve(prefix + "manifest.json");
            if (!Files.exists(manifestPath)) {
                Files.createDirectories(manifestPath.getParent());
                List<String> kinds = switch (claim.path("stage_type").asText()) {
                    case "MEDIA" -> List.of("media_info", "audio");
                    case "ASR" -> content.containsKey("asr_runtime") ? List.of("transcript", "asr_runtime") : List.of("transcript");
                    default -> List.of("analysis_result");
                };
                var artifacts = new ArrayList<Map<String, Object>>();
                for (String kind : kinds) {
                    if (omittedKinds.contains(kind)) continue;
                    String key = prefix + switch (kind) {
                        case "asr_runtime" -> "asr/runtime.json";
                        case "transcript" -> content.containsKey("asr_runtime") ? "asr/transcript.json" : "synthetic-transcript.bin";
                        default -> "synthetic-" + kind + ".bin";
                    };
                    Path artifact = storageRoot.resolve(key);
                    Files.createDirectories(artifact.getParent());
                    if (content.containsKey(kind)) Files.write(artifact, JSON.writeValueAsBytes(content.get(kind)));
                    else Files.writeString(artifact, "synthetic protocol fixture: " + kind, StandardCharsets.UTF_8);
                    artifacts.add(Map.of("kind", kind, "key", key, "sha256", fileHash(artifact)));
                }
                var manifest = new java.util.LinkedHashMap<String, Object>();
                manifest.put("schema_version", 1);
                manifest.put("job_id", claim.path("job_id").asText());
                manifest.put("video_id", claim.path("video_id").asText());
                manifest.put("analysis_generation", claim.path("generation").asInt());
                manifest.put("stage_id", claim.path("stage_id").asText());
                manifest.put("stage_type", claim.path("stage_type").asText());
                manifest.put("attempt", claim.path("attempt").asInt());
                manifest.put("run_token", claim.path("run_token").asText());
                manifest.put("input_sha256", claim.path("source_hash").asText());
                manifest.put("data_kind", "model_result");
                manifest.put("review_status", "DRAFT");
                manifest.put("artifacts", artifacts);
                Files.write(manifestPath, JSON.writeValueAsBytes(manifest));
            }
            return completion(claim, fileHash(manifestPath));
        } catch (Exception failure) { throw new RuntimeException(failure); }
    }

    private static String fileHash(Path path) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(path)));
    }

    private static String stagePath(JsonNode claim, String action) { return "/internal/stages/" + claim.path("stage_id").asText() + "/" + action; }

    private HttpResponse<byte[]> worker(String method, String path, Object body) { return send(method, path, body, null, WORKER_KEY); }

    private HttpResponse<byte[]> send(String method, String path, Object body, String idempotency, String workerKey) {
        try {
            var request = HttpRequest.newBuilder(base.resolve(path)).timeout(Duration.ofSeconds(20));
            if (idempotency != null) { request.header("Idempotency-Key", idempotency); }
            if (workerKey != null) { request.header("X-Worker-Key", workerKey); }
            if (body != null) { request.header("Content-Type", "application/json"); }
            request.method(method, body == null ? HttpRequest.BodyPublishers.noBody() : HttpRequest.BodyPublishers.ofByteArray(JSON.writeValueAsBytes(body)));
            return http.send(request.build(), HttpResponse.BodyHandlers.ofByteArray());
        } catch (Exception exception) { throw new RuntimeException(exception); }
    }

    private static List<HttpResponse<byte[]>> concurrently(Supplier<HttpResponse<byte[]>> first, Supplier<HttpResponse<byte[]>> second) throws Exception {
        CountDownLatch start = new CountDownLatch(1);
        CountDownLatch ready = new CountDownLatch(2);
        var firstFuture = CompletableFuture.supplyAsync(() -> { ready.countDown(); await(start); return first.get(); });
        var secondFuture = CompletableFuture.supplyAsync(() -> { ready.countDown(); await(start); return second.get(); });
        assertTrue(ready.await(10, TimeUnit.SECONDS), "Concurrent workers must both reach the barrier");
        start.countDown();
        return List.of(firstFuture.get(30, TimeUnit.SECONDS), secondFuture.get(30, TimeUnit.SECONDS));
    }

    private static void await(CountDownLatch latch) {
        try { if (!latch.await(10, TimeUnit.SECONDS)) { throw new AssertionError("Test barrier timed out"); } }
        catch (InterruptedException exception) { Thread.currentThread().interrupt(); throw new RuntimeException(exception); }
    }

    private static JsonNode json(HttpResponse<byte[]> response) { return JSON.readTree(response.body()); }
    private static String text(HttpResponse<byte[]> response) { return new String(response.body(), StandardCharsets.UTF_8); }
    private static void error(HttpResponse<byte[]> response, int status, String code) {
        assertEquals(status, response.statusCode(), text(response));
        JsonNode error = json(response);
        assertEquals(code, error.path("error_code").asText());
        assertFalse(error.path("request_id").asText().isBlank());
        assertFalse(text(response).contains(WORKER_KEY));
    }
}

/** Auth failure paths need no database, including the explicitly unconfigured case. */
class InternalWorkerAuthFilterTests {
    @Test
    void missingConfigurationFailsClosedAndOtherRoutesRemainPublic() throws Exception {
        var json = new ObjectMapper();
        var filter = new InternalWorkerAuthFilter("", json);
        var response = new MockHttpServletResponse();
        AtomicBoolean reached = new AtomicBoolean();
        filter.doFilter(new MockHttpServletRequest("GET", "/internal/stages/ready"), response,
                (request, result) -> reached.set(true));
        assertEquals(503, response.getStatus());
        assertEquals("WORKER_AUTH_NOT_CONFIGURED", json.readTree(response.getContentAsByteArray()).path("error_code").asText());
        assertFalse(reached.get());
        response = new MockHttpServletResponse();
        filter.doFilter(new MockHttpServletRequest("GET", "/api/jobs"), response, (request, result) -> reached.set(true));
        assertTrue(reached.get());
    }

    @Test
    void wrongCredentialNeverReachesWorkerHandlerAndExactCredentialDoes() throws Exception {
        String secret = "unit-only-worker-key";
        var filter = new InternalWorkerAuthFilter(secret, new ObjectMapper());
        for (String value : List.of("", "wrong", secret)) {
            var request = new MockHttpServletRequest("POST", "/internal/stages/claim");
            request.addHeader("X-Worker-Key", value);
            var response = new MockHttpServletResponse();
            AtomicBoolean reached = new AtomicBoolean();
            filter.doFilter(request, response, (input, output) -> reached.set(true));
            assertEquals(value.equals(secret), reached.get());
            if (!value.equals(secret)) {
                assertEquals(401, response.getStatus());
                assertFalse(response.getContentAsString().contains(secret));
                assertFalse(response.getContentAsString().contains(value.isEmpty() ? "not-a-secret" : value));
            }
        }
    }
}
