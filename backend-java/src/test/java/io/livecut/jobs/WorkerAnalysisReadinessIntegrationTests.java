package io.livecut.jobs;

import static org.junit.jupiter.api.Assertions.*;
import static io.livecut.jobs.WorkerModels.*;
import java.net.URI;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Path;
import java.util.*;
import io.livecut.LivecutBackendApplication;
import io.livecut.video.VideoApiException;
import io.livecut.video.VideoService;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.WebApplicationType;
import org.springframework.boot.builder.SpringApplicationBuilder;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.datasource.DataSourceTransactionManager;
import org.springframework.mock.web.MockMultipartFile;

/** Dedicated real MySQL, no listening HTTP server, synthetic media and zero model requests. */
@EnabledIfEnvironmentVariable(named="LIVECUT_DB_URL",matches="jdbc:mysql:.*")
@TestInstance(TestInstance.Lifecycle.PER_CLASS)
class WorkerAnalysisReadinessIntegrationTests {
    @TempDir static Path storage;
    private ConfigurableApplicationContext context;
    private JdbcTemplate jdbc;
    private WorkerCapacityService workers;
    private final List<String> ownWorkers=new ArrayList<>(),ownJobs=new ArrayList<>(),ownVideos=new ArrayList<>();
    private record Agent(String id,String session) {}
    static boolean dedicatedTestDatabase(String url){
        if(url==null||!url.startsWith("jdbc:mysql://"))return false;
        try{
            URI database=URI.create(url.substring(5));
            return ("127.0.0.1".equals(database.getHost())||"localhost".equalsIgnoreCase(database.getHost()))
                &&database.getPort()>0&&database.getPort()<=65535&&"/livecut_test".equals(database.getRawPath())
                &&database.getRawUserInfo()==null&&database.getRawFragment()==null;
        }catch(IllegalArgumentException invalid){return false;}
    }
    @BeforeAll void start(){
        assertTrue(dedicatedTestDatabase(System.getenv("LIVECUT_DB_URL")),"Only an independent local test database is permitted");
        context=new SpringApplicationBuilder(LivecutBackendApplication.class).web(WebApplicationType.NONE).run(
            "--livecut.storage.root="+storage,"--livecut.worker.api-key=readiness-test-only",
            "--livecut.jobs.scan-enabled=false","--livecut.uploads.scan-enabled=false","--livecut.events.scan-enabled=false",
            "--livecut.source-imports.scan-enabled=false","--livecut.dispatch.mode=poll","--livecut.workers.require-registration=true",
            "--livecut.workers.ffmpeg-slots=1","--livecut.workers.asr-slots=1","--livecut.workers.text-slots=1",
            "--spring.datasource.url="+System.getenv("LIVECUT_DB_URL"),"--spring.datasource.username="+System.getenv("LIVECUT_DB_USER"),
            "--spring.datasource.password="+System.getenv("LIVECUT_DB_PASSWORD"));
        jdbc=context.getBean(JdbcTemplate.class);workers=context.getBean(WorkerCapacityService.class);
    }
    @AfterEach void cleanup(){
        for(String id:ownJobs)jdbc.update("DELETE FROM analysis_job WHERE id=?",id);
        for(String id:ownVideos)jdbc.update("DELETE FROM video_asset WHERE id=?",id);
        for(String id:ownWorkers)jdbc.update("DELETE FROM worker_instance WHERE worker_id=?",id);
        ownJobs.clear();ownVideos.clear();ownWorkers.clear();
    }
    @AfterAll void close(){if(context!=null)context.close();}
    private Agent worker(List<String> types,List<Integer> protocols,String target,AnalysisReadiness readiness){
        var agent=new Agent("readiness-"+UUID.randomUUID(),UUID.randomUUID().toString());ownWorkers.add(agent.id());
        workers.register(new Registration(agent.id(),agent.session(),types,1,target,protocols,readiness));return agent;
    }
    private Agent worker(List<String> types,AnalysisReadiness readiness){return worker(types,List.of(1),null,readiness);}
    private static AnalysisReadiness report(String asr,String text,String ocr){return new AnalysisReadiness(asr,text,ocr);}
    private AnalysisReadiness snapshot(){return workers.snapshot(null).analysisReadiness();}
    private void expire(Agent a){jdbc.update("UPDATE worker_instance SET last_seen_at=TIMESTAMPADD(SECOND,-60,CURRENT_TIMESTAMP(6)) WHERE worker_id=?",a.id());}
    private static void conflict(Runnable action){assertEquals("WORKER_REGISTRATION_CONFLICT",assertThrows(VideoApiException.class,action::run).getCode());}

