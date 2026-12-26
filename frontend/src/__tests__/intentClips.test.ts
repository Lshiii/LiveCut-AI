import test from 'node:test'
import assert from 'node:assert/strict'
import { reactive } from 'vue'
import type { TextProgress } from '../textProgress.ts'
import { editIntentBoundary, intentCanCancel, intentCanConfirm, intentCanExport, intentCanResume, intentDeliveryOrder, intentOutputValidation, intentPartIds,
  intentPayload, IntentReadScope, IntentResponseError, newestIntentSnapshot, parseIntentSnapshot,
  parseResumedIntentSnapshot, intentResumeReceipt, refreshIntentEvidence, supportsIndependentReview, supportsWholeVideoRoughCut,
  supportsVisualRoughCut, WHOLE_VIDEO_ROUGH_CUT, WHOLE_VIDEO_VISUAL_ROUGH_CUT, type IntentSnapshot } from '../intentClips.ts'
import { clipVisualFrameUrl, type IntentVisualReview } from '../intentVisualReview.ts'
import { intentSaveRecovered } from '../intentSaveRecovery.ts'
import { intentIsActive, intentProgressRouteMissing, intentQueueReasonCopy, parseIntentProgress } from '../intentProgress.ts'

const JOB = '11111111-1111-4111-8111-111111111111'
const REQUEST = '22222222-2222-4222-8222-222222222222'
test('deliveries keep the latest revision first across shuffled polls and order same-version batches by creation time', () => {
  const old = { id: 'old', approved_revision: 1, created_at: '2026-11-21T15:05:06Z' }
  const early = { id: 'z', approved_revision: 2, created_at: '2026-11-21T14:15:16.234110Z' }
  const late = { id: 'a', approved_revision: 2, created_at: '2026-11-21T14:15:16.234962Z' }
  const responses = [[old, late, early], [early, old, late], [late, early, old]]
  for (const response of responses) {
    const receiptOrder = [...response]
    assert.deepEqual(intentDeliveryOrder(response), [late, early, old])
    assert.deepEqual(response, receiptOrder)
  }
})
function snapshot(): IntentSnapshot {
  const utterances = ['u10', 'u2', 'u30', 'u4', 'u50', 'u6'].map((utterance_id, i) => ({ utterance_id,
    start_ms: i * 1000, end_ms: (i + 1) * 1000, text: i === 2 ? '关注一下再继续' : `缓存解释第${i}句` }))
  return { id: REQUEST, job_id: JOB, video_id: '33333333-3333-4333-8333-333333333333', instruction: '原因和方法分别剪出，跳过关注引导',
    status: 'PLAN_READY', state_version: 3, created_at: '2026-10-30T00:00:00Z', updated_at: '2026-10-30T00:00:30Z',
    budget: { max_text_calls: 6, text_calls_reserved: 2 }, stage: { id: '44444444-4444-4444-8444-444444444444', stage_type: 'SEGMENT', status: 'SUCCEEDED', attempt: 1, error_code: null },
    source: { video_sha256: 'a'.repeat(64), transcript_hash: 'b'.repeat(64), duration_ms: 6000 }, revision: 0,
    plan_hash: 'c'.repeat(64), confirmed_revisions: [], utterances,
    plan: { schema_version: '1.0', request_id: REQUEST, job_id: JOB, video_id: '33333333-3333-4333-8333-333333333333',
      source_hash: 'a'.repeat(64), transcript_hash: 'b'.repeat(64), duration_ms: 6000, instruction: '原因和方法分别剪出，跳过关注引导',
      goals: [{ goal_id: 'cause', description: '失效原因' }, { goal_id: 'solution', description: '解决方法' }],
      constraints: { keep_explanation_complete: true, exclude: ['关注引导'] },
      outputs: [{ output_id: 'output-cause', goal_id: 'cause', title: '缓存为何失效', status: 'FOUND', reason: '保留前提和结论', enabled: false,
        parts: [{ start_utterance_id: 'u10', end_utterance_id: 'u2', start_ms: 0, end_ms: 2000 }, { start_utterance_id: 'u4', end_utterance_id: 'u4', start_ms: 3000, end_ms: 4000 }],
        excluded: [{ utterance_id: 'u30', reason: '关注引导' }], evidence_utterance_ids: ['u10', 'u2', 'u4'] },
      { output_id: 'output-solution', goal_id: 'solution', title: '如何解决', status: 'FOUND', reason: '原句说明解决方法', enabled: false,
        parts: [{ start_utterance_id: 'u50', end_utterance_id: 'u6', start_ms: 4000, end_ms: 6000 }], excluded: [], evidence_utterance_ids: ['u50', 'u6'] }],
      provenance: { text_model_id: 'qwen-plus', prompt_version: 'intent-clips-v1', retrieval_mode: 'bm25', index_hash: 'd'.repeat(64) } } }
}

