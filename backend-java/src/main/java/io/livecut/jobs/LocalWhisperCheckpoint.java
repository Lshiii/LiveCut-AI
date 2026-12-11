package io.livecut.jobs;

import static io.livecut.jobs.LocalWhisperAsr.integer;
import static io.livecut.jobs.LocalWhisperAsr.text;

import java.util.Locale;
import java.util.Set;
import java.util.regex.Pattern;
import org.springframework.http.HttpStatus;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.JsonNodeFactory;

/** Accepted checkpoints belong to one analysis ASR stage and append an immutable chunk prefix. */
final class LocalWhisperCheckpoint {
    private static final String STRATEGY = "local_whisper_checkpoint_v1";
    private static final String DIRECTORY = "asr-local/";
    private static final Pattern CHECKPOINT_FILENAME = Pattern.compile("checkpoint-[a-f0-9]{32}\\.json");
    private static final Pattern CHUNK_FILENAME = Pattern.compile("completed-[a-f0-9]{32}\\.json");
    private static final Pattern TOKEN = Pattern.compile("[A-Za-z0-9_-]{16,64}");
    private static final Set<String> FIELDS = Set.of("schema_version", "strategy", "video_sha256", "audio_sha256",
            "stage_input_hash", "binary_sha256", "model_sha256", "language", "duration_ms", "frame_count",
            "chunk_seconds", "chunk_count", "completed");
    private static final Set<String> CHUNK_FIELDS = Set.of("index", "key", "sha256");

    private record Document(JsonNode metadata, JsonNode completed, long frames, int total) {}

    private final ArtifactVerifier verifier;
    private final ArtifactVerifier.ManifestIdentity identity;
    private final JobModels.StageRow stage;
    private final LocalWhisperAsr.Source source;
    private final String stagePrefix;

    LocalWhisperCheckpoint(ArtifactVerifier verifier, ArtifactVerifier.ManifestIdentity identity,
            JobModels.StageRow stage, LocalWhisperAsr.Source source) {
        this.verifier = verifier;
        this.identity = identity;
        this.stage = stage;
        this.source = source;
        this.stagePrefix = "jobs/" + identity.jobId() + "/stages/" + identity.stageId() + "/attempts/";
    }

    JobModels.AsrChunkProgress append(String key, String hash) {
        if (!matchesFile(key, identity.attemptPrefix() + DIRECTORY, CHECKPOINT_FILENAME)) throw invalid();
        Document current = read(key, hash);
        Document previous = accepted();
        int retained = previous == null ? 0 : previous.completed().size();
        if (current.completed().size() != retained + 1) throw invalid();
        if (previous != null) {
            for (String field : FIELDS) {
                if (!"completed".equals(field) && !current.metadata().path(field).equals(previous.metadata().path(field))) {
                    throw invalid();
                }
            }
        }
        for (int index = 0; index < retained; index++) {
            if (!current.completed().path(index).equals(previous.completed().path(index))) throw invalid();
        }
        String currentChunkDirectory = identity.attemptPrefix() + DIRECTORY + chunkDirectory(retained);
        if (!matchesFile(current.completed().path(retained).path("key").asText(), currentChunkDirectory, CHUNK_FILENAME)) {
            throw invalid();
        }
        readRows(current);
        return new JobModels.AsrChunkProgress(current.completed().size(), current.total());
    }

    void verifyReplay() {
        Document previous = accepted();
        if (previous == null) throw invalid();
        readRows(previous);
    }

    void verifyPublication(LocalWhisperAsr.Publication publication) {
        Document previous = accepted();
        if (previous == null || previous.completed().size() != previous.total()) throw invalid();
        for (String field : Set.of("binary_sha256", "model_sha256", "audio_sha256", "language", "chunk_seconds")) {
            if (!publication.runtime().path(field).equals(previous.metadata().path(field))) throw invalid();
        }
        if (!publication.rows().equals(readRows(previous))) throw invalid();
    }

    private Document accepted() {
        if (stage.checkpointKey() == null) {
            if (stage.checkpointHash() != null || stage.asrChunkProgress() != null) throw invalid();
            return null;
        }
        Document previous = read(stage.checkpointKey(), stage.checkpointHash());
        var counts = stage.asrChunkProgress();
        if (counts == null || counts.completedChunks() != previous.completed().size() || counts.totalChunks() != previous.total()) {
            throw invalid();
        }
        return previous;
    }

