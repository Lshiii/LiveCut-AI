package io.livecut.jobs;

import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Pattern;
import org.springframework.http.HttpStatus;
import tools.jackson.databind.JsonNode;

final class LocalWhisperAsr {
    static final int PROTOCOL = 32;
    static final int CHECKPOINT_PROTOCOL = 33;
    static final String STRATEGY = "local_whisper_v1";
    static final String MODEL = "whisper.cpp";
    static final String MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe";
    private static final int MODEL_BYTES = 147_951_465;
    static final int CHUNK_SECONDS = 900;
    static final int CHUNK_MS = CHUNK_SECONDS * 1_000;
    static final int MAX_AUDIO_MS = 10 * CHUNK_MS;
    static final int MAX_UTTERANCES = 10_000;
    static final int MAX_TEXT_BYTES = 1024 * 1024;
    private static final Pattern UNSUPPORTED_TEXT = Pattern.compile("[\\x00-\\x09\\x0b-\\x1f\\x7f-\\x9f\\uD800-\\uDFFF\\uFEFF]");
    private static final Set<String> RUNTIME_FIELDS = Set.of("schema_version", "backend", "binary_sha256", "model_sha256",
            "model_size_bytes", "audio_sha256", "language", "chunk_seconds", "transcript_sha256");
    private static final Set<String> UTTERANCE_FIELDS = Set.of("utterance_id", "source_chunk_id", "start_ms", "end_ms", "text");

    private LocalWhisperAsr() {}

    static boolean enabled(Map<String, Object> config) {
        return STRATEGY.equals(config.get(ChunkedAsr.CONFIG_KEY));
    }

    static boolean protocol(int protocol) {
        return protocol == PROTOCOL || protocol == CHECKPOINT_PROTOCOL;
    }

    record Source(String audioHash, long durationMs) {}
    record Publication(JsonNode runtime, JsonNode rows) {}

    static Source readSource(ArtifactVerifier verifier, ArtifactVerifier.ManifestIdentity mediaIdentity,
            ArtifactVerifier.VerifiedManifest media) {
        var audio = requireArtifact(media, "audio");
        var info = requireArtifact(media, "media_info");
        return new Source(audio.sha256(), integer(verifier.readJsonArtifact(info, mediaIdentity).path("duration_ms")));
    }

    static Publication verify(ArtifactVerifier verifier, ArtifactVerifier.ManifestIdentity identity,
            ArtifactVerifier.VerifiedManifest manifest, ArtifactVerifier.ManifestIdentity mediaIdentity,
            ArtifactVerifier.VerifiedManifest media) {
        if (manifest.artifacts().size() != 2) throw invalidResult();
        var transcript = requireArtifact(manifest, "transcript");
        var runtime = requireArtifact(manifest, "asr_runtime");
        Source source = readSource(verifier, mediaIdentity, media);
        if (!runtime.key().equals(identity.attemptPrefix() + "asr/runtime.json") || runtime.sizeBytes() > 4096
                || !transcript.key().equals(identity.attemptPrefix() + "asr/transcript.json")
                || transcript.sizeBytes() > ArtifactVerifier.MAX_ANALYSIS_BYTES) {
            throw invalidResult();
        }
        JsonNode report = verifier.readJsonArtifact(runtime, identity);
        if (!report.isObject() || !report.propertyNames().equals(RUNTIME_FIELDS)
                || !text(report, "schema_version", "1.0") || !text(report, "backend", MODEL)
                || !text(report, "model_sha256", MODEL_SHA256) || integer(report.path("model_size_bytes")) != MODEL_BYTES
                || !text(report, "audio_sha256", source.audioHash()) || !text(report, "transcript_sha256", transcript.sha256())
                || !report.path("binary_sha256").isString() || !report.path("binary_sha256").asText().matches("[a-f0-9]{64}")
                || !report.path("language").isString() || !report.path("language").asText().matches("auto|[a-z]{2,3}")
                || integer(report.path("chunk_seconds")) != CHUNK_SECONDS) {
            throw invalidResult();
        }

        long videoDuration = source.durationMs();
        JsonNode rows = verifier.readJsonArtifact(transcript, identity);
        if (videoDuration < 1 || videoDuration > MAX_AUDIO_MS || !rows.isArray() || rows.isEmpty() || rows.size() > MAX_UTTERANCES) {
            throw invalidResult();
        }
        int index = 0, textBytes = 0;
        long previousEnd = 0;
        for (JsonNode row : rows) {
            long start = integer(row.path("start_ms")), end = integer(row.path("end_ms"));
            long chunk = start / CHUNK_MS + 1;
            if (start < previousEnd || end <= start || end > videoDuration || end > chunk * CHUNK_MS
                    || !validRow(row, ++index, chunk)) {
                throw invalidResult();
            }
            textBytes += textBytes(row);
            if (textBytes > MAX_TEXT_BYTES) throw invalidResult();
            previousEnd = end;
        }
        return new Publication(report, rows);
    }

    static boolean validRow(JsonNode row, int index, long chunk) {
        JsonNode cue = row.path("text");
        return row.isObject() && row.propertyNames().equals(UTTERANCE_FIELDS) && cue.isString() && !cue.asText().isBlank()
                && cue.asText().length() <= 2_000 && !UNSUPPORTED_TEXT.matcher(cue.asText()).find()
                && text(row, "utterance_id", String.format(Locale.ROOT, "whisper_u%06d", index))
                && text(row, "source_chunk_id", String.format(Locale.ROOT, "local_whisper_c%03d", chunk));
    }

    static int textBytes(JsonNode row) {
        return row.path("text").asText().getBytes(StandardCharsets.UTF_8).length;
    }

    private static ArtifactVerifier.VerifiedArtifact requireArtifact(ArtifactVerifier.VerifiedManifest manifest, String kind) {
        return manifest.artifacts().stream().filter(artifact -> kind.equals(artifact.kind())).findFirst()
                .orElseThrow(LocalWhisperAsr::invalidResult);
    }

    static boolean text(JsonNode object, String key, String expected) {
        JsonNode value = object.path(key);
        return value.isString() && expected.equals(value.asText());
    }

    static long integer(JsonNode value) {
        return value.isIntegralNumber() && value.canConvertToLong() ? value.asLong() : -1;
    }

    static JobException invalidSource() {
        return new JobException(HttpStatus.CONFLICT, "INVALID_LOCAL_WHISPER_SOURCE", "Local Whisper needs its original analysis and zero provider submissions");
    }

    private static JobException invalidResult() {
        return new JobException(HttpStatus.CONFLICT, "INVALID_LOCAL_WHISPER_RESULT", "Local Whisper transcript or runtime provenance did not match the verified source");
    }
}
