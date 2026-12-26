import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync } from 'node:fs'
import test, { type TestContext } from 'node:test'
import { parse } from '@vue/compiler-sfc'
import * as ts from 'typescript'
import { defineComponent, h, nextTick, ref, watch } from 'vue'
import * as compatibility from '../mediaCompatibility.ts'
import * as paired from '../pairedUpload.ts'
import * as upload from '../upload.ts'
import type { AnalysisSrt } from '../srtAnalysis.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const srt = '1\r\n00:00:00,000 --> 00:00:01,000\r\nA condition.\r\n'
const videoFile = () => new File(['synthetic video'], 'lesson.mp4')
const subtitleFile = () => new File([srt], 'lesson.srt')
const hash = async (file: Blob) => createHash('sha256').update(new Uint8Array(await file.arrayBuffer())).digest('hex')
const id = '11111111-1111-4111-8111-111111111111'
function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>(a => { resolve = a })
  return { promise, resolve }
}

test('paired selection is explicit, order independent, and leaves the single-video path available', () => {
  const video = videoFile(), subtitle = subtitleFile()
  assert.deepEqual(paired.uploadSelection([subtitle, video]), { video, subtitle })
  assert.deepEqual(paired.uploadSelection([video, subtitle]), { video, subtitle })
  assert.deepEqual(paired.uploadSelection([video]), { video, subtitle: null })
  for (const files of [[], [subtitle], [video, subtitle, subtitleFile()], [video, videoFile()],
    [video, new File(['x'], 'other.txt')]]) assert.throws(() => paired.uploadSelection(files), /一个 MP4/)
})

test('paired subtitles retain original SRT bytes and convert WebVTT through the existing analysis path', async () => {
  const selected = await paired.readUploadSubtitle(subtitleFile())
  assert.equal(selected.text, srt)
  assert.equal(selected.sha256, createHash('sha256').update(srt).digest('hex'))
  const vtt = await paired.readUploadSubtitle(new File(['WEBVTT\n\n00:00.000 --> 00:01.000\nA &amp; B\n'], 'lesson.vtt'))
  assert.match(vtt.text, /00:00:00,000 --> 00:00:01,000\nA & B/)
})

for (const [name, body] of [
  ['missing timestamp', 'not subtitles'], ['empty cue', '1\n00:00:00,000 --> 00:00:01,000\n'],
  ['overlap', srt + '\n2\n00:00:00,500 --> 00:00:02,000\nAnother.\n'],
  ['missing blank separator', srt + '2\n00:00:02,000 --> 00:00:03,000\nAnother.\n'],
  ['control character', srt.replace('condition', 'con\tdition')],
  ['too much cue text', srt.replace('A condition.', 'x'.repeat(2001))],
] as const) test(`paired subtitle rejects ${name} before starting video upload`, async () => {
  await assert.rejects(paired.readUploadSubtitle(new File([body], 'bad.srt')))
})