    private Document read(String key, String hash) {
        String prefix = attemptPrefix(key);
        if (!matchesFile(key, prefix + DIRECTORY, CHECKPOINT_FILENAME)) throw invalid();
        JsonNode json = verifier.readLocalWhisperCheckpointJson(key, hash, prefix + DIRECTORY, false);
        if (json == null || !json.isObject() || !json.propertyNames().equals(FIELDS)) throw invalid();
        long frames = integer(json.path("frame_count"));
        long duration = integer(json.path("duration_ms"));
        JsonNode chunks = json.path("completed");
        if (!text(json, "schema_version", "1.0") || !text(json, "strategy", STRATEGY)
                || !text(json, "video_sha256", identity.sourceHash()) || !text(json, "stage_input_hash", stage.inputHash())
                || !text(json, "audio_sha256", source.audioHash()) || !text(json, "model_sha256", LocalWhisperAsr.MODEL_SHA256)
                || !digest(json.path("binary_sha256")) || !json.path("language").isString()
                || !json.path("language").asText().matches("auto|[a-z]{2,3}")
                || duration != source.durationMs() || duration < 1 || duration > LocalWhisperAsr.MAX_AUDIO_MS
                || frames < Math.max(1, duration * 16 - 1600) || frames > duration * 16
                || integer(json.path("chunk_seconds")) != LocalWhisperAsr.CHUNK_SECONDS) {
            throw invalid();
        }
        int total = (int) ((frames - 1) / (LocalWhisperAsr.CHUNK_MS * 16L) + 1);
        if (integer(json.path("chunk_count")) != total || !chunks.isArray() || chunks.isEmpty() || chunks.size() > total) {
            throw invalid();
        }
        return new Document(json, chunks, frames, total);
    }

    private JsonNode readRows(Document document) {
        var rows = JsonNodeFactory.instance.arrayNode();
        int textBytes = 0;
        for (int index = 0; index < document.completed().size(); index++) {
            JsonNode ref = document.completed().path(index);
            if (!ref.isObject() || !ref.propertyNames().equals(CHUNK_FIELDS) || integer(ref.path("index")) != index
                    || !ref.path("key").isString() || !digest(ref.path("sha256"))) throw invalid();
            String key = ref.path("key").asText(), hash = ref.path("sha256").asText();
            String prefix = attemptPrefix(key) + DIRECTORY + chunkDirectory(index);
            if (!matchesFile(key, prefix, CHUNK_FILENAME)) throw invalid();
            JsonNode chunk = verifier.readLocalWhisperCheckpointJson(key, hash, prefix, true);
            if (chunk == null || !chunk.isArray() || rows.size() + chunk.size() > LocalWhisperAsr.MAX_UTTERANCES) throw invalid();
            long chunkEnd = Math.min((document.frames() + 15) / 16, (index + 1L) * LocalWhisperAsr.CHUNK_MS);
            long previousEnd = index * (long) LocalWhisperAsr.CHUNK_MS;
            for (JsonNode row : chunk) {
                long start = integer(row.path("start_ms")), end = integer(row.path("end_ms"));
                if (start < previousEnd || end <= start || end > chunkEnd
                        || !LocalWhisperAsr.validRow(row, rows.size() + 1, index + 1L)) throw invalid();
                textBytes += LocalWhisperAsr.textBytes(row);
                if (textBytes > LocalWhisperAsr.MAX_TEXT_BYTES) throw invalid();
                rows.add(row);
                previousEnd = end;
            }
        }
        return rows;
    }

    private String attemptPrefix(String key) {
        if (key == null || !key.startsWith(stagePrefix)) throw invalid();
        String[] suffix = key.substring(stagePrefix.length()).split("/", 3);
        if (suffix.length != 3 || !suffix[0].matches("[1-9][0-9]{0,9}") || !TOKEN.matcher(suffix[1]).matches()) throw invalid();
        long attempt = Long.parseLong(suffix[0]);
        if (attempt > identity.attempt() || attempt == identity.attempt() && !suffix[1].equals(identity.runToken())) throw invalid();
        return stagePrefix + suffix[0] + "/" + suffix[1] + "/";
    }

    private static boolean matchesFile(String key, String prefix, Pattern filename) {
        return key.startsWith(prefix) && filename.matcher(key.substring(prefix.length())).matches();
    }

    private static String chunkDirectory(int zeroBased) {
        return String.format(Locale.ROOT, "c%03d/", zeroBased + 1);
    }

    private static boolean digest(JsonNode node) {
        return node.isString() && node.asText().matches("[a-f0-9]{64}");
    }

    static JobException invalid() {
        return new JobException(HttpStatus.CONFLICT, "INVALID_LOCAL_WHISPER_CHECKPOINT",
                "The local Whisper checkpoint does not match the accepted source, runtime or chunk prefix");
    }
}
