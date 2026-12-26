package io.livecut.jobs;

import static org.junit.jupiter.api.Assertions.*;

import java.util.UUID;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.json.JsonMapper;
import tools.jackson.databind.node.ObjectNode;

class TranscriptIndexTests {
    private static final JsonMapper JSON = JsonMapper.builder().build();
    private static final ArtifactVerifier.ManifestIdentity OWNER = new ArtifactVerifier.ManifestIdentity(
            UUID.randomUUID().toString(), UUID.randomUUID().toString(), 1, UUID.randomUUID().toString(),
            "SEGMENT", 1, "a".repeat(32), "b".repeat(64));
    private static final JsonNode CUES = JSON.readTree("""
        [{"utterance_id":"u1","start_ms":10,"end_ms":20,"text":"First\\npoint."},
         {"utterance_id":"u2","start_ms":40,"end_ms":50,"text":"然后再举个例子。"}]
        """);

    private ObjectNode index() {
        var index = JSON.createObjectNode().put("schema_version","1.0").put("analysis_mode","topics")
                .put("data_kind","transcript_index").put("pipeline_version","transcript_index_v1")
                .put("job_id",OWNER.jobId()).put("video_id",OWNER.videoId()).put("analysis_generation",1)
                .put("duration_ms",70).put("transcript_version","asr-v1").put("review_status","DRAFT");
        index.putObject("provenance").put("asr_model_id","test").put("config_hash","0".repeat(64));
        index.putArray("frames");
        index.set("utterances",CUES.deepCopy());
        index.putArray("segments").add(JSON.readTree("""
            {"segment_id":"p1","start_ms":10,"end_ms":50,"start_utterance_id":"u1","end_utterance_id":"u2",
             "title":"First point.","summary":"然后再…","keywords":[],"audio_evidence_utterance_ids":["u1","u2"]}
            """));
        return index;
    }

    private void verify(JsonNode node) {
        TranscriptIndex.verify(node, OWNER, "test", CUES, JSON.valueToTree(70L));
    }

    @Test void preservesLiteralEllipsesWithinOneOfSeveralExcerptedSentences() {
        var node = index();
        ((ObjectNode)node.at("/utterances/0")).put("text","First … point.");
        ((ObjectNode)node.at("/segments/0")).put("title","First … point.")
                .put("summary","First … point.\n…\n然后再…");
        TranscriptIndex.verify(node, OWNER, "test", node.path("utterances"), JSON.valueToTree(70L));
        ((ObjectNode)node.at("/segments/0")).put("summary","First … point.\n…\nunknown");
        assertThrows(JobException.class, () -> TranscriptIndex.verify(node, OWNER, "test",
                node.path("utterances"), JSON.valueToTree(70L)));
    }

    @Test void onlyOrderedVerbatimExcerptsCanNavigateTheOriginalTranscript() {
        verify(index());
        for (String key : new String[]{"title","summary","start_utterance_id","end_utterance_id"}) {
            var node = index();
            ((ObjectNode)node.at("/segments/0")).put(key,"invented");
            assertThrows(JobException.class, () -> verify(node));
        }
        var truncated = index();
        ((ObjectNode)truncated.at("/segments/0")).putArray("audio_evidence_utterance_ids").add("u1");
        assertThrows(JobException.class, () -> verify(truncated));
        var changed = index();
        ((ObjectNode)changed.at("/utterances/0")).put("text","forged");
        assertThrows(JobException.class, () -> verify(changed));
        assertThrows(JobException.class, () -> verify(index().put("duration_ms",69)));
        assertThrows(JobException.class, () -> verify(index().put("data_kind","model_result")));
        assertThrows(JobException.class, () -> verify(index().put("analysis_generation",2)));
    }
}
