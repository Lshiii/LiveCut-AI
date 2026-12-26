package io.livecut.jobs;

import java.util.HashSet;
import java.util.Map;
import java.util.Set;
import org.springframework.http.HttpStatus;
import tools.jackson.databind.JsonNode;

/** Local navigation over a complete ASR/SRT source. These excerpts are not generated chapters. */
public final class TranscriptIndex {
    public static final String CONFIG_KEY = "topic_strategy";
    public static final String STRATEGY = "transcript_index_v1";
    public static final String KIND = "transcript_index";
    public static final int CUT_PROTOCOL = 37;
    static final int PROTOCOL = 38;
    public static final int EDITORIAL_PROTOCOL = 39;
    public static final int DEMONSTRATION_PROTOCOL = 40;

    private TranscriptIndex() {}

    static boolean enabled(Map<String, Object> config) {
        return STRATEGY.equals(config.get(CONFIG_KEY));
    }

    public static boolean enabled(JsonNode config) {
        return STRATEGY.equals(config.path(CONFIG_KEY).asText());
    }

    public static boolean matches(JsonNode result, boolean indexed) {
        if (!indexed) return "model_result".equals(result.path("data_kind").asText());
        return KIND.equals(result.path("data_kind").asText())
                && STRATEGY.equals(result.path("pipeline_version").asText());
    }

    static void checkStage(Map<String, Object> config, String stage, int protocol) {
        boolean indexStage = enabled(config) && Set.of("SEGMENT", "TIMELINE").contains(stage);
        if (indexStage != (protocol == PROTOCOL)) throw invalid();
    }

    static void verify(JsonNode result, ArtifactVerifier.ManifestIdentity owner, String asrModel,
                       JsonNode transcript, JsonNode duration) {
        if (!matches(result, true) || !"1.0".equals(result.path("schema_version").asText())
                || !"topics".equals(result.path("analysis_mode").asText())
                || !"DRAFT".equals(result.path("review_status").asText())
                || !"asr-v1".equals(result.path("transcript_version").asText())
                || !owner.jobId().equals(result.path("job_id").asText())
                || !owner.videoId().equals(result.path("video_id").asText())
                || integer(result, "analysis_generation") != owner.generation()
                || !duration.isIntegralNumber() || !duration.canConvertToLong() || duration.asLong() < 1
                || integer(result, "duration_ms") != duration.asLong()
                || !transcript.isArray() || transcript.isEmpty() || transcript.size() > 100_000
                || !transcript.equals(result.path("utterances"))
                || !result.path("frames").isArray() || !result.path("frames").isEmpty()
                || !result.path("segments").isArray() || result.path("segments").size() > 48
                || result.size() != 14) throw invalid();
        JsonNode provenance = result.path("provenance");
        if (provenance.size() != 2 || !asrModel.equals(provenance.path("asr_model_id").asText())
                || !provenance.path("config_hash").asText("").matches("[0-9a-f]{64}")) throw invalid();

        int cursor = 0;
        long previous = 0;
        Set<String> cues = new HashSet<>(), ids = new HashSet<>();
        for (JsonNode section : result.path("segments")) {
            JsonNode evidence = section.path("audio_evidence_utterance_ids");
            if (section.size() != 9 || !ids.add(id(section, "segment_id"))
                    || !evidence.isArray() || evidence.isEmpty() || evidence.size() > transcript.size() - cursor
                    || !section.path("keywords").isArray() || !section.path("keywords").isEmpty()) throw invalid();
            String title = text(section, "title", 76);
            String summary = text(section, "summary", 320);
            JsonNode first = transcript.get(cursor);
            Set<String> extracts = new HashSet<>();
            for (JsonNode entry : evidence) {
                JsonNode cue = transcript.get(cursor++);
                String cueId = id(cue, "utterance_id");
                long start = integer(cue, "start_ms"), end = integer(cue, "end_ms");
                if (!entry.isString() || !entry.stringValue().equals(cueId) || !cues.add(cueId)
                        || start < previous || end <= start || end > duration.asLong()) throw invalid();
                previous = end;
                extracts.add(text(cue, "text", 100_000).replaceAll("(?U)\\s+", " ").strip());
            }
            JsonNode last = transcript.get(cursor - 1);
            if (integer(section, "start_ms") != integer(first, "start_ms")
                    || integer(section, "end_ms") != integer(last, "end_ms")
                    || !id(first, "utterance_id").equals(id(section, "start_utterance_id"))
                    || !id(last, "utterance_id").equals(id(section, "end_utterance_id"))
                    || !excerpt(title, extracts)) throw invalid();
            if (!excerpt(summary, extracts)) {
                for (String excerpt : summary.split("\n…\n", -1)) if (!excerpt(excerpt, extracts)) throw invalid();
            }
        }
        if (cursor != transcript.size()) throw invalid();
    }

    private static boolean excerpt(String excerpt, Set<String> texts) {
        if (texts.contains(excerpt)) return true;
        if (!excerpt.endsWith("…") || excerpt.length() <= 1) return false;
        String prefix = excerpt.substring(0, excerpt.length() - 1);
        return texts.stream().anyMatch(row -> row.startsWith(prefix));
    }

    private static String id(JsonNode row, String key) {
        String value = text(row, key, 128);
        if (!value.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")) throw invalid();
        return value;
    }

    private static String text(JsonNode row, String key, int max) {
        JsonNode value = row.path(key);
        if (!value.isString() || value.stringValue().isBlank()
                || value.stringValue().codePointCount(0, value.stringValue().length()) > max) throw invalid();
        return value.stringValue();
    }

    private static long integer(JsonNode row, String key) {
        JsonNode value = row.path(key);
        if (!value.isIntegralNumber() || !value.canConvertToLong()) throw invalid();
        return value.asLong();
    }

    static JobException invalid() {
        return new JobException(HttpStatus.CONFLICT, "TRANSCRIPT_INDEX_INVALID",
                "The local index must preserve the complete verified transcript");
    }
}
