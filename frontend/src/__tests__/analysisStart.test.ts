import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { readFileSync } from 'node:fs'
import { parse } from '@vue/compiler-sfc'
import * as ts from 'typescript'
import { computed, effectScope, nextTick, ref, shallowRef, watch } from 'vue'
import { analysisStartIssues } from '../analysisStart.ts'
import { analysisCanResume, analysisResumeInput, analysisResumeReceipt, matchingAnalysisReceipt } from '../analysisResume.ts'
import { EXECUTOR_STAGES, parseExecutorSnapshot, type ExecutorSnapshot, type ExecutorState } from '../executors.ts'
import { newAnalysisConfig } from '../sampling.ts'
import { CHUNKED_ASR_CAPABILITY, CHUNKED_ASR_STRATEGY, chunkedAsrReceiptKey, cloudAnalysisResponseMatches, cloudAnalysisSettings, estimateChunkedAsr, supportsChunkedAsr } from '../chunkedAsr.ts'
import { parseAnalysisSnapshot, SnapshotError } from '../snapshotStream.ts'
import { parseSrtAnalysisReceipt, srtAnalysisStorageKey, supportsSrtAnalysis } from '../srtAnalysis.ts'
import * as localWhisper from '../localWhisper.ts'

type Readiness = NonNullable<ExecutorSnapshot['analysis_readiness']>
const configured: Readiness = { asr: 'CONFIGURED', text: 'CONFIGURED', ocr: 'CONFIGURED' }
const missing: Readiness = { asr: 'MISSING', text: 'MISSING', ocr: 'MISSING' }

function state(report?: Readiness, status: ExecutorState['status'] = 'fresh'): ExecutorState {
  return { status, snapshot: parseExecutorSnapshot({
    generated_at: '2026-12-03T06:00:00Z', heartbeat_timeout_seconds: 35,
    online_workers: 1, total_slots: 1, busy_slots: 0, available_slots: 1,
    workers: [{ worker_id: 'analysis-worker', status: 'ONLINE', stage_types: [...EXECUTOR_STAGES],
      slots: 1, busy_slots: 0, last_seen_at: '2026-12-03T06:00:00Z', target_job_id: null }],
    stages: EXECUTOR_STAGES.map(stage_type => ({ stage_type, online_workers: 1, total_slots: 1,
      busy_slots: 0, available_slots: 1, reason: 'AVAILABLE' })),
    resources: ['FFMPEG', 'ASR', 'TEXT'].map(name => ({ name, limit: 1, in_use: 0 })),
    ...(report && { analysis_readiness: report }),
  }) }
}

function issues(observed: ExecutorState, useOcr = false, reuseAsr = false) {
  return analysisStartIssues(observed, useOcr, reuseAsr).map(({ key, status }) => ({ key, status }))
}

test('fresh explicit missing and invalid configuration returns only the required known problems', () => {
  const observed = state({ asr: 'MISSING', text: 'INVALID', ocr: 'MISSING' })
  const original = JSON.stringify(observed)
  assert.deepEqual(issues(observed, true), [
    { key: 'asr', status: 'MISSING' }, { key: 'text', status: 'INVALID' }, { key: 'ocr', status: 'MISSING' },
  ])
  assert.deepEqual(issues(state({ asr: 'INVALID', text: 'MISSING', ocr: 'INVALID' }), true), [
    { key: 'asr', status: 'INVALID' }, { key: 'text', status: 'MISSING' }, { key: 'ocr', status: 'INVALID' },
  ])
  assert.equal(JSON.stringify(observed), original, 'A preflight observation cannot alter capacity or configuration')
})

test('subtitle and reused-transcript analysis needs text and selected OCR but no automatic transcription', () => {
  assert.deepEqual(issues(state(missing), false, true), [{ key: 'text', status: 'MISSING' }])
  assert.deepEqual(issues(state(missing), true, true), [
    { key: 'text', status: 'MISSING' }, { key: 'ocr', status: 'MISSING' },
  ])
  assert.deepEqual(issues(state({ ...configured, asr: 'INVALID' }), false, true), [])
})

