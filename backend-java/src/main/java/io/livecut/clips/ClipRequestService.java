package io.livecut.clips;

import static io.livecut.clips.ClipPlanValidator.*;
import static io.livecut.clips.ClipRequestModels.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.sql.Timestamp;
import java.time.Instant;
import java.util.*;
import java.util.function.Consumer;
import io.livecut.dispatch.StageWakeups;
import io.livecut.jobs.ArtifactVerifier;
import io.livecut.jobs.JobException;
import io.livecut.jobs.TranscriptIndex;
import io.livecut.jobs.JobModels.StageRow;
import io.livecut.jobs.StageDiagnostics;
import io.livecut.jobs.TextExecutionPolicy;
import io.livecut.jobs.WorkerCapacityService;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;

/** Intent requests own revisions and budgets; source analysis and user drafts remain untouched. */
@Service
public class ClipRequestService {
    private final StageWakeups wakeups;
    private final JdbcTemplate jdbc;
    private final ArtifactVerifier artifacts;
    private final TransactionTemplate tx;
    private final TransactionTemplate progressRead;
    private final ClipManualReview manual;
    private final WorkerCapacityService workers;
    @Value("${livecut.jobs.max-attempts:3}")
    private int maxStageAttempts;
    @Value("${LIVECUT_TEXT_MODEL:}")
    private String preferredTextModel;
    @Value("${LIVECUT_TEXT_FALLBACK_MODELS:}")
    private String configuredFallbackModels;
    @Value("${LIVECUT_CLIP_REVIEW_MODEL:}")
    private String configuredReviewer;
    @Value("${LIVECUT_AGENT_VISUAL_MODEL:}")
    private String configuredVisualModel;
    public boolean visualRoughCutConfigured(){return ClipIndependentReview.validModel(configuredVisualModel);}
    public boolean independentReviewConfigured(){
        return ClipIndependentReview.validModel(configuredReviewer) && !configuredReviewer.equalsIgnoreCase(preferredTextModel);
    }
    private record FrozenSource(String video,String hash,String transcriptKey,String transcriptHash,long duration,JsonNode utterances,String model,JsonNode topicHints,boolean indexed) {}
    public ClipRequestService(JdbcTemplate jdbc,ArtifactVerifier artifacts,PlatformTransactionManager manager,
            ClipManualReview manual,StageWakeups wakeups,WorkerCapacityService workers){
        this.wakeups=wakeups;this.jdbc=jdbc;this.artifacts=artifacts;this.manual=manual;this.workers=workers;
        tx=new TransactionTemplate(manager);tx.setIsolationLevel(TransactionDefinition.ISOLATION_READ_COMMITTED);
        progressRead=new TransactionTemplate(manager);progressRead.setReadOnly(true);
        progressRead.setIsolationLevel(TransactionDefinition.ISOLATION_REPEATABLE_READ);
    }
    public Snapshot create(String parentId,CreateRequest input,String key){
        String parent=uuid(parentId);String instruction=input==null?null:input.instruction();
        if(key==null||!key.matches("[A-Za-z0-9_-]{1,100}"))throw bad("INVALID_CLIP_REQUEST","A bounded instruction and idempotency key are required");
        int budget=validateBrief(instruction,input==null?null:input.maxTextCalls());
        JsonNode selection=AnswerClipSource.selector(input.sourceAnswer());
        String reviewMode=input.reviewMode();
        if(reviewMode!=null&&(!ClipIndependentReview.MODE.equals(reviewMode)||selection!=null||budget<3))
            throw bad("INVALID_CLIP_REQUEST","Independent review requires a text instruction and at least three text requests");
        String explicitPolicy=input.outputPolicy();
        validateExplicitPolicy(explicitPolicy,selection,reviewMode,budget);
        String fingerprint=sha(parent+"\n"+instruction+"\n"+budget+(selection==null?"":"\n"+canonicalJson(selection))
            +(reviewMode==null?"":"\n"+reviewMode)+(explicitPolicy==null?"":"\n"+explicitPolicy));
        var preparedScreen=ClipVisualReview.POLICY.equals(explicitPolicy)&&visualRoughCutConfigured()&&!knownCreateKey(key)
                ? ClipScreenSource.discover(jdbc,artifacts,parent):null;
        try{return tx.execute(status->{
            Map<String,Object> job=lockAnalysis(parent);
            List<Map<String,Object>> existing=jdbc.queryForList("SELECT * FROM clip_request WHERE idempotency_key=? FOR UPDATE",key);
            if(!existing.isEmpty())return existingCreate(existing.getFirst(),fingerprint);
            String visualModel=ClipVisualReview.POLICY.equals(explicitPolicy)?requireVisualModel():null;
            FrozenSource source=source(job,explicitPolicy!=null);
            JsonNode screen=visualModel==null?null:ClipScreenSource.current(jdbc,preparedScreen,job,source.hash(),source.duration());
            AnswerClipSource.Frozen answer=selection==null?null:AnswerClipSource.resolve(jdbc,artifacts,job,source.hash(),source.transcriptHash(),source.duration(),source.utterances(),selection);
            String outputPolicy = explicitPolicy!=null?explicitPolicy:answer==null?ClipOutputPolicy.detect(instruction):null;
            return insertRequest(parent,source,instruction,budget,key,fingerprint,null,answer,outputPolicy,
                reviewMode==null?null:configuredReviewerFor(source.model()),visualModel,screen);
        });}catch(DuplicateKeyException collision){return tx.execute(status->{lockAnalysis(parent);var rows=jdbc.queryForList("SELECT * FROM clip_request WHERE idempotency_key=? FOR UPDATE",key);if(rows.isEmpty())throw collision;return existingCreate(rows.getFirst(),fingerprint);});}
    }
    static int validateBrief(String instruction,Integer maxTextCalls){
        if(instruction==null||instruction.isBlank()||instruction.length()>2000)throw bad("INVALID_CLIP_REQUEST","A bounded instruction and idempotency key are required");
        int budget=maxTextCalls==null?6:maxTextCalls;
        if(budget<1||budget>24)throw bad("INVALID_CLIP_REQUEST","Text budget must be 1..24");
        return budget;
    }
    static void validateExplicitPolicy(String explicitPolicy,JsonNode selection,String reviewMode,int budget){
        if(explicitPolicy!=null&&(!ClipOutputPolicy.wholeVideo(explicitPolicy)||selection!=null||reviewMode!=null
                ||budget<(ClipVisualReview.POLICY.equals(explicitPolicy)?3:2)))
            throw bad("INVALID_CLIP_REQUEST","Whole-video rough cut requires a text instruction and at least two requests, or three with visual review");
    }
    private boolean knownCreateKey(String key){return Boolean.TRUE.equals(jdbc.queryForObject("SELECT EXISTS(SELECT 1 FROM clip_request WHERE idempotency_key=?)",Boolean.class,key));}
    private Snapshot existingCreate(Map<String,Object> existing,String fingerprint){
        if(!fingerprint.equals(existing.get("request_hash")))throw conflict("IDEMPOTENCY_CONFLICT","Key belongs to a different clipping instruction");
        return snapshot(existing);
    }
    public Page list(String parentId){String parent=uuid(parentId);return tx.execute(status->{lockAnalysis(parent);return new Page(jdbc.queryForList("SELECT * FROM clip_request WHERE job_id=? ORDER BY created_at DESC,id DESC LIMIT 100",parent).stream().map(this::snapshot).toList());});}
    public Snapshot get(String id){return tx.execute(status->snapshot(lockPublicOwner(uuid(id))));}
    public Progress progress(String requestId, boolean includeQueueReason) {
        String id = uuid(requestId);
        if (!includeQueueReason) return readProgress(id, false).progress();
        return progressRead.execute(tx -> {
            ProgressLookup lookup = readProgress(id, true);
            Progress progress = lookup.progress();
            if (lookup.protocol() == null) return progress;
            String reason = workers.queuedStageReason(progress.jobId(), progress.stage().stageType(),
                lookup.protocol(), lookup.observedAt());
            return new Progress(progress.id(), progress.jobId(), progress.videoId(), progress.status(),
                progress.stateVersion(), progress.budget(), progress.stage(), reason);
        });
    }