test('clip progress is bound to verified active detail and cannot return plan authority', () => {
  const verified: IntentSnapshot = { ...snapshot(), status: 'QUEUED', state_version: 1, plan: null, plan_hash: null,
    budget: { max_text_calls: 6, text_calls_reserved: 0 }, stage: { ...snapshot().stage, status: 'READY', attempt: 0 } }
  const { id, job_id, video_id } = verified
  const raw = { id, job_id, video_id, status: 'RUNNING', state_version: 4,
    budget: { max_text_calls: 6, text_calls_reserved: 2 }, stage: { ...verified.stage, status: 'RETRY_WAIT', attempt: 1,
      text_progress: { state: 'RETRY_WAIT', attempt_number: 1, max_attempts: 3, timeout_seconds: 90, elapsed_seconds: 1,
        retry_in_seconds: 2, provider: 'primary', model_id: 'deepseek-flash', raw_key: 'private' } } }
  const parsed = parseIntentProgress(raw, verified)
  assert.equal(parsed.stage.text_progress?.state, 'RETRY_WAIT')
  assert.equal(parsed.budget.text_calls_reserved, 2)
  assert.equal(intentIsActive(parsed), true)
  assert.equal(JSON.stringify(parsed).includes('private'), false)
  assert.ok(verified.utterances.length)
  assert.equal(verified.status, 'QUEUED')
  for (const other of [
    { ...raw, id: job_id }, { ...raw, job_id: id }, { ...raw, video_id: id },
    { ...raw, state_version: 3 }, { ...raw, budget: { ...raw.budget, text_calls_reserved: 1 } },
    { ...raw, plan: snapshot().plan }, { ...raw, stage: { ...raw.stage, id, attempt: 2 } },
    { ...raw, stage: { ...raw.stage, attempt: 0 } }, { ...raw, status: 'PLAN_READY' },
  ]) assert.throws(() => parseIntentProgress(other, verified, parsed), IntentResponseError)
  const ready = parseIntentProgress({ ...raw, status: 'PLAN_READY', state_version: 5,
    stage: { ...raw.stage, status: 'SUCCEEDED', text_progress: null } }, verified, parsed)
  assert.equal(intentIsActive(ready), false)
  assert.equal(Object.hasOwn(ready, 'plan'), false)
  assert.equal(Object.hasOwn(ready, 'confirmed_revisions'), false)
  assert.throws(() => parseIntentProgress(raw, snapshot()), IntentResponseError)
})

test('only an actual missing progress route allows legacy detail polling', () => {
  for (const code of ['HTTP_404', 'RESOURCE_NOT_FOUND']) assert.equal(intentProgressRouteMissing({ status: 404, code }), true)
  for (const failure of [{ status: 404, code: 'CLIP_REQUEST_NOT_FOUND' }, { status: 500, code: 'RESOURCE_NOT_FOUND' },
    { code: 'HTTP_404' }, new Error('NETWORK_UNAVAILABLE')]) assert.equal(intentProgressRouteMissing(failure), false)
})

test('clip queue reasons can change at the same version and only describe a ready stage', () => {
  const full = snapshot()
  const verified: IntentSnapshot = { ...full, status: 'RUNNING', state_version: 5, plan: null, plan_hash: null,
    stage: { ...full.stage, status: 'READY' } }
  const { id, job_id, video_id, status, state_version, budget, stage } = verified
  const raw = { id, job_id, video_id, status, state_version, budget, stage }
  let previous = parseIntentProgress(raw, verified)
  assert.equal(previous.queue_reason, undefined)
  for (const reason of Object.keys(intentQueueReasonCopy)) {
    previous = parseIntentProgress({ ...raw, queue_reason: reason }, verified, previous)
    assert.equal(previous.queue_reason, reason)
  }
  const priorTextProgress: TextProgress = { state: 'REQUESTING', attempt_number: 1, max_attempts: 3,
    provider: 'primary', model_id: 'deepseek-flash', timeout_seconds: 90, elapsed_seconds: 8, retry_in_seconds: 0 }
  const staleEvent = { ...raw, stage: { ...stage, text_progress: priorTextProgress } }
  assert.equal(parseIntentProgress(staleEvent, verified, previous).stage.text_progress, undefined)
  assert.equal(parseIntentProgress({ ...raw, queue_reason: 'PRIVATE_WORKER_DETAILS' }, verified, previous).queue_reason, undefined)
  assert.equal(parseIntentProgress({ ...raw, queue_reason: '__proto__' }, verified, previous).queue_reason, undefined)
  for (const stageStatus of ['RUNNING', 'RETRY_WAIT']) {
    const next = parseIntentProgress({ ...raw, state_version: 6, queue_reason: 'BUSY',
      stage: { ...stage, status: stageStatus } }, verified, previous)
    assert.equal(next.queue_reason, undefined)
  }
})

