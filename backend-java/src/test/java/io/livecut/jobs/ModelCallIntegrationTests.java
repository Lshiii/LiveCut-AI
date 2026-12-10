package io.livecut.jobs;

import static io.livecut.jobs.ModelCallModels.*;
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
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.HexFormat;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.Callable;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;

import io.livecut.LivecutBackendApplication;
import io.livecut.video.VideoApiException;
import io.livecut.video.VideoService;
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
import org.springframework.jdbc.core.RowMapper;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.transaction.PlatformTransactionManager;
import tools.jackson.databind.ObjectMapper;

/** Real MySQL transaction/capacity tests; no model requests or recognition claims. */
@EnabledIfEnvironmentVariable(named = "LIVECUT_DB_URL", matches = "jdbc:mysql:.*")
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class ModelCallIntegrationTests {
    private static final String TOKEN = "11111111-1111-4111-8111-111111111111";
    private static final String NEXT_TOKEN = "22222222-2222-4222-8222-222222222222";
    private static final String INPUT_HASH = "a".repeat(64);
    private static final String WORKER_KEY = "model-call-asr-lookup-test-only";
    @TempDir static Path storageRoot;
    private ConfigurableApplicationContext context;
    private JdbcTemplate jdbc;
    private ModelCallService calls;
    private final List<String> videoIds = new ArrayList<>();
    private final List<String> jobIds = new ArrayList<>();
    private record Fixture(String jobId, String stageId) {}

    @BeforeAll
    void start() {
        context = new SpringApplicationBuilder(LivecutBackendApplication.class).run(
                "--server.port=0", "--server.address=127.0.0.1",
                "--livecut.jobs.scan-enabled=false", "--livecut.workers.require-registration=false",
                "--livecut.worker.api-key=" + WORKER_KEY,
                "--livecut.storage.root=" + storageRoot,
                "--spring.datasource.url=" + System.getenv("LIVECUT_DB_URL"),
                "--spring.datasource.username=" + System.getenv("LIVECUT_DB_USER"),
                "--spring.datasource.password=" + System.getenv("LIVECUT_DB_PASSWORD"));
        jdbc = context.getBean(JdbcTemplate.class);
        calls = context.getBean(ModelCallService.class);
    }

    @AfterEach
    void cleanupOwnRows() {
        for (String id : jobIds) { jdbc.update("DELETE FROM analysis_job WHERE id = ?", id); }
        for (String id : videoIds) { jdbc.update("DELETE FROM video_asset WHERE id = ?", id); }
        jobIds.clear(); videoIds.clear();
    }

    @AfterAll
    void stop() { if (context != null) { context.close(); } }

    @Test
    void repeatedReservationAndSameOperationDoNotConsumeAnotherSlot() {
        Fixture fixture = fixture("SEGMENT", 2);
        ReserveRequest request = reserve(fixture, "same-request", "text-op", "TEXT");
        assertEquals("RESERVED", calls.reserve(request).outcome());
        assertEquals("EXISTING", calls.reserve(request).outcome());
        var alias = new ReserveRequest(fixture.stageId(), 1, TOKEN, "other-request", INPUT_HASH, "text-op", "qwen-plus", "TEXT");
        assertEquals("same-request", calls.reserve(alias).call().requestId());
        assertEquals(1, reserved(fixture));
        var changed = new ReserveRequest(fixture.stageId(), 1, TOKEN, "same-request", "b".repeat(64), "text-op", "qwen-plus", "TEXT");
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.reserve(changed));
        assertEquals(1, reserved(fixture));
    }
    @Test
    void onlyFrozenFallbackModelsShareTheOriginalTextBudget(){
        Fixture fixture=fixture("SEGMENT",1);
        jdbc.update("UPDATE analysis_job SET config_json=JSON_SET(config_json,'$.text_fallback_models',JSON_ARRAY('deepseek-flash')) WHERE id=?",fixture.jobId());
        var fallback=new ReserveRequest(fixture.stageId(),1,TOKEN,"fallback-approved",INPUT_HASH,"fallback-operation","deepseek-flash","TEXT");
        assertEquals("RESERVED",calls.reserve(fallback).outcome());
        assertEquals("MODEL_BUDGET_EXHAUSTED",reserveOutcome(reserve(fixture,"primary-after-fallback","primary-operation","TEXT")));
        var other=new ReserveRequest(fixture.stageId(),1,TOKEN,"fallback-unapproved",INPUT_HASH,"other-operation","unapproved-model","TEXT");
        assertEquals("MODEL_CONFIG_CONFLICT",reserveOutcome(other));assertEquals(1,reserved(fixture));
        Fixture historical=fixture("SEGMENT",2);
        assertEquals("MODEL_CONFIG_CONFLICT",reserveOutcome(new ReserveRequest(historical.stageId(),1,TOKEN,"old-no-fallback",INPUT_HASH,"fallback-operation","deepseek-flash","TEXT")));
        Fixture asr=fixture("ASR",2);
        jdbc.update("UPDATE analysis_job SET config_json=JSON_SET(config_json,'$.text_fallback_models',JSON_ARRAY('deepseek-flash')) WHERE id=?",asr.jobId());
        assertEquals("MODEL_CONFIG_CONFLICT",reserveOutcome(new ReserveRequest(asr.stageId(),1,TOKEN,"asr-not-text",INPUT_HASH,"fallback-operation","deepseek-flash","ASR")));
    }

    @Test
    void concurrentLastSlotReservationsCannotOverspend() throws Exception {
        Fixture fixture = fixture("SEGMENT", 1);
        Callable<String> first = () -> reserveOutcome(reserve(fixture, "last-one", "op-one", "TEXT"));
        Callable<String> second = () -> reserveOutcome(reserve(fixture, "last-two", "op-two", "TEXT"));
        try (var executor = Executors.newFixedThreadPool(2)) {
            var futures = executor.invokeAll(List.of(first, second));
            List<String> outcomes = List.of(futures.get(0).get(), futures.get(1).get());
            assertTrue(outcomes.contains("RESERVED"));
            assertTrue(outcomes.contains("MODEL_BUDGET_EXHAUSTED"));
        }
        assertEquals(1, reserved(fixture));
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id = ?", Integer.class, fixture.jobId()));
    }

    @Test
    void differentJobsCanReserveTheirFirstCallsConcurrently() throws Exception {
        Fixture first = fixture("SEGMENT", 1);
        Fixture second = fixture("SEGMENT", 1);
        String prefix = "first-" + UUID.randomUUID();
        String firstId = prefix + "-a";
        String secondId = prefix + "-b";
        ModelCallService overlapping = serviceWithOverlappingIdReads(Set.of(firstId, secondId), false);
        Callable<String> reserveFirst = () -> overlapping.reserve(reserve(first, firstId, "op-a", "TEXT")).outcome();
        Callable<String> reserveSecond = () -> overlapping.reserve(reserve(second, secondId, "op-b", "TEXT")).outcome();
        try (var executor = Executors.newFixedThreadPool(2)) {
            var futures = executor.invokeAll(List.of(reserveFirst, reserveSecond), 30, TimeUnit.SECONDS);
            for (var future : futures) {
                assertFalse(future.isCancelled(), "Concurrent reservations must finish without a lock timeout");
                assertEquals("RESERVED", future.get());
            }
        }
        assertEquals(1, reserved(first));
        assertEquals(1, reserved(second));
        assertEquals(2, jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?, ?)",
                Integer.class, first.jobId(), second.jobId()));
    }

    @Test
    void crossSwappedRequestIdsFailWithoutAcquiringAnotherJobsOperationLock() throws Exception {
        Fixture first = fixture("SEGMENT", 2);
        Fixture second = fixture("SEGMENT", 2);
        String prefix = "swapped-" + UUID.randomUUID();
        String firstId = prefix + "-a";
        String secondId = prefix + "-b";
        calls.reserve(reserve(first, firstId, "op-a", "TEXT"));
        calls.reserve(reserve(second, secondId, "op-b", "TEXT"));
        ModelCallService overlapping = serviceWithOverlappingIdReads(Set.of(firstId, secondId), true);
        Callable<String> reserveFirst = () -> reserveOutcome(overlapping, reserve(first, secondId, "op-a", "TEXT"));
        Callable<String> reserveSecond = () -> reserveOutcome(overlapping, reserve(second, firstId, "op-b", "TEXT"));
        try (var executor = Executors.newFixedThreadPool(2)) {
            var futures = executor.invokeAll(List.of(reserveFirst, reserveSecond), 30, TimeUnit.SECONDS);
            for (var future : futures) {
                assertFalse(future.isCancelled(), "Conflicting request IDs must return without a lock timeout");
                assertEquals("MODEL_CALL_INPUT_CONFLICT", future.get());
            }
        }
        assertEquals(1, reserved(first));
        assertEquals(1, reserved(second));
        assertEquals(2, jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?, ?)",
                Integer.class, first.jobId(), second.jobId()));
    }

    @Test
    void dispatchGrantIsGivenOnceAndUnknownDoesNotReleaseCapacity() {
        Fixture fixture = fixture("SEGMENT", 1);
        calls.reserve(reserve(fixture, "dispatch-once", "op", "TEXT"));
        assertEquals("UPDATED", update(fixture, "dispatch-once", "DISPATCHING", null, Map.of()).outcome());
        assertEquals("ALREADY_APPLIED", update(fixture, "dispatch-once", "DISPATCHING", null, Map.of()).outcome());
        update(fixture, "dispatch-once", "UNKNOWN_OUTCOME", null, Map.of());
        assertEquals("UNKNOWN_OUTCOME", calls.reserve(reserve(fixture, "dispatch-once", "op", "TEXT")).call().status());
        assertCode("MODEL_CALL_STATE_CONFLICT", () -> update(fixture, "dispatch-once", "DISPATCHING", null, Map.of()));
        assertCode("MODEL_BUDGET_EXHAUSTED", () -> calls.reserve(reserve(fixture, "another-call", "another-op", "TEXT")));
        assertEquals(1, reserved(fixture));
    }

    @Test
    void expiredOwnerCanSettleItsCallWithoutMutatingNewAttempt() {
        Fixture fixture = fixture("SEGMENT", 2);
        calls.reserve(reserve(fixture, "late-accounting", "op", "TEXT"));
        update(fixture, "late-accounting", "DISPATCHING", null, Map.of());
        update(fixture, "late-accounting", "UNKNOWN_OUTCOME", null, Map.of());
        reclaim(fixture);
        assertCode("STALE_ATTEMPT", () -> calls.reserve(reserve(fixture, "illegal-new", "new-op", "TEXT")));
        assertCode("STALE_ATTEMPT", () -> update(fixture, "late-accounting", "DISPATCHING", null, Map.of()));
        var settled = update(fixture, "late-accounting", "SUCCEEDED", null, Map.of("input_tokens", 10, "output_tokens", 2));
        assertEquals("SUCCEEDED", settled.call().status());
        assertEquals(10L, settled.call().usage().get("input_tokens"));
        assertEquals(2, jdbc.queryForObject("SELECT attempt FROM job_stage WHERE id = ?", Integer.class, fixture.stageId()));
        assertEquals(NEXT_TOKEN, jdbc.queryForObject("SELECT run_token FROM job_stage WHERE id = ?", String.class, fixture.stageId()));
        assertCode("MODEL_CALL_STATE_CONFLICT", () -> update(fixture, "late-accounting", "FAILED", null, Map.of()));
    }

    @Test
    void existingAsrTaskCanBeRecoveredByNewAttemptWithoutResubmission() {
        Fixture fixture = fixture("ASR", 2);
        calls.reserve(reserve(fixture, "asr-existing", "asr-op", "ASR"));
        update(fixture, "asr-existing", "DISPATCHING", null, Map.of());
        update(fixture, "asr-existing", "SUBMITTED", "provider-task-1", Map.of());
        reclaim(fixture);
        var resumed = new ReserveRequest(fixture.stageId(), 2, NEXT_TOKEN, "asr-existing", INPUT_HASH, "asr-op", "paraformer-v2", "ASR");
        assertEquals("provider-task-1", calls.reserve(resumed).call().providerTaskId());
        var success = calls.update("asr-existing", new UpdateRequest(fixture.stageId(), 2, NEXT_TOKEN, "SUCCEEDED", "provider-task-1", Map.of("audio_ms", 60000)));
        assertEquals("SUCCEEDED", success.call().status());
        assertEquals(1, jdbc.queryForObject("SELECT asr_calls_reserved FROM analysis_job WHERE id = ?", Integer.class, fixture.jobId()));
    }

    @Test
    void asrLookupReturnsOriginalTaskAcrossAttemptsWithoutReservingNewBudget() throws Exception {
        Fixture fixture = fixture("ASR", 2);
        var original = canonicalAsrLookup(fixture, 1, TOKEN);
        assertEquals(new CallResponse("NOT_FOUND", null), calls.lookupAsr(original));
        assertEquals(0, asrReserved(fixture));
        assertEquals("RESERVED", calls.reserve(original).outcome());
        assertEquals("RESERVED", calls.lookupAsr(original).call().status());
        update(fixture, original.requestId(), "DISPATCHING", null, Map.of());
        assertEquals("DISPATCHING", calls.lookupAsr(original).call().status());
        update(fixture, original.requestId(), "UNKNOWN_OUTCOME", null, Map.of());
        assertNull(calls.lookupAsr(original).call().providerTaskId());
        assertEquals("UNKNOWN_OUTCOME", calls.lookupAsr(original).call().status());
        // Disk can fail after accepting the paid submission. The independently stored task ID must remain readable.
        update(fixture, original.requestId(), "SUBMITTED", "provider-task-lookup", Map.of());
        reclaim(fixture);
        assertCode("STALE_ATTEMPT", () -> calls.lookupAsr(original));
        var next = canonicalAsrLookup(fixture, 2, NEXT_TOKEN);
        var recovered = calls.lookupAsr(next);
        assertEquals("EXISTING", recovered.outcome());
        assertEquals("SUBMITTED", recovered.call().status());
        assertEquals("provider-task-lookup", recovered.call().providerTaskId());
        assertNull(recovered.call().responseKey());
        assertEquals(next.requestId(), recovered.call().requestId());
        assertEquals(1, asrReserved(fixture));
        calls.update(next.requestId(), new UpdateRequest(fixture.stageId(), 2, NEXT_TOKEN,
                "SUCCEEDED", recovered.call().providerTaskId(), Map.of("audio_ms", 60000)));
        assertEquals("SUCCEEDED", calls.lookupAsr(next).call().status());
        assertEquals(1, asrReserved(fixture));
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id = ?", Integer.class, fixture.jobId()));
    }

    @Test
    void asrLookupRejectsWrongOrExpiredIdentityAndCannotRecoverExistingSubtitles() throws Exception {
        Fixture asr = fixture("ASR", 2);
        var request = canonicalAsrLookup(asr, 1, TOKEN);
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.lookupAsr(new ReserveRequest(asr.stageId(), 1, TOKEN,
                request.requestId(), "b".repeat(64), request.operationKey(), request.modelId(), "ASR")));
        assertCode("MODEL_CONFIG_CONFLICT", () -> calls.lookupAsr(new ReserveRequest(asr.stageId(), 1, TOKEN,
                request.requestId(), request.inputHash(), request.operationKey(), "another-asr", "ASR")));
        assertCode("MODEL_KIND_CONFLICT", () -> calls.lookupAsr(new ReserveRequest(asr.stageId(), 1, TOKEN,
                request.requestId(), request.inputHash(), request.operationKey(), request.modelId(), "TEXT")));
        assertCode("MODEL_KIND_CONFLICT", () -> calls.lookupAsr(canonicalAsrLookup(fixture("SEGMENT", 2), 1, TOKEN)));
        assertCode("STALE_ATTEMPT", () -> calls.lookupAsr(canonicalAsrLookup(new Fixture(asr.jobId(), UUID.randomUUID().toString()), 1, TOKEN)));
        jdbc.update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id = ?", asr.stageId());
        assertCode("STALE_ATTEMPT", () -> calls.lookupAsr(request));

        Fixture uploaded = fixture("ASR", 2);
        jdbc.update("UPDATE analysis_job SET config_json=JSON_SET(config_json,'$.transcript_source','uploaded_srt_v1') WHERE id = ?", uploaded.jobId());
        assertCode("MODEL_CALL_FORBIDDEN", () -> calls.lookupAsr(canonicalAsrLookup(uploaded, 1, TOKEN)));
        Fixture reused = fixture("ASR", 2);
        jdbc.update("UPDATE analysis_job SET preparation_source_json=JSON_OBJECT('marker','fixture') WHERE id = ?", reused.jobId());
        assertCode("MODEL_CALL_FORBIDDEN", () -> calls.lookupAsr(canonicalAsrLookup(reused, 1, TOKEN)));
        assertEquals(0, asrReserved(uploaded));
        assertEquals(0, asrReserved(reused));
    }

    @Test
    void asrLookupHttpRequiresWorkerAuthenticationAndUses200ForNoDispatch() throws Exception {
        var request = canonicalAsrLookup(fixture("ASR", 2), 1, TOKEN);
        int port = Integer.parseInt(context.getEnvironment().getRequiredProperty("local.server.port"));
        URI endpoint = URI.create("http://127.0.0.1:" + port + "/internal/model-calls/asr-lookup");
        ObjectMapper mapper = context.getBean(ObjectMapper.class);
        String payload = mapper.writeValueAsString(request);
        try (HttpClient client = HttpClient.newHttpClient()) {
            var denied = client.send(HttpRequest.newBuilder(endpoint).header("Content-Type", "application/json")
                    .POST(HttpRequest.BodyPublishers.ofString(payload)).build(), HttpResponse.BodyHandlers.ofString());
            assertEquals(401, denied.statusCode());
            var absent = client.send(HttpRequest.newBuilder(endpoint).header("Content-Type", "application/json")
                    .header("X-Worker-Key", WORKER_KEY).POST(HttpRequest.BodyPublishers.ofString(payload)).build(), HttpResponse.BodyHandlers.ofString());
            assertEquals(200, absent.statusCode());
            assertEquals("NOT_FOUND", mapper.readTree(absent.body()).path("outcome").asText());
            assertTrue(mapper.readTree(absent.body()).path("call").isNull());
        }
    }

    @Test
    void chunkedAsrConfigFreezesOnlyAsrProtocolAndRequiresExplicitBudget() {
        var jobs = context.getBean(JobService.class);
        String video = uploadFixtureVideo();
        Map<String, Object> config = Map.of("asr_strategy", "fixed_15min_v1", "max_asr_submissions", 10);
        var request = new JobModels.CreateJobRequest(video, config, null);
        String key = UUID.randomUUID().toString();
        var chunked = jobs.create(request, key);
        jobIds.add(chunked.id());
        assertEquals(chunked.id(), jobs.create(request, key).id());
        assertEquals(10, chunked.budget().maxAsrSubmissions());
        assertEquals(List.of(31, 1, 1, 1), jdbc.queryForList(
                "SELECT required_worker_protocol FROM job_stage WHERE job_id=? ORDER BY stage_type", Integer.class, chunked.id()));
        assertCode("IDEMPOTENCY_CONFLICT", () -> jobs.create(new JobModels.CreateJobRequest(video, Map.of(), null), key));
        for (Map<String, Object> invalid : List.<Map<String, Object>>of(
                Map.of("asr_strategy", "fixed_15min_v1"),
                Map.of("asr_strategy", "fixed_15min_v1", "max_asr_submissions", 9),
                Map.of("asr_strategy", "fixed_15min_v1", "max_asr_submissions", 10, "analysis_mode", "commerce"),
                Map.of("asr_strategy", "unknown", "max_asr_submissions", 10))) {
            assertCode("INVALID_ARGUMENT", () -> jobs.create(new JobModels.CreateJobRequest(video, invalid, null), UUID.randomUUID().toString()));
        }
        String srt = "1\n00:00:00,000 --> 00:00:01,000\nTest.\n";
        assertCode("INVALID_ARGUMENT", () -> jobs.create(new JobModels.CreateJobRequest(video, config, srt), UUID.randomUUID().toString()));
    }

    @Test
    void chunkedAsrReplacementRequiresExplicitRetryAndOriginalConfirmedFailure() {
        var jobs = context.getBean(JobService.class);
        Fixture fixture = chunkedAsrFixture();
        var first = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-0-0-" + INPUT_HASH, INPUT_HASH);
        var prematureReplacement = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-0-1-" + INPUT_HASH, INPUT_HASH);
        assertEquals("NOT_FOUND", calls.lookupAsr(first).outcome());
        assertEquals("RESERVED", calls.reserve(first).outcome());
        update(fixture, first.requestId(), "DISPATCHING", null, Map.of());
        update(fixture, first.requestId(), "SUBMITTED", "cloud-chunk-1", Map.of());
        update(fixture, first.requestId(), "FAILED", "cloud-chunk-1", Map.of());
        assertCode("ASR_REPLACEMENT_NOT_ALLOWED", () -> calls.reserve(prematureReplacement));

        // A reclaimed lease without a user action may inspect the same task, but cannot replace it.
        reclaim(fixture);
        var automaticReplacement = canonicalAsrRequest(fixture, 2, NEXT_TOKEN, prematureReplacement.operationKey(), INPUT_HASH);
        assertCode("ASR_REPLACEMENT_NOT_ALLOWED", () -> calls.reserve(automaticReplacement));
        String secondInput = "b".repeat(64);
        var changedFirst = canonicalAsrRequest(fixture, 2, NEXT_TOKEN, "asr-chunk-0-0-" + secondInput, secondInput);
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.reserve(changedFirst));
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.lookupAsr(canonicalAsrLookup(fixture, 2, NEXT_TOKEN)));

        jobs.fail(fixture.stageId(), new JobModels.FailRequest(2, NEXT_TOKEN, "TASK_FAILED", false, null));
        jobs.retry(fixture.jobId());
        assertEquals(3, jdbc.queryForObject("SELECT asr_replacement_authorized_attempt FROM job_stage WHERE id=?", Integer.class, fixture.stageId()));
        jdbc.update("UPDATE job_stage SET status='RUNNING',attempt=3,run_token=?,lease_until=DATE_ADD(CURRENT_TIMESTAMP(6), INTERVAL 60 SECOND),hard_deadline_at=DATE_ADD(CURRENT_TIMESTAMP(6), INTERVAL 1800 SECOND) WHERE id=?", TOKEN, fixture.stageId());
        var wrongReplacement = canonicalAsrRequest(fixture, 3, TOKEN, "asr-chunk-0-1-" + secondInput, secondInput);
        assertCode("ASR_REPLACEMENT_NOT_ALLOWED", () -> calls.reserve(wrongReplacement));
        var replacement = canonicalAsrRequest(fixture, 3, TOKEN, prematureReplacement.operationKey(), INPUT_HASH);
        assertEquals("RESERVED", calls.reserve(replacement).outcome());
        assertEquals("EXISTING", calls.reserve(replacement).outcome());
        assertEquals("EXISTING", calls.lookupAsr(replacement).outcome());
        assertEquals(2, asrReserved(fixture));
    }

    @Test
    void chunkedAsrUsesOneSharedTenCallBudgetAndKeepsOutcomesForEachChunk() {
        Fixture fixture = chunkedAsrFixture();
        var missingSource = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-0-1-" + INPUT_HASH, INPUT_HASH);
        assertCode("ASR_REPLACEMENT_NOT_ALLOWED", () -> calls.reserve(missingSource));
        for (int chunk = 0; chunk < 10; chunk++) {
            var request = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-" + chunk + "-0-" + INPUT_HASH, INPUT_HASH);
            assertEquals("RESERVED", calls.reserve(request).outcome());
            assertEquals("EXISTING", calls.lookupAsr(request).outcome());
        }
        assertEquals(10, asrReserved(fixture));
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.reserve(canonicalAsrRequest(
                fixture, 1, TOKEN, "asr-chunk-10-0-" + INPUT_HASH, INPUT_HASH)));
        assertCode("MODEL_CALL_INPUT_CONFLICT", () -> calls.reserve(canonicalAsrRequest(
                fixture("ASR", 2), 1, TOKEN, "asr-chunk-0-0-" + INPUT_HASH, INPUT_HASH)));
    }

    @Test
    void chunkedAsrFencesExpiredWorkAndCannotRetroactivelyInventTaskIdentity() {
        Fixture fixture = chunkedAsrFixture();
        var original = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-0-0-" + INPUT_HASH, INPUT_HASH);
        var undispatched = canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-1-0-" + INPUT_HASH, INPUT_HASH);
        calls.reserve(original);
        calls.reserve(undispatched);
        update(fixture, original.requestId(), "DISPATCHING", null, Map.of());
        assertCode("MODEL_TASK_CONFLICT", () -> update(fixture, original.requestId(), "FAILED", "invented-task", Map.of()));
        update(fixture, original.requestId(), "FAILED", null, Map.of());
        assertCode("MODEL_TASK_CONFLICT", () -> update(fixture, original.requestId(), "FAILED", "invented-task", Map.of()));
        assertNull(calls.lookupAsr(original).call().providerTaskId());

        jdbc.update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6), INTERVAL 1 SECOND) WHERE id=?", fixture.stageId());
        assertCode("STALE_ATTEMPT", () -> calls.reserve(canonicalAsrRequest(fixture, 1, TOKEN, "asr-chunk-2-0-" + INPUT_HASH, INPUT_HASH)));
        assertCode("STALE_ATTEMPT", () -> update(fixture, undispatched.requestId(), "DISPATCHING", null, Map.of()));
        assertCode("STALE_ATTEMPT", () -> context.getBean(JobService.class).checkpoint(fixture.stageId(),
                new JobModels.CheckpointRequest(1, TOKEN, "expired-checkpoint.json", INPUT_HASH)));
        assertEquals(2, asrReserved(fixture));
    }

    @Test
    void usageAndProviderIdentityCannotBeOverwritten() {
        Fixture fixture = fixture("ASR", 2);
        calls.reserve(reserve(fixture, "identity", "asr-op", "ASR"));
        update(fixture, "identity", "DISPATCHING", null, Map.of());
        update(fixture, "identity", "SUBMITTED", "provider-original", Map.of("input_tokens", 5));
        assertCode("MODEL_TASK_CONFLICT", () -> update(fixture, "identity", "SUBMITTED", "provider-different", Map.of()));
        assertCode("MODEL_USAGE_CONFLICT", () -> update(fixture, "identity", "SUBMITTED", null, Map.of("input_tokens", 6)));
        assertCode("INVALID_MODEL_CALL", () -> update(fixture, "identity", "SUBMITTED", null, Map.of("input_tokens", 1.5)));
        assertCode("INVALID_MODEL_CALL", () -> update(fixture, "identity", "SUBMITTED", null, Map.of("input_tokens", -1)));
        var added = update(fixture, "identity", "SUCCEEDED", null, Map.of("audio_ms", 1000));
        assertEquals(5L, added.call().usage().get("input_tokens"));
        assertEquals(1000L, added.call().usage().get("audio_ms"));
        assertEquals("ALREADY_APPLIED", update(fixture, "identity", "SUCCEEDED", null, Map.of()).outcome());
    }

    @Test
    void dispatchMetadataOrANewAttemptCannotObtainAnotherNetworkGrant() {
        Fixture fixture = fixture("SEGMENT", 2);
        calls.reserve(reserve(fixture, "one-network-grant", "op", "TEXT"));
        assertEquals("UPDATED", update(fixture, "one-network-grant", "DISPATCHING", null, Map.of()).outcome());
        assertCode("INVALID_MODEL_CALL", () -> update(fixture, "one-network-grant", "DISPATCHING", null, Map.of("input_tokens", 0)));
        assertCode("INVALID_MODEL_CALL", () -> update(fixture, "one-network-grant", "DISPATCHING", "invented-task", Map.of()));
        reclaim(fixture);
        var replay = new UpdateRequest(fixture.stageId(), 2, NEXT_TOKEN, "DISPATCHING", null, Map.of());
        assertEquals("ALREADY_APPLIED", calls.update("one-network-grant", replay).outcome());
        assertEquals(1, jdbc.queryForObject("SELECT dispatch_attempt FROM model_call WHERE request_id = 'one-network-grant'", Integer.class));
        assertEquals(1, reserved(fixture));
    }

    @Test
    void stageAndModelMustMatchImmutableConfiguration() {
        Fixture fixture = fixture("SEGMENT", 2);
        assertCode("MODEL_KIND_CONFLICT", () -> calls.reserve(reserve(fixture, "bad-kind", "op", "ASR")));
        var badModel = new ReserveRequest(fixture.stageId(), 1, TOKEN, "bad-model", INPUT_HASH, "op", "another-model", "TEXT");
        assertCode("MODEL_CONFIG_CONFLICT", () -> calls.reserve(badModel));
        assertEquals(0, reserved(fixture));
    }

    @Test
    void providerResponseBytesAreCheckedBeforeSettlementAndRemainRecoverableAcrossAttempts() throws Exception {
        Fixture fixture = fixture("SEGMENT", 2);
        String requestId = "response-" + UUID.randomUUID();
        calls.reserve(reserve(fixture, requestId, "response-op", "TEXT"));
        update(fixture, requestId, "DISPATCHING", null, Map.of());
        String key = "jobs/" + fixture.jobId() + "/stages/" + fixture.stageId()
                + "/attempts/1/" + TOKEN + "/provider-responses/" + requestId + ".json";
        var missing = new UpdateRequest(fixture.stageId(), 1, TOKEN, "SUCCEEDED", null, Map.of(), key, INPUT_HASH);
        assertCode("ARTIFACT_NOT_FOUND", () -> calls.update(requestId, missing));
        assertEquals("DISPATCHING", jdbc.queryForObject("SELECT status FROM model_call WHERE request_id=?", String.class, requestId));
        assertNull(jdbc.queryForObject("SELECT response_key FROM model_call WHERE request_id=?", String.class, requestId));

        // This intentionally opaque binary body proves byte integrity only.
        byte[] raw = new byte[] {0, -1, 7, 31};
        Path response = storageRoot.resolve(key);
        Files.createDirectories(response.getParent());
        Files.write(response, raw);
        String digest = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw));
        var corrupt = new UpdateRequest(fixture.stageId(), 1, TOKEN, "SUCCEEDED", null, Map.of(), key, INPUT_HASH);
        assertCode("ARTIFACT_HASH_MISMATCH", () -> calls.update(requestId, corrupt));
        String otherAttempt = key.replace("/attempts/1/", "/attempts/2/");
        var misplaced = new UpdateRequest(fixture.stageId(), 1, TOKEN, "SUCCEEDED", null, Map.of(), otherAttempt, digest);
        assertCode("INVALID_RESPONSE_REFERENCE", () -> calls.update(requestId, misplaced));

        var valid = new UpdateRequest(fixture.stageId(), 1, TOKEN, "SUCCEEDED", null, Map.of("input_tokens", 2), key, digest);
        assertEquals("UPDATED", calls.update(requestId, valid).outcome());
        reclaim(fixture);
        var resumed = new ReserveRequest(fixture.stageId(), 2, NEXT_TOKEN, requestId, INPUT_HASH, "response-op", "qwen-plus", "TEXT");
        var saved = calls.reserve(resumed);
        assertEquals("EXISTING", saved.outcome());
        assertEquals(key, saved.call().responseKey());
        assertEquals(digest, saved.call().responseHash());
        assertEquals(1, reserved(fixture));
        assertEquals("ALREADY_APPLIED", calls.update(requestId, valid).outcome());
    }

    private Fixture fixture(String stageType, int textLimit) {
        String video = uploadFixtureVideo();
        String jobId = UUID.randomUUID().toString();
        String stageId = UUID.randomUUID().toString();
        jdbc.update("INSERT INTO analysis_job (id,video_id,generation,idempotency_key,request_hash,config_hash,config_json,status,max_text_calls,max_asr_submissions) VALUES (?, ?, 1, ?, ?, ?, ?, 'RUNNING', ?, 1)",
                jobId, video, UUID.randomUUID().toString(), INPUT_HASH, INPUT_HASH,
                "{\"asr_model\":\"paraformer-v2\",\"text_model\":\"qwen-plus\",\"visual_provider\":\"ocr\"}", textLimit);
        jobIds.add(jobId);
        jdbc.update("INSERT INTO job_stage (id,job_id,stage_type,status,attempt,run_token,worker_id,lease_until,hard_deadline_at,input_hash) VALUES (?, ?, ?, 'RUNNING', 1, ?, 'budget-tests', DATE_ADD(CURRENT_TIMESTAMP(6), INTERVAL 60 SECOND), DATE_ADD(CURRENT_TIMESTAMP(6), INTERVAL 1800 SECOND), ?)",
                stageId, jobId, stageType, TOKEN, INPUT_HASH);
        return new Fixture(jobId, stageId);
    }

    private String uploadFixtureVideo() {
        byte[] header = ByteBuffer.allocate(32).putInt(24).put("ftypisom".getBytes(StandardCharsets.US_ASCII))
                .putInt(0).put("isomiso2".getBytes(StandardCharsets.US_ASCII)).putInt(8)
                .put("free".getBytes(StandardCharsets.US_ASCII)).array();
        var asset = context.getBean(VideoService.class).upload(new MockMultipartFile("file", "synthetic.mp4", "video/mp4", header));
        videoIds.add(asset.id());
        return asset.id();
    }

    private Fixture chunkedAsrFixture() {
        Fixture fixture = fixture("ASR", 2);
        jdbc.update("UPDATE job_stage SET required_worker_protocol=31,owner_id=? WHERE id=?", fixture.jobId(), fixture.stageId());
        jdbc.update("UPDATE analysis_job SET config_json=JSON_SET(config_json,'$.asr_strategy','fixed_15min_v1'), max_asr_submissions=10 WHERE id=?", fixture.jobId());
        return fixture;
    }

    private ReserveRequest reserve(Fixture fixture, String id, String operation, String kind) {
        return new ReserveRequest(fixture.stageId(), 1, TOKEN, id, INPUT_HASH, operation, "ASR".equals(kind) ? "paraformer-v2" : "qwen-plus", kind);
    }
    private static ReserveRequest canonicalAsrLookup(Fixture fixture, int attempt, String token) {
        return canonicalAsrRequest(fixture, attempt, token, "asr-" + INPUT_HASH, INPUT_HASH);
    }

    private static ReserveRequest canonicalAsrRequest(Fixture fixture, int attempt, String token, String operation, String inputHash) {
        try {
            String requestId = HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256")
                    .digest((fixture.stageId() + ":" + operation).getBytes(StandardCharsets.UTF_8)));
            return new ReserveRequest(fixture.stageId(), attempt, token, requestId, inputHash, operation, "paraformer-v2", "ASR");
        } catch (NoSuchAlgorithmException failure) {
            throw new AssertionError(failure);
        }
    }
    private CallResponse update(Fixture fixture, String id, String state, String taskId, Map<String, Object> usage) {
        return calls.update(id, new UpdateRequest(fixture.stageId(), 1, TOKEN, state, taskId, usage));
    }
    private int reserved(Fixture fixture) {
        return jdbc.queryForObject("SELECT text_calls_reserved FROM analysis_job WHERE id = ?", Integer.class, fixture.jobId());
    }
    private int asrReserved(Fixture fixture) {
        return jdbc.queryForObject("SELECT asr_calls_reserved FROM analysis_job WHERE id = ?", Integer.class, fixture.jobId());
    }
    private String reserveOutcome(ReserveRequest request) {
        return reserveOutcome(calls, request);
    }
    private String reserveOutcome(ModelCallService service, ReserveRequest request) {
        try { return service.reserve(request).outcome(); }
        catch (VideoApiException failure) { return failure.getCode(); }
    }

    private ModelCallService serviceWithOverlappingIdReads(Set<String> requestIds, boolean expectExisting) {
        CountDownLatch bothReads = new CountDownLatch(2);
        Set<String> observed = ConcurrentHashMap.newKeySet();
        JdbcTemplate overlapping = new JdbcTemplate(jdbc.getDataSource()) {
            @Override
            public <T> List<T> query(String sql, RowMapper<T> mapper, Object... arguments) {
                List<T> rows = super.query(sql, mapper, arguments);
                if (sql.equals("SELECT * FROM model_call WHERE request_id = ? FOR UPDATE")
                        && arguments.length == 1 && requestIds.contains(arguments[0])
                        && expectExisting == !rows.isEmpty() && observed.add((String) arguments[0])) {
                    // Pause only after the real database read has acquired its locks.
                    // Both transactions must overlap to exercise gap locks and cross-job cycles.
                    bothReads.countDown();
                    try {
                        if (!bothReads.await(10, TimeUnit.SECONDS)) {
                            throw new IllegalStateException("Both model-call transactions did not reach their locked ID read");
                        }
                    } catch (InterruptedException failure) {
                        Thread.currentThread().interrupt();
                        throw new IllegalStateException("Interrupted while overlapping model-call transactions", failure);
                    }
                }
                return rows;
            }
        };
        return new ModelCallService(overlapping, context.getBean(PlatformTransactionManager.class),
                context.getBean(JobService.class), context.getBean(ObjectMapper.class), context.getBean(ArtifactVerifier.class));
    }
    private void reclaim(Fixture fixture) {
        jdbc.update("UPDATE job_stage SET attempt = 2, run_token = ? WHERE id = ?", NEXT_TOKEN, fixture.stageId());
    }
    private static void assertCode(String code, Runnable action) {
        RuntimeException exception = assertThrows(RuntimeException.class, action::run);
        String actual = exception instanceof VideoApiException video ? video.getCode()
                : exception instanceof JobException job ? job.getCode() : exception.getClass().getSimpleName();
        assertEquals(code, actual);
    }
}
