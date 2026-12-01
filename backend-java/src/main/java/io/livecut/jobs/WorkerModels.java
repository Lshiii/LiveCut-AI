package io.livecut.jobs;

import java.time.Instant;
import java.util.List;
import com.fasterxml.jackson.annotation.JsonInclude;
import com.fasterxml.jackson.annotation.JsonProperty;

/** Internal sessions are credentials for registration, never part of public views. */
public final class WorkerModels {
    private WorkerModels() {}
    public record Registration(@JsonProperty("worker_id") String workerId,
                               @JsonProperty("session_id") String sessionId,
                               @JsonProperty("stage_types") List<String> stageTypes,
                               Integer slots, @JsonProperty("target_job_id") String targetJobId,
                               @JsonProperty("supported_protocol_versions") List<Integer> supportedProtocolVersions,
                               @JsonProperty("analysis_readiness") AnalysisReadiness analysisReadiness) {
        public Registration {
            supportedProtocolVersions=supportedProtocolVersions==null?List.of(1):List.copyOf(supportedProtocolVersions);
        }
        public Registration(String workerId,String sessionId,List<String> stageTypes,Integer slots,String targetJobId){
            this(workerId,sessionId,stageTypes,slots,targetJobId,List.of(1),null);
        }
        public Registration(String workerId,String sessionId,List<String> stageTypes,Integer slots,String targetJobId,List<Integer> supportedProtocolVersions){
            this(workerId,sessionId,stageTypes,slots,targetJobId,supportedProtocolVersions,null);
        }
    }
    /** Local configuration observations, not a successful provider probe or execution permission. */
    public record AnalysisReadiness(String asr, String text, String ocr) {}
    public record AnalysisReadinessCapability(@JsonProperty("analysis_readiness_supported") boolean analysisReadinessSupported) {}
    public record Session(@JsonProperty("worker_id") String workerId,
                          @JsonProperty("session_id") String sessionId) {}
    public record Receipt(String outcome, @JsonProperty("worker_id") String workerId,
                          @JsonProperty("session_id") String sessionId,
                          @JsonProperty("heartbeat_timeout_seconds") int heartbeatTimeoutSeconds,
                          @JsonProperty("last_seen_at") Instant lastSeenAt) {
        @JsonProperty("session_ready_supported")
        @JsonInclude(JsonInclude.Include.NON_NULL)
        public Boolean sessionReadySupported() {
            return "REGISTERED".equals(outcome) ? Boolean.TRUE : null;
        }
    }
    public record WorkerView(@JsonProperty("worker_id") String workerId, String status,
                             @JsonProperty("stage_types") List<String> stageTypes, int slots,
                             @JsonProperty("busy_slots") int busySlots,
                             @JsonProperty("last_seen_at") Instant lastSeenAt,
                             @JsonProperty("target_job_id") String targetJobId) {}
    public record StageView(@JsonProperty("stage_type") String stageType,
                            @JsonProperty("online_workers") int onlineWorkers,
                            @JsonProperty("total_slots") int totalSlots,
                            @JsonProperty("busy_slots") int busySlots,
                            @JsonProperty("available_slots") int availableSlots, String reason) {}
    public record ResourceView(String name, int limit, @JsonProperty("in_use") int inUse) {}
    public record Snapshot(@JsonProperty("generated_at") Instant generatedAt,
                           @JsonProperty("heartbeat_timeout_seconds") int heartbeatTimeoutSeconds,
                           @JsonProperty("online_workers") int onlineWorkers,
                           @JsonProperty("total_slots") int totalSlots,
                           @JsonProperty("busy_slots") int busySlots,
                           @JsonProperty("available_slots") int availableSlots,
                           List<WorkerView> workers, List<StageView> stages, List<ResourceView> resources,
                           @JsonProperty("analysis_readiness") @JsonInclude(JsonInclude.Include.NON_NULL) AnalysisReadiness analysisReadiness) {
        public Snapshot(Instant generatedAt,int heartbeatTimeoutSeconds,int onlineWorkers,int totalSlots,int busySlots,int availableSlots,
                        List<WorkerView> workers,List<StageView> stages,List<ResourceView> resources){
            this(generatedAt,heartbeatTimeoutSeconds,onlineWorkers,totalSlots,busySlots,availableSlots,workers,stages,resources,null);
        }
    }
}
