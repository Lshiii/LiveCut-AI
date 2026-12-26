package io.livecut.clips;

import java.util.Locale;
import io.livecut.downloads.JsonAttachment;
import io.livecut.exports.ExportModels;
import io.livecut.exports.ExportService;
import io.livecut.jobs.JobException;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import tools.jackson.databind.JsonNode;

@RestController
public class ClipRequestController {
    private final ClipRequestService requests;
    private final ExportService exports;
    private final ClipRequestHistoryService history;
    public ClipRequestController(ClipRequestService requests,ExportService exports,ClipRequestHistoryService history){this.requests=requests;this.exports=exports;this.history=history;}
    @GetMapping("/api/clip-capabilities/anchor-context")
    public java.util.Map<String,Object> anchorContextCapability(){return java.util.Map.of("anchor_context_supported",true,"worker_protocol",5);}
    @GetMapping("/api/clip-capabilities/single-montage")
    public java.util.Map<String,Object> singleMontageCapability(){
        return java.util.Map.of("single_montage_supported",true,"worker_protocol",ClipOutputPolicy.MONTAGE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut")
    public java.util.Map<String,Object> wholeVideoRoughCutCapability(){
        return java.util.Map.of("whole_video_rough_cut_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-context")
    public java.util.Map<String,Object> wholeVideoRoughCutContextCapability(){
        return java.util.Map.of("whole_video_rough_cut_context_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_CONTEXT_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-bridge")
    public java.util.Map<String,Object> wholeVideoRoughCutBridgeCapability(){
        return java.util.Map.of("whole_video_rough_cut_bridge_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_BRIDGE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-duration")
    public java.util.Map<String,Object> wholeVideoRoughCutDurationCapability(){
        return java.util.Map.of("whole_video_rough_cut_duration_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_DURATION_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-shared")
    public java.util.Map<String,Object> wholeVideoRoughCutSharedCapability(){
        return java.util.Map.of("whole_video_rough_cut_shared_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_SHARED_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-options")
    public java.util.Map<String,Object> wholeVideoRoughCutOptionsCapability(){
        return java.util.Map.of("whole_video_rough_cut_options_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_OPTIONS_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-repair")
    public java.util.Map<String,Object> wholeVideoRoughCutRepairCapability(){
        return java.util.Map.of("whole_video_rough_cut_repair_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_REPAIR_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-opening")
    public java.util.Map<String,Object> wholeVideoRoughCutOpeningCapability(){
        return java.util.Map.of("whole_video_rough_cut_opening_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_OPENING_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-exclusions")
    public java.util.Map<String,Object> wholeVideoRoughCutExclusionsCapability(){
        return java.util.Map.of("whole_video_rough_cut_exclusions_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_EXCLUSIONS_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-duration-phrases")
    public java.util.Map<String,Object> wholeVideoRoughCutDurationPhrasesCapability(){
        return java.util.Map.of("whole_video_rough_cut_duration_phrases_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_DURATION_PHRASES_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-contiguous")
    public java.util.Map<String,Object> wholeVideoRoughCutContiguousCapability(){
        return java.util.Map.of("whole_video_rough_cut_contiguous_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_CONTIGUOUS_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-source-trim")
    public java.util.Map<String,Object> wholeVideoRoughCutSourceTrimCapability(){
        return java.util.Map.of("whole_video_rough_cut_source_trim_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_SOURCE_TRIM_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-coverage")
    public java.util.Map<String,Object> wholeVideoRoughCutCoverageCapability(){
        return java.util.Map.of("whole_video_rough_cut_coverage_supported",true,"worker_protocol",ClipOutputPolicy.ROUGH_CUT_COVERAGE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-indexed")
    public java.util.Map<String,Object> indexedRoughCutCapability(){
        return java.util.Map.of("whole_video_rough_cut_indexed_supported",true,"worker_protocol",ClipOutputPolicy.INDEXED_ROUGH_CUT_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-editorial")
    public java.util.Map<String,Object> editorialRoughCutCapability(){
        return java.util.Map.of("whole_video_rough_cut_editorial_supported",true,"worker_protocol",ClipOutputPolicy.EDITORIAL_ROUGH_CUT_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/whole-video-rough-cut-demonstration")
    public java.util.Map<String,Object> demonstrationRoughCutCapability(){
        return java.util.Map.of("whole_video_rough_cut_demonstration_supported",true,"worker_protocol",ClipOutputPolicy.DEMONSTRATION_ROUGH_CUT_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/independent-review")
    public java.util.Map<String,Object> independentReviewCapability(){
        return java.util.Map.of("independent_review_supported",requests.independentReviewConfigured(),"worker_protocol",ClipIndependentReview.PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut")
    public java.util.Map<String,Object> visualRoughCutCapability(){
        return java.util.Map.of("visual_rough_cut_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.LEGACY_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-guidance")
    public java.util.Map<String,Object> visualRoughCutGuidanceCapability(){
        return java.util.Map.of("visual_rough_cut_guidance_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.GUIDANCE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-comparison")
    public java.util.Map<String,Object> visualRoughCutComparisonCapability(){
        return java.util.Map.of("visual_rough_cut_comparison_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.COMPARISON_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-evidence")
    public java.util.Map<String,Object> visualRoughCutEvidenceCapability(){
        return java.util.Map.of("visual_rough_cut_evidence_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.EVIDENCE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-long-cue")
    public java.util.Map<String,Object> visualRoughCutLongCueCapability(){
        return java.util.Map.of("visual_rough_cut_long_cue_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.LONG_CUE_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-focus")
    public java.util.Map<String,Object> visualRoughCutFocusCapability(){
        return java.util.Map.of("visual_rough_cut_focus_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.FOCUS_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-screen")
    public java.util.Map<String,Object> visualRoughCutScreenCapability(){
        return java.util.Map.of("visual_rough_cut_screen_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.SCREEN_PROTOCOL);
    }

    @GetMapping("/api/clip-capabilities/visual-rough-cut-duration")
    public java.util.Map<String,Object> visualRoughCutDurationCapability(){
        return java.util.Map.of("visual_rough_cut_duration_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.DURATION_PROTOCOL);
    }
    @GetMapping("/api/clip-capabilities/visual-rough-cut-screen-duration")
    public java.util.Map<String,Object> visualRoughCutScreenDurationCapability(){
        return java.util.Map.of("visual_rough_cut_screen_duration_supported",requests.visualRoughCutConfigured(),"worker_protocol",ClipVisualReview.SCREEN_DURATION_PROTOCOL);
    }

    @GetMapping("/api/clip-requests/{id}/visual-frames/{frameId}")
    public ResponseEntity<byte[]> visualFrame(@PathVariable String id,@PathVariable String frameId){
        return ResponseEntity.ok().contentType(org.springframework.http.MediaType.IMAGE_JPEG)
            .cacheControl(org.springframework.http.CacheControl.noStore()).header("X-Content-Type-Options","nosniff")
            .body(requests.visualFrame(id,frameId));
    }

    @PostMapping("/api/jobs/{jobId}/clip-requests")
    public ClipRequestModels.Snapshot create(@PathVariable String jobId,@RequestBody ClipRequestModels.CreateRequest request,@RequestHeader(value="Idempotency-Key",required=false) String key){return requests.create(jobId,request,key);}
    @GetMapping("/api/jobs/{jobId}/clip-requests")
    public ClipRequestModels.Page list(@PathVariable String jobId){return requests.list(jobId);}
    @GetMapping("/api/jobs/{jobId}/clip-request-history")
    public ClipRequestModels.HistoryPage history(@PathVariable String jobId,@RequestParam(required=false) String limit,@RequestParam(required=false) String cursor){return history.list(jobId,limit,cursor);}
    @GetMapping("/api/clip-requests/{id}")
    public ClipRequestModels.Snapshot get(@PathVariable String id){return requests.get(id);}
    @GetMapping("/api/clip-requests/{id}/progress")
    public ResponseEntity<ClipRequestModels.Progress> progress(@PathVariable String id,
            @RequestParam(value="include_queue_reason", defaultValue="false") String includeQueueReason) {
        if (!"true".equals(includeQueueReason) && !"false".equals(includeQueueReason))
            throw new JobException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "include_queue_reason must be true or false");
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(requests.progress(id, "true".equals(includeQueueReason)));
    }
    @PostMapping("/api/clip-requests/{id}/manual-reviews")
    public JsonNode manualReview(@PathVariable String id,@RequestBody JsonNode request,@RequestHeader(value="Idempotency-Key",required=false) String key){return requests.createManualReview(id,request,key);}
    @GetMapping("/api/clip-requests/{id}/manual-reviews/{reviewId}")
    public JsonNode manualReview(@PathVariable String id,@PathVariable String reviewId){return requests.getManualReview(id,reviewId);}
    @PostMapping("/api/clip-requests/{id}/cancel")
    public ClipRequestModels.Snapshot cancel(@PathVariable String id){return requests.cancel(id);}
    @PostMapping("/api/clip-requests/{id}/resume")
    public ClipRequestModels.Snapshot resume(@PathVariable String id,@RequestBody(required=false) ClipRequestModels.ResumeRequest request,@RequestHeader(value="Idempotency-Key",required=false) String key){return requests.resume(id,request,key);}
    @PutMapping("/api/clip-requests/{id}/plan")
    public ClipRequestModels.Snapshot save(@PathVariable String id,@RequestBody JsonNode request){return requests.save(id,request);}
    @PostMapping("/api/clip-requests/{id}/confirm")
    public ClipRequestModels.Snapshot confirm(@PathVariable String id,@RequestBody JsonNode request){return requests.confirm(id,request);}
    @PostMapping("/api/clip-requests/{id}/exports")
    public ExportModels.Snapshot export(@PathVariable String id,@RequestBody JsonNode request){return exports.createClipRequest(id,request);}
    @GetMapping("/api/clip-requests/{id}/exports")
    public ExportModels.Page exports(@PathVariable String id){return exports.listClipRequest(id);}

    @GetMapping("/api/clip-requests/{id}/revisions/{revision}/outputs/{outputId}/timeline.otio")
    public ResponseEntity<byte[]> timeline(@PathVariable String id, @PathVariable long revision, @PathVariable String outputId,
                                            @RequestParam("plan_hash") String planHash,
                                            @RequestParam(value = "manual_review_hash", required = false) String reviewHash) {
        var timeline = exports.confirmedTimeline(id, revision, outputId, planHash, reviewHash);
        String slug = outputId.toLowerCase(Locale.ROOT).replaceAll("[^a-z0-9-]", "-");
        return JsonAttachment.response("livecut-" + id.toLowerCase(Locale.ROOT) + "-r" + revision + "-"
                + slug.substring(0, Math.min(50, slug.length())) + ".otio", timeline);
    }
}