test('disabled OCR does not turn an irrelevant local dependency into a confirmation requirement', () => {
  assert.deepEqual(issues(state(missing)), [
    { key: 'asr', status: 'MISSING' }, { key: 'text', status: 'MISSING' },
  ])
  const observed = state({ ...configured, ocr: 'INVALID' })
  assert.deepEqual(issues(observed), [])
  assert.deepEqual(issues(observed, true), [{ key: 'ocr', status: 'INVALID' }])
})

test('configured, unknown and absent executors retain their existing advisory or queued behavior', () => {
  for (const status of ['CONFIGURED', 'UNKNOWN', 'NO_EXECUTOR'] as const) {
    assert.deepEqual(issues(state({ asr: status, text: status, ocr: status }), true), [], status)
  }
  assert.deepEqual(issues(state({ asr: 'NO_EXECUTOR', text: 'MISSING', ocr: 'UNKNOWN' }), true), [
    { key: 'text', status: 'MISSING' },
  ])
})

test('cached problems in loading, stale and unavailable observations never become known current failures', () => {
  for (const status of ['loading', 'stale', 'unavailable'] as const) {
    const observed = state(missing, status), original = JSON.stringify(observed)
    assert.deepEqual(issues(observed, true), [], status)
    assert.equal(JSON.stringify(observed), original)
  }
  assert.deepEqual(issues({ status: 'fresh', snapshot: null }, true), [])
  assert.deepEqual(issues(state(), true), [], 'Legacy executors without readiness metadata remain compatible')
})

test('busy capacity does not add problems and a configured alternative is not treated as missing', () => {
  const observed = state(configured), snapshot = observed.snapshot!
  snapshot.available_slots = 0; snapshot.busy_slots = 1
  snapshot.stages.forEach(stage => { stage.available_slots = 0; stage.busy_slots = 1; stage.reason = 'BUSY' })
  assert.deepEqual(issues(observed, true), [])
  snapshot.analysis_readiness = { ...configured, text: 'INVALID' }
  assert.deepEqual(issues(observed, true), [{ key: 'text', status: 'INVALID' }], 'Busy does not hide a genuine config problem')
})

const videoId = '11111111-1111-4111-8111-111111111111'
const jobId = '22222222-2222-4222-8222-222222222222'
const originalKey = '33333333-3333-4333-8333-333333333333'
const source = { id: videoId, content_hash: 'a'.repeat(64) }
const subtitle = { name: 'source.srt', sha256: 'b'.repeat(64), text: '1\n00:00:00,000 --> 00:00:01,000\nOriginal words\n' }
class ApiError extends Error {
  readonly code: string
  readonly status?: number
  constructor(code: string, _requestId?: string, status?: number) {
    super(code)
    this.code = code
    this.status = status
  }
}

