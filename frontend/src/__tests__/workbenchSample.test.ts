import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import test, { type TestContext } from 'node:test'
import { parse } from '@vue/compiler-sfc'
import * as ts from 'typescript'
import { computed, effectScope, h, nextTick, ref, watch } from 'vue'
import * as deferredRoughCut from '../deferredRoughCut.ts'
import * as waitingRoughCutBrief from '../waitingRoughCutBrief.ts'
import { allHostNodes, compileHostComponent, hostNode, hostRenderer } from './support/vueHost.ts'
import { isWorkbenchSampleAnalysis, isWorkbenchSampleVideo, loadWorkbenchSample, sampleBriefForUpload, workbenchSampleRoughCutBrief,
  workbenchSampleSubtitle, workbenchSampleSubtitleIdentity } from '../workbenchSample.ts'
import { readAnalysisSrt, SRT_TRANSCRIPT_SOURCE } from '../srtAnalysis.ts'
import { continuationForVideo } from '../workbenchTasks.ts'

const video = readFileSync(new URL('../../preview/public/sample/lesson.mp4', import.meta.url))
const subtitle = readFileSync(new URL('../../preview/public/sample/lesson.srt', import.meta.url), 'utf8')
const sample = { id: '11111111-1111-4111-8111-111111111111', size_bytes: video.length,
  content_hash: '1ae04ea82aed61bbc344195ba2264869ef17c0113ffaeb6d393df08235e5282e' }
const url = new URL('http://127.0.0.1/assets/lesson-fixed.mp4')
function deferred<T>() { let resolve!: (value: T) => void; const promise = new Promise<T>(done => { resolve = done }); return { promise, resolve } }

const sampleAnalysis = () => ({ video_id: sample.id, status: 'REVIEW_READY', config: {
  analysis_mode: 'topics', transcript_source: SRT_TRANSCRIPT_SOURCE, subtitle_sha256: workbenchSampleSubtitleIdentity.sha256,
} })

test('offer the first cut before chapter analysis only for the exact lesson and selected SRT', () => {
  const identity = workbenchSampleSubtitleIdentity
  assert.equal(sampleBriefForUpload(sample, 'srt', identity), workbenchSampleRoughCutBrief)
  assert.equal(sampleBriefForUpload(undefined, 'srt', identity), undefined)
  assert.equal(sampleBriefForUpload({ ...sample, content_hash: '0'.repeat(64) }, 'srt', identity), undefined)
  assert.equal(sampleBriefForUpload({ ...sample, size_bytes: video.length - 1 }, 'srt', identity), undefined)
  assert.equal(sampleBriefForUpload(sample, 'srt', null), undefined)
  assert.equal(sampleBriefForUpload(sample, 'srt', { sha256: '0'.repeat(64) }), undefined)
  assert.equal(sampleBriefForUpload(sample, 'local', identity), undefined)
  assert.equal(sampleBriefForUpload(sample, 'asr', identity), undefined)
})

test('the sample helper only fills an empty request and never submits or changes the call limit', async t => {
  for (const name of ['Document', 'ShadowRoot']) {
    if (name in globalThis) continue
    Object.defineProperty(globalThis, name, { value: class {}, configurable: true })
    t.after(() => { Reflect.deleteProperty(globalThis, name) })
  }
  const component = compileHostComponent(new URL('../AnalysisRoughCutSetup.vue', import.meta.url), {
    './deferredRoughCut': deferredRoughCut, './waitingRoughCutBrief': waitingRoughCutBrief,
  })
  const root = hostNode('root'), updates: string[] = []
  const submit = t.mock.fn(), budget = t.mock.fn()
  const render = (instruction: string, disabled = false) => hostRenderer.render(h(component, {
    instruction, budget: 2, source: 'srt', sampleBrief: workbenchSampleRoughCutBrief, quick: true,
    checking: false, needsSubtitle: false, split: false, chapterBudget: 12, submitting: false, disabled,
    'onUpdate:instruction': (text: string) => updates.push(text), 'onUpdate:budget': budget, onSubmit: submit,
  }), root)
  t.after(() => hostRenderer.render(null, root))
  const button = () => allHostNodes(root).find(node => node.props.id === 'analysis-sample-brief')
  render('', true)
  button()!.props.onClick()
  assert.deepEqual(updates, [])
  render('')
  const fill = button()!.props.onClick
  fill()
  await nextTick()
  assert.deepEqual(updates, [workbenchSampleRoughCutBrief])
  render('自己写的要求')
  assert.equal(button(), undefined)
  fill()
  assert.deepEqual(updates, [workbenchSampleRoughCutBrief])
  assert.equal(submit.mock.callCount(), 0)
  assert.equal(budget.mock.callCount(), 0)
})