    private record ProgressLookup(Progress progress, Integer protocol, Instant observedAt) {}

    private ProgressLookup readProgress(String id, boolean includeQueueReason) {
        return jdbc.query("""
            SELECT r.id,r.job_id,r.video_id,r.status,r.state_version,r.max_text_calls,r.text_calls_reserved,
                   j.id AS parent_id,j.status AS parent_status,s.id AS stage_id,s.stage_type,s.status AS stage_status,
                   s.attempt,s.error_code,s.diagnostic_json,s.text_progress_json,s.required_worker_protocol,
                   s.next_run_at<=CURRENT_TIMESTAMP(6) AS due,CURRENT_TIMESTAMP(6) AS observed_at
            FROM clip_request r
            LEFT JOIN analysis_job j ON j.id=r.job_id
            LEFT JOIN job_stage s ON s.owner_type='CLIP_REQUEST' AND s.owner_id=r.id AND s.job_id=r.job_id
            WHERE r.id=?
            LIMIT 2
            """, rs -> {
            if (!rs.next()) throw missing("CLIP_REQUEST_NOT_FOUND");
            if (rs.getString("parent_id") == null) throw missing("JOB_NOT_FOUND");
            String stageId = rs.getString("stage_id");
            if (stageId == null) throw conflict("CLIP_STAGE_UNAVAILABLE", "Clipping stage is unavailable");
            int attempt = rs.getInt("attempt");
            String errorCode = rs.getString("error_code");
            Stage stage = new Stage(stageId, rs.getString("stage_type"), rs.getString("stage_status"), attempt,
                errorCode, StageDiagnostics.read(rs.getString("diagnostic_json"), errorCode, attempt),
                TextExecutionPolicy.readProgress(rs.getString("text_progress_json")));
            String requestStatus = rs.getString("status");
            Progress result = new Progress(rs.getString("id"), rs.getString("job_id"), rs.getString("video_id"),
                requestStatus, rs.getLong("state_version"),
                new Budget(rs.getInt("max_text_calls"), rs.getInt("text_calls_reserved")), stage, null);
            boolean queued = includeQueueReason && "READY".equals(stage.status()) && "REVIEW_READY".equals(rs.getString("parent_status"))
                && ("QUEUED".equals(requestStatus) || "RUNNING".equals(requestStatus)) && rs.getBoolean("due")
                && attempt < maxStageAttempts;
            Integer protocol = queued ? rs.getInt("required_worker_protocol") : null;
            Instant observedAt = queued ? rs.getTimestamp("observed_at").toInstant() : null;
            if (rs.next()) throw conflict("CLIP_STAGE_UNAVAILABLE", "Clipping stage is unavailable");
            return new ProgressLookup(result, protocol, observedAt);
        }, id);
    }
    public JsonNode createManualReview(String id,JsonNode body,String key){
        String request=uuid(id);JsonNode input=ClipManualReview.input(body,key);String fingerprint=ClipManualReview.fingerprint(request,input);
        try{return tx.execute(status->{
            var owner=lockPublicOwner(request);var existing=jdbc.queryForList("SELECT * FROM clip_plan_manual_review WHERE id=?",key);
            var verifyVisual=visualProof(owner);
            if(!existing.isEmpty()){
                var row=existing.getFirst();if(!request.equals(row.get("request_id"))||!fingerprint.equals(row.get("request_hash")))throw conflict("IDEMPOTENCY_CONFLICT","Manual review key belongs to another immutable submission");
                return manualAt(owner,((Number)row.get("revision")).longValue(),verifyVisual);
            }
            requireReady(owner);long base=number(input,"base_revision");requireCurrent(owner,base);
            var current=planRow(owner,base);String expected=input.path("plan_hash").asText();JsonNode automatic=automaticPlan(owner),plan=checkedPlan(owner,current,expected,automatic);
            manual.stored(owner,current,plan,automatic,verifyVisual);manual.verifySource(owner);
            long next=Math.addExact(base,1);JsonNode review=manual.build(owner,plan,automatic,input,key,next,ClipManualReview.now(),verifyVisual);String hash=review.path("review_hash").asText();
            jdbc.update("INSERT INTO clip_plan_revision (request_id,revision,plan_hash,plan_json,manual_review_id,manual_review_hash) VALUES (?,?,?,?,?,?)",request,next,expected,canonicalJson(plan),key,hash);
            jdbc.update("INSERT INTO clip_plan_manual_review (id,request_id,request_hash,base_revision,base_plan_hash,revision,plan_hash,review_hash,review_json,source_snapshot_hash,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",key,request,fingerprint,base,expected,next,expected,hash,canonicalJson(review),ClipManualReview.sourceHash(owner),Timestamp.from(Instant.parse(review.path("created_at").asText())));
            jdbc.update("UPDATE clip_request SET latest_revision=?,state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",next,request);
            return review;
        });}catch(DuplicateKeyException collision){throw conflict("IDEMPOTENCY_CONFLICT","Manual review key belongs to another immutable submission");}
    }
    public JsonNode getManualReview(String id,String reviewId){String request=uuid(id),key=uuid(reviewId);return tx.execute(status->{var owner=lockPublicOwner(request);var rows=jdbc.queryForList("SELECT revision FROM clip_plan_manual_review WHERE id=? AND request_id=?",Long.class,key,request);if(rows.isEmpty()){
        if(!jdbc.queryForList("SELECT revision FROM clip_plan_revision WHERE request_id=? AND manual_review_id=?",request,key).isEmpty())throw ClipManualReview.invalid();
        throw missing("CLIP_MANUAL_REVIEW_NOT_FOUND");
    }JsonNode review=manualAt(owner,rows.getFirst(),visualProof(owner));if(review==null||!key.equals(review.path("id").asText()))throw ClipManualReview.invalid();return review;});}
    /** Cancellation fences execution, while old dispatched calls may still settle their accounting. */
    public Snapshot cancel(String id){
        String requestId=uuid(id);
        return tx.execute(status->{
            var owner=lockPublicOwner(requestId);
            if("CANCELLED".equals(owner.get("status")))return snapshot(owner);
            if(!active(owner))throw conflict("CLIP_REQUEST_NOT_CANCELLABLE","Only queued or running clipping requests can be cancelled");
            var stages=jdbc.queryForList("SELECT id,status FROM job_stage FORCE INDEX (idx_stage_owner_status) WHERE owner_type='CLIP_REQUEST' AND owner_id=? FOR UPDATE",requestId);
            if(stages.size()!=1||!Set.of("READY","RUNNING","RETRY_WAIT").contains(stages.getFirst().get("status")))throw conflict("CLIP_STAGE_UNAVAILABLE","The clipping stage has already changed");
            jdbc.update("UPDATE job_stage SET status='CANCELLED',run_token=NULL,worker_id=NULL,worker_session_id=NULL,lease_until=NULL,hard_deadline_at=NULL,last_retryable=FALSE,error_code='USER_CANCELLED',diagnostic_json=NULL,text_progress_json=NULL,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",stages.getFirst().get("id"));
            wakeups.releasedForOwner("CLIP_REQUEST",requestId);
            jdbc.update("UPDATE clip_request SET status='CANCELLED',state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",requestId);
            return snapshot(lockOwner(requestId,String.valueOf(owner.get("job_id"))));
        });
    }
    /** A deliberate new recovery round never resets the old request's budget or call records. */
    public Snapshot resume(String id,ResumeRequest input,String key){
        String requestId=uuid(id);
        if(key==null||!key.matches("[A-Za-z0-9_-]{1,100}"))throw bad("INVALID_CLIP_REQUEST","A recovery idempotency key is required");
        int budget=input==null||input.maxTextCalls()==null?6:input.maxTextCalls();
        if(budget<1||budget>24)throw bad("INVALID_CLIP_REQUEST","Text budget must be 1..24");
        String fingerprint=sha("resume\n"+requestId+"\n"+budget);
        var screenParent=jdbc.queryForList(
            "SELECT c.job_id FROM clip_request c JOIN job_stage s ON s.job_id=c.job_id AND s.owner_type='CLIP_REQUEST' AND s.owner_id=c.id AND s.stage_type=? AND s.required_worker_protocol IN (?,?) WHERE c.id=? AND c.output_policy=? AND c.status IN ('FAILED','CANCELLED') AND NOT EXISTS(SELECT 1 FROM clip_request replay WHERE replay.idempotency_key=?)",
            String.class,ClipVisualReview.STAGE,ClipVisualReview.SCREEN_PROTOCOL,ClipVisualReview.SCREEN_DURATION_PROTOCOL,requestId,ClipVisualReview.POLICY,key);
        var preparedScreen=screenParent.size()==1?ClipScreenSource.discover(jdbc,artifacts,screenParent.getFirst()):null;
        try{return tx.execute(status->{
            var prior=lockPublicOwner(requestId);String parent=String.valueOf(prior.get("job_id"));
            var existing=jdbc.queryForList("SELECT * FROM clip_request WHERE idempotency_key=? FOR UPDATE",key);
            if(!existing.isEmpty())return existingCreate(existing.getFirst(),fingerprint);
            if(!Set.of("FAILED","CANCELLED").contains(prior.get("status")))throw conflict("CLIP_REQUEST_NOT_RESUMABLE","Only failed or cancelled requests may start a new recovery round");
            String policy=(String)prior.get("output_policy");
            boolean wholeVideo=ClipOutputPolicy.wholeVideo(policy);
            String visualModel=(String)prior.get("visual_model_id");
            if(ClipVisualReview.POLICY.equals(policy)){
                if(budget<3)throw bad("INVALID_CLIP_REQUEST","Visual rough cut requires at least three model requests");
                if(!requireVisualModel().equals(visualModel))
                    throw conflict("CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE","The original visual rough-cut model is no longer configured");
            }else if(wholeVideo&&budget<2)throw bad("INVALID_CLIP_REQUEST","Whole-video rough cut needs at least two text requests");
            var job=lockAnalysis(parent);FrozenSource source=source(job,wholeVideo);
            if(!source.video().equals(prior.get("video_id"))||!source.hash().equals(prior.get("source_hash"))||!source.transcriptHash().equals(prior.get("transcript_hash"))||source.duration()!=((Number)prior.get("duration_ms")).longValue())throw conflict("CLIP_RESUME_SOURCE_CHANGED","The frozen source no longer matches this clipping request");
            JsonNode priorSource=JSON.readTree(String.valueOf(prior.get("source_json")));
            if(wholeVideo){
                var priorHints=priorSource.path("topic_hints");
                if(!priorHints.isArray()||!canonicalJson(source.topicHints()).equals(canonicalJson(priorHints)))
                    throw conflict("CLIP_RESUME_SOURCE_CHANGED","The frozen topic overview no longer matches this clipping request");
            }
            JsonNode screen=null;
            if(prior.get(ClipVisualReview.STAGE_PROTOCOL) instanceof Number version && ClipVisualReview.usesScreen(version.intValue())){
                screen=ClipScreenSource.current(jdbc,preparedScreen,job,source.hash(),source.duration());
                ClipScreenSource.requireMatch(priorSource.path(ClipScreenSource.FIELD),screen);
            }else if(priorSource.has(ClipScreenSource.FIELD))throw ClipScreenSource.invalid();
            String reviewer=(String)prior.get("review_model_id");
            if(reviewer!=null){
                if(budget<3)throw bad("INVALID_CLIP_REQUEST","Independent review requires at least three text requests");
                if(!reviewer.equals(configuredReviewerFor(source.model())))
                    throw conflict("CLIP_REVIEW_UNAVAILABLE","The original review model is no longer configured");
            }
            return insertRequest(parent,source,String.valueOf(prior.get("instruction")),budget,key,fingerprint,requestId,AnswerClipSource.stored(prior),policy,reviewer,visualModel,screen);
        });}catch(DuplicateKeyException collision){return tx.execute(status->{lockPublicOwner(requestId);var rows=jdbc.queryForList("SELECT * FROM clip_request WHERE idempotency_key=? FOR UPDATE",key);if(rows.isEmpty())throw collision;return existingCreate(rows.getFirst(),fingerprint);});}
    }
    private String configuredReviewerFor(String planner){
        if(!independentReviewConfigured()||configuredReviewer.equalsIgnoreCase(planner))
            throw conflict("CLIP_REVIEW_UNAVAILABLE","Configure a different model for independent clip review");
        return configuredReviewer;
    }
    private String requireVisualModel(){
        if(!visualRoughCutConfigured())throw conflict("CLIP_VISUAL_ROUGH_CUT_UNAVAILABLE","Configure a visual model for visual rough cut");
        return configuredVisualModel;
    }