/** Run actual Workbench guards, receipt handling and entry methods; no unrelated editor mount or provider. */
function coordinator(t: TestContext, capability?: (path: string) => Promise<unknown>, response?: (...args: unknown[]) => unknown) {
  const script = parse(readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')).descriptor.scriptSetup!.content
  const ast = ts.createSourceFile('Workbench.ts', script, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS)
  const declarations = ['selectedSourceVideo', 'currentVideo', 'setupExecutorState', 'analysisStartReview',
    'resumeUsesOcr', 'analysisIssues', 'analysisSetupVersion', 'canResumeFromAsr', 'canReplaySrt', 'localWhisperReady'].map(name => {
    const found = ast.statements.find(node => ts.isVariableStatement(node)
      && node.declarationList.declarations.some(value => value.name.getText(ast) === name))
    assert.ok(found, name)
    return found.getText(ast)
  })
  const methods = ['allowAnalysisStart', 'createJob', 'submitSrtJob', 'resumeFromAsr', 'srtScopeCurrent',
    'getSrtReceipt', 'syncSrtReceipt', 'sameSrtReceipt', 'withSrtReceiptLock',
    'getLocalWhisperReceipt', 'syncLocalWhisperReceipt', 'sameLocalWhisperReceipt', 'clearLocalWhisperReceipt',
    'localWhisperScopeCurrent', 'acceptLocalWhisperJob', 'submitLocalWhisperJob', 'reconcileLocalWhisperJob'].map(name => {
    const found = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === name)
    assert.ok(found, name)
    return found.getText(ast)
  })
  const invalidation = ast.statements.find(node => ts.isExpressionStatement(node)
    && node.getText(ast).startsWith('watch([selectedVideoId, () => currentVideo.value?.content_hash'))
  assert.ok(invalidation)
  const storage = new Map<string, string>(), writes: string[] = [], posts: any[] = [], gets: string[] = []
  let uuidCalls = 0
  const context: Record<string, any> = {
    computed, ref, shallowRef, watch, nextTick, analysisStartIssues, analysisCanResume, analysisResumeInput,
    analysisResumeReceipt, matchingAnalysisReceipt, newAnalysisConfig, ApiError, SnapshotError, parseSrtAnalysisReceipt, ...localWhisper,
    CHUNKED_ASR_CAPABILITY, chunkedAsrReceiptKey, cloudAnalysisSettings, supportsChunkedAsr, cloudAnalysisResponseMatches, parseAnalysisSnapshot,
    srtAnalysisStorageKey, supportsSrtAnalysis, navigator: {}, stopped: false, selectionVersion: 0,
    fullWorkbench: ref(true), online: ref(true), activeTab: ref('task'), selectedVideoId: ref(videoId),
    videos: ref([{ ...source }]), selectedJob: ref(null), executorScope: ref({ jobId: null, state: state(missing) }),
    jobs: ref([]), latestSnapshot: (job: unknown) => job, adoptHttpSnapshot: (job: unknown) => { context.selectedJob.value = job },
    transcriptMode: ref('asr'), splitAsr: ref(false), visualProvider: ref('none'), maxTextCalls: ref(24), maxOcrFrames: ref(120),
    recoveryBudget: ref(12), selectedSrt: shallowRef(null), srtReading: ref(false), srtReceipt: shallowRef(null),
    pendingResumeRoughCut: shallowRef(null), syncResumeRoughCutReceipt: () => {},
    absentSrtKey: ref(''), editorsDirty: ref(false), editorsPending: ref(false), pending: ref(''),
    localWhisperCapability: ref(null), localWhisperReceipt: ref(null), absentLocalWhisperKey: ref(''),
    setupMode: ref('analysis'), quickStart: ref(false), roughCutInstruction: ref(''), roughCutBudget: ref(2), analysisRoughCutReceipt: ref(null),
    getAnalysisRoughCutReceipt: () => null, syncAnalysisRoughCutReceipt: () => {},
    errorMessage: ref(''), detailConnectionError: ref(''), notice: ref(''), pendingResumes: new Map(),
    detailRecovery: { cancel: () => {} }, cancelImportedSubtitleRead: () => {},
    crypto: { randomUUID: () => { uuidCalls++; return '44444444-4444-4444-8444-444444444444' } },
    localStorage: {
      getItem: (key: string) => storage.get(key) ?? null,
      setItem: (key: string, value: string) => { writes.push(key); storage.set(key, value) },
      removeItem: (key: string) => { writes.push(key); storage.delete(key) },
    },
    post: async (...args: unknown[]) => { posts.push(args); if (response) return response(...args); throw new Error('Simulated unknown POST result') },
    api: async (path: string) => { gets.push(path); return capability ? capability(path) : { srt_transcript_supported: true, worker_protocol: 12 } },
    loadDetail: async () => {}, refresh: async () => {},
    document: { hidden: false }, location: { href: 'http://test/' }, history: { replaceState: () => {} },
    showError: (error: Error) => { context.errorMessage.value = error.message },
  }
  const code = ts.transpileModule([...declarations, invalidation.getText(ast), ...methods,
    'return { createJob, submitSrtJob, resumeFromAsr, syncSrtReceipt, submitLocalWhisperJob, syncLocalWhisperReceipt, reconcileLocalWhisperJob, review: analysisStartReview };'].join('\n'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const scope = effectScope()
  const actions = scope.run(() => new Function(...Object.keys(context), code)(...Object.values(context)))!
  t.after(() => scope.stop())
  function resumeSource() {
    context.selectedJob.value = { id: jobId, video_id: videoId, generation: 2, state_version: 8, status: 'FAILED',
      config: { analysis_mode: 'topics', visual_provider: 'none' }, actions: { can_resume_from_asr: true } }
    context.executorScope.value = { jobId, state: state(missing) }
  }
  return { context, actions, storage, writes, posts, gets, resumeSource, uuidCalls: () => uuidCalls }
}

test('new ASR analysis first reviews known problems without writing an identity, then submits only after approval', async t => {
  const ui = coordinator(t)
  await ui.actions.createJob()
  const review = ui.actions.review.value
  assert.ok(review); assert.equal(review.operation, 'create'); assert.equal(review.usesAsr, true)
  assert.deepEqual(ui.writes, []); assert.deepEqual(ui.posts, []); assert.deepEqual(ui.gets, [])
  assert.equal(ui.uuidCalls(), 0); assert.equal(ui.context.pending.value, '')
  ui.context.executorScope.value = { jobId: null, state: state(missing) }
  assert.equal(ui.actions.review.value, review, 'An equivalent polling response does not revoke approval')
  await ui.actions.createJob(review)
  assert.equal(ui.posts.length, 1); assert.equal(ui.uuidCalls(), 1)
  assert.equal(ui.posts[0][0], '/api/jobs')
  assert.deepEqual(ui.posts[0][1], { video_id: videoId, config: newAnalysisConfig('none', 24) })
  assert.equal(ui.actions.review.value, null)
})

test('split estimates include the partial last segment and reserve first submissions before replacements', () => {
  for (const invalid of [0, -1, 0.5, NaN, Infinity]) assert.equal(estimateChunkedAsr(invalid), null)
  assert.deepEqual(estimateChunkedAsr(15 * 60_000), { overLimit: false, chunks: 1, replacementSlots: 9 })
  assert.deepEqual(estimateChunkedAsr(15 * 60_000 + 1), { overLimit: false, chunks: 2, replacementSlots: 8 })
  assert.deepEqual(estimateChunkedAsr(7_411_625), { overLimit: false, chunks: 9, replacementSlots: 1 })
  assert.deepEqual(estimateChunkedAsr(150 * 60_000), { overLimit: false, chunks: 10, replacementSlots: 0 })
  assert.deepEqual(estimateChunkedAsr(150 * 60_000 + 1), { overLimit: true })
})

test('split ASR is explicit, capability-gated, and a changed strategy invalidates a readiness approval', async t => {
  const ui = coordinator(t, async path => {
    if (path !== CHUNKED_ASR_CAPABILITY) throw new ApiError('JOB_SUBMISSION_NOT_FOUND', undefined, 404)
    return { chunked_asr_supported: true, worker_protocol: 31 }
  })
  await ui.actions.createJob()
  const oldReview = ui.actions.review.value
  ui.context.splitAsr.value = true
  assert.equal(ui.actions.review.value, null)
  await ui.actions.createJob(oldReview)
  assert.deepEqual(ui.posts, []); assert.deepEqual(ui.gets, []); assert.deepEqual(ui.writes, [])
  await ui.actions.createJob()
  const splitReview = ui.actions.review.value
  assert.ok(splitReview.usesAsr)
  assert.deepEqual(ui.posts, []); assert.deepEqual(ui.gets, []); assert.deepEqual(ui.writes, [])
  await ui.actions.createJob(splitReview)
  assert.deepEqual(ui.gets, [CHUNKED_ASR_CAPABILITY]); assert.equal(ui.posts.length, 1)
  assert.deepEqual(ui.posts[0][1], { video_id: videoId,
    config: { ...newAnalysisConfig('none', 24), asr_strategy: CHUNKED_ASR_STRATEGY, max_asr_submissions: 10 } })
  const requestHeaders = ui.posts[0][2]
  await ui.actions.createJob()
  assert.equal(ui.posts.length, 2); assert.deepEqual(ui.posts[1][2], requestHeaders)
  assert.deepEqual(ui.gets, [CHUNKED_ASR_CAPABILITY, `/api/jobs/submissions/${requestHeaders['Idempotency-Key']}`]); assert.equal(ui.uuidCalls(), 1)
})

test('unsupported or changed split capability attempt preserves the form without spending or writing a receipt', async t => {
  for (const capability of [null, { chunked_asr_supported: false, worker_protocol: 31 },
    { chunked_asr_supported: true, worker_protocol: 30 }, { chunked_asr_supported: true, worker_protocol: 31, escaped: true }]) {
    const ui = coordinator(t, async () => capability)
    ui.context.splitAsr.value = true
    ui.context.executorScope.value = { jobId: null, state: state(configured) }
    await ui.actions.createJob()
    assert.deepEqual(ui.gets, [CHUNKED_ASR_CAPABILITY]); assert.deepEqual(ui.posts, []); assert.deepEqual(ui.writes, [])
    assert.equal(ui.context.errorMessage.value, 'JOB_CHUNKED_ASR_UNAVAILABLE'); assert.ok(ui.context.splitAsr.value)
  }
  let complete!: (value: unknown) => void
  const ui = coordinator(t, () => new Promise(resolve => { complete = resolve }))
  ui.context.splitAsr.value = true
  ui.context.executorScope.value = { jobId: null, state: state(configured) }
  const start = ui.actions.createJob()
  ui.context.maxTextCalls.value = 25
  complete({ chunked_asr_supported: true, worker_protocol: 31 })
  await start
  assert.deepEqual(ui.posts, []); assert.deepEqual(ui.writes, [])
})

test('only the exact split response clears a possibly committed request identity', async t => {
  const config = cloudAnalysisSettings(newAnalysisConfig('none', 24), true)
  const storageKey = chunkedAsrReceiptKey(videoId, JSON.stringify({ video_id: videoId, config }))
  const snapshot = {
    id: jobId, video_id: videoId, generation: 1, status: 'QUEUED', state_version: 1, created_at: '2026-12-10T00:00:00Z', config,
    stages: ['MEDIA', 'ASR', 'SEGMENT', 'TIMELINE'].map((stage_type, i) => ({ id: `44444444-4444-4444-8444-00000000000${i}`,
      stage_type, status: i === 0 ? 'READY' : 'BLOCKED', attempt: 0, error_code: null })),
    budget: { max_text_calls: 24, text_calls_reserved: 0, max_asr_submissions: 10, asr_calls_reserved: 0 },
    actions: { can_cancel: true, can_retry: false, retry_block_reason: 'JOB_NOT_RETRYABLE', max_attempts: 3 },
  }
  for (const update of [{ visual_provider: 'ocr' }, { asr_strategy: undefined }, { max_asr_submissions: 2 }, { max_text_calls: 25 }, {}]) {
    const ui = coordinator(t, async () => ({ chunked_asr_supported: true, worker_protocol: 31 }),
      () => ({ ...snapshot, config: { ...config, ...update } }))
    ui.context.splitAsr.value = true
    ui.context.executorScope.value = { jobId: null, state: state(configured) }
    await ui.actions.createJob()
    assert.equal(ui.posts.length, 1)
    assert.equal(ui.storage.has(storageKey), Object.keys(update).length > 0)
  }
  const ui = coordinator(t, async path => {
    assert.equal(path, `/api/jobs/submissions/${originalKey}`)
    return snapshot
  })
  const input = JSON.stringify({ video_id: videoId, config })
  ui.storage.set(storageKey, JSON.stringify({ input, key: originalKey }))
  ui.storage.set('livecut-pending-create', 'untouched ordinary request')
  ui.context.splitAsr.value = true
  await ui.actions.createJob()
  assert.deepEqual(ui.posts, []); assert.equal(ui.uuidCalls(), 0)
  assert.equal(ui.storage.has(storageKey), false)
  assert.equal(ui.storage.get('livecut-pending-create'), 'untouched ordinary request')
})

test('new subtitle and resumed analysis review text without ASR and do not pre-create receipts', async t => {
  for (const kind of ['srt', 'resume'] as const) {
    const ui = coordinator(t)
    if (kind === 'srt') { ui.context.splitAsr.value = true; ui.context.transcriptMode.value = 'srt'; ui.context.selectedSrt.value = subtitle }
    else ui.resumeSource()
    const start = kind === 'srt' ? ui.actions.createJob : ui.actions.resumeFromAsr
    await start()
    const review = ui.actions.review.value
    assert.ok(review); assert.equal(review.usesAsr, false)
    assert.deepEqual(review.issues.map((issue: any) => issue.key), ['text'])
    assert.deepEqual(ui.writes, []); assert.deepEqual(ui.posts, []); assert.deepEqual(ui.gets, [])
    assert.equal(ui.context.pendingResumes.size, 0); assert.equal(ui.uuidCalls(), 0)
    await start(review)
    assert.equal(ui.posts.length, 1); assert.equal(ui.uuidCalls(), 1)
    if (kind === 'srt') {
      assert.equal(ui.posts[0][1].subtitle_srt, subtitle.text)
      assert.equal(ui.posts[0][1].config.max_asr_submissions, 0)
      assert.equal(Object.hasOwn(ui.posts[0][1].config, 'asr_strategy'), false)
    } else {
      assert.equal(ui.posts[0][0], `/api/jobs/${jobId}/resume-from-asr`)
      assert.deepEqual(ui.posts[0][1], { max_text_calls: 12 })
    }
  }
})

test('exact ASR, subtitle and resume UNKNOWN receipts reuse their original identities despite missing config', async t => {
  for (const kind of ['asr', 'asr-legacy', 'srt', 'resume'] as const) {
    const ui = coordinator(t)
    const key = kind === 'asr-legacy' ? 'historical-create-01' : originalKey
    if (kind === 'asr' || kind === 'asr-legacy') {
      ui.storage.set('livecut-pending-create', JSON.stringify({ key,
        input: JSON.stringify({ video_id: videoId, config: newAnalysisConfig('none', 24) }) }))
      await ui.actions.createJob()
    } else if (kind === 'resume') {
      ui.resumeSource()
      ui.storage.set(`livecut-analysis-resume-${jobId}-12`, JSON.stringify({ key: originalKey, input: analysisResumeInput(jobId, 12) }))
      await ui.actions.resumeFromAsr()
    } else {
      ui.context.selectedSrt.value = subtitle
      ui.storage.set(srtAnalysisStorageKey(videoId), JSON.stringify({ key: originalKey, video_id: videoId,
        video_sha256: source.content_hash, subtitle_sha256: subtitle.sha256,
        config: { ...newAnalysisConfig('none', 24), max_asr_submissions: 0 } }))
      ui.actions.syncSrtReceipt(); ui.context.absentSrtKey.value = originalKey
      await ui.actions.submitSrtJob(true)
    }
    assert.equal(ui.actions.review.value, null, kind)
    assert.equal(ui.posts.length, 1, kind)
    assert.deepEqual(ui.posts[0][2], { 'Idempotency-Key': key }, kind)
    assert.equal(ui.uuidCalls(), 0, 'A readiness warning must never replace an unknown request identity')
  }
})

test('a malformed or foreign saved ASR receipt does not bypass review or get overwritten by the first click', async t => {
  const input = JSON.stringify({ video_id: videoId, config: newAnalysisConfig('none', 24) })
  for (const receipt of [{ key: 'invalid key with spaces', input }, { key: originalKey, input: 'different payload' },
    { key: 23, input }, { key: originalKey }]) {
    const ui = coordinator(t), original = JSON.stringify(receipt)
    ui.storage.set('livecut-pending-create', original)
    await ui.actions.createJob()
    assert.ok(ui.actions.review.value)
    assert.equal(ui.storage.get('livecut-pending-create'), original)
    assert.deepEqual(ui.posts, []); assert.deepEqual(ui.writes, []); assert.equal(ui.uuidCalls(), 0)
  }
})

test('a detached approval cannot submit after source, payload, visibility or required readiness changes', async t => {
  for (const change of ['video', 'hash', 'budget', 'ocr', 'subtitle', 'readiness', 'tab', 'offline', 'dirty'] as const) {
    const ui = coordinator(t)
    await ui.actions.createJob(); const review = ui.actions.review.value
    if (change === 'video') ui.context.selectedVideoId.value = originalKey
    else if (change === 'hash') ui.context.videos.value = [{ ...source, content_hash: 'c'.repeat(64) }]
    else if (change === 'budget') ui.context.maxTextCalls.value = 12
    else if (change === 'ocr') ui.context.visualProvider.value = 'ocr'
    else if (change === 'subtitle') ui.context.selectedSrt.value = subtitle
    else if (change === 'readiness') ui.context.executorScope.value = { jobId: null, state: state(configured) }
    else if (change === 'tab') ui.context.activeTab.value = 'clips'
    else if (change === 'offline') ui.context.online.value = false
    else ui.context.editorsDirty.value = true
    assert.equal(ui.actions.review.value, null, change)
    await ui.actions.createJob(review)
    assert.deepEqual(ui.posts, [], change); assert.deepEqual(ui.writes, [], change)
    assert.equal(ui.uuidCalls(), 0, change)
  }
})

test('readiness or source changes during subtitle capability lookup stop before receipt creation and POST', async t => {
  for (const change of ['readiness', 'source'] as const) {
    let resolve!: (value: unknown) => void
    const capability = new Promise(done => { resolve = done })
    const ui = coordinator(t, () => capability)
    ui.context.transcriptMode.value = 'srt'; ui.context.selectedSrt.value = subtitle
    await ui.actions.createJob(); const review = ui.actions.review.value
    const submitting = ui.actions.createJob(review)
    assert.deepEqual(ui.gets, ['/api/job-capabilities/srt-transcript'])
    if (change === 'readiness') ui.context.executorScope.value = { jobId: null, state: state({ ...missing, text: 'INVALID' }) }
    else ui.context.selectedVideoId.value = originalKey
    resolve({ srt_transcript_supported: true, worker_protocol: 12 })
    await submitting
    assert.deepEqual(ui.posts, [], change); assert.deepEqual(ui.writes, [], change)
    assert.equal(ui.uuidCalls(), 0, change)
    assert.equal(ui.context.srtReceipt.value, null, change)
    assert.equal(ui.context.pending.value, '', change)
  }
})

const localCapability = { local_whisper_supported: true, worker_protocol: 32, worker_available: true }
const localSettings = localWhisper.localWhisperSettings(newAnalysisConfig('none', 24))
const localStorageKey = localWhisper.localWhisperStorageKey(videoId)
const localReceipt = { key: originalKey, video_id: videoId, video_sha256: source.content_hash,
  after_generation: 3, config: localSettings }
const localSnapshot = {
  id: jobId, video_id: videoId, generation: 4, status: 'QUEUED', state_version: 1, created_at: '2026-12-10T00:00:00Z',
  config: { ...localSettings, asr_model: 'whisper.cpp' },
  stages: ['MEDIA', 'ASR', 'SEGMENT', 'TIMELINE'].map((stage_type, i) => ({
    id: '44444444-4444-4444-8444-00000000000' + i, stage_type, status: i === 0 ? 'READY' : 'BLOCKED', attempt: 0, error_code: null,
  })),
  budget: { max_text_calls: 24, text_calls_reserved: 0, max_asr_submissions: 0, asr_calls_reserved: 0 },
  actions: { can_cancel: true, can_retry: false, retry_block_reason: 'JOB_NOT_RETRYABLE', max_attempts: 3 },
}

test('local Whisper capability accepts only the protocol and explicit current worker readiness', () => {
  assert.deepEqual(localWhisper.parseLocalWhisperCapability(localCapability), { workerAvailable: true })
  assert.deepEqual(localWhisper.parseLocalWhisperCapability({ ...localCapability, worker_available: false }), { workerAvailable: false })
  for (const malformed of [null, {}, { ...localCapability, worker_protocol: 31 }, { ...localCapability, local_whisper_supported: false },
    { ...localCapability, worker_available: 'true' }, { ...localCapability, extra: true }]) {
    assert.equal(localWhisper.parseLocalWhisperCapability(malformed), null)
  }
})

test('local Whisper explicitly submits zero provider calls and rechecks readiness after preflight', async t => {
  const ui = coordinator(t, async () => localCapability)
  ui.context.transcriptMode.value = 'local'
  ui.context.splitAsr.value = true
  ui.context.localWhisperCapability.value = { workerAvailable: true }
  await ui.actions.createJob()
  const review = ui.actions.review.value
  assert.ok(review)
  assert.deepEqual(review.issues.map((issue: any) => issue.key), ['text'])
  assert.equal(review.usesAsr, false)
  assert.deepEqual(ui.posts, [])
  assert.deepEqual(ui.gets, [])
  await ui.actions.createJob(review)
  assert.deepEqual(ui.gets, [localWhisper.LOCAL_WHISPER_CAPABILITY])
  assert.equal(ui.posts.length, 1, ui.context.errorMessage.value)
  assert.deepEqual(ui.posts[0][1], { video_id: videoId, config: localSettings })
  assert.equal(ui.storage.size, 1)
  const saved = JSON.parse(ui.storage.get(localStorageKey)!)
  assert.equal(saved.config.max_asr_submissions, 0)
  assert.equal(saved.video_sha256, source.content_hash)
})

test('local Whisper refuses incompatible or lost worker support before storing a receipt', async t => {
  for (const update of [{ worker_available: false }, { worker_protocol: 31 }]) {
    const ui = coordinator(t, async () => ({ ...localCapability, ...update }))
    ui.context.transcriptMode.value = 'local'
    ui.context.localWhisperCapability.value = { workerAvailable: true }
    ui.context.executorScope.value = { jobId: null, state: state(configured) }
    await ui.actions.createJob()
    assert.equal(ui.context.errorMessage.value, 'LOCAL_WHISPER_UNAVAILABLE')
    assert.deepEqual(ui.posts, [])
    assert.deepEqual(ui.writes, [])
  }
  for (const change of ['source', 'hidden'] as const) {
    let complete!: (value: unknown) => void
    const ui = coordinator(t, () => new Promise(resolve => { complete = resolve }))
    ui.context.transcriptMode.value = 'local'
    ui.context.localWhisperCapability.value = { workerAvailable: true }
    ui.context.executorScope.value = { jobId: null, state: state(configured) }
    const start = ui.actions.createJob()
    if (change === 'source') ui.context.videos.value = [{ ...source, content_hash: 'c'.repeat(64) }]
    else ui.context.document.hidden = true
    complete(localCapability)
    await start
    assert.deepEqual(ui.posts, [], change)
    assert.deepEqual(ui.writes, [], change)
  }
})

test('local Whisper reconciling an original persisted receipt uses its exact key and settings', async t => {
  const lookup = '/api/jobs/submissions/' + originalKey
  const ui = coordinator(t, async path => {
    if (path === lookup) throw new ApiError('JOB_SUBMISSION_NOT_FOUND', undefined, 404)
    assert.equal(path, localWhisper.LOCAL_WHISPER_CAPABILITY)
    return localCapability
  }, () => localSnapshot)
  ui.storage.set(localStorageKey, JSON.stringify(localReceipt))
  await ui.actions.createJob()
  assert.deepEqual(ui.posts, [])
  assert.equal(ui.context.errorMessage.value, 'LOCAL_WHISPER_RECEIPT_PENDING')
  ui.context.maxTextCalls.value = 80
  ui.context.visualProvider.value = 'ocr'
  await ui.actions.reconcileLocalWhisperJob()
  assert.equal(ui.context.absentLocalWhisperKey.value, originalKey)
  await ui.actions.submitLocalWhisperJob(undefined, true)
  assert.deepEqual(ui.posts, [['/api/jobs', { video_id: videoId, config: localSettings }, { 'Idempotency-Key': originalKey }]])
  assert.deepEqual(ui.gets, [lookup, localWhisper.LOCAL_WHISPER_CAPABILITY])
  assert.equal(ui.context.selectedJob.value.id, jobId)
  assert.equal(ui.storage.has(localStorageKey), false)
  assert.equal(ui.uuidCalls(), 0)
})

test('local Whisper never adopts a receipt from another source or the incorrect generation', async t => {
  assert.equal(localWhisper.parseLocalWhisperReceipt(localReceipt, { ...source, content_hash: 'd'.repeat(64) }), null)
  assert.equal(localWhisper.parseLocalWhisperReceipt({ ...localReceipt, config: { ...localSettings, asr_model: 'dashscope' } }, source), null)
  assert.throws(() => parseAnalysisSnapshot({ ...localSnapshot, budget: { ...localSnapshot.budget, max_asr_submissions: 1 } }, jobId))
  const wrongGeneration = { ...localSnapshot, generation: localReceipt.after_generation }
  const ui = coordinator(t, async () => wrongGeneration)
  ui.storage.set(localStorageKey, JSON.stringify(localReceipt))
  ui.actions.syncLocalWhisperReceipt()
  await ui.actions.reconcileLocalWhisperJob()
  assert.equal(ui.context.errorMessage.value, 'INVALID_SERVER_RESPONSE')
  assert.equal(ui.context.selectedJob.value, null)
  assert.equal(ui.storage.has(localStorageKey), true)
  assert.deepEqual(ui.posts, [])
})
