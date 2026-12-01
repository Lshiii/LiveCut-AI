package io.livecut.jobs;

import static org.junit.jupiter.api.Assertions.*;
import java.util.List;
import io.livecut.video.VideoApiException;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;
import tools.jackson.databind.ObjectMapper;
import static io.livecut.jobs.WorkerModels.*;

class WorkerAnalysisReadinessTests {
    private static final ObjectMapper JSON=new ObjectMapper();
    @Test void missingAndExplicitUnknownHaveTheSameMeaning(){
        var unknown=new AnalysisReadiness("UNKNOWN","UNKNOWN","UNKNOWN");
        assertEquals(unknown,WorkerAnalysisReadiness.normalize(null));
        assertEquals(unknown,WorkerAnalysisReadiness.wire(JSON.readTree("null")));
        assertNull(WorkerAnalysisReadiness.encode(unknown));
        assertEquals(unknown,WorkerAnalysisReadiness.stored(null));
    }
    @Test void configurationRoundTripsWithoutProviderDetails(){
        var report=new AnalysisReadiness("CONFIGURED","MISSING","INVALID");
        assertEquals(report,WorkerAnalysisReadiness.stored(WorkerAnalysisReadiness.encode(report)));
        assertEquals(report,WorkerAnalysisReadiness.wire(JSON.valueToTree(report)));
    }
    @ParameterizedTest @ValueSource(strings={
        "[]","\"CONFIGURED\"","{}",
        "{\"asr\":\"CONFIGURED\",\"text\":\"CONFIGURED\"}",
        "{\"asr\":true,\"text\":\"CONFIGURED\",\"ocr\":\"CONFIGURED\"}",
        "{\"asr\":null,\"text\":\"CONFIGURED\",\"ocr\":\"CONFIGURED\"}",
        "{\"asr\":\"NO_EXECUTOR\",\"text\":\"CONFIGURED\",\"ocr\":\"CONFIGURED\"}",
        "{\"asr\":\"configured\",\"text\":\"CONFIGURED\",\"ocr\":\"CONFIGURED\"}",
        "{\"asr\":\"CONFIGURED\",\"text\":\"CONFIGURED\",\"ocr\":\"CONFIGURED\",\"url\":\"https://private.invalid\"}"
    }) void wireRejectsPartialCoercedAndProviderMetadata(String raw){
        assertEquals("INVALID_WORKER",assertThrows(VideoApiException.class,()->WorkerAnalysisReadiness.wire(JSON.readTree(raw))).getCode());
    }
    @Test void corruptAdvisoryDataCannotBlockExistingExecution(){
        assertEquals(WorkerAnalysisReadiness.normalize(null),WorkerAnalysisReadiness.stored("not-json"));
        assertEquals(WorkerAnalysisReadiness.normalize(null),WorkerAnalysisReadiness.stored("{\"private\":\"value\"}"));
    }
    @Test void ocrRequiresTextAndOcrOnOneWorker(){
        assertEquals("MISSING",WorkerAnalysisReadiness.ocr(new AnalysisReadiness("UNKNOWN","MISSING","UNKNOWN")));
        assertEquals("MISSING",WorkerAnalysisReadiness.ocr(new AnalysisReadiness("UNKNOWN","CONFIGURED","MISSING")));
        assertEquals("INVALID",WorkerAnalysisReadiness.ocr(new AnalysisReadiness("UNKNOWN","INVALID","MISSING")));
        assertEquals("UNKNOWN",WorkerAnalysisReadiness.ocr(new AnalysisReadiness("UNKNOWN","CONFIGURED","UNKNOWN")));
        assertEquals("CONFIGURED",WorkerAnalysisReadiness.ocr(new AnalysisReadiness("UNKNOWN","CONFIGURED","CONFIGURED")));
    }
    @Test void unknownAlternativePreventsDefinitiveFailureWhileConfiguredAlternativeWins(){
        assertEquals("NO_EXECUTOR",WorkerAnalysisReadiness.aggregate(List.of()));
        assertEquals("MISSING",WorkerAnalysisReadiness.aggregate(List.of("MISSING")));
        assertEquals("INVALID",WorkerAnalysisReadiness.aggregate(List.of("MISSING","INVALID")));
        assertEquals("UNKNOWN",WorkerAnalysisReadiness.aggregate(List.of("INVALID","UNKNOWN")));
        assertEquals("CONFIGURED",WorkerAnalysisReadiness.aggregate(List.of("UNKNOWN","CONFIGURED","INVALID")));
    }
}