    private Snapshot insertRequest(String parent,FrozenSource source,String instruction,int budget,String key,String fingerprint,
            String resumedFrom,AnswerClipSource.Frozen answer,String outputPolicy,String reviewer,String visualModel,JsonNode screen){
        String id=UUID.randomUUID().toString(),stage=UUID.randomUUID().toString();
        Map<String,Object> frozen=new TreeMap<>();frozen.put("utterances",source.utterances());if(answer!=null)frozen.put("answer_result",answer.answer());
        if(source.topicHints()!=null)frozen.put("topic_hints",source.topicHints());
        if(screen!=null)frozen.put(ClipScreenSource.FIELD,screen);
        String sourceJson=canonicalJson(JSON.valueToTree(frozen)),answerJson=answer==null?null:canonicalJson(answer.source());
        List<String> fallbackModels=TextExecutionPolicy.configuredFallbacks(configuredFallbackModels);
        if(reviewer!=null)fallbackModels=fallbackModels.stream().filter(model->!reviewer.equalsIgnoreCase(model)).toList();
        jdbc.update("INSERT INTO clip_request (id,job_id,video_id,idempotency_key,request_hash,instruction,text_model_id,source_hash,transcript_hash,transcript_key,source_json,duration_ms,max_text_calls,text_fallback_models_json,resumed_from_request_id,source_answer_json,source_answer_hash,output_policy,review_model_id,visual_model_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            id,parent,source.video(),key,fingerprint,instruction,source.model(),source.hash(),source.transcriptHash(),source.transcriptKey(),sourceJson,source.duration(),budget,TextExecutionPolicy.serialize(fallbackModels),resumedFrom,answerJson,answerJson==null?null:sha(answerJson),outputPolicy,reviewer,visualModel);
        String policySuffix = outputPolicy == null ? "" : "\n" + outputPolicy;
        String reviewSuffix = reviewer == null ? "" : "\n" + ClipIndependentReview.MODE + "\n" + reviewer;
        int protocol = reviewer == null ? ClipOutputPolicy.requiredProtocol(outputPolicy,answer) : ClipIndependentReview.PROTOCOL;
        if(ClipOutputPolicy.WHOLE_VIDEO.equals(outputPolicy)&&resumedFrom!=null)protocol=transcriptRoughCutStageProtocol(resumedFrom);
        else if(ClipOutputPolicy.WHOLE_VIDEO.equals(outputPolicy)&&source.indexed()) {
            protocol=workers.indexedCutProtocol()==ClipOutputPolicy.EDITORIAL_ROUGH_CUT_PROTOCOL
                ? ClipOutputPolicy.EDITORIAL_ROUGH_CUT_PROTOCOL : ClipOutputPolicy.INDEXED_ROUGH_CUT_PROTOCOL;
        }
        else if(visualModel!=null&&resumedFrom!=null)protocol=visualStageProtocol(resumedFrom);
        else if(screen!=null)protocol=ClipVisualReview.SCREEN_DURATION_PROTOCOL;
        String inputHash=stageInputHash(fingerprint,source.hash(),source.transcriptHash(),source.model(),fallbackModels,
            answerJson==null?"":"\n"+answerJson,policySuffix,topicSuffix(source.topicHints()),reviewSuffix,visualSuffix(visualModel,protocol,screen),transcriptContextSuffix(outputPolicy,protocol));
        jdbc.update("INSERT INTO job_stage (id,job_id,owner_type,owner_id,stage_type,shard_key,status,input_hash,required_worker_protocol) VALUES (?,?,'CLIP_REQUEST',?,?,?,'READY',?,?)",
            stage,parent,id,ClipOutputPolicy.stageType(outputPolicy,answer),"clip-"+id,inputHash,protocol);
        wakeups.ready(stage);
        return snapshot(lockOwner(id,parent));
    }

    private static String stageInputHash(String request,String source,String transcript,String model,List<String> fallbacks,String... suffixes){
        return sha(String.join("\n",request,source,transcript,model,TextExecutionPolicy.serialize(fallbacks))+String.join("",suffixes));
    }

    private static String topicSuffix(JsonNode topics){return topics==null?"":"\n"+sha(canonicalJson(topics));}

    private static String transcriptContextSuffix(String policy,int protocol){
        return ClipOutputPolicy.WHOLE_VIDEO.equals(policy)
            &&ClipOutputPolicy.transcriptContextProtocol(protocol)
                ?"\nrough-cut-context="+protocol:"";
    }

    private int transcriptRoughCutStageProtocol(String requestId){
        var protocols=jdbc.queryForList("SELECT required_worker_protocol FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=? AND stage_type='SEGMENT'",
                Integer.class,requestId);
        if(protocols.size()!=1||!ClipOutputPolicy.transcriptRoughCutProtocol(protocols.getFirst()))
            throw conflict("CLIP_STAGE_UNAVAILABLE","Original transcript rough-cut stage does not match its frozen protocol");
        return protocols.getFirst();
    }

    /** Execution revisions have distinct identities. Older requests keep their original hashes. */
    private static void verifyTranscriptContext(Map<String,Object> owner,StageRow stage,JsonNode frozen){
        if(!ClipOutputPolicy.transcriptContextProtocol(stage.requiredWorkerProtocol()))return;
        String expected=stageInputHash((String)owner.get("request_hash"),(String)owner.get("source_hash"),
            (String)owner.get("transcript_hash"),(String)owner.get("text_model_id"),TextExecutionPolicy.storedFallbacks(owner.get("text_fallback_models_json")),
            "\n"+ClipOutputPolicy.WHOLE_VIDEO,topicSuffix(frozen.path("topic_hints")),transcriptContextSuffix(ClipOutputPolicy.WHOLE_VIDEO,stage.requiredWorkerProtocol()));
        if(!expected.equals(stage.inputHash()))throw conflict("CLIP_STAGE_UNAVAILABLE","Frozen transcript rough-cut context does not match its stage input");
    }

    private static String visualSuffix(String model,int protocol,JsonNode screen){
        return model==null?"":"\n"+model+(protocol==ClipVisualReview.LEGACY_PROTOCOL?"":"\nvisual-guidance="+protocol)
            +(screen==null?"":"\nscreen-context="+ClipScreenSource.digest(screen));
    }

    /** Check the stored descriptor, leaving verification of source files to the worker before its first call. */
    private static JsonNode frozenVisualContext(Map<String,Object> owner,StageRow stage,JsonNode frozen){
        JsonNode screen=frozen.get(ClipScreenSource.FIELD);
        if(ClipVisualReview.usesScreen(stage.requiredWorkerProtocol()))ClipScreenSource.requireOwner(owner,frozen.path(ClipScreenSource.FIELD));
        else if(screen!=null)throw ClipScreenSource.invalid();
        else if(stage.requiredWorkerProtocol()!=ClipVisualReview.DURATION_PROTOCOL)return null;
        String expected=stageInputHash((String)owner.get("request_hash"),(String)owner.get("source_hash"),
            (String)owner.get("transcript_hash"),(String)owner.get("text_model_id"),TextExecutionPolicy.storedFallbacks(owner.get("text_fallback_models_json")),
            "\n"+ClipVisualReview.POLICY,topicSuffix(frozen.path("topic_hints")),visualSuffix((String)owner.get("visual_model_id"),stage.requiredWorkerProtocol(),screen));
        if(!expected.equals(stage.inputHash())){
            if(screen!=null)throw ClipScreenSource.invalid();
            throw conflict("CLIP_STAGE_UNAVAILABLE","Frozen visual rough-cut context does not match its stage input");
        }
        return screen;
    }
    private int visualStageProtocol(String requestId){
        var protocols=jdbc.queryForList("SELECT required_worker_protocol FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=? AND stage_type=?",
                Integer.class,requestId,ClipVisualReview.STAGE);
        if(protocols.size()!=1||!ClipVisualReview.supportsProtocol(protocols.getFirst()))
            throw conflict("CLIP_STAGE_UNAVAILABLE","Original visual rough-cut stage does not match its frozen protocol");
        return protocols.getFirst();
    }
    private Map<String,Object> withStageProtocol(Map<String,Object> owner){
        if(ClipOutputPolicy.WHOLE_VIDEO.equals(owner.get("output_policy"))){
            if(owner.containsKey(ClipOutputPolicy.STAGE_PROTOCOL))return owner;
            var enriched=new HashMap<>(owner);
            enriched.put(ClipOutputPolicy.STAGE_PROTOCOL,transcriptRoughCutStageProtocol(String.valueOf(owner.get("id"))));
            return enriched;
        }
        if(!ClipVisualReview.POLICY.equals(owner.get("output_policy"))||owner.containsKey(ClipVisualReview.STAGE_PROTOCOL))
            return owner;
        var enriched=new HashMap<>(owner);
        enriched.put(ClipVisualReview.STAGE_PROTOCOL,visualStageProtocol(String.valueOf(owner.get("id"))));
        return enriched;
    }
    public Snapshot save(String id,JsonNode input){
        fields(input,Set.of("base_revision","outputs"));long base=number(input,"base_revision");
        return tx.execute(status->{var owner=lockPublicOwner(uuid(id));requireReady(owner);requireCurrent(owner,base);
            var previous=planRow(owner,base);JsonNode old=JSON.readTree(String.valueOf(previous.get("plan_json"))),automatic=automaticPlan(owner);
            var verifyVisual=visualProof(owner);
            manual.stored(owner,previous,old,automatic,verifyVisual);
            ObjectNode updated=(ObjectNode)old.deepCopy();updated.set("outputs",input.path("outputs").deepCopy());
            validateReview(updated,owner,automatic);long next=Math.addExact(base,1);String serialized=canonicalJson(updated);
            jdbc.update("INSERT INTO clip_plan_revision (request_id,revision,plan_hash,plan_json) VALUES (?,?,?,?)",id,next,sha(serialized),serialized);
            jdbc.update("UPDATE clip_request SET latest_revision=?,state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=?",next,id);
            return snapshot(lockOwner(id,String.valueOf(owner.get("job_id"))),verifyVisual);});
    }
    public Snapshot confirm(String id,JsonNode input){
        fields(input,input.has("manual_review_hash")?Set.of("revision","plan_hash","manual_review_hash"):Set.of("revision","plan_hash"));long rev=number(input,"revision");String expected=hash(text(input,"plan_hash",64));String manualHash=manualHash(input);
        return tx.execute(status->{var owner=lockPublicOwner(uuid(id));requireReady(owner);requireCurrent(owner,rev);
            var verifyVisual=visualProof(owner);
            var selected=deliverySelection(owner,rev,expected,manualHash,false,verifyVisual);
            if(selected.outputs().isEmpty())throw conflict("CLIP_PLAN_EMPTY_SELECTION","Select at least one output before confirming");
            var rows=jdbc.queryForList("SELECT plan_hash,manual_review_hash FROM clip_plan_confirmation WHERE request_id=? AND revision=?",id,rev);
            if(!rows.isEmpty()){var previous=rows.getFirst();if(!expected.equals(previous.get("plan_hash"))||!Objects.equals(manualHash,previous.get("manual_review_hash")))throw conflict("CLIP_PLAN_CONFIRMATION_CONFLICT","Confirmation cannot be rewritten with different review authority");}
            else jdbc.update("INSERT INTO clip_plan_confirmation (request_id,revision,plan_hash,manual_review_hash) VALUES (?,?,?,?)",id,rev,expected,manualHash);
            return snapshot(owner,verifyVisual);});
    }
    public Map<String,Object> lockOwner(String id,String parent){
        var rows=jdbc.queryForList("SELECT * FROM clip_request WHERE id=? AND job_id=? FOR UPDATE",id,parent);
        if(rows.isEmpty())throw missing("CLIP_REQUEST_NOT_FOUND");
        return withStageProtocol(rows.getFirst());
    }
    public Map<String,Object> lockPublicOwner(String id){var parent=jdbc.queryForList("SELECT job_id FROM clip_request WHERE id=?",String.class,id);if(parent.isEmpty())throw missing("CLIP_REQUEST_NOT_FOUND");lockAnalysis(parent.getFirst());return lockOwner(id,parent.getFirst());}
    public boolean active(Map<String,Object> owner){return owner!=null&&Set.of("QUEUED","RUNNING").contains(owner.get("status"));}
    public void refreshLocked(String id){
        var stages=jdbc.queryForList("SELECT status,attempt FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=? ORDER BY id FOR UPDATE",id);
        boolean pending=stages.stream().anyMatch(s->Set.of("READY","RUNNING","RETRY_WAIT").contains(s.get("status")));
        boolean attempted=stages.stream().anyMatch(s->((Number)s.get("attempt")).intValue()>0);
        boolean failed=stages.stream().anyMatch(s->"FAILED".equals(s.get("status")));
        boolean cancelled=stages.stream().anyMatch(s->"CANCELLED".equals(s.get("status")));
        String state=cancelled?"CANCELLED":pending?(attempted?"RUNNING":"QUEUED"):failed?"FAILED":"PLAN_READY";
        jdbc.update("UPDATE clip_request SET status=?,state_version=state_version+1,updated_at=CURRENT_TIMESTAMP(6) WHERE id=? AND status<>'CANCELLED'",state,id);
    }
    public Map<String,Object> claimConfig(StageRow stage){
        var owner=jdbc.queryForMap("SELECT * FROM clip_request WHERE id=?",stage.ownerId());Map<String,Object> clip=new TreeMap<>();
        var answer=AnswerClipSource.stored(owner);
        String outputPolicy = (String)owner.get("output_policy");
        String expected=ClipOutputPolicy.stageType(outputPolicy,answer);
        String reviewer = (String)owner.get("review_model_id");
        String visualModel = (String)owner.get("visual_model_id");
        int protocol = reviewer == null ? ClipOutputPolicy.requiredProtocol(outputPolicy,answer) : ClipIndependentReview.PROTOCOL;
        boolean matchesProtocol=ClipVisualReview.POLICY.equals(outputPolicy)
                ? ClipVisualReview.supportsProtocol(stage.requiredWorkerProtocol())
                : ClipOutputPolicy.WHOLE_VIDEO.equals(outputPolicy)
                    ? reviewer==null&&answer==null&&ClipOutputPolicy.transcriptRoughCutProtocol(stage.requiredWorkerProtocol())
                    : stage.requiredWorkerProtocol()==protocol;
        if(!expected.equals(stage.stageType())||!matchesProtocol||reviewer!=null&&answer!=null
                ||ClipVisualReview.POLICY.equals(outputPolicy)!=(visualModel!=null)
                ||visualModel!=null&&(!ClipIndependentReview.validModel(visualModel)||answer!=null||reviewer!=null))
            throw conflict("CLIP_STAGE_UNAVAILABLE","Clipping stage does not match its frozen policy and protocol");
        if(outputPolicy!=null)clip.put("output_policy",outputPolicy);
        if(ClipOutputPolicy.wholeVideo(outputPolicy)){
            JsonNode frozenSource=JSON.readTree(String.valueOf(owner.get("source_json")));
            JsonNode hints=frozenSource.path("topic_hints");
            if(!hints.isArray()||hints.size()>RoughCutTopics.MAX_TOPICS)
                throw conflict("CLIP_STAGE_UNAVAILABLE","Frozen rough-cut topic hints are invalid");
            clip.put("topic_hints",hints);
            verifyTranscriptContext(owner,stage,frozenSource);
            JsonNode screen=frozenVisualContext(owner,stage,frozenSource);
            if(screen!=null)clip.put(ClipScreenSource.FIELD,screen);
        }
        if(visualModel!=null)clip.put("visual_model_id",visualModel);
        if(reviewer!=null){clip.put("review_mode",ClipIndependentReview.MODE);clip.put("review_model_id",reviewer);}
        else if(ClipOutputPolicy.SINGLE_MONTAGE.equals(outputPolicy))clip.put("component_candidates_enabled",true);
        if(answer!=null)clip.put("answer_source",answer.source());
        clip.put("request_id",stage.ownerId());clip.put("instruction",owner.get("instruction"));clip.put("source_job_id",stage.jobId());
        clip.put("source_transcript_key",owner.get("transcript_key"));clip.put("source_transcript_hash",owner.get("transcript_hash"));
        clip.put("duration_ms",((Number)owner.get("duration_ms")).longValue());clip.put("max_text_calls",((Number)owner.get("max_text_calls")).intValue());clip.put("text_model_id",owner.get("text_model_id"));
        return Map.of("clip_request",clip,"text_model",owner.get("text_model_id"),"text_fallback_models",TextExecutionPolicy.storedFallbacks(owner.get("text_fallback_models_json")),"max_text_calls",owner.get("max_text_calls"),"max_asr_submissions",0,"visual_provider","none");
    }
    public ArtifactVerifier.VerifiedManifest verifyResult(StageRow stage,Map<String,Object> job,String key,String hash){
        var owner=lockOwner(stage.ownerId(),stage.jobId());var identity=identity(stage,job,String.valueOf(owner.get("source_hash")));
        if(ClipOutputPolicy.transcriptContextProtocol(stage.requiredWorkerProtocol()))
            verifyTranscriptContext(owner,stage,JSON.readTree(String.valueOf(owner.get("source_json"))));
        if(ClipVisualReview.supportsProtocol(stage.requiredWorkerProtocol())){
            JsonNode screen=frozenVisualContext(owner,stage,JSON.readTree(String.valueOf(owner.get("source_json"))));
            if(screen!=null)ClipScreenSource.verify(jdbc,artifacts,owner,screen);
        }
        var manifest=artifacts.verifyClipPlanManifest(key,hash,identity);var plan=manifest.artifacts().stream().filter(a->a.kind().equals("clip_plan")).findFirst().orElseThrow();
        var checked=validate(artifacts.readJsonArtifact(plan,identity),owner,true);
        if(checked.path("provenance").has(ClipVisualReview.COMPARISON_FIELD)
                &&!ClipVisualReview.supportsComparison(stage.requiredWorkerProtocol()))
            throw ClipPlanValidator.bad("Visual comparison requires its frozen worker protocol");
        if(ClipIndependentReview.hasVerdict(checked)&&!Boolean.TRUE.equals(jdbc.queryForObject(
                "SELECT EXISTS(SELECT 1 FROM model_call WHERE stage_id=? AND model_id=? AND kind='TEXT' AND status='SUCCEEDED' AND response_key IS NOT NULL AND response_hash IS NOT NULL)",
                Boolean.class,stage.id(),owner.get("review_model_id"))))
            throw ClipPlanValidator.bad("Independent verdict requires a completed reviewer call");
        if(ClipVisualReview.POLICY.equals(owner.get("output_policy")))
            verifyVisualFrames(owner,job,checked,manifest,identity);
        return manifest;
    }
    public byte[] visualFrame(String id,String frameId){
        if(frameId==null||!frameId.matches("f000[1-4]"))throw missing("CLIP_VISUAL_FRAME_NOT_FOUND");
        return tx.execute(status->{
            var owner=lockPublicOwner(uuid(id));
            if(!ClipVisualReview.POLICY.equals(owner.get("output_policy"))||!"PLAN_READY".equals(owner.get("status")))
                throw missing("CLIP_VISUAL_FRAME_NOT_FOUND");
            byte[] bytes=readPublishedVisualFrames(owner,automaticPlan(owner)).get(frameId);
            if(bytes==null)throw missing("CLIP_VISUAL_FRAME_NOT_FOUND");
            return bytes;
        });
    }

    private Map<String,byte[]> readPublishedVisualFrames(Map<String,Object> owner,JsonNode automatic){
        var job=jdbc.queryForMap("SELECT id,video_id,generation FROM analysis_job WHERE id=?",owner.get("job_id"));
        var stages=jdbc.queryForList("SELECT * FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=? AND stage_type=? AND status='SUCCEEDED'",
            owner.get("id"),ClipVisualReview.STAGE);
        if(stages.size()!=1)throw missing("CLIP_VISUAL_FRAME_NOT_FOUND");
        var stage=stages.getFirst();
        var identity=identity(stage,job,String.valueOf(owner.get("source_hash")));
        var manifest=artifacts.verifyClipPlanManifest(String.valueOf(stage.get("manifest_key")),String.valueOf(stage.get("manifest_hash")),identity);
        var ref=manifest.artifacts().stream().filter(file->file.kind().equals("clip_plan")).findFirst().orElseThrow();
        if(!automatic.equals(artifacts.readJsonArtifact(ref,identity)))
            throw conflict("CLIP_PLAN_SOURCE_INVALID","Automatic plan does not match its fenced manifest");
        return verifyVisualFrames(owner,job,automatic,manifest,identity);
    }

    /** One check per transaction even when a response contains the review and its confirmation. */
    private Consumer<JsonNode> visualProof(Map<String,Object> owner){
        return new Consumer<>(){
            private boolean verified;

            @Override public void accept(JsonNode automatic){
                if(verified)return;
                try{readPublishedVisualFrames(owner,automatic);}
                catch(JobException|NoSuchElementException invalid){throw ClipManualReview.invalid();}
                verified=true;
            }
        };
    }

    private Map<String,byte[]> verifyVisualFrames(Map<String,Object> owner,Map<String,Object> job,JsonNode plan,
            ArtifactVerifier.VerifiedManifest manifest,ArtifactVerifier.ManifestIdentity identity){
        JsonNode frames=ClipVisualReview.frames(plan);
        JsonNode media=null;
        if(!frames.isEmpty()){
            if(!Boolean.TRUE.equals(jdbc.queryForObject(
                    "SELECT EXISTS(SELECT 1 FROM model_call WHERE stage_id=? AND model_id=? AND kind='TEXT' AND operation_key LIKE 'clip-vision-%' AND status='SUCCEEDED' AND response_key IS NOT NULL AND response_hash IS NOT NULL)",
                    Boolean.class,identity.stageId(),owner.get("visual_model_id"))))
                throw ClipPlanValidator.bad("Published visual evidence requires a completed visual model call");
            var completed=completedStage(identity.jobId(),"MEDIA",false);
            var sourceIdentity=identity(completed,job,identity.sourceHash());
            var sourceManifest=artifacts.verifyMediaManifest(String.valueOf(completed.get("manifest_key")),String.valueOf(completed.get("manifest_hash")),sourceIdentity,((Number)completed.get("required_worker_protocol")).intValue());
            var ref=sourceManifest.artifacts().stream().filter(file->file.kind().equals("media_info")).findFirst().orElseThrow();
            media=artifacts.readJsonArtifact(ref,sourceIdentity);
        }
        return ClipVisualReview.verifiedFrames(artifacts,manifest,identity,plan,media,frames);
    }

    public void recordSuccess(StageRow stage,Map<String,Object> job,ArtifactVerifier.VerifiedManifest manifest){
        var owner=lockOwner(stage.ownerId(),stage.jobId());var identity=identity(stage,job,String.valueOf(owner.get("source_hash")));
        var file=manifest.artifacts().stream().filter(a->a.kind().equals("clip_plan")).findFirst().orElseThrow();
        var plan=validate(artifacts.readJsonArtifact(file,identity),owner,true);String serialized=canonicalJson(plan);
        jdbc.update("INSERT INTO clip_plan_revision (request_id,revision,plan_hash,plan_json) VALUES (?,0,?,?)",stage.ownerId(),sha(serialized),serialized);
    }
    public JsonNode confirmedCandidate(Map<String,Object> owner,long rev,String expected,boolean confirmed){
        return deliverySelection(owner,rev,expected,null,confirmed).plan();
    }
    public record DeliverySelection(JsonNode plan,JsonNode review,List<JsonNode> outputs) { public DeliverySelection{outputs=List.copyOf(outputs);} }
    /** A timeline exposes quote text in editor markers; bind it to the original ASR artifact before download. */
    public JsonNode timelineUtterances(Map<String,Object> request, DeliverySelection selection) {
        if (selection.review() != null) {
            // deliverySelection has already verified the artifact and its equality to this frozen row.
            return JSON.readTree(String.valueOf(request.get("source_json"))).path("utterances");
        }
        try { return manual.verifySource(request); }
        catch (JobException invalid) { throw conflict("CLIP_SOURCE_INVALID", "Timeline evidence failed source verification"); }
    }
    public DeliverySelection deliverySelection(Map<String,Object> owner,long revision,String planHash,String manualHash,boolean confirmed){
        return deliverySelection(owner,revision,planHash,manualHash,confirmed,visualProof(owner));
    }
    private DeliverySelection deliverySelection(Map<String,Object> owner,long revision,String planHash,String manualHash,boolean confirmed,Consumer<JsonNode> verifyVisual){
        owner=withStageProtocol(owner);
        var row=planRow(owner,revision);JsonNode automatic=automaticPlan(owner),plan=checkedPlan(owner,row,planHash,automatic),review=manual.stored(owner,row,plan,automatic,verifyVisual);
        String actual=review==null?null:review.path("review_hash").asText();if(!Objects.equals(actual,manualHash))throw conflict("CLIP_MANUAL_REVIEW_MISMATCH","Supply this revision's exact manual review hash");
        if(confirmed){var rows=jdbc.queryForList("SELECT plan_hash,manual_review_hash FROM clip_plan_confirmation WHERE request_id=? AND revision=?",owner.get("id"),revision);if(rows.size()!=1||!planHash.equals(rows.getFirst().get("plan_hash"))||!Objects.equals(actual,rows.getFirst().get("manual_review_hash")))throw conflict("EXPORT_REQUIRES_CONFIRMATION","Confirm this exact plan and manual review first");}
        Set<String> human=new HashSet<>();if(review!=null)review.path("outputs").forEach(value->human.add(value.path("output_id").asText()));List<JsonNode> selected=new ArrayList<>();
        for(JsonNode output:plan.path("outputs"))if(output.path("enabled").asBoolean()||human.contains(output.path("output_id").asText()))selected.add(output);
        return new DeliverySelection(plan,review,selected);
    }
    public static String manualHash(JsonNode input){return input.has("manual_review_hash")?hash(text(input,"manual_review_hash",64)):null;}
    private Map<String,Object> planRow(Map<String,Object> owner,long revision){var rows=jdbc.queryForList("SELECT * FROM clip_plan_revision WHERE request_id=? AND revision=?",owner.get("id"),revision);if(rows.size()!=1)throw missing("CLIP_PLAN_REVISION_NOT_FOUND");return rows.getFirst();}
    private JsonNode checkedPlan(Map<String,Object> owner,Map<String,Object> row,String expected,JsonNode automatic){if(!expected.equals(row.get("plan_hash")))throw conflict("CLIP_PLAN_HASH_CONFLICT","Plan hash does not match this revision");JsonNode plan=JSON.readTree(String.valueOf(row.get("plan_json")));if(!ClipManualReview.digest(plan).equals(expected))throw conflict("CLIP_PLAN_SOURCE_INVALID","Saved plan failed its canonical hash");return validateReview(plan,owner,automatic);}
    private JsonNode manualAt(Map<String,Object> owner,long revision,Consumer<JsonNode> verifyVisual){var row=planRow(owner,revision);JsonNode automatic=automaticPlan(owner),plan=checkedPlan(owner,row,String.valueOf(row.get("plan_hash")),automatic);return manual.stored(owner,row,plan,automatic,verifyVisual);}
    private List<Long> effectiveConfirmations(Map<String,Object> owner,Consumer<JsonNode> verifyVisual){List<Long> result=new ArrayList<>();for(var row:jdbc.queryForList("SELECT c.revision,c.plan_hash,c.manual_review_hash,r.manual_review_id,r.manual_review_hash AS marker_hash FROM clip_plan_confirmation c JOIN clip_plan_revision r ON r.request_id=c.request_id AND r.revision=c.revision AND r.plan_hash=c.plan_hash WHERE c.request_id=? ORDER BY c.revision",owner.get("id"))){
        if(row.get("manual_review_id")==null&&row.get("marker_hash")==null&&row.get("manual_review_hash")==null){
            if(jdbc.queryForObject("SELECT COUNT(*) FROM clip_plan_manual_review WHERE request_id=? AND revision=?",Integer.class,owner.get("id"),row.get("revision"))==0)result.add(((Number)row.get("revision")).longValue());
        }else if(Objects.equals(row.get("marker_hash"),row.get("manual_review_hash"))){try{JsonNode review=manualAt(owner,((Number)row.get("revision")).longValue(),verifyVisual);if(review!=null&&review.path("review_hash").asText().equals(row.get("manual_review_hash")))result.add(((Number)row.get("revision")).longValue());}catch(JobException invalid){/* Invalid historical proof cannot grant confirmation. */}}
    }return result;}
    /** Revision zero is inserted only when the automatic stage succeeds; public review APIs never replace it. */
    private JsonNode automaticPlan(Map<String,Object> owner){
        var rows=jdbc.queryForList("SELECT plan_hash,plan_json FROM clip_plan_revision WHERE request_id=? AND revision=0",owner.get("id"));
        if(rows.size()!=1)throw conflict("CLIP_PLAN_SOURCE_INVALID","The original automatic plan is unavailable");
        try{
            var row=rows.getFirst();JsonNode plan=JSON.readTree(String.valueOf(row.get("plan_json")));
            if(!sha(canonicalJson(plan)).equals(row.get("plan_hash")))throw new IllegalArgumentException("Automatic plan hash mismatch");
            validate(plan,withStageProtocol(owner),true);return plan;
        }catch(RuntimeException invalid){throw conflict("CLIP_PLAN_SOURCE_INVALID","The original automatic plan failed validation");}
    }
    private JsonNode revision(Map<String,Object> owner,long rev){var rows=jdbc.queryForList("SELECT plan_json FROM clip_plan_revision WHERE request_id=? AND revision=?",String.class,owner.get("id"),rev);if(rows.isEmpty())throw missing("CLIP_PLAN_REVISION_NOT_FOUND");return JSON.readTree(rows.getFirst());}
    private Snapshot snapshot(Map<String,Object> owner){return snapshot(owner,visualProof(owner));}
    private Snapshot snapshot(Map<String,Object> owner,Consumer<JsonNode> verifyVisual){
        var answer=AnswerClipSource.stored(owner);
        String id=String.valueOf(owner.get("id"));long rev=((Number)owner.get("latest_revision")).longValue();
        var stages=jdbc.queryForList("SELECT * FROM job_stage WHERE owner_type='CLIP_REQUEST' AND owner_id=?",id);if(stages.size()!=1)throw conflict("CLIP_STAGE_UNAVAILABLE","Clipping stage is unavailable");var s=stages.getFirst();
        if(ClipVisualReview.POLICY.equals(owner.get("output_policy"))&&ClipVisualReview.STAGE.equals(s.get("stage_type")))
            owner.put(ClipVisualReview.STAGE_PROTOCOL,s.get("required_worker_protocol"));
        if(ClipOutputPolicy.WHOLE_VIDEO.equals(owner.get("output_policy"))){
            if(!"SEGMENT".equals(s.get("stage_type"))||!ClipOutputPolicy.transcriptRoughCutProtocol(((Number)s.get("required_worker_protocol")).intValue()))
                throw conflict("CLIP_STAGE_UNAVAILABLE","Transcript rough-cut stage does not match its frozen protocol");
            owner.put(ClipOutputPolicy.STAGE_PROTOCOL,s.get("required_worker_protocol"));
        }
        var planRows=jdbc.queryForList("SELECT * FROM clip_plan_revision WHERE request_id=? AND revision=?",id,rev);
        JsonNode plan=planRows.isEmpty()?null:JSON.readTree(String.valueOf(planRows.getFirst().get("plan_json")));
        JsonNode review=planRows.isEmpty()?null:manual.stored(owner,planRows.getFirst(),plan,planRows.getFirst().get("manual_review_id")==null?plan:automaticPlan(owner),verifyVisual);
        Stage stage=new Stage(String.valueOf(s.get("id")),String.valueOf(s.get("stage_type")),String.valueOf(s.get("status")),((Number)s.get("attempt")).intValue(),(String)s.get("error_code"),StageDiagnostics.read((String)s.get("diagnostic_json"),(String)s.get("error_code"),((Number)s.get("attempt")).intValue()),TextExecutionPolicy.readProgress(s.get("text_progress_json")));
        return new Snapshot(id,String.valueOf(owner.get("job_id")),String.valueOf(owner.get("video_id")),String.valueOf(owner.get("instruction")),String.valueOf(owner.get("status")),((Number)owner.get("state_version")).longValue(),instant(owner.get("created_at")),instant(owner.get("updated_at")),
            new Budget(((Number)owner.get("max_text_calls")).intValue(),((Number)owner.get("text_calls_reserved")).intValue()),stage,new Source(String.valueOf(owner.get("source_hash")),String.valueOf(owner.get("transcript_hash")),((Number)owner.get("duration_ms")).longValue()),rev,
            planRows.isEmpty()?null:String.valueOf(planRows.getFirst().get("plan_hash")),effectiveConfirmations(owner,verifyVisual),plan,JSON.readTree(String.valueOf(owner.get("source_json"))).path("utterances"),(String)owner.get("resumed_from_request_id"),answer==null?null:answer.source(),review,owner.get("review_model_id")==null?null:ClipIndependentReview.MODE,
            ClipOutputPolicy.wholeVideo(owner.get("output_policy"))?(String)owner.get("output_policy"):null);
    }
    private FrozenSource source(Map<String,Object> job,boolean wholeVideo){
        if(!"REVIEW_READY".equals(job.get("status"))||!"topics".equals(JSON.readTree(String.valueOf(job.get("config_json"))).path("analysis_mode").asText()))throw conflict("CLIP_SOURCE_NOT_READY","A completed topic analysis is required");
        String parent=String.valueOf(job.get("id")),video=String.valueOf(job.get("video_id")),hash=jdbc.queryForObject("SELECT content_hash FROM video_asset WHERE id=?",String.class,video);
        Map<String,Object> asr=completedStage(parent,"ASR"),timeline=completedStage(parent,"TIMELINE");
        var asrIdentity=identity(asr,job,hash);var manifest=artifacts.verifyManifest(String.valueOf(asr.get("manifest_key")),String.valueOf(asr.get("manifest_hash")),asrIdentity);
        var transcript=manifest.artifacts().stream().filter(a->a.kind().equals("transcript")).findFirst().orElseThrow();JsonNode utterances=artifacts.readJsonArtifact(transcript,asrIdentity);
        var timelineIdentity=identity(timeline,job,hash);JsonNode result=artifacts.readAnalysisResult(String.valueOf(timeline.get("manifest_key")),String.valueOf(timeline.get("manifest_hash")),timelineIdentity);
        long duration=number(result,"duration_ms");if(duration<=0||!utterances.isArray()||utterances.isEmpty()||utterances.size()>100000||!utterances.equals(result.path("utterances")))throw conflict("CLIP_SOURCE_INVALID","Frozen ASR and analysis must match");
        Set<String> ids=new HashSet<>();long previous=0;
        for(JsonNode row:utterances){String uid=id(row,"utterance_id");long start=number(row,"start_ms"),end=number(row,"end_ms");text(row,"text",100000);if(!ids.add(uid)||start<previous||end<=start||end>duration)throw conflict("CLIP_SOURCE_INVALID","Invalid source ASR chronology");previous=end;}
        JsonNode config=JSON.readTree(String.valueOf(job.get("config_json")));
        boolean indexed=TranscriptIndex.enabled(config);
        if ((indexed || TranscriptIndex.KIND.equals(result.path("data_kind").asText())) && !TranscriptIndex.matches(result, indexed))
            throw conflict("CLIP_SOURCE_INVALID","Index result must match the original analysis strategy");
        String model=config.path("text_model").asText();
        if(!preferredTextModel.isBlank())model=preferredTextModel;
        if(!model.matches("[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}"))throw bad("INVALID_CLIP_REQUEST","Invalid configured text model");
        return new FrozenSource(video,hash,transcript.key(),transcript.sha256(),duration,utterances,model,
            wholeVideo?RoughCutTopics.freeze(result,utterances,parent,video,((Number)job.get("generation")).intValue()):null,indexed);
    }
    private Map<String,Object> completedStage(String parent,String type){return completedStage(parent,type,true);}
    private Map<String,Object> completedStage(String parent,String type,boolean lock){var rows=jdbc.queryForList("SELECT * FROM job_stage WHERE job_id=? AND owner_type='ANALYSIS' AND stage_type=? AND status='SUCCEEDED'"+(lock?" FOR UPDATE":""),parent,type);if(rows.size()!=1)throw conflict("CLIP_SOURCE_UNAVAILABLE","Completed source artifacts are required");return rows.getFirst();}
    private ArtifactVerifier.ManifestIdentity identity(Map<String,Object> stage,Map<String,Object> job,String hash){return new ArtifactVerifier.ManifestIdentity(String.valueOf(job.get("id")),String.valueOf(job.get("video_id")),((Number)job.get("generation")).intValue(),String.valueOf(stage.get("id")),String.valueOf(stage.get("stage_type")),((Number)stage.get("attempt")).intValue(),String.valueOf(stage.get("run_token")),hash);}
    private ArtifactVerifier.ManifestIdentity identity(StageRow stage,Map<String,Object> job,String hash){return new ArtifactVerifier.ManifestIdentity(stage.jobId(),String.valueOf(job.get("video_id")),((Number)job.get("generation")).intValue(),stage.id(),stage.stageType(),stage.attempt(),stage.runToken(),hash);}
    private Map<String,Object> lockAnalysis(String id){var rows=jdbc.queryForList("SELECT * FROM analysis_job WHERE id=? FOR UPDATE",id);if(rows.isEmpty())throw missing("JOB_NOT_FOUND");return rows.getFirst();}
    private static void requireReady(Map<String,Object> owner){if(!"PLAN_READY".equals(owner.get("status")))throw conflict("CLIP_PLAN_NOT_READY","Wait for the clipping proposal");}
    private static void requireCurrent(Map<String,Object> owner,long rev){if(((Number)owner.get("latest_revision")).longValue()!=rev)throw conflict("CLIP_PLAN_REVISION_CONFLICT","The clipping plan changed; reload before saving");}
    public static String canonicalJson(JsonNode node){return JSON.writeValueAsString(canonical(node));}
    private static Object canonical(JsonNode node){if(node.isObject()){Map<String,Object> result=new TreeMap<>();for(String key:node.propertyNames())result.put(key,canonical(node.path(key)));return result;}if(node.isArray()){List<Object> result=new ArrayList<>();node.forEach(v->result.add(canonical(v)));return result;}if(node.isNull())return null;if(node.isString())return node.stringValue();if(node.isBoolean())return node.booleanValue();if(node.isIntegralNumber())return node.longValue();throw bad("INVALID_CLIP_PLAN","Unexpected number type");}
    public static String sha(String value){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8)));}catch(Exception error){throw new IllegalStateException(error);}}
    public static String uuid(String value){try{String id=UUID.fromString(value).toString();if(!id.equals(value))throw new IllegalArgumentException();return id;}catch(Exception error){throw bad("INVALID_ARGUMENT","Expected a UUID");}}
    private static Instant instant(Object value){return value instanceof Timestamp stamp?stamp.toInstant():((java.time.LocalDateTime)value).toInstant(java.time.ZoneOffset.UTC);}
    private static JobException bad(String code,String message){return new JobException(HttpStatus.BAD_REQUEST,code,message);}
    private static JobException conflict(String code,String message){return new JobException(HttpStatus.CONFLICT,code,message);}
    private static JobException missing(String code){return new JobException(HttpStatus.NOT_FOUND,code,"Requested clipping resource was not found");}
}
