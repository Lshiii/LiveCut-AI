package io.livecut.clips;

import static io.livecut.clips.ClipPlanValidator.*;

import java.util.LinkedHashMap;
import java.util.Map;
import java.util.Set;
import io.livecut.agent.AgentVisualArtifacts;
import io.livecut.agent.AgentVisualEvidence;
import io.livecut.jobs.ArtifactVerifier;
import io.livecut.jobs.JobException;
import tools.jackson.databind.JsonNode;

/** The visual check belongs to the automatic plan and remains unchanged by later edits. */
public final class ClipVisualReview {
    public static final String POLICY="whole_video_visual_rough_cut_v1";
    public static final String STAGE="VISUAL_ROUGH_CUT";
    public static final int LEGACY_PROTOCOL=11;
    public static final int GUIDANCE_PROTOCOL=14;
    public static final String OPERATION_PREFIX="clip-vision-";
    static final String PROMPT="rough-cut-visual-v1", FIELD="visual_review";
    static final String FRAME_KIND="clip_visual_frame";
    private static final Set<String> REVIEW_REQUIRED=Set.of("MISMATCH","INSUFFICIENT","UNAVAILABLE");

    private ClipVisualReview() {}

    public static boolean supportsProtocol(int protocol) {
        return protocol==LEGACY_PROTOCOL || protocol==GUIDANCE_PROTOCOL;
    }

    static void validate(JsonNode plan,Map<String,Object> owner,long duration,boolean initial) {
        JsonNode review=plan.path("provenance").path(FIELD);
        if (!POLICY.equals(owner.get("output_policy"))) {
            if(!review.isMissingNode()) throw bad("Visual evidence requires the frozen visual rough-cut policy");
            return;
        }
        if(!ClipIndependentReview.validModel((String)owner.get("visual_model_id")))
            throw bad("The visual rough-cut model is unavailable");
        fields(review,Set.of("status","question","summary","candidate","frames"));
        String status=text(review,"status",20);
        if(!Set.of("SKIPPED","SUPPORTED","MISMATCH","INSUFFICIENT","UNAVAILABLE").contains(status))
            throw bad("Invalid visual review status");
        JsonNode frames=array(review,"frames",0,4);
        JsonNode candidate=review.path("candidate");
        if(status.equals("SKIPPED")){
            if(!review.path("question").isNull()||!review.path("summary").isNull()||!candidate.isNull()||!frames.isEmpty())
                throw bad("Skipped visual review must have empty evidence");
            return;
        }
        text(review,"question",300);
        text(review,"summary",400);
        fields(candidate,Set.of("start_ms","end_ms"));
        long start=number(candidate,"start_ms"),end=number(candidate,"end_ms");
        if(start>=end||end>duration||end-start>15000) throw bad("Invalid visual review interval");
        JsonNode utterances=JSON.readTree(String.valueOf(owner.get("source_json"))).path("utterances");
        boolean foundStart=false, foundEnd=false;
        for(JsonNode utterance:utterances){
            if(number(utterance,"start_ms")==start)foundStart=true;
            if(number(utterance,"end_ms")==end)foundEnd=true;
        }
        if(!foundStart||!foundEnd)throw bad("Visual review interval must use frozen source cue boundaries");
        if(initial&&REVIEW_REQUIRED.contains(status)&&plan.path("outputs").get(0).path("status").asText().equals("FOUND"))
            throw bad("A visual verdict that needs review cannot publish a found output");
        if(status.equals("UNAVAILABLE")){
            if(!frames.isEmpty()) throw bad("Unavailable visual review must have empty evidence");
            return;
        }
        if(frames.size()<2) throw bad("A completed visual review requires two to four frames");
        try{AgentVisualEvidence.validateFrames(frames,duration);}
        catch(JobException invalid){throw bad("Visual frames do not match the source timebase and metadata");}
        JsonNode previous=null;
        for(JsonNode frame:frames){
            long requested=number(frame,"requested_ms");
            if(requested<start||requested>=end
                    ||previous!=null&&(requested<=number(previous,"requested_ms")||AgentVisualEvidence.compareActualPositions(previous,frame)>=0)
                    ||AgentVisualEvidence.compareActualMillis(frame,start)<0||AgentVisualEvidence.compareActualMillis(frame,end)>=0)
                throw bad("Visual frame is out of order or outside its frozen interval");
            previous=frame;
        }
    }

    static Map<String,byte[]> verifiedFrames(ArtifactVerifier verifier,ArtifactVerifier.VerifiedManifest manifest,
            ArtifactVerifier.ManifestIdentity identity,JsonNode plan,JsonNode media) {
        JsonNode frames=plan.path("provenance").path(FIELD).path("frames");
        Map<String,ArtifactVerifier.VerifiedArtifact> references=new LinkedHashMap<>();
        for(var artifact:manifest.artifacts()){
            if(FRAME_KIND.equals(artifact.kind()))
                references.put(artifact.key(),artifact);
            else if(!Set.of("clip_plan","retrieval_index","retrieval_trace","text_execution_trace").contains(artifact.kind())
                    ||artifact.key().startsWith(identity.attemptPrefix()+"visual-frames/"))
                throw bad("Unexpected visual rough-cut artifact");
        }
        if(references.size()!=frames.size()) throw bad("Visual evidence manifest does not match the plan");
        if(frames.isEmpty()) return Map.of();
        long width=number(media,"width"),height=number(media,"height");
        if(width<1||height<1||number(media,"duration_ms")!=number(plan,"duration_ms"))
            throw bad("Visual evidence source dimensions or duration are invalid");
        for(String field:media.path("audio_codec").isString()
                ? Set.of("format_start_time_seconds","video_start_time_seconds","audio_start_time_seconds")
                : Set.of("format_start_time_seconds","video_start_time_seconds")){
            JsonNode time=media.path(field);
            if(!time.isNumber()||!Double.isFinite(time.doubleValue())||Math.abs(time.doubleValue())>0.000001)
                throw bad("Visual evidence source timeline is invalid");
        }
        JsonNode rotation=media.path("rotation_degrees");
        if(!rotation.isIntegralNumber()||!rotation.canConvertToInt()||rotation.intValue()%90!=0)
            throw bad("Visual evidence source rotation is invalid");
        if(rotation.intValue()%180!=0){long swap=width;width=height;height=swap;}
        Map<String,byte[]> checked=new LinkedHashMap<>();
        for(JsonNode frame:frames){
            String id=text(frame,"frame_id",5);
            var ref=references.remove(identity.attemptPrefix()+"visual-frames/"+id+".jpg");
            if(ref==null||ref.sizeBytes()!=number(frame,"bytes")||!ref.sha256().equals(text(frame,"sha256",64))
                    ||number(frame,"width")>width||number(frame,"height")>height)
                throw bad("Visual evidence does not match its source or declared JPEG");
            byte[] bytes=verifier.readVisualFrame(ref,identity);
            try{AgentVisualArtifacts.verifyJpeg(bytes,frame);}
            catch(JobException invalid){throw bad("Visual evidence JPEG is invalid");}
            checked.put(id,bytes);
        }
        return checked;
    }
}