test('a two-goal plan retains disjoint parts and maps non-lexicographic source IDs in source order', () => {
  const value = parseIntentSnapshot(snapshot(), JOB, REQUEST)
  assert.equal(value.plan?.outputs.length, 2)
  assert.deepEqual(intentPartIds(value.plan!.outputs[0]!.parts[0]!, value.utterances), ['u10', 'u2'])
  assert.equal(intentOutputValidation(value.plan!.outputs, value.utterances, 6000, value.plan!.goals), '')
})
test('a montage keeps one output with ordered source ranges and accepts only ordinary retrieval modes', () => {
  const value = snapshot(), plan = value.plan!
  plan.provenance.prompt_version = 'montage-clips-v1'
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
  plan.goals.pop()
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
  plan.outputs.pop()
  for (const retrieval of ['bm25', 'bm25_dense_rrf']) {
    plan.provenance.retrieval_mode = retrieval
    assert.deepEqual(parseIntentSnapshot(value, JOB).plan?.outputs[0]?.parts, plan.outputs[0]?.parts)
  }
  plan.provenance.retrieval_mode = 'anchor_context'
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
})
test('whole-video rough cuts bind one source-grounded output and preserve the original duration limit', () => {
  const value = snapshot(), plan = value.plan!
  value.output_policy = WHOLE_VIDEO_ROUGH_CUT
  value.source.duration_ms = plan.duration_ms = 7200000
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-clips-v1'
  plan.constraints.max_duration_ms = 3000
  assert.equal(parseIntentSnapshot(value, JOB).plan?.constraints.max_duration_ms, 3000)
  for (const alter of [
    (bad: IntentSnapshot) => { delete bad.output_policy },
    (bad: IntentSnapshot) => { bad.review_mode = 'independent_v1' },
    (bad: IntentSnapshot) => { bad.budget = { max_text_calls: 1, text_calls_reserved: 1 } },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'montage-clips-v1' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-clips-v9' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-visual-v2' },
    (bad: IntentSnapshot) => { bad.plan!.goals.push(snapshot().plan!.goals[1]!); bad.plan!.outputs.push(snapshot().plan!.outputs[1]!) },
    (bad: IntentSnapshot) => { bad.plan!.constraints.max_duration_ms = 2999 },
    (bad: IntentSnapshot) => { bad.plan!.constraints.max_duration_ms = 1800001 },
    (bad: IntentSnapshot) => { bad.source.video_sha256 = 'f'.repeat(64) },
    (bad: IntentSnapshot) => { bad.source.transcript_hash = 'f'.repeat(64) },
  ]) {
    const forged = structuredClone(value); alter(forged)
    assert.throws(() => parseIntentSnapshot(forged, JOB), IntentResponseError)
  }
  const edited = structuredClone(value)
  edited.revision = 1; edited.state_version++; edited.plan_hash = 'e'.repeat(64)
  edited.plan!.outputs[0]!.parts.push({ start_utterance_id: 'u50', end_utterance_id: 'u6', start_ms: 4000, end_ms: 6000 })
  assert.equal(newestIntentSnapshot(parseIntentSnapshot(value, JOB), parseIntentSnapshot(edited, JOB)).revision, 1)
  edited.plan!.constraints.max_duration_ms = 4000
  assert.throws(() => newestIntentSnapshot(parseIntentSnapshot(value, JOB), parseIntentSnapshot(edited, JOB)), IntentResponseError)

  const legacy = snapshot()
  assert.equal(parseIntentSnapshot({ ...legacy, output_policy: null }, JOB).output_policy, undefined)
  legacy.plan!.constraints.max_duration_ms = 3000
  assert.throws(() => parseIntentSnapshot(legacy, JOB), IntentResponseError)
  assert.equal(supportsWholeVideoRoughCut({ whole_video_rough_cut_supported: true, worker_protocol: 10 }), true)
  assert.equal(supportsWholeVideoRoughCut({ whole_video_rough_cut_supported: true, worker_protocol: 9 }), false)
  assert.equal(supportsWholeVideoRoughCut({ whole_video_rough_cut_supported: true, worker_protocol: 10, extra: true }), false)
})
test('whole-video rough-cut provenance remains readable across versions and bound to the original policy', () => {
  const legacy = snapshot(), plan = legacy.plan!
  legacy.output_policy = WHOLE_VIDEO_ROUGH_CUT
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-clips-v1'
  const parsedLegacy = parseIntentSnapshot(legacy, JOB)
  for (const version of ['rough-cut-clips-v2', 'rough-cut-clips-v3', 'rough-cut-clips-v4', 'rough-cut-clips-v5', 'rough-cut-clips-v6', 'rough-cut-clips-v7', 'rough-cut-clips-v8']) {
    const current = structuredClone(legacy)
    current.plan!.provenance.prompt_version = version
    const parsed = parseIntentSnapshot(current, JOB)
    assert.equal(parsed.plan?.provenance.prompt_version, version)
    assert.throws(() => newestIntentSnapshot(parsedLegacy, parsed), IntentResponseError)
    delete current.output_policy
    assert.throws(() => parseIntentSnapshot(current, JOB), IntentResponseError)
    current.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT
    current.stage.stage_type = 'VISUAL_ROUGH_CUT'
    current.budget.max_text_calls = 3
    assert.throws(() => parseIntentSnapshot(current, JOB), IntentResponseError)
  }
})
test('visual duration prompts preserve the cap, the visual report and the original prompt version', () => {
  const value = snapshot(), plan = value.plan!
  value.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT
  value.stage.stage_type = 'VISUAL_ROUGH_CUT'
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-visual-v2'
  plan.provenance.visual_review = { status: 'SKIPPED', question: null, summary: null, candidate: null, frames: [] }
  plan.constraints.max_duration_ms = 3000
  const current = parseIntentSnapshot(value, JOB)
  assert.equal(current.plan?.provenance.prompt_version, 'rough-cut-visual-v2')
  const legacy = structuredClone(value)
  legacy.plan!.provenance.prompt_version = 'rough-cut-visual-v1'
  assert.throws(() => newestIntentSnapshot(parseIntentSnapshot(legacy, JOB), current), IntentResponseError)
  for (const alter of [
    (bad: IntentSnapshot) => { bad.plan!.constraints.max_duration_ms = 2999 },
    (bad: IntentSnapshot) => { delete bad.plan!.provenance.visual_review },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-visual-v3' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-clips-v5' },
  ]) {
    const forged = structuredClone(value); alter(forged)
    assert.throws(() => parseIntentSnapshot(forged, JOB), IntentResponseError)
  }
})
test('visual rough-cut evidence is tied to the original visual stage, exact source PTS and immutable report', () => {
  const value = snapshot(), plan = value.plan!
  value.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT
  value.stage.stage_type = 'VISUAL_ROUGH_CUT'
  value.source.duration_ms = plan.duration_ms = 7000
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-visual-v1'
  const frames = [{
    frame_id: 'f0001', requested_ms: 4200, timestamp_ms: 4200, source_pts: 42000,
    source_time_base: '1/10000', sha256: 'a'.repeat(64), bytes: 2000, width: 320, height: 180,
  }, {
    frame_id: 'f0002', requested_ms: 5000, timestamp_ms: 6000, source_pts: 59996,
    source_time_base: '1/10000', sha256: 'b'.repeat(64), bytes: 1900, width: 320, height: 180,
  }]
  const report: IntentVisualReview = { status: 'SUPPORTED', question: '有示意图吗？', summary: '第一帧展示命中分支。',
    candidate: { start_ms: 4000, end_ms: 6000 }, frames }
  plan.provenance.visual_review = report
  const parsed = parseIntentSnapshot(value, JOB)
  assert.deepEqual(parsed.plan?.provenance.visual_review, report, 'sampled candidate need not be in retained parts')
  assert.equal(clipVisualFrameUrl(parsed.id, frames[0]!.frame_id), `/api/clip-requests/${REQUEST}/visual-frames/f0001`)
  for (const id of ['../../image.jpg', 'f9999']) assert.throws(() => clipVisualFrameUrl(parsed.id, id))
  for (const alter of [
    (bad: IntentSnapshot) => { bad.stage.stage_type = 'SEGMENT' },
    (bad: IntentSnapshot) => { bad.output_policy = WHOLE_VIDEO_ROUGH_CUT },
    (bad: IntentSnapshot) => { bad.budget.max_text_calls = 2 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-clips-v1' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.prompt_version = 'rough-cut-clips-v4' },
    (bad: IntentSnapshot) => { delete bad.plan!.provenance.visual_review },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.frames[1]!.source_pts = 60000 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.frames[1]!.frame_id = 'f0001' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.frames.pop() },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.candidate!.start_ms = 4001 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.status = 'MISMATCH' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.question = '𠮷'.repeat(151) },
    (bad: IntentSnapshot) => { Object.assign(bad.plan!.provenance.visual_review!, { extra: 'untrusted' }) },
  ]) {
    const forged = structuredClone(value); alter(forged)
    assert.throws(() => parseIntentSnapshot(forged, JOB), IntentResponseError)
  }

  const revised = structuredClone(value)
  revised.revision = 1; revised.state_version++; revised.plan_hash = 'e'.repeat(64)
  assert.equal(newestIntentSnapshot(parsed, parseIntentSnapshot(revised, JOB)).revision, 1)
  revised.plan!.provenance.visual_review!.summary = '服务端试图重写初稿证据。'
  assert.throws(() => newestIntentSnapshot(parsed, parseIntentSnapshot(revised, JOB)), IntentResponseError)
  plan.provenance.visual_review = { status: 'SKIPPED', question: null, summary: null, candidate: null, frames: [] }
  assert.equal(parseIntentSnapshot(value, JOB).plan?.provenance.visual_review?.status, 'SKIPPED')
  plan.provenance.visual_review = { ...report, status: 'UNAVAILABLE', frames: [] }
  plan.outputs[0]!.status = 'NEEDS_REVIEW'
  assert.equal(parseIntentSnapshot(value, JOB).plan?.provenance.visual_review?.status, 'UNAVAILABLE')
  plan.provenance.visual_review.frames = frames
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)

  assert.equal(supportsVisualRoughCut({ visual_rough_cut_supported: true, worker_protocol: 11 }), true)
  assert.equal(supportsVisualRoughCut({ visual_rough_cut_supported: false, worker_protocol: 11 }), false)
  assert.equal(supportsVisualRoughCut({ visual_rough_cut_supported: false, worker_protocol: 11 }, true), true)
  assert.equal(supportsVisualRoughCut({ visual_rough_cut_supported: true, worker_protocol: 10 }, true), false)
})