test('the explicit sample brief belongs only to the exact completed MP4 and companion subtitle analysis', () => {
  assert.equal(isWorkbenchSampleAnalysis(sample, sampleAnalysis()), true)
  const renamed = { ...sample, original_filename: '我的课堂样片.mp4' }
  assert.equal(isWorkbenchSampleAnalysis(renamed, sampleAnalysis()), true, 'The filename is not source identity')
  assert.equal(workbenchSampleRoughCutBrief,
    'Make one clip under 20 seconds explaining when a stale cache value is safe to reuse and what to do if its schema version changed. Keep the complete explanation.')
})

test('an unknown or changed sample source, analysis, or subtitle never offers the preset', () => {
  assert.equal(isWorkbenchSampleAnalysis(undefined, sampleAnalysis()), false)
  assert.equal(isWorkbenchSampleAnalysis(sample, undefined), false)
  assert.equal(isWorkbenchSampleAnalysis(sample, null), false)
  for (const candidate of [{ ...sample, content_hash: 'a'.repeat(64) }, { ...sample, size_bytes: video.length - 1 },
    { ...sample, id: '22222222-2222-4222-8222-222222222222' }]) {
    assert.equal(isWorkbenchSampleAnalysis(candidate, sampleAnalysis()), false)
  }
  for (const status of ['QUEUED', 'RUNNING', 'FAILED', 'CANCELED', 'SUCCEEDED', 'REVIEW_READY ']) {
    assert.equal(isWorkbenchSampleAnalysis(sample, { ...sampleAnalysis(), status }), false, status)
  }
  assert.equal(isWorkbenchSampleAnalysis(sample, { ...sampleAnalysis(), config: undefined }), false)
  for (const [key, value] of [
    ['analysis_mode', undefined], ['analysis_mode', 'products'], ['transcript_source', undefined],
    ['transcript_source', 'asr'], ['subtitle_sha256', undefined], ['subtitle_sha256', 'b'.repeat(64)],
  ] as const) {
    const job = sampleAnalysis()
    assert.equal(isWorkbenchSampleAnalysis(sample, { ...job, config: { ...job.config, [key]: value } }), false, key)
  }
})

test('bundled bytes become the ordinary named MP4/SRT files only after bounded verification', async () => {
  let calls = 0
  const controller = new AbortController()
  const files = await loadWorkbenchSample(url, subtitle, controller.signal, async (input, init) => {
    calls++; assert.equal(input, url); assert.equal(init?.signal, controller.signal)
    assert.equal(init?.credentials, 'omit'); assert.equal(init?.redirect, 'error')
    return new Response(video)
  })
  assert.equal(calls, 1)
  assert.deepEqual(files.map(file => file.name), ['lesson.mp4', 'lesson.srt'])
  assert.equal(files[0]!.type, 'video/mp4')
  assert.deepEqual(new Uint8Array(await files[0]!.arrayBuffer()), new Uint8Array(video))
  assert.equal((await readAnalysisSrt(files[1]!)).sha256, workbenchSampleSubtitleIdentity.sha256)
  assert.ok(isWorkbenchSampleVideo(sample))
  assert.ok(!isWorkbenchSampleVideo({ ...sample, size_bytes: video.length + 1 }))
  assert.ok(!isWorkbenchSampleVideo({ ...sample, content_hash: 'a'.repeat(64) }))
})

test('changed companion subtitles fail before fetching a video', async () => {
  let calls = 0
  await assert.rejects(loadWorkbenchSample(url, subtitle.replace('stale', 'STALE'), new AbortController().signal,
    async () => { calls++; return new Response(video) }), /字幕校验/)
  assert.equal(calls, 0)
})