/** Exercise the real component around a controlled resumable uploader; upload.ts owns its wire tests. */
function mountUpload(t: TestContext) {
  let instance: any, exposed: any, allowed = true, hashCalls = 0
  let inspect = async (_file: File): Promise<'supported' | 'unknown' | 'unsupported'> => 'unknown'
  const completed: any[][] = [], busyEvents: boolean[] = []
  const original = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { localStorage: null } })
  t.after(() => original ? Object.defineProperty(globalThis, 'window', original) : Reflect.deleteProperty(globalThis, 'window'))
  class ControlledUploader {
    state: any = { phase: 'idle', filename: '', size: 0, hashedBytes: 0, snapshot: null, resumedParts: 0,
      retryAttempt: 0, error: '', storageAvailable: true, maxVideoBytes: upload.MAX_UPLOAD_BYTES }
    file: File | null = null
    calls = 0; pauseNext = false; failNext = false; rejectPreflight = false; mismatchHash = false
    discardCalls = 0; failDiscard = false
    changed: (state: any) => void
    dependencies: any
    constructor(changed: (state: any) => void, dependencies: any) { this.changed = changed; this.dependencies = dependencies; instance = this }
    get busy() { return ['preflight', 'hashing', 'checking', 'uploading', 'merging', 'discarding'].includes(this.state.phase) }
    get canResume() { return !!this.file && ['paused', 'error'].includes(this.state.phase) }
    emit(update: any) { this.state = { ...this.state, ...update }; this.changed(this.state) }
    checkLimit() { this.emit({ maxVideoBytes: upload.MAX_UPLOAD_BYTES }) }
    async start(file: File) {
      this.calls++
      if (this.rejectPreflight) { this.rejectPreflight = false; throw new upload.UploadError('UPLOAD_FILE_EXCEEDS_LIMIT') }
      this.file = file
      this.emit({ phase: 'hashing', filename: file.name, size: file.size, snapshot: null })
      const sourceHash = await this.dependencies.hashFile(file, new AbortController().signal, () => {})
      if (this.pauseNext || this.failNext) {
        this.emit({ phase: this.pauseNext ? 'paused' : 'error' }); this.pauseNext = this.failNext = false; return null
      }
      const video = { id, original_filename: file.name, size_bytes: file.size,
        content_hash: this.mismatchHash ? 'b'.repeat(64) : sourceHash,
        content_url: `/api/videos/${id}/content`, media_validation_status: 'HEADER_CHECKED', created_at: '2026-12-02T00:00:00Z' }
      this.emit({ phase: 'completed', snapshot: { status: 'COMPLETED', video } })
      return video
    }
    resume() { return this.file ? this.start(this.file) : Promise.resolve(null) }
    discard() {
      this.discardCalls++
      if (this.failDiscard) { this.failDiscard = false; this.emit({ phase: 'error' }); return Promise.resolve() }
      this.file = null; this.emit({ phase: 'idle' }); return Promise.resolve()
    }
    destroy() {}
    pause() { this.emit({ phase: 'paused' }) }
  }
  const component = compileHostComponent(new URL('../UploadPanel.vue', import.meta.url), {
    './upload': { ...upload, ResumableUploader: ControlledUploader }, './pairedUpload': paired,
    './localMp4Compatibility': { checkWorkbenchMp4: (file: File) => inspect(file) },
    './mediaCompatibility': compatibility,
    './fileHash': { hashFileInWorker: async (file: File) => { hashCalls++; return hash(file) } },
  })
  const root = hostNode('root')
  hostRenderer.render(h(defineComponent({ setup: () => () => h(component, {
    ref: (value: any) => { exposed = value }, canStart: () => allowed,
    onComplete: (...values: any[]) => completed.push(values), onBusy: (value: boolean) => busyEvents.push(value),
  }) })), root)
  const stop = () => hostRenderer.render(null, root)
  t.after(stop)
  return { root, completed, busyEvents, uploader: () => instance, run: (files?: File[]) => exposed.uploadFiles(files),
    stop, disallow: () => { allowed = false }, hashCalls: () => hashCalls, inspectWith: (next: typeof inspect) => { inspect = next },
    input: () => allHostNodes(root).find(n => n.type === 'input')!, text: () => hostText(root) }
}

test('one accessible chooser accepts the pair, validates early and emits only registered video plus subtitle', async t => {
  const ui = mountUpload(t)
  assert.ok('multiple' in ui.input().props && ui.input().props.multiple !== false)
  assert.match(ui.input().props.accept, /\.srt/)
  assert.equal(ui.input().props['aria-describedby'], 'upload-files-help')
  await ui.run([new File(['bad'], 'bad.srt'), videoFile()])
  assert.equal(ui.uploader().calls, 0)
  assert.equal(ui.hashCalls(), 0)
  assert.equal(ui.completed.length, 0)
  assert.match(ui.text(), /字幕格式有误/)
  await ui.run([subtitleFile(), videoFile()])
  assert.equal(ui.completed.length, 1)
  assert.equal(ui.completed[0]![1].text, srt)
  assert.equal(ui.completed[0]![0].content_hash, await hash(videoFile()))
  assert.equal(ui.busyEvents.at(-1), false)
})

test('known incompatible MP4 files are rejected before starting a single or paired upload', async t => {
  const ui = mountUpload(t)
  const rejected = videoFile()
  const tested: File[] = []
  ui.inspectWith(async file => { tested.push(file); return file === rejected ? 'unsupported' : 'unknown' })
  await ui.run([rejected])
  await ui.run([rejected, subtitleFile()])
  await flushHost()
  assert.deepEqual(tested, [rejected, rejected])
  assert.equal(ui.uploader().calls, 0)
  assert.equal(ui.hashCalls(), 0)
  assert.equal(ui.completed.length, 0)
  assert.match(ui.text(), /未开始上传/)
  assert.equal(ui.input().props.disabled, false)

  await ui.run([videoFile(), subtitleFile()])
  await flushHost()
  assert.equal(ui.completed[0]![1].text, srt)
  assert.doesNotMatch(ui.text(), /未开始上传/)
})

