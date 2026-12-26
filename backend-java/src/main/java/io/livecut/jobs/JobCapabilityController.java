package io.livecut.jobs;

import java.util.Map;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
class JobCapabilityController {
    private final WorkerCapacityService workers;

    JobCapabilityController(WorkerCapacityService workers) {
        this.workers = workers;
    }

    @GetMapping("/api/job-capabilities/transcript-index")
    Map<String, Object> transcriptIndex() {
        return Map.of("transcript_index_supported", true, "worker_protocol", TranscriptIndex.PROTOCOL);
    }

    @GetMapping("/api/job-capabilities/quick-cut")
    ResponseEntity<Map<String, Object>> quickCut() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(Map.of("topic_strategy", TranscriptIndex.STRATEGY, "worker_available", workers.transcriptIndexAvailable()));
    }

    @GetMapping("/api/job-capabilities/local-whisper")
    ResponseEntity<Map<String, Object>> localWhisper() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(Map.of("local_whisper_supported", true, "worker_protocol", LocalWhisperAsr.PROTOCOL,
                        "worker_available", workers.availableLocalWhisperProtocol() > 0));
    }

    @GetMapping("/api/job-capabilities/local-whisper-checkpoint")
    Map<String, Object> localWhisperCheckpoint() {
        return Map.of("local_whisper_checkpoint_supported", true, "worker_protocol", LocalWhisperAsr.CHECKPOINT_PROTOCOL);
    }

    @GetMapping("/api/job-capabilities/chunked-asr")
    Map<String, Object> chunkedAsr() {
        return Map.of("chunked_asr_supported", true, "worker_protocol", ChunkedAsr.PROTOCOL);
    }

    @GetMapping("/api/job-capabilities/srt-transcript")
    Map<String, Object> subtitleTranscript() {
        return Map.of("srt_transcript_supported", true, "worker_protocol", UploadedSubtitles.PROTOCOL);
    }

    @GetMapping("/api/job-capabilities/silent-srt-transcript")
    Map<String, Object> silentSubtitleTranscript() {
        return Map.of("silent_srt_transcript_supported", true, "worker_protocol", UploadedSubtitles.SILENT_MEDIA_PROTOCOL);
    }
}
