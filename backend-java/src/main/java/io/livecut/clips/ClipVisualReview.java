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
    public static final int COMPARISON_PROTOCOL=15;
    public static final int EVIDENCE_PROTOCOL=16;
    public static final int LONG_CUE_PROTOCOL=17;
    public static final int FOCUS_PROTOCOL=18;
    public static final int SCREEN_PROTOCOL=19;
    public static final int DURATION_PROTOCOL=35;
    public static final int SCREEN_DURATION_PROTOCOL=36;
    public static final String OPERATION_PREFIX="clip-vision-";
    static final String STAGE_PROTOCOL="frozen_visual_protocol";
    static final String PROMPT="rough-cut-visual-v1", FIELD="visual_review", COMPARISON_FIELD="visual_comparison";
    static final String DURATION_PROMPT="rough-cut-visual-v2";
    static final String FRAME_KIND="clip_visual_frame";
    private static final Set<String> REVIEW_REQUIRED=Set.of("MISMATCH","INSUFFICIENT","UNAVAILABLE");

    private ClipVisualReview() {}

    public static boolean supportsProtocol(int protocol) {
        return protocol==LEGACY_PROTOCOL || protocol==GUIDANCE_PROTOCOL || supportsComparison(protocol);
    }

    static boolean supportsComparison(int protocol) {
        return protocol==COMPARISON_PROTOCOL || protocol==EVIDENCE_PROTOCOL || supportsCueInterior(protocol);
    }

    private static boolean supportsCueInterior(int protocol) {
        return protocol==LONG_CUE_PROTOCOL || protocol==FOCUS_PROTOCOL || protocol==DURATION_PROTOCOL || usesScreen(protocol);
    }

    static boolean usesScreen(int protocol) {
        return protocol==SCREEN_PROTOCOL || protocol==SCREEN_DURATION_PROTOCOL;
    }

    static String prompt(Object protocol) {
        return protocol instanceof Number value && (value.intValue()==DURATION_PROTOCOL || value.intValue()==SCREEN_DURATION_PROTOCOL)
            ? DURATION_PROMPT : PROMPT;
    }

    static boolean supportsRetainedPart(JsonNode automatic,JsonNode output) {
        JsonNode review=automatic.path("provenance").path(FIELD);
        if(!"SUPPORTED".equals(review.path("status").asText())||review.path("frames").isEmpty())return false;
        JsonNode candidate=review.path("candidate");
        long start=number(candidate,"start_ms"),end=number(candidate,"end_ms");
        return output.path("parts").valueStream().anyMatch(part->number(part,"start_ms")<=start&&end<=number(part,"end_ms"));
    }

    static void validate(JsonNode plan,Map<String,Object> owner,JsonNode utterances,long duration,boolean initial) {
        JsonNode provenance=plan.path("provenance"),review=provenance.path(FIELD),comparison=provenance.path(COMPARISON_FIELD);
        if (!POLICY.equals(owner.get("output_policy"))) {
            if(!review.isMissingNode()||!comparison.isMissingNode()) throw bad("Visual evidence requires the frozen visual rough-cut policy");
            return;
        }
        if(!ClipIndependentReview.validModel((String)owner.get("visual_model_id")))
            throw bad("The visual rough-cut model is unavailable");
        if(comparison.isMissingNode()){
            boolean longCue=owner.get(STAGE_PROTOCOL) instanceof Number protocol&&supportsCueInterior(protocol.intValue());
            boolean interior=validateObservation(review,utterances,duration,false,longCue);
            validateFramesInCandidates(frames(plan),duration,review);
            if(interior&&initial&&!review.path("frames").isEmpty()){
                JsonNode candidate=review.path("candidate");
                long start=number(candidate,"start_ms"),end=number(candidate,"end_ms");
                if(plan.path("outputs").get(0).path("parts").valueStream().noneMatch(part->
                        number(part,"start_ms")<=start&&end<=number(part,"end_ms")))
                    throw bad("Visual evidence sampled inside a cue must fit one retained source part");
            }
        }else{
            fields(comparison,Set.of("primary","alternative","selected"));
            JsonNode primary=comparison.path("primary"),alternative=comparison.path("alternative");
            validateObservation(primary,utterances,duration,true,false);
            validateObservation(alternative,utterances,duration,true,false);
            JsonNode first=primary.path("candidate"),second=alternative.path("candidate");
            if(!primary.path("question").equals(alternative.path("question"))
                    ||number(first,"start_ms")<number(second,"end_ms")&&number(second,"start_ms")<number(first,"end_ms"))
                throw bad("Visual comparison requires the same question and disjoint source intervals");
            String primaryStatus=primary.path("status").asText(),alternativeStatus=alternative.path("status").asText();
            if(primaryStatus.equals("UNAVAILABLE")!=alternativeStatus.equals("UNAVAILABLE"))
                throw bad("A visual comparison must have evidence for both candidates or neither");
            boolean selectAlternative=!primaryStatus.equals("SUPPORTED")&&alternativeStatus.equals("SUPPORTED");
            if(!text(comparison,"selected",20).equals(selectAlternative?"ALTERNATIVE":"PRIMARY")
                    ||!review.equals(selectAlternative?alternative:primary))
                throw bad("Visual review must preserve the selected comparison observation");
            validateFramesInCandidates(frames(plan),duration,primary,alternative);
        }
        if(initial&&REVIEW_REQUIRED.contains(review.path("status").asText())
                &&plan.path("outputs").get(0).path("status").asText().equals("FOUND"))
            throw bad("A visual verdict that needs review cannot publish a found output");
    }

    private static boolean validateObservation(JsonNode review,JsonNode utterances,long duration,boolean paired,boolean longCue){
        fields(review,Set.of("status","question","summary","candidate","frames"));
        String status=text(review,"status",20);
        if(!Set.of("SKIPPED","SUPPORTED","MISMATCH","INSUFFICIENT","UNAVAILABLE").contains(status))
            throw bad("Invalid visual review status");
        JsonNode frames=array(review,"frames",0,4);
        JsonNode candidate=review.path("candidate");
        if(status.equals("SKIPPED")){
            if(paired||!review.path("question").isNull()||!review.path("summary").isNull()||!candidate.isNull()||!frames.isEmpty())
                throw bad("Skipped visual review must have empty evidence");
            return false;
        }
        text(review,"question",300);
        text(review,"summary",400);
        fields(candidate,Set.of("start_ms","end_ms"));
        long start=number(candidate,"start_ms"),end=number(candidate,"end_ms");
        if(start>=end||end>duration||end-start>15000) throw bad("Invalid visual review interval");
        boolean foundStart=false,foundEnd=false,insideLongCue=false;
        for(JsonNode utterance:utterances){
            long cueStart=number(utterance,"start_ms"),cueEnd=number(utterance,"end_ms");
            if(cueStart==start)foundStart=true;
            if(cueEnd==end)foundEnd=true;
            if(longCue&&cueEnd-cueStart>15000&&cueStart<=start&&end<=cueEnd)insideLongCue=true;
        }
        boolean interior=!foundStart||!foundEnd;
        if(interior&&!insideLongCue)throw bad("Visual review interval must use frozen source cue boundaries or fit one long source cue");
        if(status.equals("UNAVAILABLE")){
            if(!frames.isEmpty()) throw bad("Unavailable visual review must have empty evidence");
            return interior;
        }
        if(frames.size()<2||paired&&frames.size()!=2)
            throw bad("A comparison requires two frames per candidate, and other visual reviews require two to four");
        return interior;
    }

    static JsonNode frames(JsonNode plan){
        JsonNode provenance=plan.path("provenance"),comparison=provenance.path(COMPARISON_FIELD);
        if(comparison.isMissingNode())return provenance.path(FIELD).path("frames");
        var frames=JSON.createArrayNode();
        comparison.path("primary").path("frames").forEach(frames::add);
        comparison.path("alternative").path("frames").forEach(frames::add);
        return frames;
    }

    private static void validateFramesInCandidates(JsonNode frames,long duration,JsonNode... observations){
        if(frames.isEmpty())return;
        try{AgentVisualEvidence.validateFrames(frames,duration);}
        catch(JobException invalid){throw bad("Visual frames do not match the source timebase and metadata");}
        for(JsonNode observation:observations){
            JsonNode candidate=observation.path("candidate"),previous=null;
            long start=number(candidate,"start_ms"),end=number(candidate,"end_ms");
            for(JsonNode frame:observation.path("frames")){
                long requested=number(frame,"requested_ms");
                if(requested<start||requested>=end
                        ||previous!=null&&(requested<=number(previous,"requested_ms")||AgentVisualEvidence.compareActualPositions(previous,frame)>=0)
                        ||AgentVisualEvidence.compareActualMillis(frame,start)<0||AgentVisualEvidence.compareActualMillis(frame,end)>=0)
                    throw bad("Visual frame is out of order or outside its frozen interval");
                previous=frame;
            }
        }
    }

    static Map<String,byte[]> verifiedFrames(ArtifactVerifier verifier,ArtifactVerifier.VerifiedManifest manifest,
            ArtifactVerifier.ManifestIdentity identity,JsonNode plan,JsonNode media,JsonNode frames) {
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