test('one long-cue observation can sit inside an initial retained clip without becoming a cut boundary', () => {
  const value = snapshot(), plan = value.plan!
  value.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT
  value.stage.stage_type = 'VISUAL_ROUGH_CUT'
  value.source.duration_ms = plan.duration_ms = 25000
  value.utterances[4]!.end_ms = value.utterances[5]!.start_ms = 24000
  value.utterances[5]!.end_ms = 25000
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-visual-v1'
  const output = plan.outputs[0]!
  const originalOutput = structuredClone(output)
  output.parts = [{ start_utterance_id: 'u4', end_utterance_id: 'u50', start_ms: 3000, end_ms: 24000 }]
  output.evidence_utterance_ids = ['u4', 'u50']
  const frames = (times: number[], first = 1) => times.map((ms, index) => ({ frame_id: `f000${first + index}`,
    requested_ms: ms - 5, timestamp_ms: ms, source_pts: ms, source_time_base: '1/1000', sha256: 'a'.repeat(64), bytes: 600, width: 320, height: 180 }))
  const review: IntentVisualReview = { status: 'SUPPORTED', question: '显示了示例吗？', summary: '画面显示示例。',
    candidate: { start_ms: 8200, end_ms: 13000 }, frames: frames([8300, 12800]) }
  plan.provenance.visual_review = review
  const parsed = parseIntentSnapshot(value, JOB)
  assert.deepEqual(parsed.plan?.provenance.visual_review, review)
  assert.deepEqual(parsed.plan?.outputs[0]?.parts, output.parts)

  const revised = structuredClone(value)
  revised.revision = 1; revised.state_version++; revised.plan_hash = 'e'.repeat(64)
  revised.plan!.outputs[0] = originalOutput
  const edited = parseIntentSnapshot(revised, JOB)
  assert.equal(newestIntentSnapshot(parsed, edited).revision, 1)
  assert.equal(intentSaveRecovered(parsed, edited, edited.plan!.outputs, 0), true)
  revised.plan!.provenance.visual_review!.summary = '历史截图已改写。'
  assert.throws(() => newestIntentSnapshot(parsed, parseIntentSnapshot(revised, JOB)), IntentResponseError)

  const outside = structuredClone(value)
  outside.plan!.outputs[0] = originalOutput
  assert.throws(() => parseIntentSnapshot(outside, JOB), IntentResponseError)
  outside.plan!.outputs[0]!.status = 'NEEDS_REVIEW'
  outside.plan!.provenance.visual_review = { ...review, status: 'UNAVAILABLE', frames: [] }
  assert.equal(parseIntentSnapshot(outside, JOB).plan?.provenance.visual_review?.status, 'UNAVAILABLE')

  for (const alter of [
    (bad: IntentSnapshot) => { bad.plan!.outputs[0]!.parts[0]!.end_ms = 13000 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review = { ...review, candidate: { start_ms: 3999, end_ms: 6000 }, frames: frames([4200, 4900]) } },
    (bad: IntentSnapshot) => {
      bad.utterances[4]!.end_ms = bad.utterances[5]!.start_ms = bad.plan!.outputs[0]!.parts[0]!.end_ms = 19000
    },
    (bad: IntentSnapshot) => {
      bad.plan!.provenance.visual_comparison = { primary: review, selected: 'PRIMARY',
        alternative: { ...review, status: 'MISMATCH', candidate: { start_ms: 0, end_ms: 2000 }, frames: frames([500, 1800], 3) } }
    },
  ]) {
    const forged = structuredClone(value); alter(forged)
    assert.throws(() => parseIntentSnapshot(forged, JOB), IntentResponseError)
  }
})

