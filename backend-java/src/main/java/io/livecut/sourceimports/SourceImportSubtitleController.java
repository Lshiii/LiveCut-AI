package io.livecut.sourceimports;

import io.livecut.jobs.JobException;
import io.livecut.video.VideoService;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/videos/{id}/imported-subtitle")
public class SourceImportSubtitleController {
    private final VideoService videos;
    private final SourceImportService imports;

    public SourceImportSubtitleController(VideoService videos, SourceImportService imports) {
        this.videos = videos;
        this.imports = imports;
    }

    @GetMapping
    public ResponseEntity<SourceImportModels.SubtitleLookup> metadata(@PathVariable String id) {
        var video = videos.get(id);
        var subtitle = imports.importedSubtitle(video.id(), video.contentHash(), false)
                .map(SourceImportModels.ImportedSubtitle::descriptor).orElse(null);
        return response().body(new SourceImportModels.SubtitleLookup(subtitle));
    }

    @GetMapping("/content")
    public ResponseEntity<SourceImportModels.SubtitleContent> content(@PathVariable String id) {
        var video = videos.get(id);
        var subtitle = imports.importedSubtitle(video.id(), video.contentHash(), true).orElseThrow(() ->
                new JobException(HttpStatus.NOT_FOUND, "SOURCE_IMPORT_SUBTITLE_NOT_FOUND", "The video has no imported subtitle"));
        return response().body(subtitle.content());
    }

    private static ResponseEntity.BodyBuilder response() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).header("X-Content-Type-Options", "nosniff");
    }
}
