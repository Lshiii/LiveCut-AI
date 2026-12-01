package io.livecut.jobs;

import java.util.List;
import java.util.Set;
import org.springframework.http.HttpStatus;
import io.livecut.video.VideoApiException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import static io.livecut.jobs.WorkerModels.*;

/** Advisory configuration metadata only. No network requests, capacity admission or claim decisions. */
final class WorkerAnalysisReadiness {
    private static final Set<String> STATES=Set.of("CONFIGURED","MISSING","INVALID","UNKNOWN");
    private static final Set<String> FIELDS=Set.of("asr","text","ocr");
    private static final ObjectMapper JSON=new ObjectMapper();
    private static final AnalysisReadiness UNKNOWN=new AnalysisReadiness("UNKNOWN","UNKNOWN","UNKNOWN");
    private WorkerAnalysisReadiness() {}

    static AnalysisReadiness normalize(AnalysisReadiness value){
        if(value==null)return UNKNOWN;
        for(String state:new String[]{value.asr(),value.text(),value.ocr()})
            if(state==null||!STATES.contains(state))throw invalid();
        return value;
    }
    static AnalysisReadiness wire(JsonNode value){
        if(value==null||value.isNull())return UNKNOWN;
        if(!value.isObject()||value.size()!=FIELDS.size()||!value.propertyNames().equals(FIELDS))throw invalid();
        for(String field:FIELDS)if(!value.path(field).isTextual())throw invalid();
        return normalize(new AnalysisReadiness(value.path("asr").asText(),value.path("text").asText(),value.path("ocr").asText()));
    }
    static String encode(AnalysisReadiness value){
        AnalysisReadiness report=normalize(value);
        return UNKNOWN.equals(report)?null:JSON.writeValueAsString(report);
    }
    static AnalysisReadiness stored(String raw){
        if(raw==null)return UNKNOWN;
        try{return wire(JSON.readTree(raw));}
        // A corrupt advisory observation must not change existing claim/heartbeat behavior.
        catch(RuntimeException invalidMetadata){return UNKNOWN;}
    }
    /** OCR analysis also needs TEXT, on this same eligible SEGMENT worker. */
    static String ocr(AnalysisReadiness report){
        List<String> states=List.of(report.ocr(),report.text());
        if(states.contains("INVALID"))return "INVALID";
        if(states.contains("MISSING"))return "MISSING";
        if(states.contains("UNKNOWN"))return "UNKNOWN";
        return "CONFIGURED";
    }
    /** A configured alternative wins; an unknown alternative prevents a definitive missing claim. */
    static String aggregate(List<String> states){
        if(states.isEmpty())return "NO_EXECUTOR";
        if(states.contains("CONFIGURED"))return "CONFIGURED";
        if(states.contains("UNKNOWN"))return "UNKNOWN";
        if(states.contains("INVALID"))return "INVALID";
        return "MISSING";
    }
    private static VideoApiException invalid(){
        return new VideoApiException(HttpStatus.BAD_REQUEST,"INVALID_WORKER","Analysis readiness must contain only asr, text and ocr configuration states");
    }
}