test('compared visual evidence binds both candidates and the selected report to the original snapshot', () => {
  const value = snapshot(), plan = value.plan!
  value.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT
  value.stage.stage_type = 'VISUAL_ROUGH_CUT'
  plan.goals.pop(); plan.outputs.pop()
  plan.provenance.prompt_version = 'rough-cut-visual-v1'
  const question = '是否有第二次颜色变化？'
  const frames = (milliseconds: number[], first: number) => milliseconds.map((ms, index) => ({
    frame_id: `f000${first + index}`, requested_ms: ms - 10, timestamp_ms: ms, source_pts: ms,
    source_time_base: '1/1000', sha256: 'a'.repeat(64), bytes: 2000, width: 320, height: 180,
  }))
  const { provenance } = plan
  provenance.visual_comparison = {
    primary: { status: 'MISMATCH', question, summary: '仅看到第一次变化。', candidate: { start_ms: 4000, end_ms: 6000 }, frames: frames([4200, 5500], 1) },
    alternative: { status: 'SUPPORTED', question, summary: '画面发生第二次变化。', candidate: { start_ms: 0, end_ms: 2000 }, frames: frames([200, 1500], 3) },
    selected: 'ALTERNATIVE',
  }
  const alternative = provenance.visual_comparison.alternative
  provenance.visual_review = { frames: alternative.frames.map(frame => ({ ...frame })), candidate: { end_ms: 2000, start_ms: 0 },
    summary: alternative.summary, question, status: 'SUPPORTED' }
  const parsed = parseIntentSnapshot(value, JOB)
  assert.deepEqual(parsed.plan?.provenance.visual_comparison, provenance.visual_comparison)
  for (const alter of [
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.selected = 'PRIMARY' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_review!.summary = '被替换的优先结论' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.question = '另一条问题' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.candidate.start_ms = 1000 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.candidate.start_ms = 3999 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.frames.pop() },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.frames[0]!.frame_id = 'f0003' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.visual_comparison!.primary.frames[1]!.source_pts = 6000 },
    (bad: IntentSnapshot) => { Object.assign(bad.plan!.provenance.visual_comparison!, { extra: true }) },
    (bad: IntentSnapshot) => { Object.assign(bad.plan!.provenance.visual_comparison!.primary, { status: 'UNAVAILABLE', frames: [] }) },
    (bad: IntentSnapshot) => { delete bad.plan!.provenance.visual_comparison },
  ]) {
    const forged = structuredClone(value); alter(forged)
    assert.throws(() => parseIntentSnapshot(forged, JOB), IntentResponseError)
  }
  const ordinary = snapshot()
  ordinary.plan!.provenance.visual_comparison = provenance.visual_comparison
  assert.throws(() => parseIntentSnapshot(ordinary, JOB), IntentResponseError)

  const revised = structuredClone(value)
  revised.revision = 1; revised.state_version++; revised.plan_hash = 'e'.repeat(64)
  const revisedSnapshot = parseIntentSnapshot(revised, JOB)
  assert.equal(newestIntentSnapshot(parsed, revisedSnapshot).revision, 1)
  assert.equal(intentSaveRecovered(parsed, revisedSnapshot, plan.outputs, 0), true)
  revised.plan!.provenance.visual_comparison!.primary.summary = '被替换的对照结论。'
  const changed = parseIntentSnapshot(revised, JOB)
  assert.throws(() => newestIntentSnapshot(parsed, changed), IntentResponseError)
  assert.equal(intentSaveRecovered(parsed, changed, plan.outputs, 0), false)

  provenance.visual_comparison.primary = { ...provenance.visual_comparison.primary, status: 'UNAVAILABLE', frames: [] }
  provenance.visual_comparison.alternative = { ...alternative, status: 'UNAVAILABLE', frames: [] }
  provenance.visual_comparison.selected = 'PRIMARY'
  provenance.visual_review = provenance.visual_comparison.primary
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError, 'an unavailable check cannot automatically pass')
  plan.outputs[0]!.status = 'NEEDS_REVIEW'
  assert.equal(parseIntentSnapshot(value, JOB).plan?.provenance.visual_review?.status, 'UNAVAILABLE')
})

