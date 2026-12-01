package io.livecut.jobs;

import java.util.Map;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
class JobCapabilityController {
    @GetMapping("/api/job-capabilities/srt-transcript")
    Map<String, Object> subtitleTranscript() {
        return Map.of("srt_transcript_supported", true, "worker_protocol", UploadedSubtitles.PROTOCOL);
    }
}
