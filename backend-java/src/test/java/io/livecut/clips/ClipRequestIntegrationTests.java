package io.livecut.clips;

import static org.junit.jupiter.api.Assertions.*;
import static io.livecut.clips.ClipPlanValidator.JSON;
import java.net.URI;
import java.net.http.*;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.concurrent.CompletableFuture;
import java.util.zip.ZipFile;
import io.livecut.LivecutBackendApplication;
import io.livecut.exports.ExportService;
import io.livecut.exports.ExportVideoDeliveryService;
import io.livecut.agent.AgentService;
import io.livecut.agent.AgentModels;
import io.livecut.jobs.*;
import io.livecut.jobs.JobModels.*;
import io.livecut.jobs.ModelCallModels.*;
import io.livecut.video.VideoService;
import io.livecut.video.VideoApiException;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.mock.web.MockMultipartFile;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;

/** Real MySQL and HTTP with explicitly synthetic media/model artifacts. */
@EnabledIfEnvironmentVariable(named="LIVECUT_DB_URL",matches="jdbc:mysql:.*")
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class ClipRequestIntegrationTests {
    @TempDir static Path root;
    private static final String KEY="intent-test-only-worker-key";
    private ConfigurableApplicationContext app;private JdbcTemplate jdbc;private JobService jobs;private ClipRequestService clips;private ExportService exports;private ModelCallService calls;
    private URI base;private final HttpClient http=HttpClient.newHttpClient();
    private final List<String> ownJobs=new ArrayList<>(),ownVideos=new ArrayList<>();
    private final List<String> ownWorkers=new ArrayList<>();
    private record Fixture(String job,String video,String hash,JsonNode utterances) {}
    @BeforeAll void start(){assertTrue(System.getenv("LIVECUT_DB_URL").matches("jdbc:mysql://[^/]+/livecut_test(?:_topics)?(?:\\?.*)?"));startContext();}
    private void startContext(String... overrides) {
        String font = System.getenv("LIVECUT_CAPTION_FONT_PATH");
        if (font == null || font.isBlank()) {
            font = Path.of("../data/fonts/noto-sans-cjk-sc-2.004/NotoSansCJKsc-Regular.otf").toAbsolutePath().normalize().toString();
        }
        var args = new ArrayList<>(List.of("--server.port=0", "--server.address=127.0.0.1", "--livecut.storage.root=" + root,
            "--livecut.captions.render-font-path=" + font, "--livecut.worker.api-key=" + KEY,
            "--livecut.workers.require-registration=false", "--livecut.jobs.scan-enabled=false", "--livecut.jobs.retry-delay-seconds=0",
            "--livecut.uploads.scan-enabled=false", "--livecut.events.scan-enabled=false", "--spring.main.banner-mode=off", "--logging.level.root=WARN"));
        Collections.addAll(args, overrides);
        app = new SpringApplicationBuilder(LivecutBackendApplication.class).run(args.toArray(String[]::new));
        jdbc = app.getBean(JdbcTemplate.class);
        jobs = app.getBean(JobService.class);
        clips = app.getBean(ClipRequestService.class);
        exports = app.getBean(ExportService.class);
        calls = app.getBean(ModelCallService.class);
        base = URI.create("http://127.0.0.1:" + app.getEnvironment().getRequiredProperty("local.server.port"));
    }
    @AfterEach void cleanup(){for(String id:ownWorkers){jdbc.update("DELETE FROM worker_instance WHERE worker_id=?",id);jdbc.update("DELETE FROM worker_session_history WHERE worker_id=?",id);}ownWorkers.clear();for(String id:ownJobs)jdbc.update("DELETE FROM analysis_job WHERE id=?",id);for(String id:ownVideos)jdbc.update("DELETE FROM video_asset WHERE id=?",id);ownJobs.clear();ownVideos.clear();}
    @AfterAll void stop(){if(app!=null)app.close();}

    @Test void indexedRoughCutRequiresAnExplicitBriefAndACompatibleWorkerAndPreservesReceipts() throws Exception {
        var source = fixture();
        var input = JSON.createObjectNode().put("video_id", source.video());
        var config = input.putObject("config").put("analysis_mode", "topics").put("visual_provider", "none")
                .put("topic_strategy", "transcript_index_v1").put("max_text_calls", 0);
        String key = "index-" + UUID.randomUUID(), path = "/api/jobs/with-rough-cut";
        assertEquals(400, send("POST", "/api/jobs", input, key, false).statusCode());
        input.putObject("rough_cut").put("instruction", "保留两个结论").put("max_text_calls", 2);
        input.put("subtitle_srt", "1\n00:00:00,000 --> 00:00:01,000\nSynthetic cue\n");
        config.put("max_text_calls", 1);
        assertEquals(400, send("POST", path, input, key, false).statusCode());
        config.put("max_text_calls", 0).put("visual_provider", "ocr");
        assertEquals(400, send("POST", path, input, key, false).statusCode());
        config.put("visual_provider", "none");
        assertEquals("QUICK_CUT_UNAVAILABLE", responseJson(send("POST", path, input, key, false),409).path("error_code").asText());
        String worker = "index-worker-" + UUID.randomUUID();
        ownWorkers.add(worker);
        app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker, UUID.randomUUID().toString(),
                List.of("SEGMENT","TIMELINE"), 1, null, List.of(1,34,37,38)));
        assertEquals(37, app.getBean(WorkerCapacityService.class).indexedCutProtocol());
        var created = responseJson(send("POST", path, input, key, false), 201);
        String job = created.path("id").asText();
        ownJobs.add(job);
        assertEquals("transcript_index_v1", created.at("/config/topic_strategy").asText());
        assertEquals(0, created.at("/budget/max_text_calls").intValue());
        assertEquals(List.of(12,13,38,38), jdbc.queryForList(
                "SELECT required_worker_protocol FROM job_stage WHERE job_id=? ORDER BY required_worker_protocol", Integer.class, job));
        jdbc.update("UPDATE worker_instance SET accepting=FALSE WHERE worker_id=?",worker);
        var capacity = app.getBean(WorkerCapacityService.class);
        assertEquals(0, capacity.indexedCutProtocol());
        String current = "editorial-worker-" + UUID.randomUUID();
        ownWorkers.add(current);
        capacity.register(new WorkerModels.Registration(current, UUID.randomUUID().toString(),
                List.of("SEGMENT","TIMELINE"), 1, null, List.of(1,34,37,38,39)));
        assertEquals(39, capacity.indexedCutProtocol());
        String newest = "demonstration-worker-" + UUID.randomUUID();
        ownWorkers.add(newest);
        capacity.register(new WorkerModels.Registration(newest, UUID.randomUUID().toString(),
                List.of("SEGMENT","TIMELINE"), 1, null, List.of(1,34,37,38,39,40)));
        assertEquals(40, capacity.indexedCutProtocol());
        var capability = send("GET", "/api/clip-capabilities/whole-video-rough-cut-demonstration", null, null, false);
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_demonstration_supported",true,"worker_protocol",40)),
                responseJson(capability, 200));
        jdbc.update("UPDATE worker_instance SET accepting=FALSE WHERE worker_id=?",newest);
        assertEquals(39, capacity.indexedCutProtocol());
        jdbc.update("UPDATE worker_instance SET accepting=FALSE WHERE worker_id=?",current);
        assertEquals(job, responseJson(send("POST", path, input, key, false), 201).path("id").asText());
        config.remove("topic_strategy");
        assertEquals(409, send("POST", path, input, key, false).statusCode());
    }

    @Test void oneSubmissionCreatesAnAnalysisAndAnExactDurableReservation() throws Exception {
        var source = fixture();
        String path = "/api/jobs/with-rough-cut";
        String key = "analysis-with-rough-cut-" + UUID.randomUUID();
        String receipt = "/api/jobs/submissions/" + key;
        var analysis = JSON.createObjectNode().put("video_id", source.video());
        analysis.putObject("config").put("analysis_mode", "topics").put("visual_provider", "none");
        analysis.put("subtitle_srt", "1\n00:00:00,000 --> 00:00:01,000\nSynthetic cue\n");
        var input = analysis.deepCopy();
        input.putObject("rough_cut").put("instruction", "保留原片里完整的缓存解释").put("max_text_calls", 2);

        var a = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> send("POST", path, input, key, false)));
        var b = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> send("POST", path, input, key, false)));
        var created = responseJson(a.get(), 201);
        String job = created.path("id").asText();
        ownJobs.add(job);
        assertEquals(job, responseJson(b.get(), 201).path("id").asText());
        assertEquals("QUEUED", created.path("status").asText());
        assertEquals(2, created.path("generation").intValue());
        assertEquals(0, created.at("/budget/max_asr_submissions").intValue());
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM analysis_subtitle_input WHERE job_id=?", Integer.class, job));
        assertEquals(job, responseJson(send("GET", receipt, null, null, false), 200).path("id").asText());

        var response = send("GET", receipt + "/rough-cut", null, null, false);
        assertEquals("no-store", response.headers().firstValue("Cache-Control").orElseThrow());
        var reserved = responseJson(response, 200).path("request");
        assertEquals(job, reserved.path("job_id").asText());
        assertEquals(source.video(), reserved.path("video_id").asText());
        assertEquals(source.hash(), reserved.path("video_sha256").asText());
        assertEquals(2, reserved.path("generation").intValue());
        assertEquals(input.at("/rough_cut/instruction"), reserved.path("instruction"));
        assertEquals(2, reserved.path("max_text_calls").intValue());
        assertEquals("WAITING", reserved.path("status").asText());
        assertNoDeferredExecution(new Fixture(job, source.video(), source.hash(), source.utterances()));
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM deferred_rough_cut WHERE job_id=?", Integer.class, job));
        assertDeferredError(send("POST", "/api/jobs", analysis, key, false), 409, "IDEMPOTENCY_CONFLICT");
        var changed = input.deepCopy();
        ((ObjectNode) changed.path("rough_cut")).put("max_text_calls", 3);
        assertDeferredError(send("POST", path, changed, key, false), 409, "IDEMPOTENCY_CONFLICT");
        ((ObjectNode) changed.path("rough_cut")).put("max_text_calls", 2).put("instruction", "不同的剪辑要求");
        assertDeferredError(send("POST", path, changed, key, false), 409, "IDEMPOTENCY_CONFLICT");

        String active = "/api/jobs/" + job + "/deferred-rough-cut";
        var cancelled = responseJson(send("POST", active + "/" + reserved.path("id").asText() + "/cancel",
                null, null, false), 200);
        var next = deferredInput(source).put("generation", 2).put("instruction", "另一个要求");
        var newReservation = responseJson(send("POST", active, next, UUID.randomUUID().toString(), false), 200);
        assertNotEquals(reserved.path("id"), newReservation.path("id"));
        assertEquals(cancelled, responseJson(send("GET", receipt + "/rough-cut", null, null, false), 200).path("request"));
        assertEquals(job, responseJson(send("POST", path, input, key, false), 201).path("id").asText());
        assertEquals(newReservation, responseJson(send("GET", active, null, null, false), 200).path("request"));
    }

    @Test void invalidInitialReservationLeavesNoAnalysisAndOrdinaryReceiptStaysOrdinary() throws Exception {
        var source = fixture();
        String path = "/api/jobs/with-rough-cut";
        String key = "analysis-only-" + UUID.randomUUID();
        String receipt = "/api/jobs/submissions/" + key;
        var input = JSON.createObjectNode().put("video_id", source.video());
        var config = input.putObject("config").put("analysis_mode", "topics").put("visual_provider", "none");
        assertDeferredError(send("POST", path, input, key, false), 400, "INVALID_DEFERRED_ROUGH_CUT");
        var request = input.putObject("rough_cut").put("instruction", "Extract one explanation").put("max_text_calls", 1);
        assertDeferredError(send("POST", path, input, key, false), 400, "INVALID_CLIP_REQUEST");
        request.put("max_text_calls", 2);
        config.put("analysis_mode", "commerce");
        assertDeferredError(send("POST", path, input, key, false), 409, "DEFERRED_ROUGH_CUT_SCOPE_CHANGED");
        assertDeferredError(send("GET", receipt, null, null, false), 404, "JOB_SUBMISSION_NOT_FOUND");
        assertDeferredError(send("GET", receipt + "/rough-cut", null, null, false), 404, "JOB_SUBMISSION_NOT_FOUND");
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM analysis_job WHERE video_id=?", Integer.class, source.video()));

        config.put("analysis_mode", "topics");
        var analysis = input.deepCopy();
        analysis.remove("rough_cut");
        var created = responseJson(send("POST", "/api/jobs", analysis, key, false), 201);
        String job = created.path("id").asText();
        ownJobs.add(job);
        assertDeferredError(send("POST", path, input, key, false), 409, "IDEMPOTENCY_CONFLICT");
        var later = deferredInput(source).put("generation", created.path("generation").intValue());
        responseJson(send("POST", "/api/jobs/" + job + "/deferred-rough-cut", later, UUID.randomUUID().toString(), false), 200);
        assertTrue(responseJson(send("GET", receipt + "/rough-cut", null, null, false), 200).path("request").isNull());
    }

    @Test void videoRoughCutReturnFindsTheLatestBoundReservationWithoutStartingWork() throws Exception {
        var source = fixture();
        var other = fixture();
        var oldReservation = responseJson(send("POST", deferredPath(source), deferredInput(source),
            UUID.randomUUID().toString(), false), 200);
        var input = JSON.createObjectNode().put("video_id", source.video());
        input.putObject("config").put("analysis_mode", "topics").put("visual_provider", "none");
        var newAnalysis = responseJson(send("POST", "/api/jobs", input, UUID.randomUUID().toString(), false), 201);
        var newer = new Fixture(newAnalysis.path("id").asText(), source.video(), source.hash(), source.utterances());
        ownJobs.add(newer.job());
        var unchangedOlderAnalysis = jobs.get(source.job());
        var unchangedNewerAnalysis = jobs.get(newer.job());
        var unchangedResponse = send("GET", videoDeferredPath(source.video()), null, null, false);
        assertEquals("no-store", unchangedResponse.headers().firstValue("Cache-Control").orElseThrow());
        var unchanged = responseJson(unchangedResponse, 200);
        assertEquals(oldReservation, unchanged.path("request"));
        assertEquals("REVIEW_READY", unchanged.path("analysis_status").asText());
        assertEquals(unchangedOlderAnalysis, jobs.get(source.job()));
        assertEquals(unchangedNewerAnalysis, jobs.get(newer.job()));
        assertNoDeferredExecution(source);
        assertNoDeferredExecution(newer);
        var empty = videoDeferredRequest(other);
        assertTrue(empty.path("request").isNull());
        assertTrue(empty.path("analysis_status").isNull());
        assertDeferredError(send("GET", videoDeferredPath(UUID.randomUUID().toString()), null, null, false),
            404, "VIDEO_NOT_FOUND");
        assertDeferredError(send("GET", videoDeferredPath("invalid-id"), null, null, false),
            400, "INVALID_VIDEO_ID");

        String olderCancel = deferredPath(source) + "/" + oldReservation.path("id").asText() + "/cancel";
        responseJson(send("POST", olderCancel, null, null, false), 200);
        assertEquals(empty, videoDeferredRequest(source));
        var newReservation = responseJson(send("POST", deferredPath(newer),
            deferredInput(newer).put("generation", newAnalysis.path("generation").intValue()),
            UUID.randomUUID().toString(), false), 200);
        var olderReplacement = responseJson(send("POST", deferredPath(source), deferredInput(source),
            UUID.randomUUID().toString(), false), 200);
        var latest = videoDeferredRequest(source);
        assertEquals(newReservation, latest.path("request"));
        assertEquals("QUEUED", latest.path("analysis_status").asText());

        String newerCancel = deferredPath(newer) + "/" + newReservation.path("id").asText() + "/cancel";
        responseJson(send("POST", newerCancel, null, null, false), 200);
        assertEquals(olderReplacement, videoDeferredRequest(source).path("request"));
        jdbc.update("UPDATE deferred_rough_cut SET video_sha256=? WHERE id=?", "0".repeat(64),
            olderReplacement.path("id").asText());
        assertEquals(empty, videoDeferredRequest(source));
    }

    @Test void deferredRoughCutSurvivesRestartAndDispatchesOneBoundedRequestAfterTimelineCompletes() throws Exception {
        var source = fixture();
        var timeline = pauseTimelineBeforeCompletion(source);
        String path = deferredPath(source);
        String key = UUID.randomUUID().toString();
        var input = deferredInput(source);
        var runningAnalysis = jobs.get(source.job());
        assertTrue(deferredRequest(source).isNull());

        var queued = responseJson(send("POST", path, input, key, false), 200);
        assertEquals("WAITING", queued.path("status").asText());
        assertEquals(source.job(), queued.path("job_id").asText());
        assertEquals(source.video(), queued.path("video_id").asText());
        assertEquals(source.hash(), queued.path("video_sha256").asText());
        assertEquals(1, queued.path("generation").asInt());
        assertEquals(input.path("instruction"), queued.path("instruction"));
        assertEquals(input.path("max_text_calls"), queued.path("max_text_calls"));
        assertTrue(queued.path("clip_request_id").isNull());
        assertEquals(0, deferredDispatcher().dispatchReady());
        assertEquals(runningAnalysis, jobs.get(source.job()));
        assertNoDeferredExecution(source);

        app.close();
        startContext();
        assertEquals(queued, deferredRequest(source));
        assertEquals(0, deferredDispatcher().dispatchReady());
        assertNoDeferredExecution(source);

        var completion = responseJson(send("POST", "/internal/stages/" + timeline.stageId() + "/complete",
            timeline.request(), null, true), 200);
        assertEquals("ACCEPTED", completion.path("outcome").asText());
        assertEquals("REVIEW_READY", jobs.get(source.job()).status());
        var dispatcher = deferredDispatcher();
        var firstScan = CompletableFuture.supplyAsync(dispatcher::dispatchReady);
        var secondScan = CompletableFuture.supplyAsync(dispatcher::dispatchReady);
        assertEquals(1, firstScan.get() + secondScan.get());

        var submitted = deferredRequest(source);
        assertEquals(queued.path("id"), submitted.path("id"));
        assertEquals("SUBMITTED", submitted.path("status").asText());
        var videoReservation = videoDeferredRequest(source);
        assertEquals(submitted, videoReservation.path("request"));
        assertEquals("REVIEW_READY", videoReservation.path("analysis_status").asText());
        String requestId = submitted.path("clip_request_id").asText();
        assertFalse(requestId.isBlank());
        var request = responseJson(send("GET", "/api/clip-requests/" + requestId, null, null, false), 200);
        assertEquals(source.job(), request.path("job_id").asText());
        assertEquals(source.video(), request.path("video_id").asText());
        assertEquals(source.hash(), request.at("/source/video_sha256").asText());
        assertEquals(source.utterances(), request.path("utterances"));
        assertEquals(input.path("instruction"), request.path("instruction"));
        assertEquals("whole_video_rough_cut_v1", request.path("output_policy").asText());
        assertEquals("QUEUED", request.path("status").asText());
        assertEquals(input.path("max_text_calls"), request.at("/budget/max_text_calls"));
        assertEquals(0, request.at("/budget/text_calls_reserved").asInt());
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id=?", Integer.class, source.job()));
        assertEquals(1, jdbc.queryForObject("SELECT COUNT(*) FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=?",
            Integer.class, requestId));
        assertEquals(0, deferredModelCalls(source));
        assertEquals(0, deferredDispatcher().dispatchReady());
        assertEquals(submitted, responseJson(send("POST", path, input, key, false), 200));
        assertDeferredError(send("POST", path, input, UUID.randomUUID().toString(), false), 409, "DEFERRED_ROUGH_CUT_ACTIVE");
    }

    @Test void deferredRoughCutSerializesConcurrentSubmissionsAndChecksSourceBeforeReserving() throws Exception {
        var source = fixture();
        pauseTimelineBeforeCompletion(source);
        String path = deferredPath(source);
        var input = deferredInput(source);
        assertDeferredError(send("POST", path, input, "not-a-uuid", false), 400, "INVALID_DEFERRED_ROUGH_CUT");
        assertDeferredError(send("POST", path, input, null, false), 400, "INVALID_DEFERRED_ROUGH_CUT");
        for (int budget : new int[]{1, 25}) {
            assertEquals(400, send("POST", path, input.deepCopy().put("max_text_calls", budget), UUID.randomUUID().toString(), false).statusCode());
        }
        for (var wrong : List.of(input.deepCopy().put("generation", 2),
            input.deepCopy().put("video_id", UUID.randomUUID().toString()),
            input.deepCopy().put("video_sha256", "f".repeat(64)))) {
            assertDeferredError(send("POST", path, wrong, UUID.randomUUID().toString(), false), 409, "DEFERRED_ROUGH_CUT_SCOPE_CHANGED");
        }
        assertTrue(deferredRequest(source).isNull());

        String key = UUID.randomUUID().toString();
        var first = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> send("POST", path, input, key, false)));
        var sameKey = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> send("POST", path, input, key, false)));
        var queued = responseJson(first.get(), 200);
        assertEquals("WAITING", queued.path("status").asText());
        assertEquals(queued, responseJson(sameKey.get(), 200));
        assertEquals(queued, deferredRequest(source));
        assertDeferredError(send("POST", path, input.deepCopy().put("max_text_calls", 4), key, false),
            409, "DEFERRED_ROUGH_CUT_IDEMPOTENCY_CONFLICT");

        var other = fixture();
        pauseTimelineBeforeCompletion(other);
        String otherPath = deferredPath(other);
        var otherInput = deferredInput(other);
        var differentKeys = List.of(UUID.randomUUID().toString(), UUID.randomUUID().toString());
        var contenders = differentKeys.stream().map(contender -> CompletableFuture.supplyAsync(
            () -> assertDoesNotThrow(() -> send("POST", otherPath, otherInput, contender, false)))).toList();
        var responses = List.of(contenders.getFirst().get(), contenders.getLast().get());
        assertEquals(List.of(200, 409), responses.stream().map(HttpResponse::statusCode).sorted().toList());
        for (var response : responses) {
            if (response.statusCode() == 200) assertEquals(deferredRequest(other), responseJson(response, 200));
            else assertDeferredError(response, 409, "DEFERRED_ROUGH_CUT_ACTIVE");
        }
        assertNoDeferredExecution(source);
        assertNoDeferredExecution(other);
    }

    @Test void deferredRoughCutRunsOnItsSchedulerWhenAnalysisFinishesBeforeTheReservation() throws Exception {
        app.close();
        try {
            startContext("--livecut.deferred-rough-cut.scan-enabled=true", "--livecut.deferred-rough-cut.scan-delay-ms=100");
            var source = fixture();
            assertEquals("REVIEW_READY", jobs.get(source.job()).status());
            var queued = responseJson(send("POST", deferredPath(source), deferredInput(source), UUID.randomUUID().toString(), false), 200);
            assertEquals("WAITING", queued.path("status").asText());

            long deadline = System.nanoTime() + java.time.Duration.ofSeconds(10).toNanos();
            var published = deferredRequest(source);
            while ("WAITING".equals(published.path("status").asText()) && System.nanoTime() < deadline) {
                Thread.sleep(25);
                published = deferredRequest(source);
            }
            assertEquals("SUBMITTED", published.path("status").asText(), published::toString);
            assertEquals(queued.path("id"), published.path("id"));
            assertEquals(source.utterances(), clips.get(published.path("clip_request_id").asText()).utterances());
            assertEquals(0, deferredModelCalls(source));
        } finally {
            app.close();
            startContext();
        }
    }

    @Test void deferredRoughCutCancellationIsIdempotentAndDoesNotCancelAReplacement() throws Exception {
        var source = fixture();
        var timeline = pauseTimelineBeforeCompletion(source);
        String path = deferredPath(source);
        var input = deferredInput(source);
        String originalKey = UUID.randomUUID().toString();
        var queued = responseJson(send("POST", path, input, originalKey, false), 200);
        String cancel = path + "/" + queued.path("id").asText() + "/cancel";
        var cancelled = responseJson(send("POST", cancel, null, null, false), 200);
        assertEquals("CANCELLED", cancelled.path("status").asText());
        assertEquals(cancelled, deferredRequest(source));
        assertEquals("RUNNING", jobs.get(source.job()).status());
        var replacementInput = input.deepCopy().put("instruction", "只剪出缓存失效的解释").put("max_text_calls", 2);
        var replacement = responseJson(send("POST", path, replacementInput, UUID.randomUUID().toString(), false), 200);
        assertNotEquals(queued.path("id"), replacement.path("id"));
        assertEquals(cancelled, responseJson(send("POST", cancel, null, null, false), 200));
        assertEquals(cancelled, responseJson(send("POST", path, input, originalKey, false), 200));
        assertEquals(replacement, deferredRequest(source));
        assertNoDeferredExecution(source);

        responseJson(send("POST", "/internal/stages/" + timeline.stageId() + "/complete", timeline.request(), null, true), 200);
        assertEquals(1, deferredDispatcher().dispatchReady());
        var submitted = deferredRequest(source);
        assertEquals(replacement.path("id"), submitted.path("id"));
        assertEquals("SUBMITTED", submitted.path("status").asText());
        assertEquals(replacementInput.path("instruction").asText(), clips.get(submitted.path("clip_request_id").asText()).instruction());
        assertDeferredError(send("POST", path + "/" + replacement.path("id").asText() + "/cancel", null, null, false),
            409, "DEFERRED_ROUGH_CUT_NOT_WAITING");
        assertEquals(submitted, deferredRequest(source));
    }

    @Test void deferredRoughCutAbortsCancelledAnalysisAndFailsClosedOnInvalidCompletedSource() throws Exception {
        var cancelledSource = fixture();
        pauseTimelineBeforeCompletion(cancelledSource);
        responseJson(send("POST", deferredPath(cancelledSource), deferredInput(cancelledSource), UUID.randomUUID().toString(), false), 200);
        responseJson(send("POST", "/api/jobs/" + cancelledSource.job() + "/cancel", null, null, false), 200);

        var invalidSource = fixture();
        var timeline = pauseTimelineBeforeCompletion(invalidSource);
        String invalidPath = deferredPath(invalidSource);
        responseJson(send("POST", invalidPath, deferredInput(invalidSource), UUID.randomUUID().toString(), false), 200);
        responseJson(send("POST", "/internal/stages/" + timeline.stageId() + "/complete", timeline.request(), null, true), 200);
        jdbc.update("UPDATE job_stage SET manifest_hash=? WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='ASR'",
            "f".repeat(64), invalidSource.job());

        deferredDispatcher().dispatchReady();
        assertEquals("CANCELLED", deferredRequest(cancelledSource).path("status").asText());
        var failed = deferredRequest(invalidSource);
        assertEquals("FAILED", failed.path("status").asText());
        assertTrue(failed.path("clip_request_id").isNull());
        assertEquals("ARTIFACT_HASH_MISMATCH", failed.path("error_code").asText());
        assertEquals("REVIEW_READY", jobs.get(invalidSource.job()).status());
        assertTrue(videoDeferredRequest(cancelledSource).path("request").isNull());
        var failedVideoReservation = videoDeferredRequest(invalidSource);
        assertEquals(failed, failedVideoReservation.path("request"));
        assertEquals("REVIEW_READY", failedVideoReservation.path("analysis_status").asText());
        assertEquals(0, deferredDispatcher().dispatchReady());
        assertNoDeferredExecution(cancelledSource);
        assertNoDeferredExecution(invalidSource);
    }

    @Test void deferredRoughCutRetriesWhenTheVerifiedSourceFileIsTemporarilyMissing() throws Exception {
        var source = fixture();
        var input = deferredInput(source).put("max_text_calls", 2);
        var queued = responseJson(send("POST", deferredPath(source), input, UUID.randomUUID().toString(), false), 200);
        String manifestKey = jdbc.queryForObject("SELECT manifest_key FROM job_stage WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='ASR'",
            String.class, source.job());
        Path manifest = root.resolve(manifestKey);
        Path hidden = Files.move(manifest, manifest.resolveSibling("manifest-temporary.json"));
        try {
            assertEquals(0, deferredDispatcher().dispatchReady());
            assertEquals(queued, deferredRequest(source));
            assertNoDeferredExecution(source);
            assertEquals(1, jdbc.queryForObject("SELECT dispatch_failures FROM deferred_rough_cut WHERE id=?",
                Integer.class, queued.path("id").asText()));
        } finally {
            Files.move(hidden, manifest);
        }
        jdbc.update("UPDATE deferred_rough_cut SET next_check_at=CURRENT_TIMESTAMP(6) WHERE id=?", queued.path("id").asText());
        assertEquals(1, deferredDispatcher().dispatchReady());
        var submitted = deferredRequest(source);
        assertEquals(queued.path("id"), submitted.path("id"));
        assertEquals("SUBMITTED", submitted.path("status").asText());
        assertEquals(2, clips.get(submitted.path("clip_request_id").asText()).budget().maxTextCalls());
        assertEquals(0, deferredModelCalls(source));
    }

    @Test void deferredRoughCutKeepsTheReservationWhileSameAnalysisIsRetried() throws Exception {
        var source = fixture();
        var timeline = pauseTimelineBeforeCompletion(source);
        var queued = responseJson(send("POST", deferredPath(source), deferredInput(source), UUID.randomUUID().toString(), false), 200);
        var failure = new FailRequest(1, timeline.request().runToken(), "SYNTHETIC_TIMELINE_FAILED", false);
        responseJson(send("POST", "/internal/stages/" + timeline.stageId() + "/fail", failure, null, true), 200);
        assertEquals("FAILED", jobs.get(source.job()).status());
        assertEquals(0, deferredDispatcher().dispatchReady());
        assertEquals(queued, deferredRequest(source));
        var videoReservation = videoDeferredRequest(source);
        assertEquals(queued, videoReservation.path("request"));
        assertEquals("FAILED", videoReservation.path("analysis_status").asText());
        assertNoDeferredExecution(source);

        responseJson(send("POST", "/api/jobs/" + source.job() + "/retry", null, null, false), 200);
        assertEquals("RUNNING", jobs.get(source.job()).status());
        assertEquals(queued, deferredRequest(source));
        assertNoDeferredExecution(source);
    }

    @Test void paperEditIsSourceBoundBudgetedAndLeavesTheParentDraftIntact() throws Exception {
        var fixture=fixture(); var parent=ready(fixture); String key=UUID.randomUUID().toString();
        String path="/api/clip-requests/"+parent.id()+"/paper-cut-suggestions";
        ObjectNode input=JSON.createObjectNode().put("base_revision",parent.revision()).put("plan_hash",parent.planHash())
                .put("output_id","out-cause").put("instruction","保留第一句，压到一秒").put("target_ms",1000);
        var rows=input.putArray("rows");
        rows.addObject().put("utterance_id","u1").put("part_index",0).put("anchor",false).put("evidence",true);
        rows.addObject().put("utterance_id","u3").put("part_index",1).put("anchor",false).put("evidence",true);
        var first=send("POST",path,input,key,false);
        assertEquals(200,first.statusCode(),()->new String(first.body(),StandardCharsets.UTF_8));
        JsonNode created=JSON.readTree(first.body()); String id=created.path("id").asText();
        assertEquals("QUEUED",created.path("status").asText()); assertEquals(key,created.path("idempotency_key").asText());
        assertEquals(id,JSON.readTree(send("POST",path,input,key,false).body()).path("id").asText());
        JsonNode videoHistory=JSON.readTree(send("GET","/api/jobs/"+fixture.job()+"/agent-session-history",null,null,false).body());
        assertTrue(videoHistory.path("items").isArray() && videoHistory.path("items").isEmpty());
        assertEquals(0,videoHistory.path("active_count").intValue());
        assertEquals(404,send("GET","/api/agent-sessions/"+id,null,null,false).statusCode());
        String cancelled=JSON.readTree(send("POST",path,input,UUID.randomUUID().toString(),false).body()).path("id").asText();
        assertEquals("CANCELLED",JSON.readTree(send("POST","/api/paper-cut-suggestions/"+cancelled+"/cancel",null,null,false).body()).path("status").asText());
        ObjectNode foreign=input.deepCopy(); ((ObjectNode)foreign.path("rows").get(1)).put("utterance_id","u2");
        assertEquals(409,send("POST",path,foreign,UUID.randomUUID().toString(),false).statusCode());
        String stage=jdbc.queryForObject("SELECT id FROM job_stage WHERE owner_type='AGENT_TURN' AND owner_id=?",String.class,id);
        var legacyError=assertThrows(VideoApiException.class,()->jobs.claim(new ClaimRequest(stage,"legacy-worker",UUID.randomUUID().toString())));
        assertEquals("WORKER_NOT_REGISTERED",legacyError.getCode());
        String worker="paper-test-"+UUID.randomUUID(),session=UUID.randomUUID().toString(); ownWorkers.add(worker);
        app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker,session,List.of("SEGMENT"),1,fixture.job(),List.of(1,8)));
        var claim=jobs.claim(new ClaimRequest(stage,worker,UUID.randomUUID().toString(),fixture.job(),session));
        assertEquals("CLAIMED",claim.outcome()); assertEquals(2,claim.config().get("max_text_calls"));
        var context=JSON.valueToTree(claim.config()).path("agent_turn").path("paper_context");
        assertEquals("修改前缀使缓存失效",context.path("rows").get(0).path("text").asText()); assertEquals(2,context.path("rows").size());
        byte[] artifact=JSON.writeValueAsBytes(Map.of("turn_id",id,"proposal",Map.of("remove_ids",List.of("u3"),"target_ms",1000,"reason","保留第一句")));
        String prefix=prefix(claim); write(prefix+"suggestion.json",artifact);
        var manifest=manifest(fixture.job(),fixture.video(),stage,"SEGMENT",claim.runToken(),fixture.hash()).put("attempt",claim.attempt());
        manifest.putArray("artifacts").addObject().put("kind","paper_cut_suggestion").put("key",prefix+"suggestion.json").put("sha256",sha(artifact));
        byte[] bytes=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",bytes);
        jobs.complete(stage,new CompleteRequest(claim.attempt(),claim.runToken(),prefix+"manifest.json",sha(bytes)));
        var result=JSON.readTree(send("GET","/api/paper-cut-suggestions/"+id,null,null,false).body());
        assertEquals("SUCCEEDED",result.path("status").asText()); assertEquals("u3",result.path("result").path("remove_ids").get(0).asText());
        assertEquals(parent.planHash(),clips.get(parent.id()).planHash());
        select(parent);
        assertEquals(id,JSON.readTree(send("POST",path,input,key,false).body()).path("id").asText());
        assertEquals(id,JSON.readTree(send("GET","/api/clip-requests/"+parent.id()+"/paper-cut-submissions/"+key,null,null,false).body()).path("id").asText());
        assertEquals(409,send("POST",path,input,UUID.randomUUID().toString(),false).statusCode());
    }

    @Test void historyForNewSourceHasNoItemsCursorOrActiveRequests()throws Exception{
        Fixture f=fixture();
        for(String query:List.of("","?limit=1","?limit=30")){
            var response=send("GET","/api/jobs/"+f.job()+"/clip-request-history"+query,null,null,false);assertEquals(200,response.statusCode());
            JsonNode page=JSON.readTree(response.body());assertEquals("1.0",page.path("schema_version").asText());assertEquals(f.job(),page.path("job_id").asText());
            assertTrue(page.path("items").isArray());assertTrue(page.path("items").isEmpty());assertTrue(page.path("next_cursor").isNull());assertEquals(0,page.path("active_count").asInt());
            assertEquals(query.isEmpty()?20:Integer.parseInt(query.substring(7)),page.path("limit").asInt());
        }
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id=?",Integer.class,f.job()));
    }

    @Test void historyTraversesBeyondLegacyLimitWithMicrosecondAndSameTimeTies()throws Exception{
        Fixture f=fixture();var seed=create(f,4);var time=java.time.LocalDateTime.of(2026,11,7,12,0,0,123456000);
        List<String> ids=new ArrayList<>();ids.add(seed.id());
        for(int i=1;i<107;i++){String id=UUID.randomUUID().toString();cloneHistoryRow(seed.id(),id);ids.add(id);}
        // Millisecond-equal rows exercise DATETIME(6), and tied microseconds exercise ascii_bin UUIDs.
        Map<String,java.time.LocalDateTime> times=new HashMap<>();
        for(int i=0;i<ids.size();i++){var created=time.plusNanos((i%3)*1000L);times.put(ids.get(i),created);jdbc.update("UPDATE clip_request SET created_at=?,updated_at=? WHERE id=?",created,created,ids.get(i));}
        ids.sort(Comparator.<String,java.time.LocalDateTime>comparing(times::get).thenComparing(Comparator.naturalOrder()).reversed());
        List<String> observed=new ArrayList<>();String cursor=null;int pages=0;
        do{JsonNode page=history(f.job(),30,cursor);assertEquals("1.0",page.path("schema_version").asText());assertEquals(f.job(),page.path("job_id").asText());assertEquals(107,page.path("active_count").asInt());assertEquals(30,page.path("limit").asInt());for(JsonNode item:page.path("items")){assertEquals(f.job(),item.path("job_id").asText());observed.add(item.path("id").asText());}cursor=page.path("next_cursor").isNull()?null:page.path("next_cursor").asText();pages++;}while(cursor!=null);
        assertEquals(ids,observed);assertEquals(4,pages);assertEquals(107,new HashSet<>(observed).size());
    }

    @Test void historyCeilingAndKeysetSurviveConcurrentInsertAndMutableStateChanges()throws Exception{
        Fixture f=fixture();var seed=create(f,4);var time=java.time.LocalDateTime.of(2026,11,7,12,0,0,123456000);List<String> ids=new ArrayList<>(List.of(seed.id()));
        for(int i=0;i<5;i++){String id=UUID.randomUUID().toString();cloneHistoryRow(seed.id(),id);ids.add(id);}
        for(int i=0;i<ids.size();i++)jdbc.update("UPDATE clip_request SET created_at=?,updated_at=? WHERE id=?",time.plusSeconds(i),time,ids.get(i));Collections.reverse(ids);
        JsonNode first=history(f.job(),2,null);String cursor=first.path("next_cursor").asText();
        String newest=UUID.randomUUID().toString();CompletableFuture.runAsync(()->{cloneHistoryRow(seed.id(),newest);jdbc.update("UPDATE clip_request SET created_at=?,updated_at=? WHERE id=?",time.plusDays(1),time.plusDays(1),newest);}).join();
        jdbc.update("UPDATE clip_request SET status='FAILED',state_version=state_version+1,updated_at=? WHERE id=?",time.plusDays(2),ids.getLast());
        List<String> observed=new ArrayList<>();for(JsonNode item:first.path("items"))observed.add(item.path("id").asText());
        do{JsonNode page=history(f.job(),2,cursor);assertEquals(6,page.path("active_count").asInt(),"count includes new active rows outside the fixed ceiling and excludes failed rows");for(JsonNode item:page.path("items"))observed.add(item.path("id").asText());cursor=page.path("next_cursor").isNull()?null:page.path("next_cursor").asText();}while(cursor!=null);
        assertEquals(ids,observed);assertEquals(newest,history(f.job(),2,null).path("items").get(0).path("id").asText());
    }

    @Test void historyRejectsInvalidForeignForgedAndDeletedBoundariesWithoutWriting()throws Exception{
        Fixture f=fixture();var a=create(f,4);var b=create(f,4);Fixture other=fixture();
        JsonNode first=history(f.job(),1,null);String cursor=first.path("next_cursor").asText();
        assertHistoryError(other.job(),"?cursor="+cursor,400,"INVALID_CLIP_HISTORY_CURSOR");
        assertHistoryError(f.job(),"?cursor=",400,"INVALID_CLIP_HISTORY_CURSOR");
        assertHistoryError(f.job(),"?cursor=%25",400,"INVALID_CLIP_HISTORY_CURSOR");
        for(String limit:List.of("0","31","01","1.0","-1","","1,2"))assertHistoryError(f.job(),"?limit="+limit,400,"INVALID_CLIP_HISTORY_LIMIT");
        assertHistoryError(UUID.randomUUID().toString(),"",404,"JOB_NOT_FOUND");
        var decoded=ClipRequestHistoryService.decode(cursor,f.job());
        var forged=new ClipRequestHistoryService.Cursor(f.job(),new ClipRequestHistoryService.Boundary(decoded.ceiling().createdAt().plusNanos(1000),decoded.ceiling().id()),decoded.after());
        assertHistoryError(f.job(),"?cursor="+ClipRequestHistoryService.encode(forged),400,"INVALID_CLIP_HISTORY_CURSOR");
        jdbc.update("DELETE FROM clip_request WHERE id=?",decoded.after().id());
        assertHistoryError(f.job(),"?cursor="+cursor,400,"INVALID_CLIP_HISTORY_CURSOR");
        assertEquals(1,jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id=?",Integer.class,f.job()));
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?,?)",Integer.class,f.job(),other.job()));
    }

    @Test void historyResponseDoesNotGrowWithFrozenTranscriptPlanOrAnswerDocuments()throws Exception{
        Fixture f=fixture();var request=ready(f);String path="/api/jobs/"+f.job()+"/clip-request-history";
        var before=send("GET",path,null,null,false);assertEquals(200,before.statusCode());
        JsonNode page=JSON.readTree(before.body()),item=page.path("items").get(0);
        assertEquals(Set.of("schema_version","job_id","items","limit","next_cursor","active_count"),page.propertyNames());
        assertEquals(Set.of("id","job_id","video_id","instruction","status","state_version","created_at","updated_at","budget","source","revision","plan_hash","source_mode"),item.propertyNames());
        assertEquals(20,page.path("limit").asInt());assertTrue(page.path("next_cursor").isNull());assertEquals(request.planHash(),item.path("plan_hash").asText());assertEquals("INSTRUCTION",item.path("source_mode").asText());
        var huge=JSON.createArrayNode();for(int i=0;i<15000;i++)huge.addObject().put("utterance_id","large-"+i).put("text","合成转写仅测试摘要不读取全文".repeat(10));
        String source=JSON.writeValueAsString(Map.of("utterances",huge)),plan=JSON.writeValueAsString(Map.of("test_padding","x".repeat(2_000_000)));
        jdbc.update("UPDATE clip_request SET source_json=? WHERE id=?",source,request.id());jdbc.update("UPDATE clip_plan_revision SET plan_json=? WHERE request_id=?",plan,request.id());
        var after=send("GET",path,null,null,false);assertEquals(200,after.statusCode());assertArrayEquals(before.body(),after.body(),"history must not serialize or validate full source or plan documents");assertTrue(after.body().length<2000);
        jdbc.update("UPDATE clip_request SET source_answer_json=?,source_answer_hash=? WHERE id=?",plan,"a".repeat(64),request.id());
        JsonNode anchored=history(f.job(),20,null).path("items").get(0);assertEquals("ANSWER_CITATIONS",anchored.path("source_mode").asText());assertFalse(anchored.has("source_answer"));
        assertTrue(send("GET","/api/clip-requests/"+request.id(),null,null,false).statusCode()>=400,"selected detail still validates frozen provenance");
    }

    @Test void historyReadsDoNotAcquireAnalysisOrRequestWriteLocks()throws Exception{
        Fixture f=fixture();var request=create(f,4);
        var template=new org.springframework.transaction.support.TransactionTemplate(app.getBean(org.springframework.transaction.PlatformTransactionManager.class));
        template.execute(status->{jdbc.queryForObject("SELECT id FROM analysis_job WHERE id=? FOR UPDATE",String.class,f.job());jdbc.queryForObject("SELECT id FROM clip_request WHERE id=? FOR UPDATE",String.class,request.id());
            var result=CompletableFuture.supplyAsync(()->{try{return history(f.job(),20,null);}catch(Exception error){throw new RuntimeException(error);}});
            assertDoesNotThrow(()->assertEquals(request.id(),result.get(5,java.util.concurrent.TimeUnit.SECONDS).path("items").get(0).path("id").asText()));return null;});
    }

    @Test void progressFollowsActiveAndTerminalRequestsWithoutCarryingEditAuthority() throws Exception {
        Fixture fixture = fixture();
        var request = create(fixture, 6);
        JsonNode queued = assertProgressMatchesDetail(request);
        assertEquals("QUEUED", queued.path("status").asText());
        assertEquals("READY", queued.path("stage").path("status").asText());

        var lease = claim(request);
        String callId = UUID.randomUUID().toString().replace("-", "").repeat(2);
        assertEquals("RESERVED", calls.reserve(new ReserveRequest(lease.stageId(), lease.attempt(), lease.runToken(),
            callId, "b".repeat(64), "progress-test", "qwen-plus", "TEXT")).outcome());
        var textProgress = Map.of("state", "RETRY_WAIT", "attempt_number", 2, "max_attempts", 3,
            "provider", "primary", "model_id", "qwen-plus", "timeout_seconds", 90,
            "elapsed_seconds", 90, "retry_in_seconds", 2);
        var update = Map.of("attempt", lease.attempt(), "run_token", lease.runToken(), "progress", textProgress);
        assertEquals(200, send("POST", "/internal/stages/" + lease.stageId() + "/text-progress", update, null, true).statusCode());
        JsonNode running = assertProgressMatchesDetail(clips.get(request.id()));
        assertEquals("RUNNING", running.path("status").asText());
        assertEquals(1, running.path("budget").path("text_calls_reserved").asInt());
        assertEquals(JSON.valueToTree(textProgress), running.path("stage").path("text_progress"));

        jobs.complete(lease.stageId(), publishPlan(fixture, request, lease, null));
        JsonNode ready = assertProgressMatchesDetail(clips.get(request.id()));
        assertEquals("PLAN_READY", ready.path("status").asText());
        assertEquals("SUCCEEDED", ready.path("stage").path("status").asText());
        assertTrue(ready.path("state_version").asLong() > running.path("state_version").asLong());

        var answer = readyAnswer(fixture, "VIDEO");
        var anchored = anchor(fixture, answer, 4, "u1", "u3");
        var anchoredLease = claim(anchored);
        jobs.fail(anchoredLease.stageId(), new FailRequest(anchoredLease.attempt(), anchoredLease.runToken(), "TEXT_RETRIES_EXHAUSTED", false));
        JsonNode failed = assertProgressMatchesDetail(clips.get(anchored.id()));
        assertEquals("FAILED", failed.path("status").asText());
        assertEquals("ANCHOR_CLIP", failed.path("stage").path("stage_type").asText());
        assertEquals("TEXT_RETRIES_EXHAUSTED", failed.path("stage").path("diagnostic").path("error_code").asText());
    }

    @Test void progressDoesNotReadFrozenDocumentsOrTakeWriteLocks() throws Exception {
        Fixture fixture = fixture();
        var answer = readyAnswer(fixture, "VIDEO");
        var request = anchor(fixture, answer, 4, "u1", "u3");
        var lease = claim(request);
        jobs.complete(lease.stageId(), publishAnchorPlan(fixture, request, lease, "FOUND", null));
        String path = "/api/clip-requests/" + request.id() + "/progress";
        var before = send("GET", path, null, null, false);
        assertEquals(200, before.statusCode());
        String padding = JSON.writeValueAsString(Map.of("test_padding", "x".repeat(2_000_000)));
        jdbc.update("UPDATE clip_request SET source_json=?,source_answer_json=? WHERE id=?", padding, padding, request.id());
        jdbc.update("UPDATE clip_plan_revision SET plan_json=? WHERE request_id=?", padding, request.id());

        var template = new org.springframework.transaction.support.TransactionTemplate(app.getBean(org.springframework.transaction.PlatformTransactionManager.class));
        var after = template.execute(status -> {
            jdbc.queryForObject("SELECT id FROM analysis_job WHERE id=? FOR UPDATE", String.class, fixture.job());
            jdbc.queryForObject("SELECT id FROM clip_request WHERE id=? FOR UPDATE", String.class, request.id());
            jdbc.queryForObject("SELECT id FROM job_stage WHERE id=? FOR UPDATE", String.class, request.stage().id());
            var response = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> send("GET", path, null, null, false)));
            return assertDoesNotThrow(() -> response.get(5, java.util.concurrent.TimeUnit.SECONDS));
        });
        assertNotNull(after);
        assertEquals(200, after.statusCode());
        assertArrayEquals(before.body(), after.body());
        assertTrue(after.body().length < 1024);
    }

    @Test void progressUsesTheExistingPublicIdAndMissingRequestErrors() throws Exception {
        String id = UUID.randomUUID().toString();
        for (String suffix : List.of("", "/progress")) {
            var missing = send("GET", "/api/clip-requests/" + id + suffix, null, null, false);
            assertEquals(404, missing.statusCode());
            assertEquals("CLIP_REQUEST_NOT_FOUND", JSON.readTree(missing.body()).path("error_code").asText());
            var invalid = send("GET", "/api/clip-requests/not-a-uuid" + suffix, null, null, false);
            assertEquals(400, invalid.statusCode());
            assertEquals("INVALID_ARGUMENT", JSON.readTree(invalid.body()).path("error_code").asText());
        }
    }

    @Test void optedInProgressUsesTheFrozenStageAndWorkerCapacity() throws Exception {
        Fixture fixture = fixture(), other = fixture();
        var request = textRoughCut(fixture);
        String path = "/api/clip-requests/" + request.id() + "/progress";
        assertEquals(400, send("GET", path + "?include_queue_reason=invalid", null, null, false).statusCode());
        assertFalse(JSON.readTree(send("GET", path, null, null, false).body()).has("queue_reason"));
        assertFalse(clipProgress(create(fixture, 4)).has("queue_reason")); // Unregistered v1 workers can claim here.
        registerQueueWorker(fixture, List.of("SEGMENT"), List.of(1, 29, 30));
        registerQueueWorker(fixture, List.of("MEDIA"), List.of(34));
        registerQueueWorker(other, List.of("SEGMENT"), List.of(34));
        String retired = registerQueueWorker(fixture, List.of("SEGMENT"), List.of(34));
        jdbc.update("UPDATE worker_instance SET last_seen_at=DATE_SUB(CURRENT_TIMESTAMP(6),INTERVAL 1 HOUR) WHERE worker_id=?", retired);
        String offline = registerQueueWorker(fixture, List.of("SEGMENT"), List.of(34));
        jdbc.update("UPDATE worker_instance SET accepting=FALSE WHERE worker_id=?", offline);
        assertEquals("NO_EXECUTOR", clipProgress(request).path("queue_reason").asText());

        String worker = registerQueueWorker(fixture, List.of("SEGMENT"), List.of(34));
        var available = clipProgress(request);
        assertEquals("AVAILABLE", available.path("queue_reason").asText());
        assertEquals(request.stateVersion(), available.path("state_version").asLong());
        assertFalse(available.has("workers"));
        assertFalse(available.toString().contains(worker));
        var occupying = claimQueueWorker(textRoughCut(fixture), worker);
        assertEquals("BUSY", clipProgress(request).path("queue_reason").asText());
        jobs.fail(occupying.stageId(), new FailRequest(occupying.attempt(), occupying.runToken(), "WORKER_TEMPORARY_FAILURE", false));

        var lease = claimQueueWorker(request, worker);
        assertFalse(clipProgress(request).has("queue_reason"));
        jobs.fail(lease.stageId(), new FailRequest(lease.attempt(), lease.runToken(), "WORKER_TEMPORARY_FAILURE", true));
        assertEquals("RETRY_WAIT", clipProgress(request).path("stage").path("status").asText());
        assertFalse(clipProgress(request).has("queue_reason"));
        jobs.recoverExpired();
        var requeued = clipProgress(request);
        assertEquals("RUNNING", requeued.path("status").asText());
        assertEquals("READY", requeued.path("stage").path("status").asText());
        assertEquals("AVAILABLE", requeued.path("queue_reason").asText());

        jdbc.update("UPDATE job_stage SET next_run_at=DATE_ADD(CURRENT_TIMESTAMP(6),INTERVAL 1 HOUR) WHERE id=?", request.stage().id());
        assertFalse(clipProgress(request).has("queue_reason"));
        clips.cancel(request.id());
        assertFalse(clipProgress(request).has("queue_reason"));
    }

    @Test void optedInVisualProgressObservesSharedMediaCapacityWithoutTakingItsLock() throws Exception {
        Fixture fixture = fixture(), other = fixture();
        var originalModel = org.springframework.test.util.ReflectionTestUtils.getField(clips, "configuredVisualModel");
        ClipRequestModels.Snapshot request;
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips, "configuredVisualModel", "qwen-plus");
            request = clips.create(fixture.job(), new ClipRequestModels.CreateRequest("找出画面变化", 3, null, null, ClipVisualReview.POLICY),
                "visual-queue-" + UUID.randomUUID());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips, "configuredVisualModel", originalModel);
        }
        registerQueueWorker(fixture, List.of("SEGMENT"), List.of(35));
        registerQueueWorker(fixture, List.of("VISUAL_ROUGH_CUT"), List.of(18, 19));
        assertEquals("NO_EXECUTOR", clipProgress(request).path("queue_reason").asText());
        registerQueueWorker(fixture, List.of("VISUAL_ROUGH_CUT"), List.of(35));
        assertEquals("AVAILABLE", clipProgress(request).path("queue_reason").asText());

        jdbc.update("UPDATE job_stage SET status='RUNNING',worker_id=?,lease_until=DATE_ADD(CURRENT_TIMESTAMP(6),INTERVAL 1 HOUR)," +
                "hard_deadline_at=DATE_ADD(CURRENT_TIMESTAMP(6),INTERVAL 2 HOUR) WHERE job_id=? AND stage_type='MEDIA'",
            "unregistered-running-worker", other.job());
        var template = new org.springframework.transaction.support.TransactionTemplate(app.getBean(org.springframework.transaction.PlatformTransactionManager.class));
        template.executeWithoutResult(status -> {
            jdbc.queryForObject("SELECT id FROM executor_capacity_lock WHERE id=1 FOR UPDATE", Integer.class);
            jdbc.queryForObject("SELECT id FROM job_stage WHERE id=? FOR UPDATE", String.class, request.stage().id());
            var pending = CompletableFuture.supplyAsync(() -> assertDoesNotThrow(() -> clipProgress(request)));
            assertEquals("RESOURCE_BUSY", assertDoesNotThrow(() -> pending.get(5, java.util.concurrent.TimeUnit.SECONDS)).path("queue_reason").asText());
        });
        jdbc.update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6),INTERVAL 1 SECOND) WHERE job_id=? AND stage_type='MEDIA'", other.job());
        assertEquals("AVAILABLE", clipProgress(request).path("queue_reason").asText());
    }

    private ClipRequestModels.Snapshot textRoughCut(Fixture fixture) {
        return clips.create(fixture.job(), new ClipRequestModels.CreateRequest("提炼核心解释", 2, null, null, ClipOutputPolicy.WHOLE_VIDEO),
            "queue-" + UUID.randomUUID());
    }

    private JsonNode clipProgress(ClipRequestModels.Snapshot request) throws Exception {
        var response = send("GET", "/api/clip-requests/" + request.id() + "/progress?include_queue_reason=true", null, null, false);
        assertEquals(200, response.statusCode(), () -> new String(response.body(), StandardCharsets.UTF_8));
        return JSON.readTree(response.body());
    }

    private String registerQueueWorker(Fixture target, List<String> stages, List<Integer> protocols) {
        String worker = "clip-queue-test-" + UUID.randomUUID();
        ownWorkers.add(worker);
        app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker, UUID.randomUUID().toString(), stages, 1, target.job(), protocols));
        return worker;
    }

    private ClaimResult claimQueueWorker(ClipRequestModels.Snapshot request, String worker) {
        String session = jdbc.queryForObject("SELECT session_id FROM worker_instance WHERE worker_id=?", String.class, worker);
        var claim = jobs.claim(new ClaimRequest(request.stage().id(), worker, UUID.randomUUID().toString(), request.jobId(), session));
        assertEquals("CLAIMED", claim.outcome());
        return claim;
    }

    private JsonNode assertProgressMatchesDetail(ClipRequestModels.Snapshot request) throws Exception {
        String path = "/api/clip-requests/" + request.id();
        var response = send("GET", path + "/progress", null, null, false);
        assertEquals(200, response.statusCode());
        assertEquals("no-store", response.headers().firstValue("Cache-Control").orElseThrow());
        JsonNode progress = JSON.readTree(response.body());
        assertEquals(Set.of("id", "job_id", "video_id", "status", "state_version", "budget", "stage"), progress.propertyNames());
        var fullResponse = send("GET", path, null, null, false);
        assertEquals(200, fullResponse.statusCode());
        JsonNode detail = JSON.readTree(fullResponse.body());
        for (String name : progress.propertyNames()) assertEquals(detail.path(name), progress.path(name), name);
        return progress;
    }

    private void cloneHistoryRow(String seed,String id){jdbc.update("INSERT INTO clip_request (id,job_id,video_id,idempotency_key,request_hash,instruction,text_model_id,source_hash,transcript_hash,transcript_key,source_json,duration_ms,max_text_calls) SELECT ?,job_id,video_id,?,request_hash,instruction,text_model_id,source_hash,transcript_hash,transcript_key,source_json,duration_ms,max_text_calls FROM clip_request WHERE id=?",id,"history-"+id,seed);}
    private JsonNode history(String job,int limit,String cursor)throws Exception{var response=send("GET","/api/jobs/"+job+"/clip-request-history?limit="+limit+(cursor==null?"":"&cursor="+cursor),null,null,false);assertEquals(200,response.statusCode(),()->new String(response.body(),StandardCharsets.UTF_8));return JSON.readTree(response.body());}
    private void assertHistoryError(String job,String query,int status,String code)throws Exception{var response=send("GET","/api/jobs/"+job+"/clip-request-history"+query,null,null,false);assertEquals(status,response.statusCode());assertEquals(code,JSON.readTree(response.body()).path("error_code").asText());}

    @Test void requestsFreezeSourceAndIdempotencyWithoutTouchingAnalysisOrDraft() throws Exception {
        Fixture f=fixture();var before=jobs.get(f.job());String key="intent-"+UUID.randomUUID();
        var first=clips.create(f.job(),new ClipRequestModels.CreateRequest("分别找原因和方法",6),key);
        assertEquals(first.id(),clips.create(f.job(),new ClipRequestModels.CreateRequest("分别找原因和方法",6),key).id());
        assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.create(f.job(),new ClipRequestModels.CreateRequest("其他要求",6),key)));
        assertEquals(before,jobs.get(f.job()));assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM review_document WHERE job_id=?",Integer.class,f.job()));
        assertEquals("QUEUED",first.status());assertNull(first.plan());assertEquals(4,first.utterances().size());assertEquals(6,first.budget().maxTextCalls());
        String publicJson=JSON.writeValueAsString(first);for(String secret:List.of("run_token","transcript_key","source_json","jobs/"))assertFalse(publicJson.contains(secret));
        assertEquals(1,clips.list(f.job()).items().size());
    }
    @Test void montageIsFrozenRoutesToCapableWorkersAndPublishesOneOutput() throws Exception {
        var f = fixture();
        var create = new ClipRequestModels.CreateRequest("把缓存失效和解决方法剪辑到一起", 6);
        var request = clips.create(f.job(), create, "montage-" + UUID.randomUUID());
        var capabilities = send("GET", "/api/clip-capabilities/single-montage", null, null, false);
        assertEquals(JSON.valueToTree(Map.of("single_montage_supported",true,"worker_protocol",7)), JSON.readTree(capabilities.body()));
        clips.cancel(request.id());
        var resumed = clips.resume(request.id(), new ClipRequestModels.ResumeRequest(3), "resume-" + UUID.randomUUID());
        String worker = "montage-" + UUID.randomUUID(), session = UUID.randomUUID().toString();
        String older = "older-" + UUID.randomUUID(), oldSession = UUID.randomUUID().toString();
        ownWorkers.addAll(List.of(worker, older));
        var capacity = app.getBean(WorkerCapacityService.class);
        capacity.register(new WorkerModels.Registration(older,oldSession,List.of("SEGMENT"),1,f.job(),List.of(1,6)));
        assertTrue(jobs.ready("SEGMENT",100,f.job(),older,oldSession).isEmpty());
        assertEquals("WORKER_PROTOCOL_MISMATCH", failure(() -> jobs.claim(new ClaimRequest(resumed.stage().id(),older,UUID.randomUUID().toString(),f.job(),oldSession))));
        capacity.register(new WorkerModels.Registration(worker,session,List.of("SEGMENT"),1,f.job(),List.of(1,7)));
        var lease = jobs.claim(new ClaimRequest(resumed.stage().id(),worker,UUID.randomUUID().toString(),f.job(),session));
        assertEquals(7,lease.requiredWorkerProtocol());
        assertEquals("single_montage_v1",((Map<?,?>)lease.config().get("clip_request")).get("output_policy"));
        var multiple=publishPlan(f,resumed,lease,plan -> ((ObjectNode)plan.path("provenance")).put("prompt_version","montage-clips-v1"));
        assertEquals("INVALID_CLIP_PLAN",failure(() -> jobs.complete(lease.stageId(), multiple)));
        var single=publishPlan(f,resumed,lease,plan -> {
            ((ObjectNode)plan.path("provenance")).put("prompt_version","montage-clips-v1");
            ((tools.jackson.databind.node.ArrayNode)plan.path("goals")).remove(1);
            ((tools.jackson.databind.node.ArrayNode)plan.path("outputs")).remove(1);
        });
        assertEquals("ACCEPTED", jobs.complete(lease.stageId(),single).outcome());
        var ready = clips.get(resumed.id());
        assertEquals(1,ready.plan().path("outputs").size());
        assertEquals(2,ready.plan().at("/outputs/0/parts").size());

        // A matching instruction saved before V32 retains its original mode on resume.
        jdbc.update("UPDATE clip_request SET output_policy=NULL WHERE id=?",request.id());
        var legacy = clips.resume(request.id(),new ClipRequestModels.ResumeRequest(3),"legacy-"+UUID.randomUUID());
        var oldLease = jobs.claim(new ClaimRequest(legacy.stage().id(),older,UUID.randomUUID().toString(),f.job(),oldSession));
        assertNull(oldLease.requiredWorkerProtocol());
        assertFalse(((Map<?,?>)oldLease.config().get("clip_request")).containsKey("output_policy"));
    }

    @Test void wholeVideoRoughCutFreezesOverviewAndPublishesOneBoundedOutput() throws Exception {
        var f=fixture();
        var capability=send("GET","/api/clip-capabilities/whole-video-rough-cut",null,null,false);
        assertEquals(200,capability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_supported",true,"worker_protocol",10)),JSON.readTree(capability.body()));
        var contextCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-context",null,null,false);
        assertEquals(200,contextCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_context_supported",true,"worker_protocol",20)),JSON.readTree(contextCapability.body()));
        var bridgeCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-bridge",null,null,false);
        assertEquals(200,bridgeCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_bridge_supported",true,"worker_protocol",21)),JSON.readTree(bridgeCapability.body()));
        var durationCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-duration",null,null,false);
        assertEquals(200,durationCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_duration_supported",true,"worker_protocol",22)),JSON.readTree(durationCapability.body()));
        var sharedCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-shared",null,null,false);
        assertEquals(200,sharedCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_shared_supported",true,"worker_protocol",23)),JSON.readTree(sharedCapability.body()));
        var optionsCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-options",null,null,false);
        assertEquals(200,optionsCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_options_supported",true,"worker_protocol",24)),JSON.readTree(optionsCapability.body()));
        var repairCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-repair",null,null,false);
        assertEquals(200,repairCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_repair_supported",true,"worker_protocol",25)),JSON.readTree(repairCapability.body()));
        var openingCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-opening",null,null,false);
        assertEquals(200,openingCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_opening_supported",true,"worker_protocol",26)),JSON.readTree(openingCapability.body()));
        var exclusionsCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-exclusions",null,null,false);
        assertEquals(200,exclusionsCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_exclusions_supported",true,"worker_protocol",27)),JSON.readTree(exclusionsCapability.body()));
        var durationPhrasesCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-duration-phrases",null,null,false);
        assertEquals(200,durationPhrasesCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_duration_phrases_supported",true,"worker_protocol",28)),JSON.readTree(durationPhrasesCapability.body()));
        var contiguousCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-contiguous",null,null,false);
        assertEquals(200,contiguousCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_contiguous_supported",true,"worker_protocol",29)),JSON.readTree(contiguousCapability.body()));
        var sourceTrimCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-source-trim",null,null,false);
        assertEquals(200,sourceTrimCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_source_trim_supported",true,"worker_protocol",30)),JSON.readTree(sourceTrimCapability.body()));
        var coverageCapability=send("GET","/api/clip-capabilities/whole-video-rough-cut-coverage",null,null,false);
        assertEquals(200,coverageCapability.statusCode());
        assertEquals(JSON.valueToTree(Map.of("whole_video_rough_cut_coverage_supported",true,"worker_protocol",34)),JSON.readTree(coverageCapability.body()));

        String path="/api/jobs/"+f.job()+"/clip-requests", key="rough-"+UUID.randomUUID();
        var body=JSON.createObjectNode().put("instruction","提炼核心解释，不超过 2 秒")
            .put("output_policy","whole_video_rough_cut_v1").put("max_text_calls",2);
        var submitted=send("POST",path,body,key,false);
        assertEquals(200,submitted.statusCode(),()->new String(submitted.body(),StandardCharsets.UTF_8));
        var created=JSON.readTree(submitted.body());
        assertEquals("whole_video_rough_cut_v1",created.path("output_policy").asText());
        String requestId=created.path("id").asText();
        assertEquals(requestId,JSON.readTree(send("POST",path,body,key,false).body()).path("id").asText());
        var legacyBody=body.deepCopy();legacyBody.remove("output_policy");
        assertEquals(409,send("POST",path,legacyBody,key,false).statusCode());
        assertEquals(400,send("POST",path,body.deepCopy().put("max_text_calls",1),UUID.randomUUID().toString(),false).statusCode());
        var staleProtocol=send("POST",path,body.deepCopy().put("required_worker_protocol",27),key,false);
        assertEquals(200,staleProtocol.statusCode());
        assertEquals(requestId,JSON.readTree(staleProtocol.body()).path("id").asText());
        assertEquals(34,jdbc.queryForObject("SELECT required_worker_protocol FROM job_stage WHERE id=?",Integer.class,created.path("stage").path("id").asText()));
        clips.cancel(requestId);
        assertEquals("INVALID_CLIP_REQUEST",failure(()->clips.resume(requestId,new ClipRequestModels.ResumeRequest(1),UUID.randomUUID().toString())));
        var resumed=clips.resume(requestId,new ClipRequestModels.ResumeRequest(2),UUID.randomUUID().toString());
        assertEquals("whole_video_rough_cut_v1",resumed.outputPolicy());
        assertEquals(requestId,resumed.resumedFromRequestId());
        var capacity=app.getBean(WorkerCapacityService.class);
        String older="rough-old-"+UUID.randomUUID(),worker="rough-new-"+UUID.randomUUID();
        String oldSession=UUID.randomUUID().toString(),session=UUID.randomUUID().toString();
        ownWorkers.addAll(List.of(older,worker));
        capacity.register(new WorkerModels.Registration(older,oldSession,List.of("SEGMENT"),1,f.job(),List.of(1,28,29,30)));
        assertEquals("WORKER_PROTOCOL_MISMATCH",failure(()->jobs.claim(new ClaimRequest(resumed.stage().id(),older,UUID.randomUUID().toString(),f.job(),oldSession))));
        capacity.register(new WorkerModels.Registration(worker,session,List.of("SEGMENT"),1,f.job(),List.of(1,28,29,30,34)));
        var lease=jobs.claim(new ClaimRequest(resumed.stage().id(),worker,UUID.randomUUID().toString(),f.job(),session));
        assertEquals(34,lease.requiredWorkerProtocol());
        var frozen=JSON.valueToTree(lease.config()).path("clip_request");
        assertEquals("whole_video_rough_cut_v1",frozen.path("output_policy").asText());
        assertEquals(JSON.valueToTree(List.of(Map.of("segment_id","topic-1","title","缓存","summary","合成缓存示例",
            "start_ms",0,"end_ms",4000,"start_utterance_id","u1","end_utterance_id","u4"))),frozen.path("topic_hints"));

        java.util.function.Consumer<ObjectNode> single=plan->{
            plan.putArray("goals").addObject().put("goal_id","montage").put("description","核心解释");
            ((tools.jackson.databind.node.ArrayNode)plan.path("outputs")).remove(1);
            ((ObjectNode)plan.at("/outputs/0")).put("goal_id","montage");
            ((ObjectNode)plan.path("provenance")).put("prompt_version","rough-cut-clips-v5");
        };
        var excessive=publishPlan(f,resumed,lease,plan->{single.accept(plan);((ObjectNode)plan.path("constraints")).put("max_duration_ms",1999);});
        assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),excessive)));
        var legacyPrompt=publishPlan(f,resumed,lease,plan->{single.accept(plan);((ObjectNode)plan.path("provenance")).put("prompt_version","rough-cut-clips-v4");});
        assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),legacyPrompt)));
        java.util.function.Consumer<ObjectNode> split=output->{
            output.putArray("parts").addObject().put("start_utterance_id","u1").put("end_utterance_id","u1").put("start_ms",0).put("end_ms",1000);
            ((tools.jackson.databind.node.ArrayNode)output.path("parts")).addObject().put("start_utterance_id","u2").put("end_utterance_id","u2").put("start_ms",1000).put("end_ms",2000);
            output.putArray("excluded");
            output.putArray("evidence_utterance_ids").add("u1").add("u2");
        };
        var splitPublication=publishPlan(f,resumed,lease,plan->{
            single.accept(plan);split.accept((ObjectNode)plan.at("/outputs/0"));
            ((ObjectNode)plan.path("constraints")).put("max_duration_ms",2000);
        });
        assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),splitPublication)));
        var bounded=publishPlan(f,resumed,lease,plan->{single.accept(plan);((ObjectNode)plan.path("constraints")).put("max_duration_ms",2000);});
        assertEquals("ACCEPTED",jobs.complete(lease.stageId(),bounded).outcome());
        assertEquals("rough-cut-clips-v5",JSON.readTree(send("GET","/api/clip-requests/"+resumed.id(),null,null,false).body()).at("/plan/provenance/prompt_version").asText());
        assertEquals("rough-cut-clips-v5",clips.list(f.job()).items().stream().filter(value->value.id().equals(resumed.id())).findFirst().orElseThrow().plan().path("provenance").path("prompt_version").asText());
        var ready=clips.get(resumed.id());
        var edited=ready.plan().path("outputs").deepCopy();
        var output=(ObjectNode)edited.get(0);
        split.accept(output);
        output.put("enabled",true);
        var selected=clips.save(ready.id(),edit(ready,edited));
        assertEquals(2,selected.plan().at("/outputs/0/parts").size());
        clips.confirm(selected.id(),confirmation(selected));
        assertEquals(1,exports.createClipRequest(selected.id(),exportInput(selected)).clips().size());
    }

    @Test void uncappedTranscriptRoughCutAlsoFreezesTheCoverageProtocol() throws Exception {
        var f=fixture();String key="uncapped-rough-"+UUID.randomUUID();
        var input=new ClipRequestModels.CreateRequest("保留完整的核心解释",2,null,null,ClipOutputPolicy.WHOLE_VIDEO);
        var request=clips.create(f.job(),input,key);
        assertEquals(34,jdbc.queryForObject("SELECT required_worker_protocol FROM job_stage WHERE id=?",Integer.class,request.stage().id()));
        assertEquals(request.id(),clips.create(f.job(),input,key).id());
        assertEquals(0,request.budget().textCallsReserved());
    }

    @ParameterizedTest @CsvSource({"10","20","21","22","23","24","25","26","27","28","29","30","34"})
    void transcriptRoughCutReplaysAndResumesItsFrozenProtocolWithoutResettingUnknownCalls(int protocol)throws Exception{
        var f=fixture();String key="context-"+UUID.randomUUID();
        var input=new ClipRequestModels.CreateRequest("保留完整解释，不超过 2 秒",2,null,null,ClipOutputPolicy.WHOLE_VIDEO);
        var request=clips.create(f.job(),input,key);
        var owner=jdbc.queryForMap("SELECT * FROM clip_request WHERE id=?",request.id());
        JsonNode source=JSON.readTree(String.valueOf(owner.get("source_json")));
        String legacyInput=String.join("\n",String.valueOf(owner.get("request_hash")),String.valueOf(owner.get("source_hash")),
            String.valueOf(owner.get("transcript_hash")),String.valueOf(owner.get("text_model_id")),
            TextExecutionPolicy.serialize(TextExecutionPolicy.storedFallbacks(owner.get("text_fallback_models_json"))))
            +"\n"+ClipOutputPolicy.WHOLE_VIDEO+"\n"+sha(ClipRequestService.canonicalJson(source.path("topic_hints")).getBytes(StandardCharsets.UTF_8));
        String coverageHash=sha((legacyInput+"\nrough-cut-context=34").getBytes(StandardCharsets.UTF_8));
        assertEquals(coverageHash,jdbc.queryForObject("SELECT input_hash FROM job_stage WHERE id=?",String.class,request.stage().id()));
        String contextInput=legacyInput+"\nrough-cut-context=";
        String frozenHash=sha((protocol==10?legacyInput:contextInput+protocol).getBytes(StandardCharsets.UTF_8));
        if(protocol!=34)jdbc.update("UPDATE job_stage SET required_worker_protocol=?,input_hash=? WHERE id=?",protocol,frozenHash,request.stage().id());
        assertEquals(request.id(),clips.create(f.job(),input,key).id());
        assertEquals(protocol,jdbc.queryForObject("SELECT required_worker_protocol FROM job_stage WHERE id=?",Integer.class,request.stage().id()));
        assertEquals(frozenHash,jdbc.queryForObject("SELECT input_hash FROM job_stage WHERE id=?",String.class,request.stage().id()));

        var capacity=app.getBean(WorkerCapacityService.class);
        String worker="context-"+UUID.randomUUID(),session=UUID.randomUUID().toString(),older="context-other-"+UUID.randomUUID(),otherSession=UUID.randomUUID().toString();
        ownWorkers.addAll(List.of(worker,older));
        capacity.register(new WorkerModels.Registration(worker,session,List.of("SEGMENT"),1,f.job(),List.of(protocol)));
        capacity.register(new WorkerModels.Registration(older,otherSession,List.of("SEGMENT"),1,f.job(),List.of(10,20,21,22,23,24,25,26,27,28,29,30,34).stream().filter(value->value!=protocol).toList()));
        assertTrue(jobs.ready("SEGMENT",10,f.job(),older,otherSession).isEmpty());
        assertEquals(request.stage().id(),jobs.ready("SEGMENT",10,f.job(),worker,session).getFirst().id());
        assertEquals("WORKER_PROTOCOL_MISMATCH",failure(()->jobs.claim(new ClaimRequest(request.stage().id(),older,UUID.randomUUID().toString(),f.job(),otherSession))));
        String claimKey=UUID.randomUUID().toString();var claimInput=new ClaimRequest(request.stage().id(),worker,claimKey,f.job(),session);
        if(protocol!=10){
            String staleHash=sha((protocol==20?legacyInput:contextInput+(protocol==34?30:protocol-1)).getBytes(StandardCharsets.UTF_8));
            assertNotEquals(staleHash,frozenHash);
            jdbc.update("UPDATE job_stage SET input_hash=? WHERE id=?",staleHash,request.stage().id());
            assertEquals("CLIP_STAGE_UNAVAILABLE",failure(()->jobs.claim(claimInput)));
            assertEquals(0,jdbc.queryForObject("SELECT attempt FROM job_stage WHERE id=?",Integer.class,request.stage().id()));
            jdbc.update("UPDATE job_stage SET input_hash=? WHERE id=?",frozenHash,request.stage().id());
        }
        var lease=jobs.claim(claimInput);assertEquals(protocol,lease.requiredWorkerProtocol());assertEquals(frozenHash,lease.inputHash());
        assertEquals("ALREADY_CLAIMED",jobs.claim(claimInput).outcome());
        assertEquals(lease.runToken(),jobs.claim(claimInput).runToken());
        String callId="context-unknown-"+UUID.randomUUID();
        calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),callId,"a".repeat(64),"context-plan","qwen-plus","TEXT"));
        calls.update(callId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));
        calls.update(callId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"UNKNOWN_OUTCOME",null,Map.of()));
        assertEquals(request.id(),clips.create(f.job(),input,key).id());
        assertEquals(1,clips.get(request.id()).budget().textCallsReserved());
        clips.cancel(request.id());String resumeKey="context-resume-"+UUID.randomUUID();
        var resumed=clips.resume(request.id(),new ClipRequestModels.ResumeRequest(2),resumeKey);
        assertEquals(resumed.id(),clips.resume(request.id(),new ClipRequestModels.ResumeRequest(2),resumeKey).id());
        assertEquals(protocol,jdbc.queryForObject("SELECT required_worker_protocol FROM job_stage WHERE id=?",Integer.class,resumed.stage().id()));
        assertEquals(0,resumed.budget().textCallsReserved());
        assertEquals(1,clips.get(request.id()).budget().textCallsReserved());
        assertEquals("UNKNOWN_OUTCOME",jdbc.queryForObject("SELECT status FROM model_call WHERE request_id=?",String.class,callId));
        var next=jobs.claim(new ClaimRequest(resumed.stage().id(),worker,UUID.randomUUID().toString(),f.job(),session));
        assertEquals(protocol,next.requiredWorkerProtocol());
        java.util.function.Consumer<ObjectNode> single=plan->{
            plan.putArray("goals").addObject().put("goal_id","montage").put("description","完整解释");
            ((tools.jackson.databind.node.ArrayNode)plan.path("outputs")).remove(1);
            ((ObjectNode)plan.at("/outputs/0")).put("goal_id","montage");
            ((ObjectNode)plan.path("provenance")).put("prompt_version",ClipOutputPolicy.transcriptPrompt(protocol));
        };
        var wrongVersion=publishPlan(f,resumed,next,plan->{single.accept(plan);((ObjectNode)plan.path("provenance")).put("prompt_version",protocol==34?"rough-cut-clips-v4":"rough-cut-clips-v5");});
        assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(next.stageId(),wrongVersion)));
        var completion=publishPlan(f,resumed,next,single);
        if(protocol!=10){
            jdbc.update("UPDATE job_stage SET input_hash=? WHERE id=?","f".repeat(64),next.stageId());
            assertEquals("CLIP_STAGE_UNAVAILABLE",failure(()->jobs.complete(next.stageId(),completion)));
            assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_revision WHERE request_id=?",Integer.class,resumed.id()));
            jdbc.update("UPDATE job_stage SET input_hash=? WHERE id=?",next.inputHash(),next.stageId());
        }
        assertEquals("ACCEPTED",jobs.complete(next.stageId(),completion).outcome());
        assertEquals("PLAN_READY",clips.get(resumed.id()).status());
        assertEquals("CANCELLED",clips.get(request.id()).status());
        assertEquals("UNKNOWN_OUTCOME",jdbc.queryForObject("SELECT status FROM model_call WHERE request_id=?",String.class,callId));
    }

    @Test void visualRoughCutAdmissionAndLedgerSurviveConfigurationAndAttemptChanges() throws Exception {
        var fixture=fixture();
        var input=new ClipRequestModels.CreateRequest("找出画面变化，不超过 2 秒",3,null,null,ClipVisualReview.POLICY);
        String key="visual-"+UUID.randomUUID();
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","");
            String capability="/api/clip-capabilities/visual-rough-cut";
            String guidanceCapability=capability+"-guidance";
            String comparisonCapability=capability+"-comparison";
            String evidenceCapability=capability+"-evidence";
            String longCueCapability=capability+"-long-cue";
            String focusCapability=capability+"-focus";
            String durationCapability=capability+"-duration";
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_supported",false,"worker_protocol",11)),
                JSON.readTree(send("GET",capability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_guidance_supported",false,"worker_protocol",14)),
                JSON.readTree(send("GET",guidanceCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_comparison_supported",false,"worker_protocol",15)),
                JSON.readTree(send("GET",comparisonCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_evidence_supported",false,"worker_protocol",16)),
                JSON.readTree(send("GET",evidenceCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_long_cue_supported",false,"worker_protocol",17)),
                JSON.readTree(send("GET",longCueCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_focus_supported",false,"worker_protocol",18)),
                JSON.readTree(send("GET",focusCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_duration_supported",false,"worker_protocol",35)),
                JSON.readTree(send("GET",durationCapability,null,null,false).body()));
            assertEquals("CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE",failure(()->clips.create(fixture.job(),input,key)));
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_supported",true,"worker_protocol",11)),
                JSON.readTree(send("GET",capability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_guidance_supported",true,"worker_protocol",14)),
                JSON.readTree(send("GET",guidanceCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_comparison_supported",true,"worker_protocol",15)),
                JSON.readTree(send("GET",comparisonCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_evidence_supported",true,"worker_protocol",16)),
                JSON.readTree(send("GET",evidenceCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_long_cue_supported",true,"worker_protocol",17)),
                JSON.readTree(send("GET",longCueCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_focus_supported",true,"worker_protocol",18)),
                JSON.readTree(send("GET",focusCapability,null,null,false).body()));
            assertEquals(JSON.valueToTree(Map.of("visual_rough_cut_duration_supported",true,"worker_protocol",35)),
                JSON.readTree(send("GET",durationCapability,null,null,false).body()));
            var tooSmall=new ClipRequestModels.CreateRequest(input.instruction(),2,null,null,ClipVisualReview.POLICY);
            assertEquals("INVALID_CLIP_REQUEST",failure(()->clips.create(fixture.job(),tooSmall,UUID.randomUUID().toString())));
            var request=clips.create(fixture.job(),input,key);
            assertEquals(ClipVisualReview.POLICY,request.outputPolicy());
            assertEquals(ClipVisualReview.STAGE,request.stage().stageType());
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","");
            assertEquals(request.id(),clips.create(fixture.job(),input,key).id());

            String worker="visual-old-"+UUID.randomUUID(),session=UUID.randomUUID().toString();
            ownWorkers.add(worker);
            app.getBean(WorkerCapacityService.class).register(
                new WorkerModels.Registration(worker,session,List.of(ClipVisualReview.STAGE),1,fixture.job(),List.of(17,18,19)));
            assertEquals("WORKER_PROTOCOL_MISMATCH",failure(()->jobs.claim(
                new ClaimRequest(request.stage().id(),worker,UUID.randomUUID().toString(),fixture.job(),session))));
            var lease=claimVisual(request);
            assertEquals(35,lease.requiredWorkerProtocol());
            var frozen=JSON.valueToTree(lease.config()).path("clip_request");
            assertEquals(ClipVisualReview.POLICY,frozen.path("output_policy").asText());
            assertEquals(frozen.path("text_model_id"),frozen.path("visual_model_id"));
            assertEquals(1,frozen.path("topic_hints").size());

            var ordinary=claim(create(fixture,6));
            assertEquals("MODEL_KIND_CONFLICT",failure(()->calls.reserve(
                visualReservation(ordinary,"clip-vision-"+"a".repeat(64),"qwen-plus"))));
            assertEquals("MODEL_KIND_CONFLICT",failure(()->calls.reserve(visualReservation(lease,"clip-vision-invalid","qwen-plus"))));
            assertEquals("MODEL_CONFIG_CONFLICT",failure(()->calls.reserve(
                visualReservation(lease,"clip-vision-"+"a".repeat(64),"wrong-model"))));
            assertEquals("RESERVED",calls.reserve(visualReservation(lease,"plan-1","qwen-plus")).outcome());
            assertEquals("RESERVED",calls.reserve(visualReservation(lease,"plan-2","qwen-plus")).outcome());
            assertEquals("MODEL_BUDGET_EXHAUSTED",failure(()->calls.reserve(
                visualReservation(lease,"plan-3","qwen-plus"))));
            var vision=visualReservation(lease,"clip-vision-"+"a".repeat(64),"qwen-plus");
            assertEquals("RESERVED",calls.reserve(vision).outcome());
            assertEquals("EXISTING",calls.reserve(vision).outcome());
            calls.update(vision.requestId(),new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));
            calls.update(vision.requestId(),new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"UNKNOWN_OUTCOME",null,Map.of()));
            jobs.fail(lease.stageId(),new FailRequest(lease.attempt(),lease.runToken(),"WORKER_TEMPORARY_FAILURE",true));
            jobs.recoverExpired();
            var next=claimVisual(request);
            assertEquals(lease.attempt()+1,next.attempt());
            assertEquals(35,next.requiredWorkerProtocol());
            assertEquals("MODEL_BUDGET_EXHAUSTED",failure(()->calls.reserve(
                visualReservation(next,"clip-vision-"+"b".repeat(64),"qwen-plus"))));
            assertEquals(3,clips.get(request.id()).budget().textCallsReserved());
            assertEquals(0,jobs.get(fixture.job()).budget().textCallsReserved());

            clips.cancel(request.id());
            assertEquals("CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE",failure(()->clips.resume(
                request.id(),new ClipRequestModels.ResumeRequest(3),UUID.randomUUID().toString())));
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var resumed=clips.resume(request.id(),new ClipRequestModels.ResumeRequest(3),UUID.randomUUID().toString());
            assertEquals(35,claimVisual(resumed).requiredWorkerProtocol());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest @CsvSource({"11", "14", "15", "16", "17", "18"})
    void visualRoughCutOldWorkerListsAndResumesLegacyRequestsWhileNewWorkWaits(int protocol) throws Exception {
        var fixture=fixture();
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("保留画面变化",3,null,null,ClipVisualReview.POLICY);
            var newer=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            String legacyKey="visual-"+UUID.randomUUID();
            var legacy=clips.create(fixture.job(),input,legacyKey);
            // Reproduce a row created before visual duration parsing was versioned.
            jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,legacy.stage().id());
            jdbc.update("UPDATE job_stage SET next_run_at=CURRENT_TIMESTAMP(6)-INTERVAL 1 SECOND WHERE id=?",newer.stage().id());
            String worker="visual-old-"+UUID.randomUUID(),session=UUID.randomUUID().toString();
            ownWorkers.add(worker);
            app.getBean(WorkerCapacityService.class).register(
                new WorkerModels.Registration(worker,session,List.of(ClipVisualReview.STAGE),1,fixture.job(),List.of(protocol)));

            assertEquals(legacy.id(),clips.create(fixture.job(),input,legacyKey).id());
            var ready=jobs.ready(ClipVisualReview.STAGE,1,fixture.job(),worker,session);
            assertEquals(List.of(legacy.stage().id()),ready.stream().map(ReadyStage::id).toList());
            var oldLease=jobs.claim(new ClaimRequest(legacy.stage().id(),worker,UUID.randomUUID().toString(),fixture.job(),session));
            assertEquals(protocol,oldLease.requiredWorkerProtocol());
            assertEquals("RESERVED",calls.reserve(visualReservation(oldLease,"clip-vision-"+"a".repeat(64),"qwen-plus")).outcome());
            clips.cancel(legacy.id());
            String resumeKey="visual-resume-"+UUID.randomUUID();
            var resumed=clips.resume(legacy.id(),new ClipRequestModels.ResumeRequest(3),resumeKey);
            var resumedLease=jobs.claim(new ClaimRequest(resumed.stage().id(),worker,UUID.randomUUID().toString(),fixture.job(),session));
            assertEquals(protocol,resumedLease.requiredWorkerProtocol());
            assertEquals(resumed.id(),clips.resume(legacy.id(),new ClipRequestModels.ResumeRequest(3),resumeKey).id());
            assertEquals("QUEUED",clips.get(newer.id()).status());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest
    @CsvSource({"false, 2, 11", "false, 2, 14", "false, 2, 15", "true, 2, 16", "false, 4, 17", "true, 4, 17", "true, 4, 18", "true, 4, 35"})
    void visualRoughCutFramesRequireCompletedLedgerAndRemainBoundToOriginalPlan(boolean silentSource,int frameCount,int protocol) throws Exception {
        var fixture=fixture();
        if(silentSource) fixtureSilentMedia(fixture);
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("保留画面变化",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            if(protocol!=ClipVisualReview.DURATION_PROTOCOL)jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,request.stage().id());
            var lease=claimVisual(request,protocol);
            assertEquals(protocol,lease.requiredWorkerProtocol());
            var colors=List.of(java.awt.Color.RED,java.awt.Color.BLUE,java.awt.Color.GREEN,java.awt.Color.ORANGE);
            var jpeg=new ArrayList<byte[]>(frameCount);
            for(var color:colors.subList(0,frameCount))jpeg.add(visualJpeg(color));
            var initial=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND");
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),initial)));
            finishVisualCall(lease);
            var mismatch=publishVisualPlan(fixture,request,lease,jpeg,"MISMATCH","FOUND");
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),mismatch)));
            var wrongPrompt=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND",plan->
                ((ObjectNode)plan.path("provenance")).put("prompt_version",protocol==35?"rough-cut-visual-v1":"rough-cut-visual-v2"));
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),wrongPrompt)));
            var correct=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND");
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),correct).outcome());
            var ready=clips.get(request.id());
            assertEquals(protocol==35?"rough-cut-visual-v2":"rough-cut-visual-v1",ready.plan().at("/provenance/prompt_version").asText());
            assertEquals(frameCount,ready.plan().path("provenance").path("visual_review").path("frames").size());
            String basePath="/api/clip-requests/"+request.id()+"/visual-frames/";
            for(int i=0;i<frameCount;i++){
                var served=send("GET",basePath+"f000"+(i+1),null,null,false);
                assertEquals(200,served.statusCode());
                assertEquals("image/jpeg",served.headers().firstValue("content-type").orElseThrow());
                assertEquals("no-store",served.headers().firstValue("cache-control").orElseThrow());
                assertArrayEquals(jpeg.get(i),served.body());
            }
            assertEquals(404,send("GET",basePath+"f000"+(frameCount+1),null,null,false).statusCode());
            var edited=select(ready);
            assertEquals(ready.plan().path("provenance"),edited.plan().path("provenance"));
            assertArrayEquals(jpeg.getLast(),send("GET",basePath+"f000"+frameCount,null,null,false).body());
            assertTrue(edited.confirmedRevisions().isEmpty());
            write(prefix(lease)+"visual-frames/f0001.jpg",jpeg.get(1));
            assertNotEquals(200,send("GET",basePath+"f0001",null,null,false).statusCode());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest @CsvSource({"15", "16", "17", "18", "35"})
    void comparisonPublishesBothGroupsAndKeepsBothAfterPlanRevision(int protocol) throws Exception {
        var fixture=fixture();
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("比较两处画面变化",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            if(protocol!=ClipVisualReview.DURATION_PROTOCOL)jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,request.stage().id());
            var lease=claimVisual(request,protocol);
            assertEquals(protocol,lease.requiredWorkerProtocol());
            var jpeg=List.of(visualJpeg(java.awt.Color.RED),visualJpeg(java.awt.Color.BLUE),
                    visualJpeg(java.awt.Color.GREEN),visualJpeg(java.awt.Color.ORANGE));
            var withoutLedger=publishVisualComparison(fixture,request,lease,jpeg,null);
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),withoutLedger)));
            finishVisualCall(lease);
            assertEquals("MODEL_BUDGET_EXHAUSTED",failure(()->calls.reserve(visualReservation(lease,"clip-vision-"+"d".repeat(64),"qwen-plus"))));

            var mutations=List.<java.util.function.Consumer<ObjectNode>>of(
                comparison->comparison.put("selected","PRIMARY"),
                comparison->((ObjectNode)comparison.at("/primary/candidate")).put("start_ms",0),
                comparison->((ObjectNode)comparison.path("primary")).put("question","不同问题"),
                comparison->((ObjectNode)comparison.at("/alternative/frames/0")).put("frame_id","f0002"),
                comparison->((ObjectNode)comparison.at("/primary/frames/1")).put("source_pts",3000).put("timestamp_ms",3000),
                comparison->((ObjectNode)comparison.path("primary")).put("status","UNAVAILABLE").putArray("frames"));
            for(var mutate:mutations){
                var invalid=publishVisualComparison(fixture,request,lease,jpeg,mutate);
                assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),invalid)));
            }
            var valid=publishVisualComparison(fixture,request,lease,jpeg,null);
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),valid).outcome());
            var ready=clips.get(request.id());
            var provenance=ready.plan().path("provenance");
            assertEquals("ALTERNATIVE",provenance.at("/visual_comparison/selected").asText());
            assertEquals(provenance.at("/visual_comparison/alternative"),provenance.path("visual_review"));
            assertEquals(2000,provenance.at("/visual_comparison/primary/candidate/start_ms").intValue());
            assertEquals(0,provenance.at("/visual_comparison/alternative/candidate/start_ms").intValue());
            String path="/api/clip-requests/"+request.id()+"/visual-frames/f000";
            for(int i=0;i<jpeg.size();i++){
                var frame=send("GET",path+(i+1),null,null,false);
                assertEquals(200,frame.statusCode());
                assertArrayEquals(jpeg.get(i),frame.body());
            }
            assertEquals(provenance,select(ready).plan().path("provenance"));
            write(prefix(lease)+"visual-frames/f0001.jpg",jpeg.get(1));
            assertNotEquals(200,send("GET",path+4,null,null,false).statusCode());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest @CsvSource({"14", "15", "16", "17", "18", "35"})
    void unavailableComparisonKeepsTextDraftOnlyOnComparisonCapableProtocols(int protocol) throws Exception {
        var fixture=fixture();
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("比较候选",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            if(protocol!=ClipVisualReview.DURATION_PROTOCOL)jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,request.stage().id());
            var lease=claimVisual(request,protocol);
            var result=publishVisualComparison(fixture,request,lease,List.of(),null);
            if(protocol==14){
                assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),result)));
            }else{
                assertEquals("ACCEPTED",jobs.complete(lease.stageId(),result).outcome());
                var ready=clips.get(request.id());
                assertEquals("NEEDS_REVIEW",ready.plan().at("/outputs/0/status").asText());
                assertEquals("UNAVAILABLE",ready.plan().at("/provenance/visual_comparison/alternative/status").asText());
                assertEquals("PRIMARY",ready.plan().at("/provenance/visual_comparison/selected").asText());
                assertEquals(0,ready.budget().textCallsReserved());
                assertEquals(404,send("GET","/api/clip-requests/"+request.id()+"/visual-frames/f0001",null,null,false).statusCode());
            }
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest @CsvSource({"17", "18", "35"})
    void longCueEvidenceDoesNotRelaxClipBoundariesOrBindSubsequentManualEdits(int protocol) throws Exception {
        var fixture=fixture(18000);
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("核对长原句中的画面",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            if(protocol!=ClipVisualReview.DURATION_PROTOCOL)jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,request.stage().id());
            var lease=claimVisual(request,protocol);
            finishVisualCall(lease);
            var jpeg=List.of(visualJpeg(java.awt.Color.RED),visualJpeg(java.awt.Color.BLUE));
            for(int[] invalid : List.of(new int[]{17000,19000},new int[]{18100,18700},new int[]{1,16000})){
                var outside=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND",
                    plan->configureLongCuePlan(plan,fixture,true,invalid[0],invalid[1]));
                assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),outside)));
            }
            var wrongPart=publishVisualPlan(fixture,request,lease,jpeg,"MISMATCH","NEEDS_REVIEW",
                plan->configureLongCuePlan(plan,fixture,false,4000,14000));
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),wrongPart)));
            var interiorCut=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND",plan->{
                configureLongCuePlan(plan,fixture,true,4000,14000);
                ((ObjectNode)plan.at("/outputs/0/parts/0")).put("start_ms",4000);
            });
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),interiorCut)));
            var paired=publishVisualPlan(fixture,request,lease,List.of(),"UNAVAILABLE","NEEDS_REVIEW",plan->{
                configureLongCuePlan(plan,fixture,true,4000,14000);
                var provenance=(ObjectNode)plan.path("provenance");
                var primary=(ObjectNode)provenance.path("visual_review");
                var alternative=primary.deepCopy();
                alternative.putObject("candidate").put("start_ms",19000).put("end_ms",20000);
                var comparison=provenance.putObject("visual_comparison").put("selected","PRIMARY");
                comparison.set("primary",primary.deepCopy());
                comparison.set("alternative",alternative);
            });
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),paired)));

            var valid=publishVisualPlan(fixture,request,lease,jpeg,"SUPPORTED","FOUND",
                plan->configureLongCuePlan(plan,fixture,true,4000,14000));
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),valid).outcome());
            var ready=clips.get(request.id());
            assertEquals(18000,ready.plan().at("/outputs/0/parts/0/end_ms").intValue());
            var editedPlan=(ObjectNode)ready.plan().deepCopy();
            var editedOutput=(ObjectNode)editedPlan.at("/outputs/0");
            editedOutput.withArray("parts").remove(0);
            editedOutput.withArray("evidence_utterance_ids").remove(0);
            editedOutput.put("enabled",true);
            var saved=clips.save(request.id(),edit(ready,editedPlan.path("outputs")));
            assertEquals(ready.plan().path("provenance"),saved.plan().path("provenance"));
            clips.confirm(saved.id(),confirmation(saved));
            var timeline=send("GET","/api/clip-requests/"+saved.id()+"/revisions/"+saved.revision()
                +"/outputs/out-cause/timeline.otio?plan_hash="+saved.planHash(),null,null,false);
            assertEquals(200,timeline.statusCode());
            assertEquals(19000,JSON.readTree(timeline.body()).at("/tracks/children/0/children/0/source_range/start_time/value").intValue());
            var frame=send("GET","/api/clip-requests/"+saved.id()+"/visual-frames/f0001",null,null,false);
            assertEquals(200,frame.statusCode());
            assertArrayEquals(jpeg.getFirst(),frame.body());
            String batchPath="/api/clip-requests/"+saved.id()+"/exports";
            var created=send("POST",batchPath,exportInput(saved),null,false);
            assertEquals(200,created.statusCode());
            var batch=JSON.readTree(created.body());
            String batchId=batch.path("id").asText();
            assertEquals("CLEAN",jdbc.queryForObject("SELECT render_mode FROM export_job WHERE id=?",String.class,batchId));
            var read=send("GET","/api/exports/"+batchId,null,null,false);
            assertEquals(200,read.statusCode());
            assertEquals(batch.path("snapshot_hash"),JSON.readTree(read.body()).path("snapshot_hash"));
            var listed=send("GET",batchPath,null,null,false);
            assertEquals(200,listed.statusCode());
            assertEquals(batchId,JSON.readTree(listed.body()).at("/items/0/id").asText());
            var exportLease=jobs.claim(new ClaimRequest(batch.at("/clips/0/stage_id").asText(),
                "long-cue-export-test",UUID.randomUUID().toString()));
            assertEquals("CLAIMED",exportLease.outcome());
            var export=JSON.valueToTree(exportLease.config()).path("export");
            assertEquals(1000,export.path("duration_ms").intValue());
            assertEquals(19000,export.at("/parts/0/start_ms").intValue());
            assertEquals(20000,export.at("/parts/0/end_ms").intValue());
            assertFalse(export.toString().contains(ClipVisualReview.STAGE_PROTOCOL));
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    @ParameterizedTest @CsvSource({"16,18000,false", "17,15000,false", "17,18000,true", "18,15000,false", "18,18000,true", "35,15000,false", "35,18000,true"})
    void unavailableLongCueCanBeOutsideRetainedSpeechOnlyWithNewProtocolAndLongSource(
            int protocol,int firstCueEnd,boolean accepted) throws Exception {
        var fixture=fixture(firstCueEnd);
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("核对长原句中的画面",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(fixture.job(),input,"visual-"+UUID.randomUUID());
            if(protocol!=ClipVisualReview.DURATION_PROTOCOL)jdbc.update("UPDATE job_stage SET required_worker_protocol=? WHERE id=?",protocol,request.stage().id());
            var lease=claimVisual(request,protocol);
            var result=publishVisualPlan(fixture,request,lease,List.of(),"UNAVAILABLE","NEEDS_REVIEW",plan->{
                configureLongCuePlan(plan,fixture,false,4000,14000);
            });
            if(accepted){
                assertEquals("ACCEPTED",jobs.complete(lease.stageId(),result).outcome());
                assertEquals(0,clips.get(request.id()).budget().textCallsReserved());
            }else assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),result)));
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);
        }
    }

    private static void configureLongCuePlan(ObjectNode plan,Fixture fixture,boolean keepLongCue,int start,int end){
        var utterances=fixture.utterances();
        plan.put("duration_ms",utterances.get(3).path("end_ms").intValue());
        var output=(ObjectNode)plan.at("/outputs/0");
        var parts=output.withArray("parts");
        ((ObjectNode)parts.get(0)).set("end_ms",utterances.get(0).get("end_ms"));
        var later=(ObjectNode)parts.get(1);
        later.set("start_ms",utterances.get(2).get("start_ms"));
        later.set("end_ms",utterances.get(2).get("end_ms"));
        if(!keepLongCue){
            parts.remove(0);
            output.withArray("evidence_utterance_ids").remove(0);
        }
        var review=(ObjectNode)plan.at("/provenance/visual_review");
        review.putObject("candidate").put("start_ms",start).put("end_ms",end);
        int offset=0;
        for(var frame:review.path("frames")){
            int time=start+100+offset++*300;
            ((ObjectNode)frame).put("requested_ms",time).put("timestamp_ms",time).put("source_pts",time);
        }
    }

    private void fixtureSilentMedia(Fixture fixture) throws Exception {
        var stage=jdbc.queryForMap("SELECT id,manifest_key FROM job_stage WHERE job_id=? AND stage_type='MEDIA'",fixture.job());
        String key=(String)stage.get("manifest_key");
        var manifest=(ObjectNode)JSON.readTree(Files.readAllBytes(root.resolve(key)));
        var references=manifest.withArray("artifacts");
        var info=(ObjectNode)references.get(1);
        assertEquals("media_info",info.path("kind").asText());
        assertEquals("audio",references.remove(0).path("kind").asText());
        String infoKey=info.path("key").asText();
        var metadata=(ObjectNode)JSON.readTree(Files.readAllBytes(root.resolve(infoKey)));
        byte[] metadataBytes=JSON.writeValueAsBytes(metadata.putNull("audio_codec"));
        write(infoKey,metadataBytes);
        info.put("sha256",sha(metadataBytes));
        byte[] manifestBytes=JSON.writeValueAsBytes(manifest);
        write(key,manifestBytes);
        jdbc.update("UPDATE job_stage SET required_worker_protocol=13,manifest_hash=? WHERE id=?",sha(manifestBytes),stage.get("id"));
    }

    private ClaimResult claimVisual(ClipRequestModels.Snapshot request){
        return claimVisual(request,ClipVisualReview.DURATION_PROTOCOL);
    }

    private ClaimResult claimVisual(ClipRequestModels.Snapshot request,int protocol){
        String worker="visual-worker-"+UUID.randomUUID(),session=UUID.randomUUID().toString();
        ownWorkers.add(worker);
        app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker,session,
            List.of(ClipVisualReview.STAGE),1,request.jobId(),List.of(protocol)));
        return jobs.claim(new ClaimRequest(request.stage().id(),worker,UUID.randomUUID().toString(),request.jobId(),session));
    }

    private static ReserveRequest visualReservation(ClaimResult lease,String operation,String model){
        return new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),UUID.randomUUID().toString(),
            "a".repeat(64),operation,model,"TEXT");
    }

    private void finishVisualCall(ClaimResult lease) throws Exception {
        var call=visualReservation(lease,"clip-vision-"+"c".repeat(64),"qwen-plus");
        assertEquals("RESERVED",calls.reserve(call).outcome());
        calls.update(call.requestId(),new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));
        byte[] response=JSON.writeValueAsBytes(Map.of("fixture",true));
        String responseKey=prefix(lease)+"provider-responses/"+call.requestId()+".json";
        write(responseKey,response);
        calls.update(call.requestId(),new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),
                "SUCCEEDED",null,Map.of("total_tokens",10),responseKey,sha(response)));
    }

    private static byte[] visualJpeg(java.awt.Color color) throws Exception {
        var image=new java.awt.image.BufferedImage(32,18,java.awt.image.BufferedImage.TYPE_INT_RGB);
        var graphics=image.createGraphics();
        try{graphics.setColor(color);graphics.fillRect(0,0,32,18);}finally{graphics.dispose();}
        var bytes=new java.io.ByteArrayOutputStream();
        assertTrue(javax.imageio.ImageIO.write(image,"JPEG",bytes));
        return bytes.toByteArray();
    }

    private CompleteRequest publishVisualPlan(Fixture fixture,ClipRequestModels.Snapshot request,ClaimResult lease,
            List<byte[]> frames,String verdict,String state) throws Exception {
        return publishVisualPlan(fixture,request,lease,frames,verdict,state,null);
    }

    private CompleteRequest publishVisualComparison(Fixture fixture,ClipRequestModels.Snapshot request,ClaimResult lease,
            List<byte[]> frames,java.util.function.Consumer<ObjectNode> mutate) throws Exception {
        boolean available=!frames.isEmpty();
        return publishVisualPlan(fixture,request,lease,frames,available?"SUPPORTED":"UNAVAILABLE",available?"FOUND":"NEEDS_REVIEW",plan->{
            var provenance=(ObjectNode)plan.path("provenance");
            var combined=(ObjectNode)provenance.path("visual_review");
            var primary=combined.deepCopy().put("status",available?"MISMATCH":"UNAVAILABLE");
            var alternative=combined.deepCopy();
            primary.putObject("candidate").put("start_ms",2000).put("end_ms",3000);
            alternative.putObject("candidate").put("start_ms",0).put("end_ms",1000);
            var first=primary.putArray("frames");var second=alternative.putArray("frames");
            if(available){
                int[] timestamps={2100,2600,100,600};
                for(int i=0;i<timestamps.length;i++){
                    var frame=(ObjectNode)combined.path("frames").get(i);
                    frame.put("requested_ms",timestamps[i]).put("timestamp_ms",timestamps[i]).put("source_pts",timestamps[i]);
                    (i<2?first:second).add(frame);
                }
            }
            var comparison=provenance.putObject("visual_comparison").put("selected",available?"ALTERNATIVE":"PRIMARY");
            comparison.set("primary",primary);comparison.set("alternative",alternative);
            provenance.set("visual_review",available?alternative.deepCopy():primary.deepCopy());
            if(mutate!=null)mutate.accept(comparison);
        });
    }

    private CompleteRequest publishVisualPlan(Fixture fixture,ClipRequestModels.Snapshot request,ClaimResult lease,
            List<byte[]> frames,String verdict,String state,java.util.function.Consumer<ObjectNode> mutate) throws Exception {
        var hashes=new ArrayList<String>();
        for(byte[] frame:frames)hashes.add(sha(frame));
        var completion=publishPlan(fixture,request,lease,plan->{
            plan.putArray("goals").addObject().put("goal_id","montage").put("description","画面变化");
            ((tools.jackson.databind.node.ArrayNode)plan.path("outputs")).remove(1);
            ((ObjectNode)plan.at("/outputs/0")).put("goal_id","montage").put("status",state);
            var review=((ObjectNode)plan.path("provenance")).put("prompt_version",ClipVisualReview.prompt(lease.requiredWorkerProtocol()))
                .putObject("visual_review").put("status",verdict).put("question","画面变化了什么").put("summary","合成视觉核对");
            review.putObject("candidate").put("start_ms",0).put("end_ms",3000);
            var observations=review.putArray("frames");
            for(int i=0;i<frames.size();i++){
                byte[] frame=frames.get(i);int timestamp=100+i*2100/(frames.size()-1);
                observations.addObject().put("frame_id","f000"+(i+1))
                    .put("requested_ms",timestamp).put("timestamp_ms",timestamp).put("source_pts",timestamp)
                    .put("source_time_base","1/1000").put("sha256",hashes.get(i)).put("bytes",frame.length)
                    .put("width",32).put("height",18);
            }
            if(mutate!=null)mutate.accept(plan);
        });
        var manifest=(ObjectNode)JSON.readTree(Files.readAllBytes(root.resolve(completion.manifestKey())));
        var artifacts=(tools.jackson.databind.node.ArrayNode)manifest.path("artifacts");
        for(String kind:List.of("retrieval_index","retrieval_trace","text_execution_trace")){
            byte[] content=JSON.writeValueAsBytes(Map.of("fixture",true));
            String key=prefix(lease)+kind+".json";
            write(key,content);
            artifacts.addObject().put("kind",kind).put("key",key).put("sha256",sha(content));
        }
        for(int i=0;i<frames.size();i++){
            byte[] frame=frames.get(i);
            String key=prefix(lease)+"visual-frames/f000"+(i+1)+".jpg";
            write(key,frame);
            artifacts.addObject().put("kind","clip_visual_frame").put("key",key).put("sha256",sha(frame));
        }
        byte[] bytes=JSON.writeValueAsBytes(manifest);
        write(completion.manifestKey(),bytes);
        return new CompleteRequest(lease.attempt(),lease.runToken(),completion.manifestKey(),sha(bytes));
    }

    @Test void incompleteAndTamperedSourcesAreRejectedBeforeCreatingAnyRequest() throws Exception {
        Fixture f=fixture();jdbc.update("UPDATE analysis_job SET status='RUNNING' WHERE id=?",f.job());
        assertEquals("CLIP_SOURCE_NOT_READY",failure(()->create(f,4)));jdbc.update("UPDATE analysis_job SET status='REVIEW_READY' WHERE id=?",f.job());
        String manifest=jdbc.queryForObject("SELECT manifest_key FROM job_stage WHERE job_id=? AND stage_type='ASR'",String.class,f.job());
        Files.writeString(root.resolve(manifest),"tampered");assertEquals("ARTIFACT_HASH_MISMATCH",failure(()->create(f,4)));
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id=?",Integer.class,f.job()));
    }
    @Test void newProviderModelDoesNotChangeSourceOrExistingRequest() throws Exception {
        Fixture f=fixture();var original=jobs.get(f.job());String key="provider-"+UUID.randomUUID();
        org.springframework.test.util.ReflectionTestUtils.setField(clips,"preferredTextModel","deepseek-flash");
        try {
            var first=clips.create(f.job(),new ClipRequestModels.CreateRequest("分别找原因和方法",6),key);
            assertEquals("deepseek-flash",jdbc.queryForObject("SELECT text_model_id FROM clip_request WHERE id=?",String.class,first.id()));
            assertEquals(original,jobs.get(f.job()));
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"preferredTextModel","qwen-plus");
            assertEquals(first.id(),clips.create(f.job(),new ClipRequestModels.CreateRequest("分别找原因和方法",6),key).id());
            var second=create(f,6);assertEquals("qwen-plus",jdbc.queryForObject("SELECT text_model_id FROM clip_request WHERE id=?",String.class,second.id()));
        } finally {org.springframework.test.util.ReflectionTestUtils.setField(clips,"preferredTextModel","");}
    }
    @Test void clipBudgetIsIndependentAndUnknownDispatchCannotSpendAgain() throws Exception {
        Fixture f=fixture();var original=jobs.get(f.job());var request=create(f,1);var lease=claim(request);
        String requestId="a".repeat(64);var reservation=new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),requestId,"b".repeat(64),"intent-first","qwen-plus","TEXT");
        assertEquals("RESERVED",calls.reserve(reservation).outcome());assertEquals("EXISTING",calls.reserve(reservation).outcome());
        assertEquals(1,clips.get(request.id()).budget().textCallsReserved());assertEquals(original,jobs.get(f.job()));
        assertEquals("UPDATED",calls.update(requestId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of())).outcome());
        calls.update(requestId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"UNKNOWN_OUTCOME",null,Map.of()));
        assertEquals("MODEL_CALL_STATE_CONFLICT",failure(()->calls.update(requestId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()))));
        assertEquals("MODEL_BUDGET_EXHAUSTED",failure(()->calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),"c".repeat(64),"d".repeat(64),"intent-second","qwen-plus","TEXT"))));
        assertEquals("MODEL_KIND_CONFLICT",failure(()->calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),"e".repeat(64),"f".repeat(64),"intent-asr","paraformer-v2","ASR"))));
        assertEquals("CLIP_REQUEST",jdbc.queryForObject("SELECT owner_type FROM model_call WHERE request_id=?",String.class,requestId));
    }

    @Test void independentReviewReservesItsOwnSlotAndRequiresLedgerBackedEvidence() throws Exception {
        var f=fixture();
        String path="/api/jobs/"+f.job()+"/clip-requests";
        var input=new ClipRequestModels.CreateRequest("分别找原因和方法",3,null,"independent_v1");
        String key=UUID.randomUUID().toString(), reviewer="independent-test-model";
        org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredReviewer",reviewer);
        try {
            assertEquals(400,send("POST",path,Map.of("instruction",input.instruction(),"max_text_calls",2,"review_mode",input.reviewMode()),UUID.randomUUID().toString(),false).statusCode());
            assertEquals(200,send("GET","/api/clip-capabilities/independent-review",null,null,false).statusCode());
            var created=send("POST",path,input,key,false);
            assertEquals(200,created.statusCode());
            JsonNode response=JSON.readTree(created.body());
            var request=clips.get(response.path("id").asText());
            assertEquals("independent_v1",request.reviewMode());
            assertEquals(request.id(),clips.create(f.job(),input,key).id());
            assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.create(f.job(),new ClipRequestModels.CreateRequest(input.instruction(),3),key)));
            var capacity=app.getBean(WorkerCapacityService.class);
            String oldWorker="old-review-"+UUID.randomUUID(), oldSession=UUID.randomUUID().toString();
            String worker="clip-review-"+UUID.randomUUID(), session=UUID.randomUUID().toString();
            ownWorkers.addAll(List.of(oldWorker,worker));
            capacity.register(new WorkerModels.Registration(oldWorker,oldSession,List.of("SEGMENT"),1,f.job(),List.of(1,8)));
            assertTrue(jobs.ready("SEGMENT",10,f.job(),oldWorker,oldSession).isEmpty());
            capacity.register(new WorkerModels.Registration(worker,session,List.of("SEGMENT"),1,f.job(),List.of(1,9)));
            var lease=jobs.claim(new ClaimRequest(request.stage().id(),worker,UUID.randomUUID().toString(),f.job(),session));
            assertEquals(9,lease.requiredWorkerProtocol());
            assertEquals(reviewer,((Map<?,?>)lease.config().get("clip_request")).get("review_model_id"));
            for(int index=0;index<2;index++)
                assertEquals("RESERVED",calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),UUID.randomUUID().toString(),"a".repeat(64),"planner-"+index,"qwen-plus","TEXT")).outcome());
            assertEquals("MODEL_BUDGET_EXHAUSTED",failure(()->calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),UUID.randomUUID().toString(),"a".repeat(64),"extra-planner","qwen-plus","TEXT"))));
            assertEquals("MODEL_CONFIG_CONFLICT",failure(()->calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),UUID.randomUUID().toString(),"a".repeat(64),"invented-review","another-model","TEXT"))));
            var result=publishPlan(f,request,lease,plan->independentReport(plan,reviewer,"u2"));
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),result)));
            String judgeCall=UUID.randomUUID().toString();
            assertEquals("RESERVED",calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),judgeCall,"b".repeat(64),"review",reviewer,"TEXT")).outcome());
            calls.update(judgeCall,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));
            String responseKey=prefix(lease)+"provider-responses/"+judgeCall+".json";
            byte[] responseBytes="{\"choices\":[]}".getBytes(StandardCharsets.UTF_8);
            write(responseKey,responseBytes);
            calls.update(judgeCall,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"SUCCEEDED",null,Map.of(),responseKey,sha(responseBytes)));
            var fake=publishPlan(f,request,lease,plan->independentReport(plan,reviewer,"nonexistent-id"));
            assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),fake)));
            var valid=publishPlan(f,request,lease,plan->independentReport(plan,reviewer,"u2"));
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),valid).outcome());
            var reviewed=clips.get(request.id());
            assertEquals(3,reviewed.budget().textCallsReserved());
            assertEquals("NEEDS_REVIEW",reviewed.plan().path("outputs").get(0).path("status").asText());
            assertEquals("SUPPORTED",reviewed.plan().path("provenance").path("independent_review").path("verdicts").get(1).path("status").asText());
        } finally {
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredReviewer","");
        }
    }

    private static void independentReport(ObjectNode plan,String reviewer,String outsideEvidence) {
        ((ObjectNode)plan.path("outputs").get(0)).put("status","NEEDS_REVIEW");
        var verdicts=((ObjectNode)plan.path("provenance")).putObject("independent_review").put("model_id",reviewer).putArray("verdicts");
        verdicts.addObject().put("output_id","out-cause").put("status","DISPUTED").put("reason","条件还需要核对").putArray("evidence_utterance_ids").add(outsideEvidence);
        verdicts.addObject().put("output_id","out-method").put("status","SUPPORTED").put("reason","原句覆盖目标").putArray("evidence_utterance_ids").add("u4");
    }

    @Test void readOnlyCallLookupDoesNotReserveOrResetExhaustedBudget() throws Exception {
        Fixture f=fixture();var request=create(f,1);var lease=claim(request);
        var input=new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),"9".repeat(64),"8".repeat(64),"lookup-only","qwen-plus","TEXT");
        assertEquals("NOT_FOUND",calls.lookup(input).outcome());assertNull(calls.lookup(input).call());
        assertEquals(0,clips.get(request.id()).budget().textCallsReserved());
        calls.reserve(input);assertEquals("EXISTING",calls.lookup(input).outcome());
        assertEquals(input.requestId(),calls.lookup(input).call().requestId());
        assertEquals(1,clips.get(request.id()).budget().textCallsReserved());
        var wrongInput=new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),input.requestId(),"7".repeat(64),input.operationKey(),"qwen-plus","TEXT");
        assertEquals("MODEL_CALL_INPUT_CONFLICT",failure(()->calls.lookup(wrongInput)));
        var stale=new ReserveRequest(lease.stageId(),lease.attempt(),"stale-token-00000000",input.requestId(),input.inputHash(),input.operationKey(),"qwen-plus","TEXT");
        assertEquals("STALE_ATTEMPT",failure(()->calls.lookup(stale)));
        assertEquals(1,clips.get(request.id()).budget().textCallsReserved());
    }

    @Test void queuedCancellationIsIdempotentAndLeavesAnalysisAndDraftUntouched() throws Exception {
        Fixture f=fixture();var before=jobs.get(f.job());var request=create(f,4);
        var cancelled=clips.cancel(request.id());assertEquals("CANCELLED",cancelled.status());assertEquals("CANCELLED",cancelled.stage().status());
        assertEquals(cancelled,clips.cancel(request.id()));assertEquals("NO_WORK",claim(cancelled).outcome());
        clips.refreshLocked(request.id());assertEquals(cancelled,clips.get(request.id()));
        assertEquals(before,jobs.get(f.job()));assertEquals(0,cancelled.budget().textCallsReserved());
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM review_document WHERE job_id=?",Integer.class,f.job()));
    }

    @Test void runningCancellationFencesLateResultsButDispatchedCallsCanSettle() throws Exception {
        Fixture f=fixture();var before=jobs.get(f.job());var request=create(f,4);var lease=claim(request);
        var completion=publishPlan(f,request,lease,null);String callId="6".repeat(64);
        calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),callId,"5".repeat(64),"cancelled-dispatch","qwen-plus","TEXT"));
        calls.update(callId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));
        var cancelled=clips.cancel(request.id());assertEquals(1,cancelled.budget().textCallsReserved());
        Map<String,Object> row=jdbc.queryForMap("SELECT run_token,worker_id,worker_session_id,lease_until,hard_deadline_at FROM job_stage WHERE id=?",lease.stageId());assertTrue(row.values().stream().allMatch(Objects::isNull));
        assertEquals("STALE_ATTEMPT",failure(()->jobs.heartbeat(lease.stageId(),new Credential(lease.attempt(),lease.runToken()))));
        assertEquals("STALE_ATTEMPT",failure(()->jobs.complete(lease.stageId(),completion)));
        assertEquals("STALE_ATTEMPT",failure(()->calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),"4".repeat(64),"3".repeat(64),"after-cancel","qwen-plus","TEXT"))));
        assertEquals("UPDATED",calls.update(callId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"UNKNOWN_OUTCOME",null,Map.of())).outcome());
        assertEquals("UPDATED",calls.update(callId,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"SUCCEEDED",null,Map.of("total_tokens",12))).outcome());
        assertEquals("CANCELLED",clips.get(request.id()).status());assertEquals(before,jobs.get(f.job()));
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_revision WHERE request_id=?",Integer.class,request.id()));
    }

    @Test void resumeCreatesOneIndependentRoundWithCurrentProviderAndFrozenSource() throws Exception {
        Fixture f=fixture();var before=jobs.get(f.job());var old=create(f,2);var lease=claim(old);
        calls.reserve(new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),"2".repeat(64),"1".repeat(64),"old-budget","qwen-plus","TEXT"));
        var cancelled=clips.cancel(old.id());String key="resume-"+UUID.randomUUID();
        org.springframework.test.util.ReflectionTestUtils.setField(clips,"preferredTextModel","deepseek-flash");
        try {
            var first=CompletableFuture.supplyAsync(()->clips.resume(old.id(),new ClipRequestModels.ResumeRequest(3),key));
            var second=CompletableFuture.supplyAsync(()->clips.resume(old.id(),new ClipRequestModels.ResumeRequest(3),key));
            var resumed=first.join();assertEquals(resumed.id(),second.join().id());
            assertNotEquals(old.id(),resumed.id());assertNotEquals(old.stage().id(),resumed.stage().id());
            assertEquals(old.id(),resumed.resumedFromRequestId());assertEquals(old.jobId(),resumed.jobId());assertEquals(old.videoId(),resumed.videoId());
            assertEquals(old.source(),resumed.source());assertEquals(old.instruction(),resumed.instruction());assertEquals(old.utterances(),resumed.utterances());
            assertEquals(3,resumed.budget().maxTextCalls());assertEquals(0,resumed.budget().textCallsReserved());assertEquals(0,resumed.stage().attempt());
            assertEquals("deepseek-flash",jdbc.queryForObject("SELECT text_model_id FROM clip_request WHERE id=?",String.class,resumed.id()));
            assertEquals(2,clips.list(f.job()).items().size());assertEquals(cancelled,clips.get(old.id()));assertEquals(before,jobs.get(f.job()));
            var newLease=claim(resumed);assertEquals(0,newLease.config().get("max_asr_submissions"));
            assertTrue(newLease.artifacts().stream().anyMatch(a->a.stageType().equals("ASR")));
            assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.resume(old.id(),new ClipRequestModels.ResumeRequest(4),key)));
        } finally {org.springframework.test.util.ReflectionTestUtils.setField(clips,"preferredTextModel","");}
    }

    @Test void readyPlansCannotBeCancelledOrResumedAndInvalidRoundsAreRejected() throws Exception {
        Fixture f=fixture();var request=ready(f);String key="resume-"+UUID.randomUUID();
        assertEquals("CLIP_REQUEST_NOT_CANCELLABLE",failure(()->clips.cancel(request.id())));
        assertEquals("CLIP_REQUEST_NOT_RESUMABLE",failure(()->clips.resume(request.id(),new ClipRequestModels.ResumeRequest(4),key)));
        assertEquals(request,clips.get(request.id()));var pending=create(f,4);
        assertEquals("CLIP_REQUEST_NOT_RESUMABLE",failure(()->clips.resume(pending.id(),null,key)));
        clips.cancel(pending.id());assertEquals("INVALID_CLIP_REQUEST",failure(()->clips.resume(pending.id(),new ClipRequestModels.ResumeRequest(25),key)));
        assertEquals("INVALID_CLIP_REQUEST",failure(()->clips.resume(pending.id(),new ClipRequestModels.ResumeRequest(0),key)));
        assertEquals("INVALID_CLIP_REQUEST",failure(()->clips.resume(pending.id(),null,"unsafe/key")));
    }

    @Test void failedRecoveryChecksSourceAgainAndDoesNotReuseAnOldAcceptedCreateKey() throws Exception {
        Fixture f=fixture();String createKey="ordinary-"+UUID.randomUUID();var old=clips.create(f.job(),new ClipRequestModels.CreateRequest("继续找原因",4),createKey);var l=claim(old);
        jobs.fail(l.stageId(),new FailRequest(l.attempt(),l.runToken(),"TEXT_RETRIES_EXHAUSTED",false));
        assertEquals("FAILED",clips.get(old.id()).status());
        assertEquals("CLIP_REQUEST_NOT_CANCELLABLE",failure(()->clips.cancel(old.id())));
        assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.resume(old.id(),null,createKey)));
        jdbc.update("UPDATE clip_request SET transcript_hash=? WHERE id=?","f".repeat(64),old.id());
        assertEquals("CLIP_RESUME_SOURCE_CHANGED",failure(()->clips.resume(old.id(),null,"changed-"+UUID.randomUUID())));
        assertEquals(1,clips.list(f.job()).items().size());
        jdbc.update("UPDATE clip_request SET transcript_hash=? WHERE id=?",old.source().transcriptHash(),old.id());
        String manifest=jdbc.queryForObject("SELECT manifest_key FROM job_stage WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='ASR'",String.class,f.job());
        Files.writeString(root.resolve(manifest),"tampered");
        assertEquals("ARTIFACT_HASH_MISMATCH",failure(()->clips.resume(old.id(),null,"tampered-"+UUID.randomUUID())));
        assertEquals(1,clips.list(f.job()).items().size());
    }

    @Test void recoveryHttpRoutesKeepLineageAndReplayTheAcceptedNewRequest() throws Exception {
        Fixture f=fixture();var old=create(f,4);
        var cancelled=send("POST","/api/clip-requests/"+old.id()+"/cancel",Map.of(),null,false);assertEquals(200,cancelled.statusCode());
        assertEquals("CANCELLED",JSON.readTree(cancelled.body()).path("status").asText());
        String path="/api/clip-requests/"+old.id()+"/resume",key="http-resume-"+UUID.randomUUID();
        var resumed=send("POST",path,Map.of("max_text_calls",5),key,false);assertEquals(200,resumed.statusCode());
        JsonNode result=JSON.readTree(resumed.body());assertEquals(old.id(),result.path("resumed_from_request_id").asText());assertEquals(5,result.path("budget").path("max_text_calls").asInt());
        assertEquals(result,JSON.readTree(send("POST",path,Map.of("max_text_calls",5),key,false).body()));
        assertEquals(400,send("POST",path,Map.of("max_text_calls",5),null,false).statusCode());
    }
    @Test void concurrentReservationsCannotOverspendLastClipSlot() throws Exception {
        Fixture f=fixture();var request=create(f,1);var lease=claim(request);
        var a=CompletableFuture.supplyAsync(()->reserveOutcome(lease,"a"));var b=CompletableFuture.supplyAsync(()->reserveOutcome(lease,"b"));
        var outcomes=List.of(a.join(),b.join());assertEquals(1,outcomes.stream().filter("RESERVED"::equals).count());assertEquals(1,outcomes.stream().filter("MODEL_BUDGET_EXHAUSTED"::equals).count());
        assertEquals(0,jobs.get(f.job()).budget().textCallsReserved());
    }
    @Test void planCompletionPublishesIndependentUnselectedRevisionAndOldCallbackIsIdempotent() throws Exception {
        Fixture f=fixture();var original=jobs.get(f.job());var request=create(f,6);var lease=claim(request);var result=publishPlan(f,request,lease,null);
        assertEquals("ACCEPTED",jobs.complete(lease.stageId(),result).outcome());assertEquals("ALREADY_APPLIED",jobs.complete(lease.stageId(),result).outcome());
        var ready=clips.get(request.id());assertEquals("PLAN_READY",ready.status());assertFalse(ready.plan().path("outputs").get(0).path("enabled").asBoolean());assertNotNull(ready.planHash());assertEquals(original,jobs.get(f.job()));
        assertEquals("CLIP_PLAN_EMPTY_SELECTION",failure(()->clips.confirm(request.id(),JSON.valueToTree(Map.of("revision",0,"plan_hash",ready.planHash())))));
        assertEquals(1,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_revision WHERE request_id=?",Integer.class,request.id()));
    }
    @Test void invalidAutomaticPlanCannotPublishOrSelectForeignSource() throws Exception {
        Fixture f=fixture();var request=create(f,6);var lease=claim(request);
        var bad=publishPlan(f,request,lease,p->((ObjectNode)p).put("request_id",UUID.randomUUID().toString()));
        assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),bad)));assertEquals("RUNNING",clips.get(request.id()).status());assertNull(clips.get(request.id()).plan());
    }
    @Test void sourceIntervalsExclusionsAndGoalCoverageAreEnforced() throws Exception {
        Fixture f=fixture();var request=ready(f);JsonNode original=request.plan();
        List<java.util.function.Consumer<ObjectNode>> corruptions=List.of(
            p->((ObjectNode)p.path("outputs").get(0).path("parts").get(0)).put("start_ms",5),
            p->((ObjectNode)p.path("outputs").get(0).path("parts").get(0)).put("start_utterance_id","foreign"),
            p->((ObjectNode)p.path("outputs").get(0).path("excluded").get(0)).put("utterance_id","u1"),
            p->((ObjectNode)p.path("outputs").get(0)).put("status","NOT_FOUND"),
            p->((ObjectNode)p.path("outputs").get(1)).put("goal_id","cause"));
        for(var corrupt:corruptions){ObjectNode p=(ObjectNode)original.deepCopy();corrupt.accept(p);assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(request.id(),edit(request,p.path("outputs")))));}
        assertEquals(0,clips.get(request.id()).revision());
    }
    @Test void staleManualEditsAreRejectedAndConfirmedExportKeepsImmutablePlan() throws Exception {
        Fixture f=fixture();var request=ready(f);var selected=select(request);
        assertEquals("CLIP_PLAN_REVISION_CONFLICT",failure(()->clips.save(request.id(),edit(request,request.plan().path("outputs")))));
        clips.confirm(selected.id(),confirmation(selected));var batch=exports.createClipRequest(selected.id(),exportInput(selected));
        assertEquals(selected.id(),batch.clipRequestId());assertEquals(2,batch.clips().size());
        var cause=batch.clips().stream().filter(c->c.segmentId().equals("out-cause")).findFirst().orElseThrow();assertEquals(2,cause.parts().size());assertEquals(2000,cause.durationMs());assertEquals(0,cause.startMs());assertEquals(3000,cause.endMs());
        assertEquals(batch.id(),exports.createClipRequest(selected.id(),exportInput(selected)).id());assertTrue(exports.list(f.job(),100,0).items().isEmpty());assertEquals(1,exports.listClipRequest(selected.id()).items().size());
        ObjectNode outputs=(ObjectNode)selected.plan().deepCopy();((ObjectNode)outputs.path("outputs").get(0)).put("title","new title");clips.save(selected.id(),edit(selected,outputs.path("outputs")));
        assertEquals(batch.snapshotHash(),exports.get(batch.id()).snapshotHash());assertEquals(batch.id(),exports.createClipRequest(selected.id(),exportInput(selected)).id());
        app.close();startContext();assertEquals(batch.snapshotHash(),exports.get(batch.id()).snapshotHash());assertEquals(2,clips.get(selected.id()).revision());
    }
    @Test void downloadsFrozenTimelineWithSyncedTracksAndEvidenceBeforeAnyRender() throws Exception {
        Fixture source = fixture();
        var selected = select(ready(source));
        String direct = "/api/clip-requests/" + selected.id() + "/revisions/" + selected.revision()
                + "/outputs/out-cause/timeline.otio?plan_hash=" + selected.planHash();
        assertEquals(409, send("GET", direct, null, null, false).statusCode());
        clips.confirm(selected.id(), confirmation(selected));
        var before = jobs.get(source.job());
        var directResponse = send("GET", direct, null, null, false);
        assertEquals(200, directResponse.statusCode());
        assertTrue(exports.listClipRequest(selected.id()).items().isEmpty());
        assertEquals(before, jobs.get(source.job()));
        assertEquals(404, send("GET", direct.replace("out-cause", "absent"), null, null, false).statusCode());
        assertEquals(409, send("GET", direct.replace(selected.planHash(), "f".repeat(64)), null, null, false).statusCode());
        var batch = exports.createClipRequest(selected.id(), exportInput(selected));
        var cause = batch.clips().stream().filter(c -> c.segmentId().equals("out-cause")).findFirst().orElseThrow();
        String path = "/api/exports/" + batch.id() + "/clips/" + cause.id() + "/timeline.otio";
        var download = http.send(HttpRequest.newBuilder(base.resolve(path)).GET().build(),
                HttpResponse.BodyHandlers.ofFile(root.resolve("downloaded-intent-timeline.otio")));
        assertEquals(200, download.statusCode());
        byte[] bytes = Files.readAllBytes(download.body());
        assertEquals('"' + sha(bytes) + '"', download.headers().firstValue("etag").orElseThrow());
        assertEquals("attachment; filename=\"livecut-" + cause.id() + ".otio\"",
                download.headers().firstValue("content-disposition").orElseThrow());
        JsonNode timeline = JSON.readTree(bytes);
        JsonNode proof = timeline.at("/metadata/livecut");
        assertEquals(source.hash(), proof.path("source_sha256").asText());
        assertEquals(selected.planHash(), proof.path("plan_hash").asText());
        assertEquals(selected.revision(), proof.path("approved_revision").longValue());
        assertEquals(batch.snapshotHash(), proof.path("snapshot_hash").asText());
        assertEquals(selected.source().transcriptHash(), proof.path("transcript_hash").asText());
        var tracks = timeline.at("/tracks/children");
        assertEquals(2, tracks.size());
        assertEquals("Video", tracks.get(0).path("kind").asText());
        assertEquals("Audio", tracks.get(1).path("kind").asText());
        for (JsonNode track : tracks) {
            JsonNode parts = track.path("children");
            assertEquals(2, parts.size());
            for (int n = 0; n < 2; n++) {
                JsonNode part = parts.get(n);
                assertEquals(2000 * n, part.at("/source_range/start_time/value").intValue());
                assertEquals(1000, part.at("/source_range/duration/value").intValue());
                assertEquals(1000, part.at("/source_range/duration/rate").intValue());
                assertEquals("./intent-synthetic.mp4", part.at("/media_reference/target_url").asText());
                assertEquals(4000, part.at("/media_reference/available_range/duration/value").intValue());
                assertEquals(n == 0 ? "u1" : "u3", part.at("/metadata/livecut/start_utterance_id").asText());
            }
        }
        var marker = tracks.get(0).at("/children/1/markers/0");
        assertEquals("u3", marker.at("/metadata/livecut/utterance_id").asText());
        assertEquals(source.utterances().get(2).path("text").asText(), marker.path("name").asText());
        assertEquals(2000, marker.at("/marked_range/start_time/value").intValue());
        assertEquals(0, tracks.get(1).at("/children/1/markers").size());
        assertEquals(batch, exports.get(batch.id()), "A timeline download may not enqueue, claim or render a stage");
        JsonNode directTimeline = JSON.readTree(directResponse.body());
        assertEquals(tracks, directTimeline.at("/tracks/children"));
        assertEquals(selected.planHash(), directTimeline.at("/metadata/livecut/plan_hash").asText());
        assertFalse(directTimeline.at("/metadata/livecut").has("export_id"));

        JsonNode updated = selected.plan().path("outputs").deepCopy();
        ((ObjectNode) updated.get(0)).put("title", "new draft");
        clips.save(selected.id(), edit(selected, updated));
        assertArrayEquals(bytes, send("GET", path, null, null, false).body());
        assertArrayEquals(directResponse.body(), send("GET", direct, null, null, false).body());
        assertEquals(404, send("GET", path.replace(cause.id(), UUID.randomUUID().toString()), null, null, false).statusCode());
        jdbc.update("UPDATE export_clip SET source_parts_json=? WHERE id=?", "[{\"start_ms\":0,\"end_ms\":3000}]", cause.id());
        assertEquals("EXPORT_SNAPSHOT_INVALID", failure(() -> exports.editableTimeline(batch.id(), cause.id())));
        var storage = JSON.readTree(jdbc.queryForObject("SELECT source_json FROM clip_request WHERE id=?", String.class, selected.id()));
        ((ObjectNode)storage.path("utterances").get(0)).put("text", "changed quote");
        jdbc.update("UPDATE clip_request SET source_json=? WHERE id=?", ClipRequestService.canonicalJson(storage), selected.id());
        assertEquals("CLIP_SOURCE_INVALID", failure(() -> exports.confirmedTimeline(selected.id(), selected.revision(),
                "out-cause", selected.planHash(), null)));

        // The CI reader imports these actual HTTP attachments with the official OTIO library.
        Path interoperability = Files.createDirectories(Path.of("target", "otio-check"));
        Files.write(interoperability.resolve("confirmed-http.otio"), bytes);
        Files.write(interoperability.resolve("confirmed-plan.otio"), directResponse.body());
    }
    @Test void partialGoalsRemainExplicitAndOnlyFoundSelectionCanExport() throws Exception {
        Fixture f=fixture();var r=create(f,4);var lease=claim(r);var completion=publishPlan(f,r,lease,p->{ObjectNode out=(ObjectNode)p.path("outputs").get(1);out.put("status","NOT_FOUND").put("reason","not discussed");out.putArray("parts");out.putArray("evidence_utterance_ids");});jobs.complete(lease.stageId(),completion);
        var ready=clips.get(r.id());ObjectNode selected=(ObjectNode)ready.plan().deepCopy();((ObjectNode)selected.path("outputs").get(0)).put("enabled",true);var saved=clips.save(r.id(),edit(ready,selected.path("outputs")));clips.confirm(r.id(),confirmation(saved));assertEquals(1,exports.createClipRequest(r.id(),exportInput(saved)).clips().size());
        ((ObjectNode)selected.path("outputs").get(1)).put("enabled",true);assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(r.id(),edit(saved,selected.path("outputs")))));
    }
    @Test void httpPlanEditsCannotRelabelUnresolvedOutputsOrReplaceTheirIdentities() throws Exception {
        for(String state:List.of("NOT_FOUND","NEEDS_REVIEW")){
            Fixture f=fixture();var ready=readyWithStatus(f,state);var original=jobs.get(f.job());
            ObjectNode promoted=(ObjectNode)ready.plan().deepCopy();ObjectNode output=(ObjectNode)promoted.path("outputs").get(1);
            output.put("status","FOUND").put("enabled",true);
            // NOT_FOUND has no parts: provide legitimate source references so shape checks alone cannot catch the promotion.
            output.putArray("parts").addObject().put("start_utterance_id","u4").put("end_utterance_id","u4").put("start_ms",3000).put("end_ms",4000);
            output.putArray("evidence_utterance_ids").add("u4");
            var relabelled=send("PUT","/api/clip-requests/"+ready.id()+"/plan",edit(ready,promoted.path("outputs")),null,false);
            assertEquals(400,relabelled.statusCode());assertEquals("INVALID_CLIP_PLAN",JSON.readTree(relabelled.body()).path("error_code").asText());
            ObjectNode renamed=(ObjectNode)ready.plan().deepCopy();((ObjectNode)renamed.path("outputs").get(1)).put("output_id","forged-output");
            assertEquals(400,send("PUT","/api/clip-requests/"+ready.id()+"/plan",edit(ready,renamed.path("outputs")),null,false).statusCode());
            // Swapping two existing IDs is no substitute for retaining each goal/output association.
            ((ObjectNode)renamed.path("outputs").get(0)).put("output_id","out-method");((ObjectNode)renamed.path("outputs").get(1)).put("output_id","out-cause");
            assertEquals(400,send("PUT","/api/clip-requests/"+ready.id()+"/plan",edit(ready,renamed.path("outputs")),null,false).statusCode());
            assertEquals(ready,clips.get(ready.id()));assertEquals(original,jobs.get(f.job()));
            assertEquals(1,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_revision WHERE request_id=?",Integer.class,ready.id()));
        }
    }
    @Test void foundReviewEditsKeepValidPartExclusionAndSelectionChanges() throws Exception {
        Fixture f=fixture();var ready=ready(f);var original=jobs.get(f.job());ObjectNode edited=(ObjectNode)ready.plan().deepCopy();
        ObjectNode exchangedGoals=(ObjectNode)ready.plan().deepCopy();((ObjectNode)exchangedGoals.path("outputs").get(0)).put("goal_id","method");((ObjectNode)exchangedGoals.path("outputs").get(1)).put("goal_id","cause");
        assertEquals(400,send("PUT","/api/clip-requests/"+ready.id()+"/plan",edit(ready,exchangedGoals.path("outputs")),null,false).statusCode());
        ObjectNode cause=(ObjectNode)edited.path("outputs").get(0);cause.put("title","人工核对后的原因").put("enabled",true);
        cause.putArray("parts").addObject().put("start_utterance_id","u1").put("end_utterance_id","u1").put("start_ms",0).put("end_ms",1000);
        cause.putArray("evidence_utterance_ids").add("u1");cause.withArray("excluded").addObject().put("utterance_id","u3").put("reason","人工移除重复解释");
        var saved=send("PUT","/api/clip-requests/"+ready.id()+"/plan",edit(ready,edited.path("outputs")),null,false);assertEquals(200,saved.statusCode());
        var selected=clips.get(ready.id());assertEquals(1,selected.revision());assertEquals("FOUND",selected.plan().path("outputs").get(0).path("status").asText());
        assertEquals(200,send("POST","/api/clip-requests/"+ready.id()+"/confirm",confirmation(selected),null,false).statusCode());
        var exported=send("POST","/api/clip-requests/"+ready.id()+"/exports",exportInput(selected),null,false);assertEquals(200,exported.statusCode());
        JsonNode clip=JSON.readTree(exported.body()).path("clips").get(0);assertEquals("人工核对后的原因",clip.path("title").asText());assertEquals(1,clip.path("parts").size());assertEquals(1000,clip.path("duration_ms").asLong());
        assertEquals(original,jobs.get(f.job()));assertEquals(ready.budget(),clips.get(ready.id()).budget());
        assertEquals(ready.plan(),JSON.readTree(jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=0",String.class,ready.id())));
    }
    @Test void legacyRelabelledDraftCannotBeConfirmedOrUsedAsTheNextReviewAuthority() throws Exception {
        Fixture f=fixture();var ready=readyWithStatus(f,"NEEDS_REVIEW");var original=jobs.get(f.job());
        ObjectNode promoted=(ObjectNode)ready.plan().deepCopy();((ObjectNode)promoted.path("outputs").get(1)).put("status","FOUND").put("enabled",true);
        var legacy=persistLegacyRevision(ready,promoted,false);String originalLegacy=jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=1",String.class,ready.id());
        assertEquals(200,send("GET","/api/clip-requests/"+ready.id(),null,null,false).statusCode());
        var rejected=send("POST","/api/clip-requests/"+ready.id()+"/confirm",confirmation(legacy),null,false);assertEquals(400,rejected.statusCode());assertEquals("INVALID_CLIP_PLAN",JSON.readTree(rejected.body()).path("error_code").asText());
        assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(legacy.id(),edit(legacy,legacy.plan().path("outputs")))));
        assertTrue(clips.get(ready.id()).confirmedRevisions().isEmpty());assertEquals(legacy,clips.get(ready.id()));
        // Correcting the submitted review back to the automatic status is allowed; the old malformed revision remains untouched.
        ObjectNode corrected=(ObjectNode)ready.plan().deepCopy();((ObjectNode)corrected.path("outputs").get(0)).put("enabled",true);
        var repaired=clips.save(ready.id(),edit(legacy,corrected.path("outputs")));clips.confirm(repaired.id(),confirmation(repaired));assertEquals(1,exports.createClipRequest(repaired.id(),exportInput(repaired)).clips().size());
        assertEquals(originalLegacy,jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=1",String.class,ready.id()));
        assertEquals(original,jobs.get(f.job()));assertEquals(ready.budget(),clips.get(ready.id()).budget());
    }
    @Test void alreadyConfirmedLegacyIdentityChangesStayReadableButCannotCreateNewExports() throws Exception {
        Fixture f=fixture();var selected=select(readyWithStatus(f,"FOUND"));clips.confirm(selected.id(),confirmation(selected));var existing=exports.createClipRequest(selected.id(),exportInput(selected));
        ObjectNode changed=(ObjectNode)selected.plan().deepCopy();((ObjectNode)changed.path("outputs").get(1)).put("output_id","historical-forged-output");
        var legacy=persistLegacyRevision(selected,changed,true);var before=clips.get(legacy.id());
        assertEquals(200,send("GET","/api/clip-requests/"+legacy.id(),null,null,false).statusCode());
        assertTrue(before.confirmedRevisions().contains(legacy.revision()));
        assertEquals("INVALID_CLIP_PLAN",failure(()->clips.confirm(legacy.id(),confirmation(legacy))));
        assertEquals("INVALID_CLIP_PLAN",failure(()->exports.createClipRequest(legacy.id(),exportInput(legacy))));
        assertEquals(before,clips.get(legacy.id()));assertEquals(existing,exports.get(existing.id()));assertEquals(existing.id(),exports.createClipRequest(selected.id(),exportInput(selected)).id());
    }
    @Test void missingOrTamperedAutomaticRevisionCannotBeReplacedByTheCurrentDraft() throws Exception {
        Fixture f=fixture();var selected=select(ready(f));String original=jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=0",String.class,selected.id());
        jdbc.update("UPDATE clip_plan_revision SET plan_hash=? WHERE request_id=? AND revision=0","0".repeat(64),selected.id());
        assertEquals("CLIP_PLAN_SOURCE_INVALID",failure(()->clips.confirm(selected.id(),confirmation(selected))));
        assertEquals("CLIP_PLAN_SOURCE_INVALID",failure(()->clips.save(selected.id(),edit(selected,selected.plan().path("outputs")))));
        assertEquals(original,jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=0",String.class,selected.id()));
        jdbc.update("DELETE FROM clip_plan_revision WHERE request_id=? AND revision=0",selected.id());
        assertEquals("CLIP_PLAN_SOURCE_INVALID",failure(()->clips.confirm(selected.id(),confirmation(selected))));
        assertEquals(selected,clips.get(selected.id()));
    }
    @Test void reclaimedClipAttemptRejectsOldResultWithoutChangingSourceJob() throws Exception {
        Fixture f=fixture();var before=jobs.get(f.job());var r=create(f,4);var first=claim(r);var result=publishPlan(f,r,first,null);jdbc.update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6),INTERVAL 1 SECOND) WHERE id=?",first.stageId());jobs.recoverExpired();var second=claim(clips.get(r.id()));assertEquals(2,second.attempt());assertEquals("STALE_ATTEMPT",failure(()->jobs.complete(first.stageId(),result)));assertEquals(before,jobs.get(f.job()));
    }
    @Test void composedManifestChecksExactPartsAndSummedOutputDuration() throws Exception {
        Fixture f=fixture();var r=select(ready(f));clips.confirm(r.id(),confirmation(r));var batch=exports.createClipRequest(r.id(),exportInput(r));var clip=batch.clips().stream().filter(c->c.segmentId().equals("out-cause")).findFirst().orElseThrow();var lease=jobs.claim(new ClaimRequest(clip.stageId(),"intent-export-test",UUID.randomUUID().toString()));
        var config=(Map<?,?>)lease.config().get("export");assertEquals(2000L,config.get("duration_ms"));assertEquals(r.id(),config.get("clip_request_id"));
        CompleteRequest completion=publishExport(lease,config,false);assertEquals("ACCEPTED",jobs.complete(lease.stageId(),completion).outcome());assertEquals("SUCCEEDED",exports.get(batch.id()).clips().stream().filter(c->c.id().equals(clip.id())).findFirst().orElseThrow().status());
        assertTrue(exports.manifest(batch.id()).clips().stream().filter(c->c.clipId().equals(clip.id())).findFirst().orElseThrow().parts().size()==2);
        var other=exports.createClipRequest(r.id(),exportInput(r));assertEquals(batch.id(),other.id());
        JsonNode downloaded=JSON.readTree(send("GET","/api/exports/"+batch.id()+"/manifest",null,null,false).body());assertEquals(r.id(),downloaded.path("clip_request_id").asText());
    }
    @Test void videoPackagePreservesSelectedComposedSourceAndIgnoresCorruptUnselectedSuccessfulClip()throws Exception{
        Fixture f=fixture();var r=select(ready(f));clips.confirm(r.id(),confirmation(r));var batch=exports.createClipRequest(r.id(),exportInput(r));
        for(var clip:batch.clips()){
            var lease=jobs.claim(new ClaimRequest(clip.stageId(),"video-package-synthetic",UUID.randomUUID().toString()));
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),publishExport(lease,(Map<?,?>)lease.config().get("export"),false)).outcome());
        }
        var selected=batch.clips().stream().filter(clip->clip.segmentId().equals("out-cause")).findFirst().orElseThrow();
        var unselected=batch.clips().stream().filter(clip->clip.segmentId().equals("out-method")).findFirst().orElseThrow();
        byte[] selectedBytes=Files.readAllBytes(exports.content(batch.id(),selected.id()).path());
        Path unselectedFile=exports.content(batch.id(),unselected.id()).path();
        Files.write(unselectedFile,new byte[]{3,2,1,0});
        jdbc.update("UPDATE export_clip SET source_parts_json=?,topic_title=? WHERE id=?","[]","损坏的未选片元数据",unselected.id());
        assertEquals("SUCCEEDED",jdbc.queryForObject("SELECT status FROM job_stage WHERE id=?",String.class,unselected.stageId()));

        var admitted=exports.videoPackagePlan(batch.id(),List.of(selected.id()));
        assertEquals(r.id(),admitted.clipRequestId());assertEquals(1,admitted.clips().size());
        assertEquals(2,admitted.clips().getFirst().parts().size());assertEquals(2000,admitted.clips().getFirst().durationMs());
        assertEquals(3000,admitted.clips().getFirst().endMs()-admitted.clips().getFirst().startMs());
        assertEquals(4,exports.videoPackageContent(admitted,admitted.clips().getFirst()).sizeBytes());
        var delivery=app.getBean(ExportVideoDeliveryService.class);
        try(var ready=delivery.bundle(batch.id(),List.of(selected.id()));ZipFile zip=new ZipFile(ready.path().toFile(),StandardCharsets.UTF_8)){
            assertEquals(Set.of("clips/001-"+selected.id()+".mp4","README.txt","manifest.json"),new HashSet<>(zip.stream().map(entry->entry.getName()).toList()));
            assertArrayEquals(selectedBytes,zip.getInputStream(zip.getEntry("clips/001-"+selected.id()+".mp4")).readAllBytes());
            JsonNode manifest=JSON.readTree(zip.getInputStream(zip.getEntry("manifest.json")).readAllBytes());
            assertEquals("export_video_package",manifest.path("data_kind").asText());assertEquals(r.id(),manifest.path("clip_request_id").asText());
            assertEquals(f.job(),manifest.path("job_id").asText());assertEquals(f.video(),manifest.path("video_id").asText());assertEquals(f.hash(),manifest.path("source_video_sha256").asText());
            assertEquals(batch.snapshotHash(),manifest.path("snapshot_hash").asText());assertEquals(r.revision(),manifest.path("approved_revision").longValue());
            assertEquals("h264-aac-v1",manifest.path("profile").asText());assertEquals("CLEAN",manifest.path("render_mode").asText());
            JsonNode clip=manifest.path("clips").get(0);assertEquals(1,manifest.path("clips").size());assertEquals(selected.id(),clip.path("clip_id").asText());
            assertEquals("out-cause",clip.path("segment_id").asText());assertEquals(0,clip.path("start_ms").longValue());assertEquals(3000,clip.path("end_ms").longValue());assertEquals(2000,clip.path("duration_ms").longValue());
            assertEquals(JSON.readTree("[{\"start_ms\":0,\"end_ms\":1000},{\"start_ms\":2000,\"end_ms\":3000}]"),clip.path("parts"));
            assertEquals(sha(selectedBytes),clip.path("file").path("sha256").asText());assertFalse(clip.has("caption_revision"));
        }
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM caption_document WHERE export_id=?",Integer.class,batch.id()));
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?",Integer.class,f.job()));
        jdbc.update("UPDATE export_clip SET source_parts_json=? WHERE id=?","[{\"start_ms\":0,\"end_ms\":1000}]",selected.id());
        assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->exports.videoPackagePlan(batch.id(),List.of(selected.id()))));
        assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->exports.videoPackageContent(admitted,admitted.clips().getFirst())));
        assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->delivery.bundle(batch.id(),List.of(selected.id()))));
        try(var temporary=Files.list(root.resolve("delivery-tmp"))){assertEquals(0,temporary.count());}
    }
    @Test void changedPartOrderOrOmittedExclusionCannotMasqueradeAsFrozenExport() throws Exception {
        Fixture f=fixture();var r=select(ready(f));clips.confirm(r.id(),confirmation(r));var batch=exports.createClipRequest(r.id(),exportInput(r));var clip=batch.clips().stream().filter(c->c.segmentId().equals("out-cause")).findFirst().orElseThrow();var lease=jobs.claim(new ClaimRequest(clip.stageId(),"intent-export-test",UUID.randomUUID().toString()));var config=(Map<?,?>)lease.config().get("export");var broken=publishExport(lease,config,true);assertEquals("INVALID_MANIFEST",failure(()->jobs.complete(lease.stageId(),broken)));
    }
    @Test void httpApiIsIndependentAndPublicPlanDoesNotLeakPrivateExecutionPaths() throws Exception {
        Fixture f=fixture();String path="/api/jobs/"+f.job()+"/clip-requests";
        var response=send("POST",path,Map.of("instruction","find causes","max_text_calls",4),"http-"+UUID.randomUUID(),false);assertEquals(200,response.statusCode());JsonNode r=JSON.readTree(response.body());assertEquals(1,JSON.readTree(send("GET",path,null,null,false).body()).path("items").size());
        String body=new String(send("GET","/api/clip-requests/"+r.path("id").asText(),null,null,false).body(),StandardCharsets.UTF_8);for(String secret:List.of("run_token","manifest_key","transcript_key","source_json","jobs/",KEY))assertFalse(body.contains(secret));
    }
    @Test void textProgressIsFencedPublicAndDoesNotTouchCompletedSource() throws Exception {
        Fixture f=fixture();var r=create(f,6);var l=claim(r);var original=jobs.get(f.job());
        var progress=Map.of("state","RETRY_WAIT","attempt_number",2,"max_attempts",3,"provider","primary","model_id","qwen-plus","timeout_seconds",90,"elapsed_seconds",90,"retry_in_seconds",2);
        String path="/internal/stages/"+l.stageId()+"/text-progress";var body=Map.of("attempt",l.attempt(),"run_token",l.runToken(),"progress",progress);
        assertEquals(401,send("POST",path,body,null,false).statusCode());
        assertEquals(200,send("POST",path,body,null,true).statusCode());
        var after=clips.get(r.id());assertEquals("RETRY_WAIT",after.stage().textProgress().get("state"));assertTrue(after.stateVersion()>r.stateVersion());assertEquals(original,jobs.get(f.job()));
        var duplicate=send("POST",path,body,null,true);assertEquals("ALREADY_APPLIED",JSON.readTree(duplicate.body()).path("outcome").asText());
        var unsafe=new HashMap<String,Object>(progress);unsafe.put("api_key","secret-not-public");
        assertEquals(400,send("POST",path,Map.of("attempt",l.attempt(),"run_token",l.runToken(),"progress",unsafe),null,true).statusCode());
        assertEquals(409,send("POST",path,Map.of("attempt",l.attempt(),"run_token","stale-token-0000000000","progress",progress),null,true).statusCode());
        jdbc.update("UPDATE job_stage SET lease_until=DATE_SUB(CURRENT_TIMESTAMP(6),INTERVAL 1 SECOND) WHERE id=?",l.stageId());jobs.recoverExpired();
        claim(clips.get(r.id()));assertNull(clips.get(r.id()).stage().textProgress());
        assertEquals(409,send("POST",path,body,null,true).statusCode());assertEquals(original,jobs.get(f.job()));
    }
    @Test void clipFallbackModelsAreFrozenAndAllowedWithoutMutatingSource() throws Exception {
        Fixture f=fixture();var original=jobs.get(f.job());
        org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredFallbackModels","deepseek-flash");
        ClipRequestModels.Snapshot r;
        try{r=create(f,2);}finally{org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredFallbackModels","");}
        var l=claim(r);assertEquals(List.of("deepseek-flash"),l.config().get("text_fallback_models"));
        var reservation=calls.reserve(new ReserveRequest(l.stageId(),l.attempt(),l.runToken(),"fallback-clip-"+UUID.randomUUID(),"a".repeat(64),"fallback-clipping","deepseek-flash","TEXT"));
        assertEquals("RESERVED",reservation.outcome());assertEquals(1,clips.get(r.id()).budget().textCallsReserved());assertEquals(original,jobs.get(f.job()));
    }

    @Test void answerAnchorsAreResolvedFromVerifiedSameSourceAndIdempotentlyFrozen()throws Exception{
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var before=jobs.get(f.job());String key="answer-anchor-"+UUID.randomUUID();
        var input=new ClipRequestModels.CreateRequest("剪出所选原句完整解释",4,selection(answer,"u1","u3"));var created=clips.create(f.job(),input,key);
        assertEquals("ANCHOR_CLIP",created.stage().stageType());assertEquals(answer.id(),created.sourceAnswer().path("turn_id").asText());assertEquals(answer.sessionId(),created.sourceAnswer().path("session_id").asText());assertEquals(JSON.valueToTree(List.of("u1","u3")),created.sourceAnswer().path("utterance_ids"));assertEquals(JSON.valueToTree(List.of("u1","u2","u3","u4")),created.sourceAnswer().path("context_utterance_ids"));assertEquals(before,jobs.get(f.job()));
        assertEquals("1.1",created.sourceAnswer().path("schema_version").asText());assertEquals(5,jdbc.queryForObject("SELECT required_worker_protocol FROM job_stage WHERE id=?",Integer.class,created.stage().id()));
        assertEquals(created.id(),clips.create(f.job(),input,key).id());assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.create(f.job(),new ClipRequestModels.CreateRequest(input.instruction(),4),key)));
        String original=jdbc.queryForObject("SELECT result_json FROM agent_turn WHERE id=?",String.class,answer.id());jdbc.update("UPDATE agent_turn SET result_json=? WHERE id=?",original.replace("缓存原因答复","被篡改答复"),answer.id());
        assertEquals(created,clips.get(created.id()));assertEquals(created.id(),clips.create(f.job(),input,key).id());assertEquals("ANSWER_SOURCE_INVALID",failure(()->anchor(f,answer,4,"u1")));
        JsonNode publicJson=JSON.readTree(send("GET","/api/clip-requests/"+created.id(),null,null,false).body());assertEquals(created.sourceAnswer(),publicJson.path("source_answer"));for(String privateField:List.of("run_token","answer_result","source_answer_json","source_answer_hash","transcript_key"))assertFalse(publicJson.toString().contains(privateField));
    }
    @Test void answerSelectorsRejectBrowserTimesForeignCitationsAndNonVideoTurnsBeforeWork()throws Exception{
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var other=fixture();
        assertEquals("ANSWER_SOURCE_UNAVAILABLE",failure(()->anchor(other,answer,4,"u1")));assertEquals("INVALID_ANSWER_SOURCE",failure(()->anchor(f,answer,4,"u4")));assertEquals("INVALID_ANSWER_SOURCE",failure(()->anchor(f,answer,4,"u3","u1")));assertEquals("INVALID_ANSWER_SOURCE",failure(()->anchor(f,answer,4,"u1","u1")));
        ObjectNode browser=(ObjectNode)selection(answer,"u1");browser.put("start_ms",2500);assertEquals(400,send("POST","/api/jobs/"+f.job()+"/clip-requests",Map.of("instruction","browser cannot choose time","source_answer",browser),"browser-"+UUID.randomUUID(),false).statusCode());
        var general=readyAnswer(f,"GENERAL");assertEquals("ANSWER_SOURCE_UNAVAILABLE",failure(()->anchor(f,general,4,"u1")));
        var agents=app.getBean(AgentService.class);var session=agents.createSession(f.job(),JSON.createObjectNode(),"queued-session-"+UUID.randomUUID());var queued=agents.createTurn(session.id(),JSON.valueToTree(Map.of("question","还未完成")),"queued-turn-"+UUID.randomUUID());assertEquals("ANSWER_SOURCE_UNAVAILABLE",failure(()->anchor(f,queued,4,"u1")));assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id IN (?,?)",Integer.class,f.job(),other.job()));assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id IN (?,?)",Integer.class,f.job(),other.job()));
    }
    @Test void anchorCapabilityAndSharedTextSlotsRejectLegacyExecutors()throws Exception{
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var first=anchor(f,answer,4,"u1");var capacity=app.getBean(WorkerCapacityService.class);String old="old-anchor-"+UUID.randomUUID(),oldSession=UUID.randomUUID().toString();ownWorkers.add(old);capacity.register(new WorkerModels.Registration(old,oldSession,List.of("SEGMENT"),3,null));
        assertEquals("WORKER_CAPABILITY_MISMATCH",failure(()->jobs.claim(new ClaimRequest(first.stage().id(),old,UUID.randomUUID().toString(),null,oldSession))));assertTrue(jobs.ready("SEGMENT",100,f.job()).stream().noneMatch(stage->stage.id().equals(first.stage().id())));assertTrue(jobs.ready("ANCHOR_CLIP",100,f.job()).stream().noneMatch(stage->stage.id().equals(first.stage().id())));
        String worker="capable-anchor-"+UUID.randomUUID(),session=UUID.randomUUID().toString();ownWorkers.add(worker);capacity.register(new WorkerModels.Registration(worker,session,List.of("ANCHOR_CLIP","SEGMENT"),3,null,List.of(1,5)));var lease=jobs.claim(new ClaimRequest(first.stage().id(),worker,UUID.randomUUID().toString(),null,session));assertEquals("CLAIMED",lease.outcome());assertEquals(first.sourceAnswer(),JSON.valueToTree(((Map<?,?>)lease.config().get("clip_request")).get("answer_source")));assertEquals(0,lease.config().get("max_asr_submissions"));
        var ordinary=create(f,4);assertEquals("CLAIMED",jobs.claim(new ClaimRequest(ordinary.stage().id(),worker,UUID.randomUUID().toString(),null,session)).outcome());var waiting=anchor(f,answer,4,"u3");assertEquals("NO_CAPACITY",jobs.claim(new ClaimRequest(waiting.stage().id(),worker,UUID.randomUUID().toString(),null,session)).outcome());
    }
    @Test void newAnchorProtocolCannotBeClaimedByOldAnchorWorkerOrAnonymousCompatibility()throws Exception{
        var f=fixture();var request=anchor(f,readyAnswer(f,"VIDEO"),2,"u1");
        assertEquals("WORKER_NOT_REGISTERED",failure(()->jobs.claim(new ClaimRequest(request.stage().id(),"old-anonymous",UUID.randomUUID().toString()))));
        String worker="old-context-"+UUID.randomUUID(),session=UUID.randomUUID().toString();ownWorkers.add(worker);
        app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker,session,List.of("ANCHOR_CLIP"),1,f.job(),List.of(1,2,3,4)));
        assertTrue(jobs.ready("ANCHOR_CLIP",100,f.job(),worker,session).isEmpty());
        assertEquals("WORKER_PROTOCOL_MISMATCH",failure(()->jobs.claim(new ClaimRequest(request.stage().id(),worker,UUID.randomUUID().toString(),f.job(),session))));
        var capability=send("GET","/api/clip-capabilities/anchor-context",null,null,false);assertEquals(200,capability.statusCode());assertEquals(JSON.valueToTree(Map.of("anchor_context_supported",true,"worker_protocol",5)),JSON.readTree(capability.body()));
        assertEquals(0,clips.get(request.id()).budget().textCallsReserved());
    }
    @Test void anchorCompletionReviewConfirmationAndExportKeepEverySelectedSourceSentence()throws Exception{
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var created=anchor(f,answer,4,"u1","u3");var lease=claim(created);var original=jobs.get(f.job());
        var omitted=publishAnchorPlan(f,created,lease,"FOUND",plan->parts((ObjectNode)plan.path("outputs").get(0),"u1","u1"));assertEquals("INVALID_CLIP_PLAN",failure(()->jobs.complete(lease.stageId(),omitted)));
        assertEquals("ACCEPTED",jobs.complete(lease.stageId(),publishAnchorPlan(f,created,lease,"FOUND",null)).outcome());var ready=clips.get(created.id());assertEquals("PLAN_READY",ready.status());
        ObjectNode cut=(ObjectNode)ready.plan().deepCopy();parts((ObjectNode)cut.path("outputs").get(0),"u3","u3");assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(ready.id(),edit(ready,cut.path("outputs")))));
        var selected=select(ready);clips.confirm(selected.id(),confirmation(selected));assertEquals(1,exports.createClipRequest(selected.id(),exportInput(selected)).clips().size());assertEquals(original,jobs.get(f.job()));
        ObjectNode legacy=(ObjectNode)selected.plan().deepCopy();parts((ObjectNode)legacy.path("outputs").get(0),"u1","u1");var tampered=persistLegacyRevision(selected,legacy,true);assertEquals("INVALID_CLIP_PLAN",failure(()->clips.confirm(tampered.id(),confirmation(tampered))));assertEquals("INVALID_CLIP_PLAN",failure(()->exports.createClipRequest(tampered.id(),exportInput(tampered))));
    }
    @Test void anchoredMissingAndNeedsReviewRemainHonestAndCannotBePromoted()throws Exception{
        for(String state:List.of("NOT_FOUND","NEEDS_REVIEW")){var f=fixture();var answer=readyAnswer(f,"VIDEO");var created=anchor(f,answer,4,"u1","u3");var lease=claim(created);jobs.complete(lease.stageId(),publishAnchorPlan(f,created,lease,state,null));var ready=clips.get(created.id());assertEquals(state,ready.plan().path("outputs").get(0).path("status").asText());assertEquals("CLIP_PLAN_EMPTY_SELECTION",failure(()->clips.confirm(ready.id(),confirmation(ready))));ObjectNode promoted=(ObjectNode)ready.plan().deepCopy();((ObjectNode)promoted.path("outputs").get(0)).put("status","FOUND").put("enabled",true);assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(ready.id(),edit(ready,promoted.path("outputs")))));}
    }
    @Test void anchorCancellationUnknownAccountingAndRecoveryKeepFrozenAnswerAndIndependentBudget()throws Exception{
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var created=anchor(f,answer,1,"u1","u3");var lease=claim(created);var completion=publishAnchorPlan(f,created,lease,"FOUND",null);var original=jobs.get(f.job());String request=UUID.randomUUID().toString().replace("-","").repeat(2);
        var reservation=new ReserveRequest(lease.stageId(),lease.attempt(),lease.runToken(),request,"b".repeat(64),"anchor-unknown","qwen-plus","TEXT");assertEquals("RESERVED",calls.reserve(reservation).outcome());assertEquals("EXISTING",calls.reserve(reservation).outcome());calls.update(request,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"DISPATCHING",null,Map.of()));clips.cancel(created.id());assertEquals("STALE_ATTEMPT",failure(()->jobs.complete(lease.stageId(),completion)));assertEquals("UPDATED",calls.update(request,new UpdateRequest(lease.stageId(),lease.attempt(),lease.runToken(),"UNKNOWN_OUTCOME",null,Map.of())).outcome());assertEquals("STALE_ATTEMPT",failure(()->calls.reserve(reservation)));
        String key="resume-anchor-"+UUID.randomUUID();var resumed=clips.resume(created.id(),new ClipRequestModels.ResumeRequest(2),key);assertEquals(created.sourceAnswer(),resumed.sourceAnswer());assertEquals("ANCHOR_CLIP",resumed.stage().stageType());assertEquals(0,resumed.budget().textCallsReserved());assertEquals(resumed.id(),clips.resume(created.id(),new ClipRequestModels.ResumeRequest(2),key).id());var next=claim(resumed);assertEquals("MODEL_KIND_CONFLICT",failure(()->calls.reserve(new ReserveRequest(next.stageId(),next.attempt(),next.runToken(),"a".repeat(64),"a".repeat(64),"bad-asr","paraformer-v2","ASR"))));assertEquals(original,jobs.get(f.job()));
    }
    private ClipRequestModels.Snapshot anchor(Fixture f,AgentModels.Turn answer,int budget,String...ids){return clips.create(f.job(),new ClipRequestModels.CreateRequest("剪出这些回答原句的完整解释",budget,selection(answer,ids)),"anchor-"+UUID.randomUUID());}
    private static JsonNode selection(AgentModels.Turn turn,String...ids){return JSON.valueToTree(Map.of("turn_id",turn.id(),"utterance_ids",List.of(ids)));}
    private AgentModels.Turn readyAnswer(Fixture f,String scope)throws Exception{
        var agents=app.getBean(AgentService.class);var session=agents.createSession(f.job(),JSON.createObjectNode(),"anchor-session-"+UUID.randomUUID());var turn=agents.createTurn(session.id(),JSON.valueToTree(Map.of("question","缓存失效原因是什么","max_text_calls",2)),"anchor-answer-"+UUID.randomUUID());var lease=jobs.claim(new ClaimRequest(turn.stage().id(),"anchor-answer-worker",UUID.randomUUID().toString()));
        ObjectNode answer=JSON.createObjectNode().put("schema_version","1.0").put("session_id",turn.sessionId()).put("turn_id",turn.id()).put("job_id",f.job()).put("video_id",f.video()).put("source_hash",f.hash()).put("transcript_hash",session.source().transcriptHash()).put("question",turn.question()).put("answer","缓存原因答复，需回看原句。").put("answer_scope",scope);var cited=answer.putArray("citations");for(int index:List.of(0,2)){var citation=cited.addObject();for(String key:List.of("utterance_id","start_ms","end_ms","text"))citation.set(key,f.utterances().get(index).path(key));}var tool=answer.putArray("tool_calls").addObject().put("step",1).put("tool_name","read_context");tool.putObject("arguments").put("utterance_id","u1").put("before",0).put("after",3);tool.putArray("result_utterance_ids").add("u1").add("u2").add("u3").add("u4");answer.putObject("provenance").put("text_model_id","qwen-plus").put("prompt_version","video-agent-v1").put("retrieval_mode","none");answer.putNull("suggested_clip_instruction");
        byte[] bytes=JSON.writeValueAsBytes(answer);String prefix=prefix(lease);write(prefix+"agent-answer.json",bytes);var manifest=manifest(f.job(),f.video(),lease.stageId(),"SEGMENT",lease.runToken(),f.hash());manifest.putArray("artifacts").addObject().put("kind","agent_answer").put("key",prefix+"agent-answer.json").put("sha256",sha(bytes));byte[] data=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",data);jobs.complete(lease.stageId(),new CompleteRequest(lease.attempt(),lease.runToken(),prefix+"manifest.json",sha(data)));return agents.getTurn(turn.id());
    }
    private CompleteRequest publishAnchorPlan(Fixture f,ClipRequestModels.Snapshot request,ClaimResult lease,String state,java.util.function.Consumer<ObjectNode> mutate)throws Exception{
        return publishPlan(f,request,lease,plan->{plan.putArray("goals").addObject().put("goal_id","answer-source").put("description",request.instruction());plan.putObject("constraints").put("keep_explanation_complete",true).putArray("exclude");var output=plan.putArray("outputs").addObject().put("output_id","anchored-output").put("goal_id","answer-source").put("title","引用原句解释").put("status",state).put("reason","合成模型fixture，不代表语义质量").put("enabled",false);output.putArray("excluded");output.putArray("parts");output.putArray("evidence_utterance_ids");if(!state.equals("NOT_FOUND"))parts(output,"u1","u3");var owner=jdbc.queryForMap("SELECT * FROM clip_request WHERE id=?",request.id());plan.putObject("provenance").put("text_model_id","qwen-plus").put("prompt_version",AnswerClipSource.prompt(request.sourceAnswer())).put("retrieval_mode","anchor_context").put("index_hash",AnswerClipSource.indexHash(owner,request.sourceAnswer()));if(mutate!=null)mutate.accept(plan);});
    }
    @Test void manualReviewHttpCreatesImmutableProofWithoutPromotingTheAiPlan()throws Exception{
        var f=fixture();var r=readyWithStatus(f,"NEEDS_REVIEW");var before=jobs.get(f.job());String key=UUID.randomUUID().toString();
        JsonNode beforeJson=JSON.readTree(send("GET","/api/clip-requests/"+r.id(),null,null,false).body());assertTrue(beforeJson.has("manual_review"));assertTrue(beforeJson.path("manual_review").isNull());
        JsonNode body=manualInput(r,"out-method");var response=send("POST","/api/clip-requests/"+r.id()+"/manual-reviews",body,key,false);assertEquals(200,response.statusCode());JsonNode review=JSON.readTree(response.body());
        assertEquals(Set.of("schema_version","id","request_id","job_id","video_id","source_hash","transcript_hash","duration_ms","automatic_plan_hash","base_revision","base_plan_hash","revision","plan_hash","outputs","created_at","review_hash"),review.propertyNames());
        assertEquals(Set.of("output_id","goal_id","output_hash","note","accept_sentence_boundaries"),review.path("outputs").get(0).propertyNames());
        assertEquals(key,review.path("id").asText());assertEquals(1,review.path("revision").asLong());assertEquals(r.planHash(),review.path("plan_hash").asText());assertEquals(r.planHash(),review.path("base_plan_hash").asText());assertEquals(r.planHash(),review.path("automatic_plan_hash").asText());
        ObjectNode withoutHash=(ObjectNode)review.deepCopy();withoutHash.remove("review_hash");assertEquals(ClipManualReview.digest(withoutHash),review.path("review_hash").asText());assertTrue(review.path("created_at").asText().matches(".*\\.[0-9]{6}Z"));
        assertEquals(ClipManualReview.digest(r.plan().path("outputs").get(1)),review.path("outputs").get(0).path("output_hash").asText());
        var fresh=clips.get(r.id());assertEquals(review,fresh.manualReview());assertEquals(r.plan(),fresh.plan());assertEquals("NEEDS_REVIEW",fresh.plan().path("outputs").get(1).path("status").asText());assertFalse(fresh.plan().path("outputs").get(1).path("enabled").asBoolean());
        assertEquals(review,JSON.readTree(send("GET","/api/clip-requests/"+r.id()+"/manual-reviews/"+key,null,null,false).body()));
        assertEquals(review,clips.createManualReview(r.id(),body,key));assertEquals(2,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_revision WHERE request_id=?",Integer.class,r.id()));assertEquals(before,jobs.get(f.job()));assertEquals(r.budget(),fresh.budget());
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?",Integer.class,f.job()));assertEquals(r.plan(),JSON.readTree(jdbc.queryForObject("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=0",String.class,r.id())));
    }
    @Test void manualReviewRequiresCanonicalBoundedExplicitInputAndNeverPartiallyWrites()throws Exception{
        var r=readyWithStatus(fixture(),"NEEDS_REVIEW");ObjectNode valid=(ObjectNode)manualInput(r,"out-method");
        List<ObjectNode> invalid=new ArrayList<>();invalid.add(valid.deepCopy().put("revision",1));invalid.add(valid.deepCopy().put("base_revision",-1));invalid.add(valid.deepCopy().put("plan_hash","A".repeat(64)));
        for(String note:List.of(""," ","x".repeat(1001),"😀".repeat(501))){ObjectNode item=valid.deepCopy();((ObjectNode)item.path("outputs").get(0)).put("note",note);invalid.add(item);}
        for(Object ack:List.of(false,"true")){ObjectNode item=valid.deepCopy();((ObjectNode)item.path("outputs").get(0)).set("accept_sentence_boundaries",JSON.valueToTree(ack));invalid.add(item);}
        ObjectNode trusted=valid.deepCopy();((ObjectNode)trusted.path("outputs").get(0)).put("output_hash","a".repeat(64));invalid.add(trusted);
        ObjectNode duplicate=valid.deepCopy();duplicate.withArray("outputs").add(duplicate.path("outputs").get(0).deepCopy());invalid.add(duplicate);
        ObjectNode tooMany=valid.deepCopy();var values=tooMany.putArray("outputs");for(int i=0;i<7;i++)values.addObject().put("output_id","out-"+i).put("note","review").put("accept_sentence_boundaries",true);invalid.add(tooMany);
        for(JsonNode body:invalid)assertEquals("INVALID_CLIP_MANUAL_REVIEW",failure(()->clips.createManualReview(r.id(),body,UUID.randomUUID().toString())));
        for(String key:List.of("bad",UUID.randomUUID().toString().toUpperCase(Locale.ROOT),"1-1-1-1-1"))assertEquals("INVALID_CLIP_MANUAL_REVIEW",failure(()->clips.createManualReview(r.id(),valid,key)));
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=?",Integer.class,r.id()));assertEquals(0,clips.get(r.id()).revision());
        ((ObjectNode)valid.path("outputs").get(0)).put("note","😀".repeat(500));assertEquals(1000,clips.createManualReview(r.id(),valid,UUID.randomUUID().toString()).path("outputs").get(0).path("note").asText().length());
    }
    @Test void manualReviewOfVisualOnlyCandidateRechecksPublishedEvidenceThroughDelivery()throws Exception{
        var ready=readyVisualManual("SUPPORTED",false);
        String output=ready.plan().at("/outputs/0/output_id").asText();
        var input=manualInput(ready,output);String key=UUID.randomUUID().toString();
        String manifest=jdbc.queryForObject("SELECT manifest_key FROM job_stage WHERE id=?",String.class,ready.stage().id());
        var frame=root.resolve(manifest).getParent().resolve("visual-frames/f0001.jpg");
        byte[] original=Files.readAllBytes(frame),changed=visualJpeg(java.awt.Color.ORANGE);

        Files.write(frame,changed);
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.createManualReview(ready.id(),input,key)));
        assertEquals(0,clips.get(ready.id()).revision());
        Files.write(frame,original);

        JsonNode proof=clips.createManualReview(ready.id(),input,key);
        var human=clips.get(ready.id());
        assertEquals(ready.plan(),human.plan());
        assertEquals(ready.planHash(),human.planHash());
        assertEquals(ready.budget(),human.budget());
        assertEquals(proof,human.manualReview());
        assertEquals(proof,clips.createManualReview(ready.id(),input,key));
        assertEquals(proof,clips.getManualReview(ready.id(),key));
        assertEquals(List.of(human.revision()),clips.confirm(human.id(),manualConfirmation(human)).confirmedRevisions());
        assertEquals(1,exports.createClipRequest(human.id(),manualExport(human)).clips().size());

        Files.write(frame,changed);
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.getManualReview(ready.id(),key)));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.createManualReview(ready.id(),input,key)));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.confirm(human.id(),manualConfirmation(human))));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.createClipRequest(human.id(),manualExport(human))));
    }
    @ParameterizedTest @CsvSource({"MISMATCH", "SKIPPED", "outside", "split"})
    void manualReviewRejectsUnsupportedOrUnretainedVisualOnlyEvidence(String condition)throws Exception{
        var ready=readyVisualManual(switch(condition){case "outside","split"->"SUPPORTED";default->condition;},false);
        if(Set.of("outside","split").contains(condition)){
            var edited=(ObjectNode)ready.plan().deepCopy();var output=(ObjectNode)edited.at("/outputs/0");
            parts(output,"u1",condition.equals("split")?"u1":"u2");
            if(condition.equals("split"))output.withArray("parts").addObject()
                .put("start_utterance_id","u2").put("end_utterance_id","u3").put("start_ms",1000).put("end_ms",3000);
            output.putArray("evidence_utterance_ids");
            ready=clips.save(ready.id(),edit(ready,edited.path("outputs")));
        }
        var reviewed=ready;
        var input=manualInput(reviewed,reviewed.plan().at("/outputs/0/output_id").asText());
        assertEquals("CLIP_MANUAL_REVIEW_NOT_ALLOWED",failure(()->clips.createManualReview(reviewed.id(),input,UUID.randomUUID().toString())));
        assertEquals(reviewed.revision(),clips.get(reviewed.id()).revision());
    }
    @Test void manualReviewCanStillUseSpeechWhenVisualEvidenceDoesNotSupportTheCandidate()throws Exception{
        var ready=readyVisualManual("MISMATCH",true);
        var input=manualInput(ready,ready.plan().at("/outputs/0/output_id").asText());
        assertEquals(1,clips.createManualReview(ready.id(),input,UUID.randomUUID().toString()).path("outputs").size());
    }
    private ClipRequestModels.Snapshot readyVisualManual(String verdict,boolean speechEvidence)throws Exception{
        var source=fixture();
        var previous=org.springframework.test.util.ReflectionTestUtils.getField(clips,"configuredVisualModel");
        try{
            org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel","qwen-plus");
            var input=new ClipRequestModels.CreateRequest("保留画面变化",3,null,null,ClipVisualReview.POLICY);
            var request=clips.create(source.job(),input,"visual-"+UUID.randomUUID());var lease=claimVisual(request);
            boolean observed=!verdict.equals("SKIPPED");
            if(observed)finishVisualCall(lease);
            var frames=observed?List.of(visualJpeg(java.awt.Color.RED),visualJpeg(java.awt.Color.BLUE)):List.<byte[]>of();
            var published=publishVisualPlan(source,request,lease,frames,verdict,"NEEDS_REVIEW",plan->{
                var output=(ObjectNode)plan.at("/outputs/0");
                parts(output,"u1","u3");output.putArray("excluded");
                if(!speechEvidence)output.putArray("evidence_utterance_ids");
                if(!observed)((ObjectNode)plan.at("/provenance/visual_review")).putNull("question").putNull("summary").putNull("candidate");
            });
            assertEquals("ACCEPTED",jobs.complete(lease.stageId(),published).outcome());
            return clips.get(request.id());
        }finally{org.springframework.test.util.ReflectionTestUtils.setField(clips,"configuredVisualModel",previous);}
    }
    @Test void manualBatchRejectsFoundMissingEmptyEvidenceAndWrongOrderAtomically()throws Exception{
        for(String status:List.of("FOUND","NOT_FOUND")){var r=readyWithStatus(fixture(),status);assertEquals("CLIP_MANUAL_REVIEW_NOT_ALLOWED",failure(()->clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString())));assertEquals(0,clips.get(r.id()).revision());}
        for(boolean emptyParts:List.of(false,true)){var r=readyManual(fixture(),p->{var out=(ObjectNode)p.path("outputs").get(1);out.putArray("evidence_utterance_ids");if(emptyParts)out.putArray("parts");});assertEquals("CLIP_MANUAL_REVIEW_NOT_ALLOWED",failure(()->clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString())));}
        var both=readyManual(fixture(),null);assertEquals("CLIP_MANUAL_REVIEW_NOT_ALLOWED",failure(()->clips.createManualReview(both.id(),manualInput(both,"out-method","out-cause"),UUID.randomUUID().toString())));
        assertEquals("CLIP_MANUAL_REVIEW_NOT_ALLOWED",failure(()->clips.createManualReview(both.id(),manualInput(both,"out-cause","missing-output"),UUID.randomUUID().toString())));assertEquals(0,clips.get(both.id()).revision());assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=?",Integer.class,both.id()));
    }
    @Test void manualBatchesReplaceClearAndOrdinarySavesInvalidateWithoutChangingOldProofs()throws Exception{
        var r=readyManual(fixture(),null);JsonNode first=clips.createManualReview(r.id(),manualInput(r,"out-cause","out-method"),UUID.randomUUID().toString());var one=clips.get(r.id());assertEquals(2,one.manualReview().path("outputs").size());
        clips.createManualReview(r.id(),manualInput(one,"out-method"),UUID.randomUUID().toString());var two=clips.get(r.id());assertEquals(1,two.manualReview().path("outputs").size());assertEquals("out-method",two.manualReview().path("outputs").get(0).path("output_id").asText());
        clips.createManualReview(r.id(),manualInput(two),UUID.randomUUID().toString());var cleared=clips.get(r.id());assertEquals(3,cleared.revision());assertTrue(cleared.manualReview().path("outputs").isEmpty());assertEquals("CLIP_PLAN_EMPTY_SELECTION",failure(()->clips.confirm(cleared.id(),manualConfirmation(cleared))));
        clips.createManualReview(r.id(),manualInput(cleared,"out-cause"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));
        var ordinary=clips.save(r.id(),edit(human,human.plan().path("outputs")));assertEquals(human.planHash(),ordinary.planHash());assertNull(ordinary.manualReview());assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->clips.confirm(ordinary.id(),JSON.createObjectNode().put("revision",ordinary.revision()).put("plan_hash",ordinary.planHash()).put("manual_review_hash",human.manualReview().path("review_hash").asText()))));
        assertEquals("CLIP_PLAN_EMPTY_SELECTION",failure(()->clips.confirm(ordinary.id(),confirmation(ordinary))));assertEquals(first,clips.getManualReview(r.id(),first.path("id").asText()));assertEquals(4,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=?",Integer.class,r.id()));
    }
    @Test void manualIdempotencyIsImmutableAcrossNewHeadsAndDifferentOwners()throws Exception{
        var r=readyWithStatus(fixture(),"NEEDS_REVIEW");String key=UUID.randomUUID().toString();var body=manualInput(r,"out-method");var proof=clips.createManualReview(r.id(),body,key);var human=clips.get(r.id());clips.save(r.id(),edit(human,human.plan().path("outputs")));
        assertEquals(proof,clips.createManualReview(r.id(),body,key));assertEquals(2,clips.get(r.id()).revision());ObjectNode altered=(ObjectNode)body.deepCopy();((ObjectNode)altered.path("outputs").get(0)).put("note","different");assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.createManualReview(r.id(),altered,key)));
        var other=readyWithStatus(fixture(),"NEEDS_REVIEW");assertEquals("IDEMPOTENCY_CONFLICT",failure(()->clips.createManualReview(other.id(),manualInput(other,"out-method"),key)));
        var missing=send("GET","/api/clip-requests/"+other.id()+"/manual-reviews/"+key,null,null,false);assertEquals(404,missing.statusCode());assertEquals("CLIP_MANUAL_REVIEW_NOT_FOUND",JSON.readTree(missing.body()).path("error_code").asText());
        assertEquals("CLIP_PLAN_REVISION_CONFLICT",failure(()->clips.createManualReview(r.id(),body,UUID.randomUUID().toString())));
    }
    @Test void concurrentManualSubmissionsSerializeBaseAndReplayOneKeyExactly()throws Exception{
        var r=readyWithStatus(fixture(),"NEEDS_REVIEW");var body=manualInput(r,"out-method");String key=UUID.randomUUID().toString();
        var a=CompletableFuture.supplyAsync(()->clips.createManualReview(r.id(),body,key));var b=CompletableFuture.supplyAsync(()->clips.createManualReview(r.id(),body,key));assertEquals(a.join(),b.join());assertEquals(1,clips.get(r.id()).revision());
        var latest=clips.get(r.id());var next=manualInput(latest,"out-method");List<String> outcomes=Collections.synchronizedList(new ArrayList<>());
        var left=CompletableFuture.runAsync(()->{try{clips.createManualReview(r.id(),next,UUID.randomUUID().toString());outcomes.add("ok");}catch(JobException e){outcomes.add(e.getCode());}});var right=CompletableFuture.runAsync(()->{try{clips.createManualReview(r.id(),next,UUID.randomUUID().toString());outcomes.add("ok");}catch(JobException e){outcomes.add(e.getCode());}});CompletableFuture.allOf(left,right).join();assertEquals(Set.of("ok","CLIP_PLAN_REVISION_CONFLICT"),new HashSet<>(outcomes));assertEquals(2,clips.get(r.id()).revision());assertEquals(2,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=?",Integer.class,r.id()));
    }
    @Test void manualConfirmationAndExportsRequireExactProofAndNeverRewriteOldConfirmation()throws Exception{
        var r=readyWithStatus(fixture(),"NEEDS_REVIEW");clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString());var human=clips.get(r.id());
        assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->clips.confirm(human.id(),confirmation(human))));assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->exports.createClipRequest(human.id(),exportInput(human))));
        ObjectNode wrong=(ObjectNode)manualConfirmation(human);wrong.put("manual_review_hash","0".repeat(64));assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->clips.confirm(human.id(),wrong)));
        jdbc.update("INSERT INTO clip_plan_confirmation (request_id,revision,plan_hash) VALUES (?,?,?)",human.id(),human.revision(),human.planHash());assertTrue(clips.get(human.id()).confirmedRevisions().isEmpty());assertEquals("CLIP_PLAN_CONFIRMATION_CONFLICT",failure(()->clips.confirm(human.id(),manualConfirmation(human))));assertEquals("EXPORT_REQUIRES_CONFIRMATION",failure(()->exports.createClipRequest(human.id(),manualExport(human))));
        jdbc.update("DELETE FROM clip_plan_confirmation WHERE request_id=? AND revision=?",human.id(),human.revision());assertEquals(List.of(human.revision()),clips.confirm(human.id(),manualConfirmation(human)).confirmedRevisions());assertEquals(1,exports.createClipRequest(human.id(),manualExport(human)).clips().size());
        var ordinary=ready(fixture());ObjectNode forged=(ObjectNode)confirmation(ordinary);forged.put("manual_review_hash",human.manualReview().path("review_hash").asText());assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->clips.confirm(ordinary.id(),forged)));
        assertEquals("INVALID_CLIP_PLAN",failure(()->clips.confirm(ordinary.id(),((ObjectNode)confirmation(ordinary)).putNull("manual_review_hash"))));assertEquals("INVALID_CLIP_PLAN",failure(()->exports.createClipRequest(ordinary.id(),((ObjectNode)exportInput(ordinary)).putNull("manual_review_hash"))));
    }
    @Test void missingManualProofAndMismatchedMarkersCannotBecomeOrdinaryVersions()throws Exception{
        for(String mutation:List.of("missing-row","wrong-id","wrong-hash","cleared-markers","row-id","source-snapshot","review-json")){
            var r=readyWithStatus(fixture(),"NEEDS_REVIEW");JsonNode proof=clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString());var human=clips.get(r.id());String key=proof.path("id").asText();
            switch(mutation){
                case "missing-row"->jdbc.update("DELETE FROM clip_plan_manual_review WHERE id=?",key);
                case "wrong-id"->jdbc.update("UPDATE clip_plan_revision SET manual_review_id=? WHERE request_id=? AND revision=1",UUID.randomUUID().toString(),r.id());
                case "wrong-hash"->jdbc.update("UPDATE clip_plan_revision SET manual_review_hash=? WHERE request_id=? AND revision=1","0".repeat(64),r.id());
                case "cleared-markers"->jdbc.update("UPDATE clip_plan_revision SET manual_review_id=NULL,manual_review_hash=NULL WHERE request_id=? AND revision=1",r.id());
                case "row-id"->jdbc.update("UPDATE clip_plan_manual_review SET id=? WHERE id=?",UUID.randomUUID().toString(),key);
                case "source-snapshot"->jdbc.update("UPDATE clip_plan_manual_review SET source_snapshot_hash=? WHERE id=?","0".repeat(64),key);
                case "review-json"->{ObjectNode changed=(ObjectNode)proof.deepCopy();((ObjectNode)changed.path("outputs").get(0)).put("note","tampered");jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",ClipRequestService.canonicalJson(changed),key);}
            }
            assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.get(r.id())),mutation);assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.confirm(r.id(),manualConfirmation(human))),mutation);assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.save(r.id(),edit(human,human.plan().path("outputs")))),mutation);
            if(mutation.equals("missing-row"))assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->clips.getManualReview(r.id(),key)));
        }
    }
    @Test void manualMarkerCheckRejectsBothHalfNullCombinationsInMysql()throws Exception{
        var r=ready(fixture());for(boolean idOnly:List.of(false,true)){
            var error=assertThrows(org.springframework.dao.DataAccessException.class,()->jdbc.update("UPDATE clip_plan_revision SET "+(idOnly?"manual_review_id":"manual_review_hash")+"=? WHERE request_id=?",idOnly?UUID.randomUUID().toString():"a".repeat(64),r.id()));assertInstanceOf(java.sql.SQLException.class,error.getMostSpecificCause());assertEquals(3819,((java.sql.SQLException)error.getMostSpecificCause()).getErrorCode());
        }assertNull(clips.get(r.id()).manualReview());
    }
    @Test void orphanHistoricalReviewIsExcludedFromConfirmedRevisions()throws Exception{
        var r=readyWithStatus(fixture(),"NEEDS_REVIEW");clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var plain=clips.save(human.id(),edit(human,human.plan().path("outputs")));
        jdbc.update("UPDATE clip_plan_revision SET manual_review_id=NULL,manual_review_hash=NULL WHERE request_id=? AND revision=1",r.id());jdbc.update("UPDATE clip_plan_confirmation SET manual_review_hash=NULL WHERE request_id=? AND revision=1",r.id());assertTrue(clips.get(plain.id()).confirmedRevisions().isEmpty());
    }
    @Test void manualReviewRechecksActualAsrSavedPlanAndOriginalAuthority()throws Exception{
        for(String mutation:List.of("source-json","source-artifact","source-label","plan-hash","r0")){
            var f=fixture();var r=readyWithStatus(f,"NEEDS_REVIEW");
            switch(mutation){
                case "source-json"->{var source=JSON.readTree(jdbc.queryForObject("SELECT source_json FROM clip_request WHERE id=?",String.class,r.id()));((ObjectNode)source.path("utterances").get(3)).put("text","falsified source text");jdbc.update("UPDATE clip_request SET source_json=? WHERE id=?",ClipRequestService.canonicalJson(source),r.id());}
                case "source-artifact"->{String path=jdbc.queryForObject("SELECT manifest_key FROM job_stage WHERE job_id=? AND stage_type='ASR'",String.class,f.job());Files.writeString(root.resolve(path),"tampered");}
                case "source-label"->jdbc.update("UPDATE clip_request SET transcript_hash=? WHERE id=?","0".repeat(64),r.id());
                case "plan-hash"->jdbc.update("UPDATE clip_plan_revision SET plan_hash=? WHERE request_id=? AND revision=0","0".repeat(64),r.id());
                case "r0"->jdbc.update("DELETE FROM clip_plan_revision WHERE request_id=? AND revision=0",r.id());
            }
            assertThrows(JobException.class,()->clips.createManualReview(r.id(),manualInput(r,"out-method"),UUID.randomUUID().toString()),mutation);assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=?",Integer.class,r.id()));
        }
    }
    @Test void manualBatchesCannotBypassExcludedSentencesOrAnswerAnchorCoverage()throws Exception{
        var r=readyManual(fixture(),null);ObjectNode invalid=(ObjectNode)r.plan().deepCopy();parts((ObjectNode)invalid.path("outputs").get(0),"u1","u3");persistLegacyRevision(r,invalid,false);var bad=clips.get(r.id());assertEquals("INVALID_CLIP_PLAN",failure(()->clips.createManualReview(r.id(),manualInput(bad,"out-cause"),UUID.randomUUID().toString())));
        var f=fixture();var answer=readyAnswer(f,"VIDEO");var created=anchor(f,answer,4,"u1","u3");var lease=claim(created);jobs.complete(lease.stageId(),publishAnchorPlan(f,created,lease,"NEEDS_REVIEW",null));var anchored=clips.get(created.id());clips.createManualReview(anchored.id(),manualInput(anchored,"anchored-output"),UUID.randomUUID().toString());var reviewed=clips.get(anchored.id());clips.confirm(reviewed.id(),manualConfirmation(reviewed));assertEquals(1,exports.createClipRequest(reviewed.id(),manualExport(reviewed)).clips().size());
        ObjectNode omitted=(ObjectNode)reviewed.plan().deepCopy();parts((ObjectNode)omitted.path("outputs").get(0),"u3","u3");assertEquals("INVALID_CLIP_PLAN",failure(()->clips.save(reviewed.id(),edit(reviewed,omitted.path("outputs")))));
    }
    @Test void manualAndFoundUnionFreezesProofWhileOrdinaryHistoricalSnapshotsStayByteCompatible()throws Exception{
        var f=fixture();var r=readyWithStatus(f,"NEEDS_REVIEW");ObjectNode selected=(ObjectNode)r.plan().deepCopy();((ObjectNode)selected.path("outputs").get(0)).put("enabled",true);var found=clips.save(r.id(),edit(r,selected.path("outputs")));clips.confirm(found.id(),confirmation(found));var old=exports.createClipRequest(found.id(),exportInput(found));String oldFrozen=jdbc.queryForObject("SELECT frozen_json FROM export_job WHERE id=?",String.class,old.id());assertFalse(JSON.readTree(oldFrozen).has("manual_review"));
        clips.createManualReview(found.id(),manualInput(found,"out-method"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var batch=exports.createClipRequest(human.id(),manualExport(human));assertEquals(2,batch.clips().size());assertNotEquals(old.snapshotHash(),batch.snapshotHash());JsonNode frozen=JSON.readTree(jdbc.queryForObject("SELECT frozen_json FROM export_job WHERE id=?",String.class,batch.id()));assertEquals(human.manualReview(),frozen.path("manual_review"));assertEquals(human.manualReview().path("review_hash").asText(),frozen.path("manual_review_hash").asText());
        assertEquals(old,exports.get(old.id()));assertEquals(old.id(),exports.createClipRequest(found.id(),exportInput(found)).id());assertEquals(oldFrozen,jdbc.queryForObject("SELECT frozen_json FROM export_job WHERE id=?",String.class,old.id()));assertEquals(batch.id(),exports.createClipRequest(human.id(),manualExport(human)).id());
    }
    @Test void manualExportStrictWorkerClaimAndEveryConsumptionRecheckImmutableProof()throws Exception{
        var r=readyManual(fixture(),null);clips.createManualReview(r.id(),manualInput(r,"out-cause"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var batch=exports.createClipRequest(human.id(),manualExport(human));var clip=batch.clips().getFirst();var lease=jobs.claim(new ClaimRequest(clip.stageId(),"manual-export-test",UUID.randomUUID().toString()));var config=(Map<?,?>)lease.config().get("export");
        assertEquals(Set.of("export_id","clip_id","approved_revision","snapshot_hash","segment_id","start_ms","end_ms","encoding_profile","parts","duration_ms","clip_request_id"),config.keySet());CompleteRequest completion=publishExport(lease,config,false);
        String key=human.manualReview().path("id").asText(),original=jdbc.queryForObject("SELECT review_json FROM clip_plan_manual_review WHERE id=?",String.class,key);ObjectNode changed=(ObjectNode)human.manualReview().deepCopy();changed.put("review_hash","0".repeat(64));jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",ClipRequestService.canonicalJson(changed),key);
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->jobs.complete(lease.stageId(),completion)));assertNull(jdbc.queryForObject("SELECT content_hash FROM export_clip WHERE id=?",String.class,clip.id()));jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",original,key);assertEquals("ACCEPTED",jobs.complete(lease.stageId(),completion).outcome());assertEquals(4,exports.content(batch.id(),clip.id()).sizeBytes());
        var captions=app.getBean(io.livecut.captions.CaptionService.class);var caption=captions.initialize(batch.id(),clip.id());assertEquals(2,caption.cues().size());assertTrue(caption.confirmedRevisions().isEmpty());
        jdbc.update("DELETE FROM clip_plan_manual_review WHERE id=?",key);assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.get(batch.id())));assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.content(batch.id(),clip.id())));assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->captions.get(batch.id(),clip.id(),null)));
    }
    @Test void videoPackageRequiresOriginalManualSelectionProofAfterMediaHasCompleted()throws Exception{
        var r=readyManual(fixture(),null);clips.createManualReview(r.id(),manualInput(r,"out-cause"),UUID.randomUUID().toString());
        var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var batch=exports.createClipRequest(human.id(),manualExport(human));var clip=batch.clips().getFirst();
        assertEquals(human.manualReview().path("review_hash"), exports.editableTimeline(batch.id(),clip.id()).at("/metadata/livecut/manual_review_hash"));
        String reviewHash=human.manualReview().path("review_hash").asText();
        assertEquals("CLIP_MANUAL_REVIEW_MISMATCH",failure(()->exports.confirmedTimeline(human.id(),human.revision(),"out-cause",human.planHash(),null)));
        assertEquals("TIMELINE_OUTPUT_NOT_SELECTED",failure(()->exports.confirmedTimeline(human.id(),human.revision(),"out-method",human.planHash(),reviewHash)));
        assertEquals(reviewHash,exports.confirmedTimeline(human.id(),human.revision(),"out-cause",human.planHash(),reviewHash).at("/metadata/livecut/manual_review_hash").asText());
        var lease=jobs.claim(new ClaimRequest(clip.stageId(),"manual-video-package-synthetic",UUID.randomUUID().toString()));
        assertEquals("ACCEPTED",jobs.complete(lease.stageId(),publishExport(lease,(Map<?,?>)lease.config().get("export"),false)).outcome());
        var admitted=exports.videoPackagePlan(batch.id(),List.of(clip.id()));assertEquals(2000,admitted.clips().getFirst().durationMs());
        var delivery=app.getBean(ExportVideoDeliveryService.class);
        try(var ready=delivery.bundle(batch.id(),List.of(clip.id()))){assertTrue(Files.exists(ready.path()));}
        assertEquals(0,jdbc.queryForObject("SELECT COUNT(*) FROM caption_document WHERE export_id=?",Integer.class,batch.id()));
        jdbc.update("DELETE FROM clip_plan_manual_review WHERE id=?",human.manualReview().path("id").asText());
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.editableTimeline(batch.id(),clip.id())));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.videoPackagePlan(batch.id(),List.of(clip.id()))));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->exports.videoPackageContent(admitted,admitted.clips().getFirst())));
        assertEquals("CLIP_MANUAL_REVIEW_INVALID",failure(()->delivery.bundle(batch.id(),List.of(clip.id()))));
        try(var temporary=Files.list(root.resolve("delivery-tmp"))){assertEquals(0,temporary.count());}
    }
    @Test void manualExportCannotClaimFrozenWrongPartsOrDetachedProofEvenWithRehashedJson()throws Exception{
        for(String mutation:List.of("proof-hash","frozen-parts","persisted-parts","missing-proof")){
            var r=readyManual(fixture(),null);clips.createManualReview(r.id(),manualInput(r,"out-cause"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var batch=exports.createClipRequest(human.id(),manualExport(human));var clip=batch.clips().getFirst();
            if(mutation.equals("persisted-parts"))jdbc.update("UPDATE export_clip SET source_parts_json=? WHERE id=?","[{\"start_ms\":0,\"end_ms\":1000}]",clip.id());
            else if(mutation.equals("missing-proof"))jdbc.update("DELETE FROM clip_plan_manual_review WHERE id=?",human.manualReview().path("id").asText());
            else{ObjectNode frozen=(ObjectNode)JSON.readTree(jdbc.queryForObject("SELECT frozen_json FROM export_job WHERE id=?",String.class,batch.id()));if(mutation.equals("proof-hash"))frozen.put("manual_review_hash","0".repeat(64));else ((ObjectNode)frozen.path("clips").get(0).path("parts").get(0)).put("end_ms",500);String serialized=ClipRequestService.canonicalJson(frozen),hash=ClipRequestService.sha(serialized);jdbc.update("UPDATE export_job SET frozen_json=?,snapshot_hash=?,fingerprint=? WHERE id=?",serialized,hash,hash,batch.id());}
            assertThrows(JobException.class,()->jobs.claim(new ClaimRequest(clip.stageId(),"manual-corrupt-claim",UUID.randomUUID().toString())),mutation);assertEquals("READY",jdbc.queryForObject("SELECT status FROM job_stage WHERE id=?",String.class,clip.stageId()));assertNull(jdbc.queryForObject("SELECT run_token FROM job_stage WHERE id=?",String.class,clip.stageId()));
        }
    }
    @Test void manualCaptionedDerivativesRecheckSourceProofOnClaimCompletionAndContent()throws Exception{
        var r=readyManual(fixture(),null);clips.createManualReview(r.id(),manualInput(r,"out-cause"),UUID.randomUUID().toString());var human=clips.get(r.id());clips.confirm(human.id(),manualConfirmation(human));var clean=exports.createClipRequest(human.id(),manualExport(human));var clip=clean.clips().getFirst();
        var cleanLease=jobs.claim(new ClaimRequest(clip.stageId(),"manual-caption-clean",UUID.randomUUID().toString()));jobs.complete(cleanLease.stageId(),publishExport(cleanLease,(Map<?,?>)cleanLease.config().get("export"),false));
        var captions=app.getBean(io.livecut.captions.CaptionService.class);captions.initialize(clean.id(),clip.id());var confirmed=captions.confirm(clean.id(),clip.id(),JSON.createObjectNode().put("revision",0).put("acknowledge_review",true));
        var renders=app.getBean(io.livecut.captions.CaptionRenderService.class);var render=renders.create(clean.id(),clip.id(),"manual-captioned-test",JSON.createObjectNode().put("caption_revision",0).put("caption_content_hash",confirmed.contentHash()).put("style_preset","WHITE_OUTLINE_V1").put("frame_preset","SOURCE"));
        String stage=jdbc.queryForObject("SELECT stage_id FROM export_clip WHERE export_id=?",String.class,render.id()),reviewId=human.manualReview().path("id").asText();String original=jdbc.queryForObject("SELECT review_json FROM clip_plan_manual_review WHERE id=?",String.class,reviewId);
        ObjectNode corrupt=(ObjectNode)human.manualReview().deepCopy();((ObjectNode)corrupt.path("outputs").get(0)).put("note","corrupt source human decision");String tampered=ClipRequestService.canonicalJson(corrupt);
        jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",tampered,reviewId);assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->jobs.claim(new ClaimRequest(stage,"manual-captioned-test",UUID.randomUUID().toString()))));assertEquals("READY",jdbc.queryForObject("SELECT status FROM job_stage WHERE id=?",String.class,stage));
        jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",original,reviewId);var lease=jobs.claim(new ClaimRequest(stage,"manual-captioned-test",UUID.randomUUID().toString()));var config=(Map<?,?>)lease.config().get("export");assertFalse(config.containsKey("manual_review"));assertFalse(config.containsKey("manual_review_hash"));CompleteRequest completion=publishCaptioned(lease,config);
        jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",tampered,reviewId);assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->jobs.complete(stage,completion)));assertNull(jdbc.queryForObject("SELECT content_hash FROM export_clip WHERE export_id=?",String.class,render.id()));
        jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",original,reviewId);assertEquals("ACCEPTED",jobs.complete(stage,completion).outcome());assertEquals("SUCCEEDED",renders.get(render.id()).status());String derivedClip=jdbc.queryForObject("SELECT id FROM export_clip WHERE export_id=?",String.class,render.id());assertEquals(4,exports.content(render.id(),derivedClip).sizeBytes());
        jdbc.update("UPDATE clip_plan_manual_review SET review_json=? WHERE id=?",tampered,reviewId);assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->exports.content(render.id(),derivedClip)));assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->renders.get(render.id())));assertEquals("EXPORT_SNAPSHOT_INVALID",failure(()->exports.get(render.id())));
    }
    private ClipRequestModels.Snapshot readyManual(Fixture f,java.util.function.Consumer<ObjectNode> mutate)throws Exception{var r=create(f,6);var lease=claim(r);jobs.complete(lease.stageId(),publishPlan(f,r,lease,p->{for(JsonNode output:p.path("outputs"))((ObjectNode)output).put("status","NEEDS_REVIEW");if(mutate!=null)mutate.accept(p);}));return clips.get(r.id());}
    private static JsonNode manualInput(ClipRequestModels.Snapshot r,String...ids){ObjectNode body=JSON.createObjectNode().put("base_revision",r.revision()).put("plan_hash",r.planHash());var outputs=body.putArray("outputs");for(String id:ids)outputs.addObject().put("output_id",id).put("note","已核对当前原句范围，接受句级边界及可能保留的混合内容").put("accept_sentence_boundaries",true);return body;}
    private static JsonNode manualConfirmation(ClipRequestModels.Snapshot r){return ((ObjectNode)confirmation(r)).put("manual_review_hash",r.manualReview().path("review_hash").asText());}
    private static JsonNode manualExport(ClipRequestModels.Snapshot r){return ((ObjectNode)exportInput(r)).put("manual_review_hash",r.manualReview().path("review_hash").asText());}
    private static void parts(ObjectNode output,String first,String last){int start=Integer.parseInt(first.substring(1)),end=Integer.parseInt(last.substring(1));output.putArray("parts").addObject().put("start_utterance_id",first).put("end_utterance_id",last).put("start_ms",(start-1)*1000).put("end_ms",end*1000);output.putArray("evidence_utterance_ids").add(first);}
    private ClipRequestModels.Snapshot create(Fixture f,int budget){return clips.create(f.job(),new ClipRequestModels.CreateRequest("分别找缓存失效原因和解决方法，跳过关注引导",budget),"intent-"+UUID.randomUUID());}
    private ClaimResult claim(ClipRequestModels.Snapshot request){
        if(request.sourceAnswer()!=null&&request.sourceAnswer().path("schema_version").asText().equals("1.1")){
            String worker="context-anchor-"+UUID.randomUUID(),session=UUID.randomUUID().toString();ownWorkers.add(worker);
            app.getBean(WorkerCapacityService.class).register(new WorkerModels.Registration(worker,session,List.of("ANCHOR_CLIP"),1,request.jobId(),List.of(1,5)));
            return jobs.claim(new ClaimRequest(request.stage().id(),worker,UUID.randomUUID().toString(),request.jobId(),session));
        }
        return jobs.claim(new ClaimRequest(request.stage().id(),"intent-test-worker",UUID.randomUUID().toString()));
    }
    private String reserveOutcome(ClaimResult l,String letter){try{return calls.reserve(new ReserveRequest(l.stageId(),l.attempt(),l.runToken(),letter.repeat(64),letter.repeat(64),"op-"+letter,"qwen-plus","TEXT")).outcome();}catch(VideoApiException e){return e.getCode();}}
    private ClipRequestModels.Snapshot ready(Fixture f)throws Exception{var r=create(f,6);var l=claim(r);jobs.complete(l.stageId(),publishPlan(f,r,l,null));return clips.get(r.id());}
    private ClipRequestModels.Snapshot readyWithStatus(Fixture f,String state)throws Exception{var r=create(f,6);var l=claim(r);jobs.complete(l.stageId(),publishPlan(f,r,l,p->{ObjectNode output=(ObjectNode)p.path("outputs").get(1);output.put("status",state);if(state.equals("NOT_FOUND")){output.putArray("parts");output.putArray("evidence_utterance_ids");}}));return clips.get(r.id());}
    /** Simulates rows written by the older API only within this test's synthetic request. */
    private ClipRequestModels.Snapshot persistLegacyRevision(ClipRequestModels.Snapshot source,JsonNode plan,boolean confirmed){
        long revision=source.revision()+1;String serialized=ClipRequestService.canonicalJson(plan),hash=ClipRequestService.sha(serialized);
        jdbc.update("INSERT INTO clip_plan_revision (request_id,revision,plan_hash,plan_json) VALUES (?,?,?,?)",source.id(),revision,hash,serialized);
        jdbc.update("UPDATE clip_request SET latest_revision=?,state_version=state_version+1 WHERE id=?",revision,source.id());
        if(confirmed)jdbc.update("INSERT INTO clip_plan_confirmation (request_id,revision,plan_hash) VALUES (?,?,?)",source.id(),revision,hash);
        return clips.get(source.id());
    }
    private ClipRequestModels.Snapshot select(ClipRequestModels.Snapshot request){ObjectNode plan=(ObjectNode)request.plan().deepCopy();for(JsonNode o:plan.path("outputs"))((ObjectNode)o).put("enabled",true);return clips.save(request.id(),edit(request,plan.path("outputs")));}
    private static JsonNode edit(ClipRequestModels.Snapshot r,JsonNode outputs){return JSON.createObjectNode().put("base_revision",r.revision()).set("outputs",outputs);}
    private static JsonNode confirmation(ClipRequestModels.Snapshot r){return JSON.valueToTree(Map.of("revision",r.revision(),"plan_hash",r.planHash()));}
    private static JsonNode exportInput(ClipRequestModels.Snapshot r){return JSON.valueToTree(Map.of("revision",r.revision(),"plan_hash",r.planHash(),"profile","mp4-h264-aac-v1"));}
    private static String failure(Runnable action){RuntimeException e=assertThrows(RuntimeException.class,action::run);if(e instanceof JobException job)return job.getCode();if(e instanceof VideoApiException api)return api.getCode();throw new AssertionError("Expected a controlled API exception",e);}
    private record PendingTimeline(String stageId, CompleteRequest request) {}

    // Keep the existing synthetic artifacts, then use the real worker callback to finish the timeline.
    private PendingTimeline pauseTimelineBeforeCompletion(Fixture source) {
        var stage = jdbc.queryForMap("SELECT id,run_token,manifest_key,manifest_hash FROM job_stage "
            + "WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type='TIMELINE'", source.job());
        String stageId = (String) stage.get("id");
        var request = new CompleteRequest(1, (String) stage.get("run_token"),
            (String) stage.get("manifest_key"), (String) stage.get("manifest_hash"));
        jdbc.update("UPDATE analysis_job SET status='RUNNING' WHERE id=?", source.job());
        jdbc.update("UPDATE job_stage SET status='RUNNING',lease_until=CURRENT_TIMESTAMP(6)+INTERVAL 10 MINUTE,"
            + "hard_deadline_at=CURRENT_TIMESTAMP(6)+INTERVAL 10 MINUTE,manifest_key=NULL,manifest_hash=NULL WHERE id=?", stageId);
        return new PendingTimeline(stageId, request);
    }

    private static String deferredPath(Fixture source) {
        return "/api/jobs/" + source.job() + "/deferred-rough-cut";
    }

    private static String videoDeferredPath(String videoId) {
        return "/api/videos/" + videoId + "/deferred-rough-cut";
    }

    private JsonNode videoDeferredRequest(Fixture source) throws Exception {
        return responseJson(send("GET", videoDeferredPath(source.video()), null, null, false), 200);
    }

    private static ObjectNode deferredInput(Fixture source) {
        return JSON.createObjectNode().put("instruction", "把缓存工作原理剪成一条短片")
            .put("max_text_calls", 3).put("video_id", source.video())
            .put("video_sha256", source.hash()).put("generation", 1);
    }

    private JsonNode deferredRequest(Fixture source) throws Exception {
        return responseJson(send("GET", deferredPath(source), null, null, false), 200).path("request");
    }

    private DeferredRoughCutService deferredDispatcher() {
        return app.getBean(DeferredRoughCutService.class);
    }

    private void assertNoDeferredExecution(Fixture source) {
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM clip_request WHERE job_id=?", Integer.class, source.job()));
        assertEquals(0, jdbc.queryForObject("SELECT COUNT(*) FROM job_stage WHERE job_id=? AND owner_type='CLIP_REQUEST'",
            Integer.class, source.job()));
        assertEquals(0, deferredModelCalls(source));
    }

    private int deferredModelCalls(Fixture source) {
        return jdbc.queryForObject("SELECT COUNT(*) FROM model_call WHERE job_id=?", Integer.class, source.job());
    }

    private static JsonNode responseJson(HttpResponse<byte[]> response, int expectedStatus) throws Exception {
        assertEquals(expectedStatus, response.statusCode(), () -> new String(response.body(), StandardCharsets.UTF_8));
        return JSON.readTree(response.body());
    }

    private static void assertDeferredError(HttpResponse<byte[]> response, int status, String error) throws Exception {
        assertEquals(error, responseJson(response, status).path("error_code").asText());
    }

    private Fixture fixture()throws Exception{return fixture(1000);}
    private Fixture fixture(int firstCueEnd)throws Exception{
        int[] boundaries={0,firstCueEnd,firstCueEnd+1000,firstCueEnd+2000,firstCueEnd+3000};
        int duration=boundaries[4];
        byte[] header=ByteBuffer.allocate(32).putInt(24).put("ftypisom".getBytes(StandardCharsets.US_ASCII)).putInt(0).put("isomiso2".getBytes(StandardCharsets.US_ASCII)).putInt(8).put("free".getBytes(StandardCharsets.US_ASCII)).array();var video=app.getBean(VideoService.class).upload(new MockMultipartFile("file","intent-synthetic.mp4","video/mp4",header));ownVideos.add(video.id());
        var job=jobs.create(new CreateJobRequest(video.id(),Map.of("analysis_mode","topics","visual_provider","none","max_text_calls",0,"max_asr_submissions",0)),"intent-source-"+UUID.randomUUID());ownJobs.add(job.id());
        var utterances=JSON.createArrayNode();for(int i=1;i<=4;i++)utterances.addObject().put("utterance_id","u"+i).put("start_ms",boundaries[i-1]).put("end_ms",boundaries[i]).put("text",i==2?"关注点赞":i==4?"只追加历史消息可以复用缓存":"修改前缀使缓存失效").put("source_chunk_id","c0");
        ObjectNode result=JSON.createObjectNode().put("schema_version","1.0").put("analysis_mode","topics").put("data_kind","model_result").put("job_id",job.id()).put("video_id",video.id()).put("analysis_generation",1).put("duration_ms",duration).put("transcript_version","synthetic").put("pipeline_version","synthetic").put("review_status","DRAFT");result.set("utterances",utterances);result.putArray("frames");result.putObject("provenance").put("asr_model_id","paraformer-v2").put("text_model_id","qwen-plus").put("prompt_version","synthetic").put("config_hash","a".repeat(64));var topic=result.putArray("segments").addObject().put("segment_id","topic-1").put("title","缓存").put("summary","合成缓存示例").put("start_ms",0).put("end_ms",duration).put("start_utterance_id","u1").put("end_utterance_id","u4");topic.putArray("keywords").add("缓存");topic.putArray("audio_evidence_utterance_ids").add("u1").add("u2").add("u3").add("u4");
        for(var s:job.stages()){String token=UUID.randomUUID().toString();String prefix="jobs/"+job.id()+"/stages/"+s.id()+"/attempts/1/"+token+"/";Map<String,byte[]> files=new LinkedHashMap<>();if(s.stageType().equals("ASR"))files.put("transcript",JSON.writeValueAsBytes(utterances));else if(s.stageType().equals("MEDIA")){files.put("audio",new byte[]{1,2,3});files.put("media_info",JSON.writeValueAsBytes(Map.of("duration_ms",duration,"width",320,"height",240,"rotation_degrees",0,"format_start_time_seconds",0,"video_start_time_seconds",0)));}else files.put("analysis_result",JSON.writeValueAsBytes(result));ObjectNode manifest=manifest(job.id(),video.id(),s.id(),s.stageType(),token,video.contentHash());var a=manifest.putArray("artifacts");for(var file:files.entrySet()){String key=prefix+file.getKey()+".json";write(key,file.getValue());a.addObject().put("kind",file.getKey()).put("key",key).put("sha256",sha(file.getValue()));}byte[] bytes=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",bytes);jdbc.update("UPDATE job_stage SET status='SUCCEEDED',attempt=1,run_token=?,manifest_key=?,manifest_hash=? WHERE id=?",token,prefix+"manifest.json",sha(bytes),s.id());}jdbc.update("UPDATE analysis_job SET status='REVIEW_READY' WHERE id=?",job.id());return new Fixture(job.id(),video.id(),video.contentHash(),utterances);
    }
    private CompleteRequest publishPlan(Fixture f,ClipRequestModels.Snapshot request,ClaimResult l,java.util.function.Consumer<ObjectNode> mutate)throws Exception{
        ObjectNode plan=JSON.createObjectNode().put("schema_version","1.0").put("request_id",request.id()).put("job_id",f.job()).put("video_id",f.video()).put("source_hash",f.hash()).put("transcript_hash",request.source().transcriptHash()).put("duration_ms",4000).put("instruction",request.instruction());plan.putArray("goals").addObject().put("goal_id","cause").put("description","原因");((tools.jackson.databind.node.ArrayNode)plan.path("goals")).addObject().put("goal_id","method").put("description","方法");plan.putObject("constraints").put("keep_explanation_complete",true).putArray("exclude").add("关注引导");var outputs=plan.putArray("outputs");var cause=outputs.addObject().put("output_id","out-cause").put("goal_id","cause").put("title","原因").put("status","FOUND").put("reason","有源语句证据").put("enabled",false);cause.putArray("parts").addObject().put("start_utterance_id","u1").put("end_utterance_id","u1").put("start_ms",0).put("end_ms",1000);((tools.jackson.databind.node.ArrayNode)cause.path("parts")).addObject().put("start_utterance_id","u3").put("end_utterance_id","u3").put("start_ms",2000).put("end_ms",3000);cause.putArray("excluded").addObject().put("utterance_id","u2").put("reason","关注引导");cause.putArray("evidence_utterance_ids").add("u1").add("u3");var method=outputs.addObject().put("output_id","out-method").put("goal_id","method").put("title","方法").put("status","FOUND").put("reason","有源语句证据").put("enabled",false);method.putArray("parts").addObject().put("start_utterance_id","u4").put("end_utterance_id","u4").put("start_ms",3000).put("end_ms",4000);method.putArray("excluded");method.putArray("evidence_utterance_ids").add("u4");plan.putObject("provenance").put("text_model_id","qwen-plus").put("prompt_version","intent-clips-v1").put("retrieval_mode","bm25").put("index_hash","a".repeat(64));if(mutate!=null)mutate.accept(plan);
        String prefix=prefix(l);byte[] data=JSON.writeValueAsBytes(plan);write(prefix+"clip-plan.json",data);ObjectNode manifest=manifest(l.jobId(),l.videoId(),l.stageId(),l.stageType(),l.runToken(),l.sourceHash());manifest.put("attempt",l.attempt());manifest.putArray("artifacts").addObject().put("kind","clip_plan").put("key",prefix+"clip-plan.json").put("sha256",sha(data));byte[] bytes=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",bytes);return new CompleteRequest(l.attempt(),l.runToken(),prefix+"manifest.json",sha(bytes));
    }
    private CompleteRequest publishExport(ClaimResult l,Map<?,?> config,boolean reverse)throws Exception{
        String prefix=prefix(l);byte[] clip=new byte[]{0,1,2,3};byte[] metadata=JSON.writeValueAsBytes(Map.of("duration_ms",config.get("duration_ms"),"video_codec","h264","audio_codec","aac","frame_rate",30,"width",640,"height",360));write(prefix+"clip.mp4",clip);write(prefix+"media-info.json",metadata);ObjectNode manifest=manifest(l.jobId(),l.videoId(),l.stageId(),l.stageType(),l.runToken(),l.sourceHash());manifest.put("attempt",l.attempt()).put("data_kind","reviewed_export").put("review_status","CONFIRMED");for(String field:List.of("export_id","clip_id","snapshot_hash","segment_id","encoding_profile","clip_request_id"))manifest.put(field,String.valueOf(config.get(field)));for(String field:List.of("approved_revision","start_ms","end_ms","duration_ms"))manifest.put(field,((Number)config.get(field)).longValue());manifest.put("stage_input_hash",l.inputHash());JsonNode parts=JSON.valueToTree(config.get("parts"));if(reverse){var reversed=JSON.createArrayNode();reversed.add(parts.get(1));reversed.add(parts.get(0));parts=reversed;}manifest.set("parts",parts);manifest.putArray("artifacts").addObject().put("kind","clip").put("key",prefix+"clip.mp4").put("sha256",sha(clip));((tools.jackson.databind.node.ArrayNode)manifest.path("artifacts")).addObject().put("kind","media_info").put("key",prefix+"media-info.json").put("sha256",sha(metadata));byte[] bytes=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",bytes);return new CompleteRequest(l.attempt(),l.runToken(),prefix+"manifest.json",sha(bytes));
    }
    private CompleteRequest publishCaptioned(ClaimResult lease,Map<?,?> config)throws Exception{
        JsonNode spec=JSON.valueToTree(config.get("caption_render"));String prefix=prefix(lease);byte[] video={1,2,3,4};byte[] media=JSON.writeValueAsBytes(Map.of("duration_ms",spec.path("input_media").path("duration_ms").longValue(),"video_codec","h264","audio_codec","aac","frame_rate",30,"width",spec.path("output").path("width").intValue(),"height",spec.path("output").path("height").intValue()));
        byte[] info=JSON.writeValueAsBytes(Map.of("schema_version",1,"caption_render_hash",config.get("caption_render_hash"),"caption_render",spec));write(prefix+"clip.mp4",video);write(prefix+"media-info.json",media);write(prefix+"render-info.json",info);
        ObjectNode manifest=manifest(lease.jobId(),lease.videoId(),lease.stageId(),lease.stageType(),lease.runToken(),lease.sourceHash()).put("attempt",lease.attempt()).put("data_kind","captioned_export").put("review_status","CONFIRMED").put("stage_input_hash",lease.inputHash()).put("render_mode","CAPTIONED").put("caption_render_hash",String.valueOf(config.get("caption_render_hash")));
        for(String field:List.of("export_id","clip_id","snapshot_hash","segment_id","encoding_profile"))manifest.put(field,String.valueOf(config.get(field)));for(String field:List.of("approved_revision","start_ms","end_ms"))manifest.put(field,((Number)config.get(field)).longValue());
        var refs=manifest.putArray("artifacts");refs.addObject().put("kind","clip").put("key",prefix+"clip.mp4").put("sha256",sha(video));refs.addObject().put("kind","media_info").put("key",prefix+"media-info.json").put("sha256",sha(media));refs.addObject().put("kind","caption_render_info").put("key",prefix+"render-info.json").put("sha256",sha(info));byte[] bytes=JSON.writeValueAsBytes(manifest);write(prefix+"manifest.json",bytes);return new CompleteRequest(lease.attempt(),lease.runToken(),prefix+"manifest.json",sha(bytes));
    }
    private static ObjectNode manifest(String job,String video,String stage,String type,String token,String hash){return JSON.createObjectNode().put("schema_version",1).put("job_id",job).put("video_id",video).put("analysis_generation",1).put("stage_id",stage).put("stage_type",type).put("attempt",1).put("run_token",token).put("input_sha256",hash).put("data_kind","model_result").put("review_status","DRAFT");}
    private static String prefix(ClaimResult l){return "jobs/"+l.jobId()+"/stages/"+l.stageId()+"/attempts/"+l.attempt()+"/"+l.runToken()+"/";}
    private static String sha(byte[] bytes)throws Exception{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));}
    private static void write(String key,byte[] bytes)throws Exception{Path file=root.resolve(key);Files.createDirectories(file.getParent());Files.write(file,bytes);}
    private HttpResponse<byte[]> send(String method,String path,Object body,String key,boolean worker)throws Exception{var builder=HttpRequest.newBuilder(base.resolve(path));if(body!=null)builder.header("Content-Type","application/json");if(key!=null)builder.header("Idempotency-Key",key);if(worker)builder.header("X-Worker-Key",KEY);return http.send(builder.method(method,body==null?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofByteArray(JSON.writeValueAsBytes(body))).build(),HttpResponse.BodyHandlers.ofByteArray());}
}
