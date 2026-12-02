package io.livecut.web;

import java.util.Map;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.CacheControl;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
class WorkbenchModeController {
    private final boolean demo;

    WorkbenchModeController(@Value("${LIVECUT_WORKBENCH_DEMO:false}") String demo) {
        this.demo = "true".equals(demo);
    }

    @GetMapping("/api/workbench-mode")
    ResponseEntity<Map<String, Boolean>> mode() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(Map.of("demo", demo));
    }
}