test('independent review binds every verdict to one candidate and to real source utterances', () => {
  const value = snapshot()
  value.review_mode = 'independent_v1'
  value.plan!.outputs[1]!.status = 'NEEDS_REVIEW'
  value.plan!.provenance.independent_review = { model_id: 'deepseek-review', verdicts: [
    { output_id: 'output-cause', status: 'SUPPORTED', reason: '原句完整解释原因。', evidence_utterance_ids: ['u2'] },
    { output_id: 'output-solution', status: 'DISPUTED', reason: '原句没有说明适用条件。', evidence_utterance_ids: ['u4'] },
  ] }
  assert.deepEqual(parseIntentSnapshot(value, JOB), { ...value, source_answer: null })
  for (const alter of [
    (bad: IntentSnapshot) => { delete bad.review_mode },
    (bad: IntentSnapshot) => { delete bad.plan!.provenance.independent_review },
    (bad: IntentSnapshot) => { bad.budget.max_text_calls = 2 },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.model_id = bad.plan!.provenance.text_model_id.toUpperCase() },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[1]!.output_id = 'output-cause' },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[0]!.evidence_utterance_ids = [] },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[0]!.evidence_utterance_ids = ['u50'] },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[1]!.evidence_utterance_ids = [] },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[1]!.evidence_utterance_ids = ['made-up'] },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[1]!.evidence_utterance_ids = ['u4', 'u2'] },
    (bad: IntentSnapshot) => { bad.plan!.provenance.independent_review!.verdicts[1]!.status = 'UNCHECKED' },
    (bad: IntentSnapshot) => { bad.plan!.outputs[1]!.status = 'FOUND' },
  ]) {
    const invalid = structuredClone(value); alter(invalid)
    assert.throws(() => parseIntentSnapshot(invalid, JOB), IntentResponseError)
  }
  const changed = structuredClone(value)
  changed.revision++; changed.state_version++; changed.plan_hash = 'e'.repeat(64)
  assert.equal(newestIntentSnapshot(value, changed), changed)
  changed.plan!.provenance.independent_review!.verdicts[1]!.reason = '改写最初结论'
  assert.throws(() => newestIntentSnapshot(value, changed), IntentResponseError)
  assert.equal(supportsIndependentReview({ independent_review_supported: true, worker_protocol: 9 }), true)
  assert.equal(supportsIndependentReview({ independent_review_supported: true, worker_protocol: 7 }), false)
  assert.equal(supportsIndependentReview({ independent_review_supported: false, worker_protocol: 9 }), false)
})
test('optional recovery metadata preserves clip plan and dirty-draft identity even when malformed', () => {
  const value = snapshot()
  const progress: TextProgress = { state: 'RETRY_WAIT', attempt_number: 2, max_attempts: 3, provider: 'primary',
    model_id: 'deepseek-flash', timeout_seconds: 90, elapsed_seconds: 95, retry_in_seconds: 2 }
  value.stage.text_progress = progress
  assert.deepEqual(parseIntentSnapshot(value, JOB).stage.text_progress, progress)
  const malformed = { ...value, stage: { ...value.stage, text_progress: { ...progress, timeout_seconds: -1 } } }
  const accepted = parseIntentSnapshot(malformed, JOB)
  assert.equal(accepted.stage.text_progress, undefined)
  assert.deepEqual(accepted.plan, value.plan)
  assert.equal(accepted.plan_hash, value.plan_hash)
  assert.deepEqual(value.stage.text_progress, progress)
})
test('request, video and immutable evidence identities must match the selected source', () => {
  assert.throws(() => parseIntentSnapshot(snapshot(), '55555555-5555-4555-8555-555555555555'), IntentResponseError)
  assert.throws(() => parseIntentSnapshot(snapshot(), JOB, '55555555-5555-4555-8555-555555555555'), IntentResponseError)
  for (const field of ['request_id', 'video_id', 'source_hash', 'transcript_hash'] as const) {
    const value = snapshot(); value.plan![field] = 'invalid'
    assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
  }
})
test('unknown, reversed or overlapping source intervals cannot become exportable', () => {
  for (const change of [
    (v: IntentSnapshot) => { v.plan!.outputs[0]!.parts[0]!.start_utterance_id = 'missing' },
    (v: IntentSnapshot) => { v.plan!.outputs[0]!.parts[0]!.start_utterance_id = 'u4' },
    (v: IntentSnapshot) => { v.plan!.outputs[0]!.parts[1] = { start_utterance_id: 'u2', end_utterance_id: 'u4', start_ms: 1000, end_ms: 4000 } },
  ]) { const value = snapshot(); change(value); assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError) }
})
test('valid source bounds alone are insufficient when times do not match referenced original sentences', () => {
  const value = snapshot(); value.plan!.outputs[0]!.parts[0]!.end_ms = 1999
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
})
test('excluded advertising and supporting evidence must not leak across retained source parts', () => {
  const conflict = snapshot(); conflict.plan!.outputs[0]!.parts[0]!.end_utterance_id = 'u30'; conflict.plan!.outputs[0]!.parts[0]!.end_ms = 3000
  assert.throws(() => parseIntentSnapshot(conflict, JOB), IntentResponseError)
  const outside = snapshot(); outside.plan!.outputs[0]!.evidence_utterance_ids.push('u50')
  assert.throws(() => parseIntentSnapshot(outside, JOB), IntentResponseError)
})
test('a missing or unresolved goal is visible but cannot be enabled or silently omitted', () => {
  const value = snapshot(); const output = value.plan!.outputs[1]!
  output.status = 'NOT_FOUND'; output.parts = []; output.evidence_utterance_ids = []
  assert.equal(parseIntentSnapshot(value, JOB).plan!.outputs[1]!.status, 'NOT_FOUND')
  output.enabled = true
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
  output.enabled = false; output.status = 'NEEDS_REVIEW'
  assert.equal(parseIntentSnapshot(value, JOB).plan!.outputs[1]!.status, 'NEEDS_REVIEW')
  value.plan!.outputs.pop()
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
})
test('shared explanatory context between different outputs is allowed while each output remains non-overlapping', () => {
  const value = snapshot(); value.plan!.outputs[1]!.parts = [{ ...value.plan!.outputs[0]!.parts[0]! }]
  value.plan!.outputs[1]!.evidence_utterance_ids = ['u10', 'u2']
  assert.equal(parseIntentSnapshot(value, JOB).plan!.outputs.length, 2)
})
test('queued snapshots can have no plan but a ready or confirmed result cannot masquerade as empty', () => {
  const value = snapshot(); value.plan = null; value.plan_hash = null; value.status = 'QUEUED'; value.stage.status = 'READY'
  assert.equal(parseIntentSnapshot(value, JOB).plan, null)
  value.status = 'PLAN_READY'
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
  value.status = 'QUEUED'; value.confirmed_revisions = [0]
  assert.throws(() => parseIntentSnapshot(value, JOB), IntentResponseError)
})
test('invalid accounting and duplicate original utterances are rejected before editing', () => {
  const accounting = snapshot(); accounting.budget.text_calls_reserved = 7
  assert.throws(() => parseIntentSnapshot(accounting, JOB), IntentResponseError)
  const duplicate = snapshot(); duplicate.utterances[1]!.utterance_id = 'u10'
  assert.throws(() => parseIntentSnapshot(duplicate, JOB), IntentResponseError)
})
test('editing a boundary derives source times and preserves an invalid ID draft for correction', () => {
  const value = snapshot(), output = value.plan!.outputs[0]!
  editIntentBoundary(output, 0, 'end_utterance_id', 'u30', value.utterances)
  assert.equal(output.parts[0]!.end_ms, 3000)
  assert.match(intentOutputValidation(value.plan!.outputs, value.utterances, 6000), /排除语句/)
  editIntentBoundary(output, 0, 'start_utterance_id', 'typing', value.utterances)
  assert.equal(output.parts[0]!.start_utterance_id, 'typing')
  assert.equal(output.parts[0]!.start_ms, -1)
  assert.notEqual(intentOutputValidation(value.plan!.outputs, value.utterances, 6000), '')
})
test('removing one source part also removes its old evidence but keeps the other part', () => {
  const value = snapshot(), output = value.plan!.outputs[0]!
  output.parts.splice(0, 1); refreshIntentEvidence(output, value.utterances)
  assert.deepEqual(output.evidence_utterance_ids, ['u4'])
  assert.equal(intentOutputValidation(value.plan!.outputs, value.utterances, 6000), '')
})
test('save payload works for reactive drafts and does not round-trip undeclared private fields', () => {
  const value = snapshot(); const draft = reactive(value.plan!.outputs)
  Object.assign(draft[0]!, { unexpected_private: 'never-submit' })
  const payload = intentPayload(draft)
  assert.equal('unexpected_private' in payload.outputs[0]!, false)
  payload.outputs[0]!.parts[0]!.end_ms = 9
  assert.equal(draft[0]!.parts[0]!.end_ms, 2000)
})
test('late snapshots cannot regress revisions, confirmed history or request state', () => {
  const known = snapshot(); known.state_version = 6; known.revision = 2; known.confirmed_revisions = [1, 2]
  assert.equal(newestIntentSnapshot(known, snapshot()), known)
  const wrongHistory = snapshot(); wrongHistory.state_version = 7; wrongHistory.revision = 3
  assert.equal(newestIntentSnapshot(known, wrongHistory), known)
  const wrongSource = snapshot(); wrongSource.source.video_sha256 = 'f'.repeat(64)
  assert.throws(() => newestIntentSnapshot(known, wrongSource), IntentResponseError)
})
test('polling a pending revision zero accepts its first plan and keeps the published hash immutable', () => {
  const ready = parseIntentSnapshot(snapshot(), JOB, REQUEST)
  for (const status of ['QUEUED', 'RUNNING'] as const) {
    const pending = parseIntentSnapshot({ ...ready, status, state_version: ready.state_version - 1,
      plan: null, plan_hash: null, utterances: [], stage: { ...ready.stage, status: status === 'QUEUED' ? 'READY' : 'RUNNING' } }, JOB, REQUEST)
    assert.equal(newestIntentSnapshot(pending, ready), ready)
    assert.equal(newestIntentSnapshot(ready, pending), ready)
    assert.equal(newestIntentSnapshot(pending, { ...ready, state_version: pending.state_version }), pending)
    assert.throws(() => newestIntentSnapshot({ ...pending, status: 'CANCELLED' }, ready), IntentResponseError)
  }
  assert.throws(() => newestIntentSnapshot(ready, { ...ready, state_version: ready.state_version + 1, plan_hash: 'e'.repeat(64) }), IntentResponseError)
})
test('confirmation requires saved selection, while export additionally requires that exact confirmed revision', () => {
  const value = snapshot(), outputs = value.plan!.outputs
  assert.equal(intentCanConfirm(value, outputs, false, false), false)
  outputs[0]!.enabled = true
  assert.equal(intentCanConfirm(value, outputs, false, false), true)
  assert.equal(intentCanConfirm(value, outputs, true, false), false)
  assert.equal(intentCanConfirm(value, outputs, false, true), false)
  assert.equal(intentCanExport(value, false, false), false)
  value.confirmed_revisions = [0]
  assert.equal(intentCanExport(value, false, false), true)
  assert.equal(intentCanExport(value, true, false), false)
  value.revision = 1
  assert.equal(intentCanExport(value, false, false), false)
})
test('selection changes invalidate late GET responses even when the same request is revisited', () => {
  const scope = new IntentReadScope(), oldA = scope.begin()
  scope.invalidate(); const requestB = scope.begin()
  scope.invalidate(); const newA = scope.begin()
  assert.equal(oldA.current(), false); assert.equal(oldA.signal.aborted, true)
  assert.equal(requestB.current(), false); assert.equal(newA.current(), true)
  newA.release(); scope.dispose(); assert.equal(newA.current(), false)
  const afterUnmount = scope.begin(); assert.equal(afterUnmount.current(), false); assert.equal(afterUnmount.signal.aborted, true)
})

