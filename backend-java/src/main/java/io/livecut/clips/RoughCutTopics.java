package io.livecut.clips;

import io.livecut.jobs.JobException;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import org.springframework.http.HttpStatus;
import tools.jackson.databind.JsonNode;

import static io.livecut.clips.ClipPlanValidator.JSON;

/** A bounded, source-verified outline for orientation. Only ASR can prove a cut. */
final class RoughCutTopics {
    static final int MAX_TOPICS = 48;

    private RoughCutTopics() {}

    static JsonNode freeze(JsonNode result, JsonNode utterances, String job, String video, int generation) {
        JsonNode topics = result.path("segments");
        if (!"topics".equals(result.path("analysis_mode").asText()) || !job.equals(result.path("job_id").asText())
                || !video.equals(result.path("video_id").asText()) || !result.path("analysis_generation").isIntegralNumber()
                || result.path("analysis_generation").asLong() != generation || !topics.isArray() || topics.size() > 10_000) {
            throw invalid();
        }

        Map<String,JsonNode> byId = new HashMap<>();
        for (JsonNode row : utterances) byId.put(row.path("utterance_id").asText(), row);
        var hints = JSON.createArrayNode();
        Set<String> topicIds = new HashSet<>();
        long previousEnd = 0;
        int selected = Math.min(MAX_TOPICS, topics.size());
        int next = 0;
        for (int index = 0; index < topics.size(); index++) {
            JsonNode topic = topics.get(index);
            String id = ClipPlanValidator.id(topic, "segment_id");
            String firstId = ClipPlanValidator.id(topic, "start_utterance_id");
            String lastId = ClipPlanValidator.id(topic, "end_utterance_id");
            long start = ClipPlanValidator.number(topic, "start_ms");
            long end = ClipPlanValidator.number(topic, "end_ms");
            JsonNode first = byId.get(firstId), last = byId.get(lastId);
            if (!topicIds.add(id) || first == null || last == null || start < previousEnd || end <= start
                    || start != first.path("start_ms").asLong() || end != last.path("end_ms").asLong()) {
                throw invalid();
            }
            previousEnd = end;
            // If a source has many short chapters, sample across the entire ordered outline.
            if (index != (selected <= 1 ? 0 : next * (topics.size() - 1) / (selected - 1))) continue;
            hints.addObject().put("segment_id", id)
                .put("title", excerpt(ClipPlanValidator.text(topic, "title", 480), 120))
                .put("summary", excerpt(ClipPlanValidator.text(topic, "summary", 4000), 320))
                .put("start_ms", start).put("end_ms", end)
                .put("start_utterance_id", firstId).put("end_utterance_id", lastId);
            next++;
        }
        return hints;
    }

    private static String excerpt(String text, int maximum) {
        String trimmed = text.strip();
        if (trimmed.length() <= maximum) return trimmed;
        int end = Character.isHighSurrogate(trimmed.charAt(maximum - 1)) ? maximum - 1 : maximum;
        return trimmed.substring(0, end).stripTrailing();
    }

    private static JobException invalid() {
        return new JobException(HttpStatus.CONFLICT, "CLIP_SOURCE_INVALID", "Frozen topic overview must match the source transcript");
    }
}