for (const [name, body] of [['short', video.subarray(0, -1)], ['oversize', Buffer.concat([video, Buffer.of(0)])],
  ['changed', Buffer.concat([Buffer.of(video[0]! ^ 1), video.subarray(1)])]] as const) {
  test(`a ${name} sample response cannot reach the uploader`, async () => {
    await assert.rejects(loadWorkbenchSample(url, subtitle, new AbortController().signal,
      async () => new Response(body)), /内容不匹配/)
  })
}

test('failed and redirected responses are refused, and cancellation before dispatch makes no request', async () => {
  const signal = new AbortController().signal
  await assert.rejects(loadWorkbenchSample(url, subtitle, signal, async () => new Response(null, { status: 404 })), /无法读取/)
  const redirected = new Response(video)
  Object.defineProperty(redirected, 'url', { value: 'https://other.invalid/lesson.mp4' })
  await assert.rejects(loadWorkbenchSample(url, subtitle, signal, async () => redirected), /无法读取/)
  const canceled = new AbortController(); canceled.abort()
  await assert.rejects(loadWorkbenchSample(url, subtitle, canceled.signal, async () => { throw new Error('must not dispatch') }), { name: 'AbortError' })
})

/** Exercise the real coordinator methods without mounting unrelated workspace editors. */
function coordinator(t: TestContext, loader?: (url: URL, text: string, signal: AbortSignal) => Promise<readonly File[]>) {
  const script = parse(readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')).descriptor.scriptSetup!.content
  const ast = ts.createSourceFile('Workbench.ts', script, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS)
  const declarations = ['continuation', 'existingSample', 'canStageImportedSubtitle', 'canUseSampleSubtitle', 'canImportSample', 'canReplaySrt'].map(name =>
    ast.statements.find(node => ts.isVariableStatement(node) && node.declarationList.declarations.some(d => d.name.getText(ast) === name))!.getText(ast))
  const methods = ['pickAsset', 'selectVideo', 'cancelSampleRead', 'importWorkbenchSample', 'uploadStarted', 'useSampleSubtitle', 'stageSrtFile', 'selectSrtFile'].map(name =>
    ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === name)!.getText(ast))
  const cancellation = ast.statements.find(node => ts.isExpressionStatement(node)
    && node.getText(ast).startsWith('watch([selectedVideoId, () => selectedJob.value?.id'))!.getText(ast)
  const handoffs: File[][] = [], writes: string[] = [], state: Record<string, any> = {
    computed, watch, nextTick, stopped: false, sampleRead: null, sampleLoading: ref(false), sampleError: ref(''),
    selectionVersion: 1, uploadSelectionVersion: 0, fullWorkbench: ref(true), online: ref(true), loading: ref(false),
    pending: ref(''), videos: ref([]), jobs: ref([]), selectedVideoId: ref(''), selectedJob: ref(null), activeTab: ref('task'),
    newRunSettings: ref(false), editorsDirty: ref(false), editorsPending: ref(false),
    selectedSrt: ref(null), srtReceipt: ref(null), localWhisperReceipt: ref(null), absentSrtKey: ref(''), srtReading: ref(false), srtReadVersion: 0, srtError: ref(''),
    analysisRoughCutReceipt: ref(null),
    importedSubtitleFailed: ref(false), transcriptMode: ref('asr'), errorMessage: ref(''), notice: ref(''),
    sampleVideoUrl: url, sampleSubtitleText: subtitle, isWorkbenchSampleVideo, workbenchSampleSubtitle, workbenchSampleSubtitleIdentity,
    readAnalysisSrt, continuationForVideo, cancelImportedSubtitleRead: () => {}, closeTasks: () => {}, canStartUpload: () => true,
    requestedTab: 0, openingTool: false, detailRecovery: { cancel: () => {} }, detailConnectionError: ref(''),
    taskStream: { select: () => {} }, location: { href: 'http://127.0.0.1/?job=old-job' }, history: { replaceState: () => {} },
    loadWorkbenchSample: loader ?? (async () => [new File([video], 'lesson.mp4'), workbenchSampleSubtitle(subtitle)]),
    uploadPanel: ref({ uploadFiles: async (files: readonly File[]) => { handoffs.push([...files]) } }),
    window: { setTimeout: () => 1, clearTimeout: () => {} }, document: { hidden: false, getElementById: () => ({ focus: () => {} }) },
    post: () => { writes.push('POST'); throw new Error('No automatic business write') },
    createJob: () => { writes.push('createJob'); throw new Error('No automatic analysis') },
  }
  state.selectedSourceVideo = computed(() => state.videos.value.find((v: any) => v.id === state.selectedVideoId.value))
  const code = ts.transpileModule([...declarations, ...methods, cancellation,
    'return { importWorkbenchSample, cancelSampleRead, uploadStarted, useSampleSubtitle, stageSrtFile, selectSrtFile, bump: () => { selectionVersion++ }, controller: () => sampleRead, continuation: () => continuation.value, canImport: () => canImportSample.value, canReplay: () => canReplaySrt.value };'].join('\n'),
  { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const scope = effectScope()
  const actions = scope.run(() => new Function(...Object.keys(state), code)(...Object.values(state)))!
  t.after(() => { actions.cancelSampleRead(); scope.stop() })
  return { state, actions, handoffs, writes }
}

test('an explicit sample click hands off the pair once without creating an analysis or issuing a POST', async t => {
  const ui = coordinator(t)
  assert.equal(ui.handoffs.length, 0)
  await ui.actions.importWorkbenchSample()
  assert.equal(ui.handoffs.length, 1)
  assert.deepEqual(ui.handoffs[0]!.map(file => file.name), ['lesson.mp4', 'lesson.srt'])
  assert.deepEqual(ui.writes, [])
  assert.equal(ui.state.sampleLoading.value, false)
})

test('a nonempty selected library with a clean prior job can still explicitly import the sample pair', async t => {
  const ui = coordinator(t)
  const ownVideo = { ...sample, id: '22222222-2222-4222-8222-222222222222', content_hash: 'a'.repeat(64) }
  ui.state.videos.value = [ownVideo]; ui.state.selectedVideoId.value = ownVideo.id
  ui.state.selectedJob.value = { id: 'prior-job', video_id: ownVideo.id, status: 'REVIEW_READY' }
  assert.equal(ui.actions.canImport(), true)
  await ui.actions.importWorkbenchSample()
  assert.equal(ui.handoffs.length, 1)
  assert.deepEqual(ui.handoffs[0]!.map(file => file.name), ['lesson.mp4', 'lesson.srt'])
  assert.deepEqual(ui.writes, [])
})

test('the existing exact sample is selected and its subtitles staged without fetching or uploading it again', async t => {
  const ui = coordinator(t, async () => { assert.fail('Existing sample must not be fetched again') })
  const ownVideo = { ...sample, id: '22222222-2222-4222-8222-222222222222', content_hash: 'a'.repeat(64) }
  ui.state.videos.value = [ownVideo, sample]; ui.state.selectedVideoId.value = ownVideo.id
  ui.state.selectedJob.value = { id: 'prior-job', video_id: ownVideo.id, status: 'REVIEW_READY' }
  ui.state.activeTab.value = 'clips'
  await ui.actions.importWorkbenchSample()
  assert.equal(ui.state.selectedVideoId.value, sample.id)
  assert.equal(ui.state.selectedJob.value, null)
  assert.equal(ui.state.activeTab.value, 'task')
  assert.equal(ui.state.selectedSrt.value.sha256, workbenchSampleSubtitleIdentity.sha256)
  assert.equal(ui.state.transcriptMode.value, 'srt')
  assert.equal(ui.handoffs.length, 0); assert.deepEqual(ui.writes, [])
})

test('an existing sample analysis remains the ordinary continuation instead of being overwritten by a new job', async t => {
  const ui = coordinator(t, async () => { assert.fail('An analyzed existing sample needs no media fetch') })
  const job = { ...sampleAnalysis(), id: 'sample-job', generation: 1 }
  ui.state.videos.value = [sample]; ui.state.jobs.value = [job]
  await ui.actions.importWorkbenchSample()
  assert.equal(ui.state.selectedVideoId.value, sample.id)
  assert.equal(ui.actions.continuation().id, job.id)
  assert.equal(ui.state.selectedSrt.value, null)
  assert.equal(ui.state.transcriptMode.value, 'asr', 'Do not silently replace the existing analysis setup')
  assert.equal(ui.handoffs.length, 0); assert.deepEqual(ui.writes, [])
})

for (const guard of ['dirty', 'editor-pending', 'pending', 'subtitle', 'receipt', 'reading', 'loading', 'offline', 'demo'] as const) {
  test(`sample access from a nonempty library preserves ${guard}`, async t => {
    const ui = coordinator(t, async () => { assert.fail('Protected workspace must not read sample media') })
    ui.state.videos.value = [sample]
    ui.state.selectedJob.value = { id: 'prior-job', video_id: 'other-source' }
    if (guard === 'dirty') ui.state.editorsDirty.value = true
    else if (guard === 'editor-pending') ui.state.editorsPending.value = true
    else if (guard === 'pending') ui.state.pending.value = 'create'
    else if (guard === 'subtitle') ui.state.selectedSrt.value = { sha256: 'a'.repeat(64) }
    else if (guard === 'receipt') ui.state.srtReceipt.value = { key: 'original', input: 'exact frozen submission' }
    else if (guard === 'reading') ui.state.srtReading.value = true
    else if (guard === 'loading') ui.state.loading.value = true
    else if (guard === 'offline') ui.state.online.value = false
    else ui.state.fullWorkbench.value = false
    const before = JSON.stringify({ video: ui.state.selectedVideoId.value, job: ui.state.selectedJob.value,
      subtitle: ui.state.selectedSrt.value, receipt: ui.state.srtReceipt.value })
    await ui.actions.importWorkbenchSample()
    assert.equal(JSON.stringify({ video: ui.state.selectedVideoId.value, job: ui.state.selectedJob.value,
      subtitle: ui.state.selectedSrt.value, receipt: ui.state.srtReceipt.value }), before)
    assert.equal(ui.handoffs.length, 0); assert.deepEqual(ui.writes, [])
  })
}

for (const change of ['scope', 'video', 'job', 'own-upload', 'dirty', 'subtitle', 'receipt', 'reading', 'cancel'] as const) test(`a late sample fetch cannot replace ${change}`, async t => {
  const pending = deferred<readonly File[]>(), ui = coordinator(t, async () => pending.promise)
  const action = ui.actions.importWorkbenchSample(), controller = ui.actions.controller()
  assert.ok(ui.state.sampleLoading.value)
  if (change === 'scope') ui.actions.bump()
  else if (change === 'video') ui.state.videos.value = [sample]
  else if (change === 'job') ui.state.selectedJob.value = { id: 'another-job' }
  else if (change === 'own-upload') ui.actions.uploadStarted()
  else if (change === 'dirty') ui.state.editorsDirty.value = true
  else if (change === 'subtitle') ui.state.selectedSrt.value = { sha256: 'a'.repeat(64) }
  else if (change === 'receipt') ui.state.srtReceipt.value = { key: 'keep-this-receipt' }
  else if (change === 'reading') ui.state.srtReading.value = true
  else ui.actions.cancelSampleRead()
  pending.resolve([new File([video], 'lesson.mp4'), workbenchSampleSubtitle(subtitle)])
  await action
  assert.equal(ui.handoffs.length, 0)
  assert.deepEqual(ui.writes, [])
  assert.equal(ui.state.sampleLoading.value, false)
  if (change !== 'scope') assert.ok(controller.signal.aborted)
})

test('a duplicate click is inert and cancellation permits an explicit retry', async t => {
  const pending = deferred<readonly File[]>(); let calls = 0
  const ui = coordinator(t, async () => { calls++; if (calls === 1) return pending.promise; return [new File([video], 'lesson.mp4'), workbenchSampleSubtitle(subtitle)] })
  const first = ui.actions.importWorkbenchSample()
  await ui.actions.importWorkbenchSample(); assert.equal(calls, 1)
  ui.actions.cancelSampleRead(); pending.resolve([]); await first
  await ui.actions.importWorkbenchSample()
  assert.equal(calls, 2); assert.equal(ui.handoffs.length, 1)
})

test('a failed read preserves the empty workspace and permits an explicit retry', async t => {
  let calls = 0
  const ui = coordinator(t, async () => {
    if (++calls === 1) throw new Error('unavailable sample')
    return [new File([video], 'lesson.mp4'), workbenchSampleSubtitle(subtitle)]
  })
  await ui.actions.importWorkbenchSample()
  assert.equal(ui.handoffs.length, 0)
  assert.match(ui.state.sampleError.value, /重试或上传自己的视频/)
  assert.equal(ui.state.sampleLoading.value, false)
  await ui.actions.importWorkbenchSample()
  assert.equal(calls, 2); assert.equal(ui.handoffs.length, 1)
  assert.equal(ui.state.sampleError.value, '')
  assert.deepEqual(ui.writes, [])
})

test('registered exact sample restores its companion through shared SRT staging without upload or analysis', async t => {
  const ui = coordinator(t)
  ui.state.videos.value = [sample]; ui.state.selectedVideoId.value = sample.id
  await ui.actions.useSampleSubtitle()
  assert.equal(ui.state.transcriptMode.value, 'srt')
  assert.equal(ui.state.selectedSrt.value.sha256, workbenchSampleSubtitleIdentity.sha256)
  assert.equal(ui.handoffs.length, 0); assert.deepEqual(ui.writes, [])
})

for (const guard of ['subtitle', 'receipt', 'dirty', 'pending', 'wrong-video'] as const) test(`subtitle recovery preserves ${guard}`, async t => {
  const ui = coordinator(t)
  ui.state.videos.value = [{ ...sample, ...(guard === 'wrong-video' ? { content_hash: 'a'.repeat(64) } : {}) }]
  ui.state.selectedVideoId.value = sample.id
  if (guard === 'subtitle') ui.state.selectedSrt.value = { sha256: 'b'.repeat(64) }
  else if (guard === 'receipt') ui.state.srtReceipt.value = { key: 'original' }
  else if (guard === 'dirty') ui.state.editorsDirty.value = true
  else if (guard === 'pending') ui.state.pending.value = 'create'
  const before = ui.state.selectedSrt.value
  await ui.actions.useSampleSubtitle()
  assert.equal(ui.state.selectedSrt.value, before)
  assert.equal(ui.state.transcriptMode.value, 'asr')
  assert.deepEqual(ui.writes, [])
})

test('sample-only expected identity rejects valid but changed SRT while ordinary manual staging stays available', async t => {
  const ui = coordinator(t), file = workbenchSampleSubtitle(subtitle.replace('stale', 'STALE'))
  await ui.actions.stageSrtFile(file, { ...workbenchSampleSubtitleIdentity, current: () => true })
  assert.equal(ui.state.selectedSrt.value, null); assert.match(ui.state.srtError.value, /字幕校验失败/)
  await ui.actions.stageSrtFile(file)
  assert.ok(ui.state.selectedSrt.value)
})

test('a recovery read that becomes stale cannot adopt even the correct companion subtitle', async t => {
  const ui = coordinator(t), bytes = deferred<ArrayBuffer>(), file = workbenchSampleSubtitle(subtitle)
  Object.defineProperty(file, 'arrayBuffer', { value: () => bytes.promise })
  let current = true
  const action = ui.actions.stageSrtFile(file, { ...workbenchSampleSubtitleIdentity, current: () => current })
  assert.equal(ui.state.srtReading.value, true)
  current = false
  bytes.resolve(new TextEncoder().encode(subtitle).buffer)
  await action
  assert.equal(ui.state.selectedSrt.value, null)
  assert.equal(ui.state.srtReading.value, false)
  assert.deepEqual(ui.writes, [])
})

test('canceling the subtitle chooser preserves the selected subtitle, existing warning and original receipt', async t => {
  const ui = coordinator(t)
  ui.state.selectedSrt.value = await readAnalysisSrt(workbenchSampleSubtitle(subtitle))
  ui.state.srtReceipt.value = { key: 'original-submission', subtitle_sha256: 'b'.repeat(64) }
  ui.state.srtError.value = '这份字幕与原提交不同。请重新选择原字幕文件。'
  const selected = ui.state.selectedSrt.value, receipt = JSON.stringify(ui.state.srtReceipt.value)
  for (const files of [undefined, []]) {
    const input = { value: 'previous-native-picker-value', files }
    await ui.actions.selectSrtFile({ currentTarget: input } as unknown as Event)
    assert.equal(input.value, '')
    assert.equal(ui.state.selectedSrt.value, selected)
    assert.equal(JSON.stringify(ui.state.srtReceipt.value), receipt)
    assert.match(ui.state.srtError.value, /原提交不同/)
    assert.equal(ui.state.srtReading.value, false)
  }
  assert.deepEqual(ui.writes, [])
})

test('choosing the exact same subtitle twice clears the native value and stages it again both times', async t => {
  const ui = coordinator(t), file = workbenchSampleSubtitle(subtitle)
  const read = file.arrayBuffer.bind(file)
  let reads = 0
  Object.defineProperty(file, 'arrayBuffer', { value: () => { reads++; return read() } })
  ui.state.transcriptMode.value = 'srt'
  for (const expectedReads of [1, 2]) {
    const input = { value: 'C:\\fakepath\\lesson.srt', files: [file] }
    await ui.actions.selectSrtFile({ currentTarget: input } as unknown as Event)
    assert.equal(input.value, '', 'Resetting the native input lets the browser dispatch change for the same file')
    assert.equal(reads, expectedReads)
    assert.equal(ui.state.selectedSrt.value.name, 'lesson.srt')
    assert.equal(ui.state.selectedSrt.value.sha256, workbenchSampleSubtitleIdentity.sha256)
    assert.equal(ui.state.srtReading.value, false)
    assert.equal(ui.state.srtError.value, '')
  }
  assert.deepEqual(ui.writes, [])
})

for (const format of ['srt', 'vtt'] as const) {
  test(`the actual ${format} chooser only enables original receipt replay for matching transmitted SRT bytes`, async t => {
    const ui = coordinator(t)
    const source = format === 'srt' ? subtitle : 'WEBVTT\n\n00:00.000 --> 00:01.000\nOriginal source cue.\n'
    const sent = format === 'srt' ? subtitle : '1\n00:00:00,000 --> 00:00:01,000\nOriginal source cue.\n\n'
    const expectedHash = createHash('sha256').update(sent).digest('hex')
    const receipt = { key: '33333333-3333-4333-8333-333333333333', video_id: sample.id,
      video_sha256: sample.content_hash, subtitle_sha256: expectedHash,
      config: { analysis_mode: 'topics', visual_provider: 'none', ocr_sampling: 'uniform', max_text_calls: 1, max_asr_submissions: 0 } }
    ui.state.srtReceipt.value = receipt; ui.state.absentSrtKey.value = receipt.key; ui.state.transcriptMode.value = 'srt'
    const before = JSON.stringify(receipt)
    const changed = source.replace(format === 'srt' ? 'stale' : 'Original', 'Changed')
    const wrongInput = { value: 'changed-file', files: [new File([changed], `lesson.${format}`)] }
    await ui.actions.selectSrtFile({ currentTarget: wrongInput } as unknown as Event)
    assert.equal(wrongInput.value, '')
    assert.equal(ui.actions.canReplay(), false)
    assert.match(ui.state.srtError.value, /原提交不同/)
    const correctInput = { value: 'correct-file', files: [new File([source], `lesson.${format}`)] }
    await ui.actions.selectSrtFile({ currentTarget: correctInput } as unknown as Event)
    assert.equal(correctInput.value, '')
    assert.equal(ui.state.selectedSrt.value.name, `lesson.${format}`)
    assert.equal(ui.state.selectedSrt.value.sha256, expectedHash)
    assert.equal(ui.state.selectedSrt.value.text, sent)
    assert.equal(ui.actions.canReplay(), true)
    assert.equal(ui.state.srtError.value, '')
    assert.equal(JSON.stringify(ui.state.srtReceipt.value), before)
    if (format === 'vtt') assert.notEqual(expectedHash, createHash('sha256').update(source).digest('hex'))
    assert.deepEqual(ui.writes, [])
  })
}