test('a rejected replacement leaves the paused upload and matching subtitle resumable', async t => {
  const ui = mountUpload(t)
  ui.uploader().pauseNext = true
  await ui.run([videoFile(), subtitleFile()])
  ui.inspectWith(async () => 'unsupported')
  await ui.run([new File(['different encoding'], 'other.mp4')])
  assert.equal(ui.uploader().calls, 1)
  assert.equal(ui.uploader().canResume, true)
  await ui.run()
  assert.equal(ui.completed[0]![0].original_filename, 'lesson.mp4')
  assert.equal(ui.completed[0]![1].text, srt)
})

for (const kind of ['pauseNext', 'failNext'] as const) {
  test(`paired identity survives same-page ${kind} and resume`, async t => {
    const ui = mountUpload(t)
    ui.uploader()[kind] = true
    await ui.run([videoFile(), subtitleFile()])
    assert.equal(ui.completed.length, 0)
    await ui.run()
    assert.equal(ui.completed.length, 1)
    assert.equal(ui.completed[0]![1].text, srt)
  })
}

test('failed replacement preflight does not move the old file subtitle onto another upload', async t => {
  const ui = mountUpload(t)
  ui.uploader().pauseNext = true
  await ui.run([videoFile(), subtitleFile()])
  ui.uploader().rejectPreflight = true
  await ui.run([new File(['different video'], 'other.mp4'), new File([srt.replace('condition', 'replacement')], 'other.srt')])
  await ui.run()
  assert.equal(ui.completed.length, 1)
  assert.equal(ui.completed[0]![0].original_filename, 'lesson.mp4')
  assert.equal(ui.completed[0]![1].text, srt)
})

test('explicit new video selection and mismatched registration never inherit the prior paired subtitle', async t => {
  const ui = mountUpload(t)
  ui.uploader().pauseNext = true
  await ui.run([videoFile(), subtitleFile()])
  await ui.run([new File(['different'], 'lesson.mp4')])
  assert.equal(ui.completed[0]![1], undefined, 'Matching name alone is not subtitle identity')
  ui.uploader().mismatchHash = true
  await ui.run([videoFile(), subtitleFile()])
  assert.equal(ui.completed[1]![1], undefined)
})

test('reading a replacement subtitle hides paused controls and rejects an already queued discard click', async t => {
  const ui = mountUpload(t)
  ui.uploader().pauseNext = true
  await ui.run([videoFile(), subtitleFile()]); await flushHost()
  const oldDiscard = allHostNodes(ui.root).find(n => n.type === 'button' && hostText(n) === '放弃本次上传')!
  const pending = deferred<ArrayBuffer>(), subtitle = new File([srt], 'replacement.srt')
  Object.defineProperty(subtitle, 'arrayBuffer', { value: () => pending.promise })
  const task = ui.run([videoFile(), subtitle]); await flushHost()
  assert.match(ui.text(), /正在校验配套字幕/)
  assert.ok(!allHostNodes(ui.root).some(n => n.props.class === 'upload-controls'))
  await oldDiscard.props.onClick()
  assert.equal(ui.uploader().discardCalls, 0)
  pending.resolve(new TextEncoder().encode(srt).buffer)
  await task; await flushHost()
  assert.equal(ui.completed.length, 1)
  assert.equal(ui.completed[0]![1].name, 'replacement.srt')
  assert.equal(ui.busyEvents.at(-1), false)
})

test('retryable discard failure preserves the active upload subtitle binding', async t => {
  const ui = mountUpload(t)
  ui.uploader().pauseNext = true
  await ui.run([videoFile(), subtitleFile()]); await flushHost()
  ui.uploader().failDiscard = true
  const discard = allHostNodes(ui.root).find(n => n.type === 'button' && hostText(n) === '放弃本次上传')!
  await discard.props.onClick(); await flushHost()
  assert.equal(ui.uploader().canResume, true)
  await ui.run()
  assert.equal(ui.completed[0]![1].text, srt)
})