    @Test void legacyNullIsUnknownAndCannotBeUpgradedWithinTheSameSession(){
        var a=worker(List.of("ASR","SEGMENT"),null);
        assertEquals(report("UNKNOWN","UNKNOWN","UNKNOWN"),snapshot());
        assertNull(jdbc.queryForObject("SELECT analysis_readiness FROM worker_instance WHERE worker_id=?",String.class,a.id()));
        workers.register(new Registration(a.id(),a.session(),List.of("ASR","SEGMENT"),1,null,List.of(1),report("UNKNOWN","UNKNOWN","UNKNOWN")));
        conflict(()->workers.register(new Registration(a.id(),a.session(),List.of("ASR","SEGMENT"),1,null,List.of(1),report("CONFIGURED","CONFIGURED","CONFIGURED"))));
        assertEquals(report("UNKNOWN","UNKNOWN","UNKNOWN"),snapshot());
    }
    @Test void reportedMetadataIsImmutableDurableAndMayChangeOnlyInANewSession(){
        var expected=report("CONFIGURED","MISSING","INVALID");var a=worker(List.of("ASR","SEGMENT"),expected);
        workers.register(new Registration(a.id(),a.session(),List.of("SEGMENT","ASR"),1,null,List.of(1),expected));
        conflict(()->workers.register(new Registration(a.id(),a.session(),List.of("ASR","SEGMENT"),1,null)));
        var reconstructed=new WorkerCapacityService(jdbc,new DataSourceTransactionManager(jdbc.getDataSource()),35,true,1,1,1);
        assertEquals(expected,reconstructed.snapshot(null).analysisReadiness());
        expire(a);workers.register(new Registration(a.id(),UUID.randomUUID().toString(),List.of("ASR","SEGMENT"),1,null,List.of(1),report("MISSING","CONFIGURED","CONFIGURED")));
        assertEquals(report("MISSING","CONFIGURED","CONFIGURED"),snapshot());
    }
    @Test void boundOfflineWrongStageAndIncompatibleWorkersDoNotClaimFirstAnalysisReadiness(){
        var configured=report("CONFIGURED","CONFIGURED","CONFIGURED");
        String target=UUID.randomUUID().toString();worker(List.of("ASR","SEGMENT"),List.of(1),target,configured);
        worker(List.of("ASR","SEGMENT"),List.of(2),null,configured);
        worker(List.of("MEDIA","TIMELINE"),configured);
        expire(worker(List.of("ASR","SEGMENT"),configured));
        assertEquals(report("NO_EXECUTOR","NO_EXECUTOR","NO_EXECUTOR"),snapshot());
        // A job/protocol-filtered executor view must not treat its scoped workers as new-job readiness.
        assertEquals(report("NO_EXECUTOR","NO_EXECUTOR","NO_EXECUTOR"),workers.snapshot(target,2).analysisReadiness());
    }
    @Test void readinessUsesEachRequiredStageAndUnknownAlternativesRemainUnknown(){
        worker(List.of("ASR"),report("CONFIGURED","CONFIGURED","CONFIGURED"));
        worker(List.of("SEGMENT"),report("CONFIGURED","MISSING","INVALID"));
        assertEquals(report("CONFIGURED","MISSING","INVALID"),snapshot());
        worker(List.of("SEGMENT"),null);
        assertEquals(report("CONFIGURED","UNKNOWN","UNKNOWN"),snapshot());
        worker(List.of("SEGMENT"),report("MISSING","CONFIGURED","CONFIGURED"));
        assertEquals(report("CONFIGURED","CONFIGURED","CONFIGURED"),snapshot());
        var unrelatedView=workers.snapshot(UUID.randomUUID().toString(),9);
        assertEquals(0,unrelatedView.onlineWorkers());
        assertEquals(report("CONFIGURED","CONFIGURED","CONFIGURED"),unrelatedView.analysisReadiness(),"The first-analysis summary ignores the executor view's job/protocol filters");
    }
    @Test void ocrNeverCombinesTextAndOcrFromDifferentWorkers(){
        worker(List.of("SEGMENT"),report("UNKNOWN","CONFIGURED","MISSING"));
        worker(List.of("SEGMENT"),report("UNKNOWN","MISSING","CONFIGURED"));
        assertEquals(report("NO_EXECUTOR","CONFIGURED","MISSING"),snapshot());
        worker(List.of("SEGMENT"),report("UNKNOWN","UNKNOWN","MISSING"));
        assertEquals("MISSING",snapshot().ocr(),"Definitively missing OCR wins within one worker even when its TEXT is unknown");
        worker(List.of("SEGMENT"),report("UNKNOWN","CONFIGURED","UNKNOWN"));
        assertEquals("UNKNOWN",snapshot().ocr());
    }
    @Test void busyCapacityAndInvalidAdvisoryStorageDoNotChangeClaimEligibility(){
        byte[] source=ByteBuffer.allocate(48).putInt(24).put("ftyp".getBytes(StandardCharsets.US_ASCII))
            .put("isom".getBytes(StandardCharsets.US_ASCII)).putInt(0).put("isomiso2".getBytes(StandardCharsets.US_ASCII))
            .putInt(24).put("free".getBytes(StandardCharsets.US_ASCII)).array();
        String video=context.getBean(VideoService.class).upload(new MockMultipartFile("file","readiness-synthetic.mp4","video/mp4",source)).id();ownVideos.add(video);
        var jobs=context.getBean(JobService.class);var job=jobs.create(new JobModels.CreateJobRequest(video,Map.of()),"readiness-job-"+UUID.randomUUID());ownJobs.add(job.id());
        var a=worker(List.of("MEDIA","ASR","SEGMENT"),report("CONFIGURED","CONFIGURED","CONFIGURED"));
        String media=job.stages().stream().filter(s->s.stageType().equals("MEDIA")).findFirst().orElseThrow().id();
        String claimId=UUID.randomUUID().toString();
        var claim=new JobModels.ClaimRequest(media,a.id(),claimId,job.id(),a.session());
        assertEquals("CLAIMED",jobs.claim(claim).outcome());
        assertEquals("BUSY",workers.snapshot(null).stages().stream().filter(s->s.stageType().equals("ASR")).findFirst().orElseThrow().reason());
        assertEquals(report("CONFIGURED","CONFIGURED","CONFIGURED"),snapshot());
        jdbc.update("UPDATE worker_instance SET analysis_readiness=? WHERE worker_id=?","{\"unexpected\":\"https://private.invalid\"}",a.id());
        assertEquals(report("UNKNOWN","UNKNOWN","UNKNOWN"),snapshot());
        assertEquals("ACCEPTED",workers.heartbeat(new Session(a.id(),a.session())).outcome());
        assertEquals("ALREADY_CLAIMED",jobs.claim(claim).outcome());
        assertTrue(jobs.ready("TIMELINE",1,null,a.id(),a.session()).isEmpty());
    }
}