function failedSnapshot(): IntentSnapshot {
  const value = snapshot()
  value.plan = null; value.plan_hash = null; value.status = 'FAILED'; value.confirmed_revisions = []
  value.stage.status = 'FAILED'; value.stage.error_code = 'TEXT_RETRIES_EXHAUSTED'
  return value
}
function continuedSnapshot(source: IntentSnapshot): IntentSnapshot {
  return { ...source, id: '55555555-5555-4555-8555-555555555555', resumed_from_request_id: source.id,
    status: 'QUEUED', state_version: 0, budget: { max_text_calls: 6, text_calls_reserved: 0 },
    stage: { id: '66666666-6666-4666-8666-666666666666', stage_type: 'SEGMENT', status: 'READY', attempt: 0, error_code: null } }
}

test('continued request ancestry is optional for old snapshots but must be a distinct valid request ID', () => {
  const source = failedSnapshot(), next = continuedSnapshot(source)
  assert.equal(parseIntentSnapshot(source, JOB).resumed_from_request_id, undefined)
  assert.equal(parseIntentSnapshot({ ...source, resumed_from_request_id: null }, JOB).resumed_from_request_id, undefined)
  assert.equal(parseIntentSnapshot(next, JOB).resumed_from_request_id, source.id)
  for (const value of [next.id, '', 12, 'https://unexpected.example/private']) {
    assert.throws(() => parseIntentSnapshot({ ...next, resumed_from_request_id: value }, JOB), IntentResponseError)
  }
})

