package io.livecut.clips;

import static io.livecut.clips.ClipPlanValidator.JSON;
import static io.livecut.clips.ClipRequestService.canonicalJson;
import static io.livecut.clips.ClipRequestService.sha;

import java.util.Map;
import io.livecut.agent.AgentScreenSource;
import io.livecut.jobs.ArtifactVerifier;
import io.livecut.jobs.JobException;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import tools.jackson.databind.JsonNode;

/** Reuse the published OCR of the exact source analysis, without storing its observations in the request. */
final class ClipScreenSource {
    static final String FIELD = "screen_context";

    /** Preparation precedes row locking because verification reads published OCR images. */
    record Discovery(AgentScreenSource.Prepared prepared, boolean invalid) {}

    static boolean optedIn(Map<String,Object> job) {
        return "ocr".equals(JSON.readTree(String.valueOf(job.get("config_json"))).path("visual_provider").asText());
    }

    static Discovery discover(JdbcTemplate jdbc, ArtifactVerifier artifacts, String parent) {
        var jobs = jdbc.queryForList("SELECT status,config_json FROM analysis_job WHERE id=?", parent);
        if(jobs.isEmpty() || !"REVIEW_READY".equals(jobs.getFirst().get("status")) || !optedIn(jobs.getFirst()))return null;
        try {
            return new Discovery(AgentScreenSource.prepare(jdbc,artifacts,parent),false);
        } catch(JobException failure) {
            // Defer this error until after the idempotency check under the job lock.
            return new Discovery(null,true);
        }
    }

    static JsonNode current(JdbcTemplate jdbc, Discovery discovered, Map<String,Object> job, String hash, long duration) {
        if(!optedIn(job))return null;
        if(discovered==null || discovered.invalid())throw invalid();
        var prepared=discovered.prepared();
        try {
            prepared.assertCurrent(jdbc);
        } catch(JobException changed) {
            throw invalid();
        }
        JsonNode context=prepared.context();
        if(!boundTo(context,job.get("id"),job.get("video_id"),hash,duration)
                ||context.path("segment").path("analysis_generation").intValue()!=((Number)job.get("generation")).intValue())throw invalid();
        return context.path("screen_source").path("text_frame_count").intValue()>0?context:null;
    }

    static void requireOwner(Map<String,Object> owner, JsonNode stored) {
        if(!boundTo(stored,owner.get("job_id"),owner.get("video_id"),owner.get("source_hash"),((Number)owner.get("duration_ms")).longValue())
                ||stored.path("screen_source").path("text_frame_count").intValue()<=0)throw invalid();
    }

    static String digest(JsonNode stored) {
        try {
            return sha(canonicalJson(stored));
        } catch(JobException badShape) {
            throw invalid();
        }
    }

    static void verify(JdbcTemplate jdbc, ArtifactVerifier artifacts, Map<String,Object> owner, JsonNode stored) {
        JsonNode published;
        try {
            published=AgentScreenSource.prepare(jdbc,artifacts,String.valueOf(owner.get("job_id"))).context();
        } catch(JobException failure) {
            throw invalid();
        }
        requireMatch(stored,published);
    }

    static void requireMatch(JsonNode stored,JsonNode current) {
        try {
            if(current!=null&&canonicalJson(current).equals(canonicalJson(stored)))return;
        } catch(JobException badShape) {
            throw invalid();
        }
        throw invalid();
    }

    private static boolean boundTo(JsonNode context,Object job,Object video,Object hash,long duration) {
        JsonNode segment=context.path("segment");
        return context.isObject() && segment.path("job_id").asText().equals(job)
                && segment.path("video_id").asText().equals(video) && segment.path("input_sha256").asText().equals(hash)
                && context.path("screen_source").path("duration_ms").longValue()==duration;
    }

    static JobException invalid() {
        return new JobException(HttpStatus.CONFLICT,"CLIP_SCREEN_SOURCE_INVALID","Published OCR for this clipping request is missing, changed, or invalid");
    }

    private ClipScreenSource() {}
}
