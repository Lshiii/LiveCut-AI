package io.livecut.clips;

import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;
import tools.jackson.databind.JsonNode;

@RestController
@RequestMapping("/api")
public class DeferredRoughCutController {
    private static final String JOB_PATH = "/jobs/{jobId}/deferred-rough-cut";
    private final DeferredRoughCutService requests;

    public DeferredRoughCutController(DeferredRoughCutService requests) {
        this.requests = requests;
    }

    @GetMapping(JOB_PATH)
    public ResponseEntity<DeferredRoughCutService.CurrentRequest> current(@PathVariable String jobId) {
        return noStore(requests.current(jobId));
    }

    @GetMapping("/videos/{videoId}/deferred-rough-cut")
    public ResponseEntity<DeferredRoughCutService.VideoRequest> latestForVideo(@PathVariable String videoId) {
        return noStore(requests.latestForVideo(videoId));
    }

    @PostMapping(JOB_PATH)
    public ResponseEntity<DeferredRoughCutService.Reservation> arm(@PathVariable String jobId,
            @RequestBody(required = false) JsonNode body,
            @RequestHeader(value = "Idempotency-Key", required = false) String key) {
        return noStore(requests.arm(jobId, body, key));
    }

    @PostMapping(JOB_PATH + "/{id}/cancel")
    public ResponseEntity<DeferredRoughCutService.Reservation> cancel(@PathVariable String jobId,
            @PathVariable String id) {
        return noStore(requests.cancel(jobId, id));
    }

    private static <T> ResponseEntity<T> noStore(T body) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(body);
    }
}