test('cancel and continue actions protect terminal results, pending operations and unsaved input', () => {
  for (const status of ['QUEUED', 'RUNNING', 'PLAN_READY', 'FAILED', 'CANCELLED'] as const) {
    const value = failedSnapshot(); value.status = status
    assert.equal(intentCanCancel(value, false, false), status === 'QUEUED' || status === 'RUNNING')
    assert.equal(intentCanResume(value, false, false), status === 'FAILED' || status === 'CANCELLED')
    assert.equal(intentCanCancel(value, true, false), false)
    assert.equal(intentCanCancel(value, false, true), false)
    assert.equal(intentCanResume(value, true, false), false)
    assert.equal(intentCanResume(value, false, true), false)
  }
  assert.equal(intentCanCancel(null, false, false), false)
  assert.equal(intentCanResume(null, false, false), false)
})

test('continuing after a lost POST response reuses the same receipt while another request or budget cannot reuse it', () => {
  const firstKey = '77777777-7777-4777-8777-777777777777', nextKey = '88888888-8888-4888-8888-888888888888'
  const receipt = intentResumeReceipt(null, REQUEST, 6, () => firstKey)
  const stored = JSON.parse(JSON.stringify(receipt))
  assert.deepEqual(intentResumeReceipt(stored, REQUEST, 6, () => { throw new Error('must reuse the existing key') }), receipt)
  assert.equal(intentResumeReceipt(stored, REQUEST, 7, () => nextKey).key, nextKey)
  assert.equal(intentResumeReceipt(stored, '55555555-5555-4555-8555-555555555555', 6, () => nextKey).key, nextKey)
  for (const invalid of [{ ...stored, key: 'unsafe\nkey' }, { ...stored, key: '' }, [], 12]) {
    assert.equal(intentResumeReceipt(invalid, REQUEST, 6, () => nextKey).key, nextKey)
  }
  for (const budget of [0, 25, 2.5, Number.NaN]) assert.throws(() => intentResumeReceipt(null, REQUEST, budget, () => firstKey), IntentResponseError)
})

test('resume accepts the new request already running but never changes old accounting or evidence', () => {
  const source = failedSnapshot(), old = JSON.stringify(source), next = continuedSnapshot(source)
  next.status = 'RUNNING'; next.stage.status = 'RUNNING'; next.stage.attempt = 1; next.budget.text_calls_reserved = 1
  const accepted = parseResumedIntentSnapshot(next, source, 6)
  assert.equal(accepted.id, next.id); assert.equal(accepted.status, 'RUNNING')
  assert.equal(JSON.stringify(source), old)
  assert.equal(source.budget.text_calls_reserved, 2)
  assert.equal(accepted.budget.text_calls_reserved, 1)
})

test('resuming a whole-video request cannot silently switch to the older output policy', () => {
  const source = failedSnapshot()
  source.output_policy = WHOLE_VIDEO_ROUGH_CUT
  const next = continuedSnapshot(source)
  assert.equal(parseResumedIntentSnapshot(next, source, 6).output_policy, WHOLE_VIDEO_ROUGH_CUT)
  assert.throws(() => parseResumedIntentSnapshot({ ...next, output_policy: undefined }, source, 6), IntentResponseError)
  assert.throws(() => newestIntentSnapshot(next, { ...next, output_policy: undefined }), IntentResponseError)
  source.output_policy = WHOLE_VIDEO_VISUAL_ROUGH_CUT; source.stage.stage_type = 'VISUAL_ROUGH_CUT'
  const visual = continuedSnapshot(source); visual.stage.stage_type = 'VISUAL_ROUGH_CUT'
  assert.equal(parseResumedIntentSnapshot(visual, source, 6).output_policy, WHOLE_VIDEO_VISUAL_ROUGH_CUT)
  assert.throws(() => parseResumedIntentSnapshot(next, source, 6), IntentResponseError)
})

test('an unrelated or source-changed resume response cannot replace the selected request', () => {
  const source = failedSnapshot()
  for (const change of [
    (v: IntentSnapshot) => { v.id = source.id },
    (v: IntentSnapshot) => { delete v.resumed_from_request_id },
    (v: IntentSnapshot) => { v.resumed_from_request_id = '99999999-9999-4999-8999-999999999999' },
    (v: IntentSnapshot) => { v.video_id = '99999999-9999-4999-8999-999999999999' },
    (v: IntentSnapshot) => { v.instruction = '其他剪辑要求' },
    (v: IntentSnapshot) => { v.source.video_sha256 = 'c'.repeat(64) },
    (v: IntentSnapshot) => { v.source.transcript_hash = 'd'.repeat(64) },
    (v: IntentSnapshot) => { v.source.duration_ms = 7000 },
    (v: IntentSnapshot) => { v.budget.max_text_calls = 7 },
  ]) {
    const value = structuredClone(continuedSnapshot(source)); change(value)
    assert.throws(() => parseResumedIntentSnapshot(value, source, 6), IntentResponseError)
  }
})

test('late polling cannot rewrite immutable continuation ancestry or instruction', () => {
  const source = failedSnapshot(), known = continuedSnapshot(source)
  for (const change of [
    (v: IntentSnapshot) => { delete v.resumed_from_request_id },
    (v: IntentSnapshot) => { v.instruction = '迟到的其他内容' },
    (v: IntentSnapshot) => { v.source.duration_ms = 7000 },
  ]) {
    const value = structuredClone(known); value.state_version++
    change(value)
    assert.throws(() => newestIntentSnapshot(known, value), IntentResponseError)
  }
})