for (const change of ['unmount', 'permission'] as const) {
  test(`late subtitle reads cannot start uploading after ${change}`, async t => {
    const ui = mountUpload(t), pending = deferred<ArrayBuffer>(), file = subtitleFile()
    Object.defineProperty(file, 'arrayBuffer', { value: () => pending.promise })
    const task = ui.run([videoFile(), file])
    await flushHost()
    assert.equal(ui.uploader().calls, 0)
    if (change === 'unmount') ui.stop()
    else ui.disallow()
    pending.resolve(new TextEncoder().encode(srt).buffer)
    await task
    assert.equal(ui.uploader().calls, 0)
    assert.equal(ui.completed.length, 0)
  })
}

function workbenchFixture(overrides: Record<string, any> = {}) {
  const script = parse(readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')).descriptor.scriptSetup!.content
  const ast = ts.createSourceFile('workbench.ts', script, ts.ScriptTarget.ES2022, true)
  const method = ast.statements.find(n => ts.isFunctionDeclaration(n) && n.name?.text === 'uploaded')!
  const reset = ast.statements.find(n => ts.isExpressionStatement(n) && n.getText(ast).startsWith('watch(selectedVideoId, () => { newRunSettings.value = false }'))!
  assert.ok(method && reset)
  const targetVideo = { id, content_hash: 'a'.repeat(64), size_bytes: 4, original_filename: 'lesson.mp4' }
  const state: Record<string, any> = { stopped: false, videos: ref([]), selectionVersion: 1, uploadSelectionVersion: 1,
    editorsDirty: ref(false), editorsPending: ref(false), selectedSrt: ref(null), srtReceipt: ref(null), srtReading: ref(false),
    analysisRoughCutReceipt: ref(null),
    selectedVideoId: ref('old'), activeTab: ref('task'), newRunSettings: ref(false), notice: ref(''), srtReadVersion: 0,
    importedSubtitleFailed: ref(false), srtError: ref(''), transcriptMode: ref('asr'),
    cancelImportedSubtitleRead: () => {}, selectVideo: () => {}, refresh: async () => {}, nextTick, watch,
    document: { getElementById: () => null } }
  Object.assign(state, overrides)
  const code = ts.transpileModule(reset.getText(ast) + '\n' + method.getText(ast) + '\nreturn uploaded;',
    { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const uploaded = new Function(...Object.keys(state), code)(...Object.values(state))
  return { state, video: targetVideo, uploaded }
}

test('registration stages subtitles for a new analysis without a pre-flush reset hiding continuation settings', async () => {
  const ui = workbenchFixture(), subtitle: AnalysisSrt = { name: 'lesson.srt', text: srt, sha256: 'b'.repeat(64) }
  await ui.uploaded(ui.video, subtitle)
  await nextTick()
  assert.deepEqual(ui.state.selectedSrt.value, subtitle)
  assert.equal(ui.state.transcriptMode.value, 'srt')
  assert.equal(ui.state.newRunSettings.value, true)
  assert.match(ui.state.notice.value, /已配对视频与字幕，跳过语音转写/)
})

test('an original subtitle receipt discovered on the uploaded video prevents staging a new body', async () => {
  const receipt = ref<unknown>(null)
  const ui = workbenchFixture({ srtReceipt: receipt, selectVideo: () => { receipt.value = { original: true } } })
  await ui.uploaded(ui.video, { name: 'new.srt', text: srt, sha256: 'c'.repeat(64) })
  assert.equal(ui.state.selectedVideoId.value, id)
  assert.equal(ui.state.selectedSrt.value, null)
  assert.deepEqual(receipt.value, { original: true })
  assert.match(ui.state.notice.value, /未替换原提交/)
})

for (const guard of ['selectionVersion', 'editorsDirty', 'editorsPending', 'selectedSrt', 'srtReceipt', 'srtReading'] as const) {
  test(`registered paired upload preserves current work when ${guard} is protected`, async () => {
    const ui = workbenchFixture(guard === 'selectionVersion' ? { selectionVersion: 2 } : {})
    if (guard !== 'selectionVersion') ui.state[guard].value = ['selectedSrt', 'srtReceipt'].includes(guard) ? { original: true } : true
    const before = ui.state.selectedSrt.value
    await ui.uploaded(ui.video, { name: 'new.srt', text: srt, sha256: 'c'.repeat(64) })
    assert.equal(ui.state.videos.value.length, 1, 'Registration remains visible even when automatic staging is blocked')
    assert.equal(ui.state.selectedVideoId.value, 'old')
    assert.equal(ui.state.selectedSrt.value, before)
  })
}
