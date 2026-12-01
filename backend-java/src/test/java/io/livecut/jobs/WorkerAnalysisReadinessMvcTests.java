package io.livecut.jobs;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import io.livecut.video.ApiErrorHandler;
import org.junit.jupiter.api.*;
import org.springframework.boot.http.converter.autoconfigure.HttpMessageConvertersAutoConfiguration;
import org.springframework.boot.jackson.autoconfigure.JacksonAutoConfiguration;
import org.springframework.boot.webmvc.autoconfigure.WebMvcAutoConfiguration;
import org.springframework.context.annotation.*;
import org.springframework.mock.web.MockServletContext;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import org.springframework.web.context.support.AnnotationConfigWebApplicationContext;
import tools.jackson.databind.ObjectMapper;

/** Production MVC conversion and internal auth filter, with no listening server or provider. */
class WorkerAnalysisReadinessMvcTests {
    @org.springframework.boot.test.context.TestConfiguration(proxyBeanMethods=false)
    @Import({WebMvcAutoConfiguration.class,JacksonAutoConfiguration.class,HttpMessageConvertersAutoConfiguration.class,ApiErrorHandler.class,WorkerController.class})
    static class Config {
        @Bean WorkerCapacityService service(){return mock(WorkerCapacityService.class);}
    }
    private AnnotationConfigWebApplicationContext context;
    private WorkerCapacityService service;
    private ObjectMapper json;
    private MockMvc mvc;
    @BeforeEach void setup(){
        context=new AnnotationConfigWebApplicationContext();context.setServletContext(new MockServletContext());context.register(Config.class);context.refresh();
        service=context.getBean(WorkerCapacityService.class);json=context.getBean(ObjectMapper.class);
        mvc=MockMvcBuilders.webAppContextSetup(context).addFilters(new InternalWorkerAuthFilter("readiness-test-only",json)).build();
    }
    @AfterEach void stop(){context.close();}
    @Test void capabilityIsAuthenticatedAndDoesNotRegisterOrProbe()throws Exception{
        assertEquals(401,mvc.perform(get("/internal/workers/analysis-readiness-capability")).andReturn().getResponse().getStatus());
        assertEquals(401,mvc.perform(get("/internal/workers/analysis-readiness-capability").header("X-Worker-Key","wrong")).andReturn().getResponse().getStatus());
        var response=mvc.perform(get("/internal/workers/analysis-readiness-capability").header("X-Worker-Key","readiness-test-only")).andReturn().getResponse();
        assertEquals(200,response.getStatus());assertEquals("no-store",response.getHeader("Cache-Control"));
        assertEquals(json.readTree("{\"analysis_readiness_supported\":true}"),json.readTree(response.getContentAsByteArray()));
        verifyNoInteractions(service);
    }
    @Test void missingServerKeyFailsClosed()throws Exception{
        var closed=MockMvcBuilders.webAppContextSetup(context).addFilters(new InternalWorkerAuthFilter("",json)).build();
        var response=closed.perform(get("/internal/workers/analysis-readiness-capability")).andReturn().getResponse();
        assertEquals(503,response.getStatus());verifyNoInteractions(service);
    }
    @Test void validOptionalMetadataSurvivesBinding()throws Exception{
        var response=mvc.perform(post("/internal/workers/register").header("X-Worker-Key","readiness-test-only").contentType("application/json")
            .content("{\"worker_id\":\"worker\",\"session_id\":\"session\",\"stage_types\":[\"ASR\"],\"slots\":1,\"analysis_readiness\":{\"asr\":\"CONFIGURED\",\"text\":\"MISSING\",\"ocr\":\"UNKNOWN\"}}")).andReturn().getResponse();
        assertEquals(200,response.getStatus());
        verify(service).register(argThat(r->r.analysisReadiness().equals(new WorkerModels.AnalysisReadiness("CONFIGURED","MISSING","UNKNOWN"))&&r.supportedProtocolVersions().equals(java.util.List.of(1))));
    }
    @Test void legacyMetadataRemainsAbsent()throws Exception{
        for(String extra:new String[]{"",",\"analysis_readiness\":null"}){
            mvc.perform(post("/internal/workers/register").header("X-Worker-Key","readiness-test-only").contentType("application/json")
                .content("{\"worker_id\":\"legacy\",\"session_id\":\"session\",\"stage_types\":[\"ASR\"],\"slots\":1"+extra+"}")).andReturn();
        }
        verify(service,times(2)).register(argThat(r->r.analysisReadiness()==null));
    }
    @Test void invalidMetadataIsRejectedBeforeServiceAndNeverEchoesProviderValues()throws Exception{
        for(String value:new String[]{"{}","[]","{\"asr\":false,\"text\":\"CONFIGURED\",\"ocr\":\"UNKNOWN\"}","{\"asr\":\"CONFIGURED\",\"text\":\"CONFIGURED\",\"ocr\":\"UNKNOWN\",\"url\":\"https://private.invalid\"}"}){
            var response=mvc.perform(post("/internal/workers/register").header("X-Worker-Key","readiness-test-only").contentType("application/json")
                .content("{\"analysis_readiness\":"+value+"}")).andReturn().getResponse();
            assertEquals(400,response.getStatus());assertEquals("INVALID_WORKER",json.readTree(response.getContentAsByteArray()).path("error_code").asText());
            assertFalse(response.getContentAsString().contains("private.invalid"));
        }
        verifyNoInteractions(service);
    }
    @Test void publicExecutorProjectionAddsOnlyTheBoundedConfigurationSummary()throws Exception{
        when(service.snapshot(null,null)).thenReturn(new WorkerModels.Snapshot(java.time.Instant.parse("2026-12-01T00:00:00Z"),35,0,0,0,0,
            java.util.List.of(),java.util.List.of(),java.util.List.of(),new WorkerModels.AnalysisReadiness("NO_EXECUTOR","UNKNOWN","MISSING")));
        var response=mvc.perform(get("/api/executors")).andReturn().getResponse();
        assertEquals(200,response.getStatus());assertEquals("no-store",response.getHeader("Cache-Control"));
        var body=json.readTree(response.getContentAsByteArray());
        assertEquals(json.readTree("{\"asr\":\"NO_EXECUTOR\",\"text\":\"UNKNOWN\",\"ocr\":\"MISSING\"}"),body.path("analysis_readiness"));
        assertFalse(body.has("session_id"));assertFalse(body.has("supported_protocol_versions"));
        verify(service).snapshot(null,null);
    }
}
