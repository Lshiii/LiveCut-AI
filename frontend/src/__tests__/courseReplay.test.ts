import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test, { type TestContext } from 'node:test'
import { h, ref } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { parseTopicTime, topicTime } from '../topics.ts'
import { transcriptTime } from '../transcriptSearch.ts'
import { parseLocalOtio } from '../../preview/localOtio.ts'
import { cs50VideoSha256, cs50VideoUrl } from '../../preview/cs50RangeSource.ts'
import * as cs50Cut from '../../preview/cs50Cut.ts'
import * as courseExamples from '../../preview/courseExamples.ts'
import * as courseJoins from '../../preview/courseJoins.ts'
import * as localChatCut from '../../preview/localChatCut.ts'
import * as chatOutline from '../../preview/chatOutline.ts'
import * as quickCut from '../../preview/quickCut.ts'
import * as spellingHints from '../../preview/spellingHints.ts'
import { localSrtForParts, type LocalCue } from '../../preview/localCut.ts'
import { readCs50Timeline } from '../../preview/localDemoTransfer.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const officialVideo = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4'
const bundledTimeline = readFileSync(new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url), 'utf8')

function fixture(t: TestContext, clipboard?: { writeText(url: string): Promise<void> }, extra = '', page = 'replay.html?lang=zh-CN&src=https://test.invalid/injected.mp4') {
  const downloads: Blob[] = []
  const start = t.mock.fn()
  const source = t.mock.fn(() => ({}))
  class TestDocument extends EventTarget {}
  const document = Object.assign(new TestDocument(), { documentElement: { lang: '' }, title: '', hidden: false, activeElement: null })
  const location = { href: 'https://test.invalid/' + page + extra + '#fragment' }
  const globals = { document, Document: TestDocument, location,
    history: { replaceState(_: unknown, _title: string, url: string) { location.href = url } },
    __CS50_ROUGH_CUT_OTIO__: bundledTimeline, window: { innerHeight: 800 }, navigator: { clipboard } }
  const original = Object.keys(globals).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)] as const)
  for (const [name, value] of Object.entries(globals)) Object.defineProperty(globalThis, name, { value, configurable: true })
  const root = hostNode('root')
  t.after(() => {
    try { hostRenderer.render(null, root) } finally {
      for (const [name, descriptor] of original) {
        if (descriptor) Object.defineProperty(globalThis, name, descriptor)
        else Reflect.deleteProperty(globalThis, name)
      }
    }
  })
  const share = compileHostComponent(new URL('../../preview/PreviewShareFeedback.vue', import.meta.url), {})
  const compareJoin = compileHostComponent(new URL('../../preview/CourseJoinCompare.vue', import.meta.url), {
    '../src/topics': { topicTime },
  })
  const lines = compileHostComponent(new URL('../../preview/CourseLines.vue', import.meta.url), {
    '../src/topics': { topicTime }, '../src/transcriptSearch': { transcriptTime },
  })
  const load = t.mock.fn(async (_signal: AbortSignal): Promise<readonly LocalCue[]> => [
    { id: 1, start_ms: 1500, end_ms: 3700, text: 'ID is Foo' },
    { id: 2, start_ms: 4500, end_ms: 6000, text: 'flip these around' },
  ])
  const chat = compileHostComponent(new URL('../../preview/LocalChatCut.vue', import.meta.url), {
    './quickCut': quickCut, './spellingHints': spellingHints,
    '../src/transcriptSearch': { transcriptTime }, './localChatCut': localChatCut, './chatOutline': chatOutline, './ChatOutlinePicker.vue': { default: { render: () => null }, __esModule: true }, './local-chat-cut.css': {},
    '../src/useMp4Export': { downloadBlob: (blob: Blob) => downloads.push(blob) },
  })
  const component = compileHostComponent(new URL('../../preview/CourseReplay.vue', import.meta.url), {
    '../src/editTimeline': editTimeline, '../src/sequencePreview': { SequencePreview }, '../src/topics': { parseTopicTime, topicTime },
    '../src/transcriptSearch': { transcriptTime },
    '../src/useMp4Export': { downloadBlob: (blob: Blob) => downloads.push(blob),
      useMp4Export: () => ({ supported: true, progress: ref(null), stopping: ref(false), feedback: ref(null), cancel() {}, start }) },
    './cs50RangeSource': { createCs50RangeSource: source, cs50VideoSha256, cs50VideoUrl },
    './cs50Cut': cs50Cut, './courseExamples': courseExamples, './CourseLines.vue': { default: lines, __esModule: true },
    './courseJoins': courseJoins, './CourseJoinCompare.vue': { default: compareJoin, __esModule: true },
    './cs50Transcript': { loadCs50Transcript: load },
    './LocalChatCut.vue': { default: chat, __esModule: true },
    './localOtio': { parseLocalOtio }, './replay.css': {}, './PreviewShareFeedback.vue': share,
  })
  hostRenderer.render(h(component), root)
  const findById = (id: string) => {
    const node = allHostNodes(root).find(node => node.props.id === id)
    assert.ok(node, id)
    return node
  }
  const video = findById('course-replay-video')
  Object.assign(video, { readyState: 0, duration: 7411.625, load() {},
    getAttribute: (name: string) => video[name] ?? null, removeAttribute: (name: string) => { delete video[name] },
    getBoundingClientRect: () => ({ top: 100, bottom: 480 }),
  })
  const emit = (prop: string, type: string) => video.props[prop]({ target: video, type })
  return { document, root, findById, video, emit, downloads, start, source, load }
}

function trialCaptions() {
  return [
    { id: 1, start_ms: 1200, end_ms: 4200, text: 'Nested lists.' },
    { id: 2, start_ms: 23000, end_ms: 26000, text: 'Sass inheritance.' },
  ]
}

test('the two-topic entry loads only on click, then exposes export only for an applied cut', async t => {
  const { root, findById, load, video, source, start } = fixture(t)
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const present = (id: string) => allHostNodes(root).some(node => node.props.id === id)
  const exportRecorded = findById('course-replay-mp4').props.onClick
  load.mock.mockImplementationOnce(async () => trialCaptions())
  assert.equal(load.mock.callCount(), 0)
  await click('course-topic-start')
  assert.equal(load.mock.callCount(), 1)
  assert.equal(video.src, undefined)
  assert.equal(findById('chat-cut-brief').value, 'nested lists\nSass inheritance')
  assert.ok(present('course-replay-pending'))
  assert.equal(present('course-replay-share'), false)
  assert.equal(present('course-replay-mp4'), false)
  exportRecorded()
  assert.equal(source.mock.callCount(), 0)
  await click('quick-cut-apply')
  assert.equal(new URL(location.href).searchParams.get('cut'), '1200-4200,23000-26000')
  assert.equal(present('quick-cut-replace'), false)
  assert.ok(present('course-replay-share'))
  await click('course-replay-mp4')
  assert.deepEqual((start.mock.calls[0]!.arguments as unknown as [{ parts: unknown }])[0].parts,
    [{ start_ms: 1200, end_ms: 4200 }, { start_ms: 23000, end_ms: 26000 }])
  await click('chat-cut-undo')
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  await click('quick-cut-apply')
  assert.ok(present('quick-cut-replace'))
  await click('chat-cut-open')
  assert.ok(present('course-replay-mp4'))
  assert.equal(load.mock.callCount(), 1)
})

test('the named landing example fills in a localized brief without fetching or sharing it', async t => {
  const { root, findById, video, load } = fixture(t, undefined, '&try=selectors&brief=untrusted')
  const field = findById('course-brief')
  assert.equal(field.value, courseExamples.selectorBrief['zh-CN'])
  allHostNodes(root).find(node => node.props.lang === 'en')!.props.onClick()
  await flushHost()
  assert.equal(field.value, courseExamples.selectorBrief.en)
  assert.equal(load.mock.callCount(), 0)
  load.mock.mockImplementationOnce(async () => [{ id: 1, start_ms: 1200, end_ms: 4200, text: 'CSS selectors.' }])
  await field.parent!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(findById('chat-cut-seconds').value, 60)
  assert.ok(findById('quick-cut-apply'))
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=en')
})

test('a new brief over the published edit stays local and undo restores all five clips', async t => {
  const { root, findById, video, load } = fixture(t, undefined, '&cut=' + courseExamples.quickCut)
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const cut = () => courseExamples.replayQuery(location.href).get('cut')
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'course-brief'))
  await click('course-remix')
  const field = findById('course-brief')
  assert.equal(field.value, courseExamples.selectorBrief['zh-CN'])
  field.props['onUpdate:modelValue']('一分钟讲清 CSS 选择器，跳过 Bootstrap')
  await click('course-remix')
  await click('course-remix')
  assert.match(findById('course-brief').value, /Bootstrap/)
  assert.equal(load.mock.callCount(), 0)
  load.mock.mockImplementationOnce(async () => [{ id: 1, start_ms: 1200, end_ms: 4200, text: 'CSS selectors.' }])
  await findById('course-brief').parent!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(findById('chat-cut-seconds').value, 60)
  assert.ok(findById('chat-mode'))
  await click('quick-cut-apply')
  assert.equal(cut(), courseExamples.quickCut)
  await click('quick-cut-replace')
  assert.equal(cut(), '1200-4200')
  await click('chat-cut-undo')
  assert.equal(cut(), courseExamples.quickCut)
  assert.ok(!location.href.includes('Bootstrap'))
  assert.equal(load.mock.callCount(), 1)
})

test('a repeated or custom example parameter is ignored', t => {
  const { findById, load } = fixture(t, undefined, '&try=selectors&try=untrusted')
  assert.match(findById('course-brief').value, /用两分钟/)
  assert.equal(load.mock.callCount(), 0)
})

test('the editable course brief is opt-in, survives cancellation and uses the active language until edited', async t => {
  const { root, findById, video, load } = fixture(t)
  const field = findById('course-brief')
  const send = () => field.parent!.props.onSubmit({ preventDefault() {} })
  assert.match(field.value, /用两分钟/)
  allHostNodes(root).find(node => node.props.lang === 'en')!.props.onClick()
  await flushHost()
  assert.match(field.value, /in two minutes/)
  const text = '嵌套列表与 Sass 继承，成片上限 40 秒'
  field.props['onUpdate:modelValue'](text)
  allHostNodes(root).find(node => node.props.lang === 'zh-CN')!.props.onClick()
  await flushHost()
  assert.equal(field.value, text)
  assert.equal(load.mock.callCount(), 0)
  const first = send()
  await send()
  await first
  await flushHost()
  assert.equal(field.value, text)
  assert.equal(load.mock.calls[0]!.arguments[0].aborted, true)
  assert.ok(!allHostNodes(root).some(n => n.props.id === 'chat-cut-brief'))
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await send()
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(findById('chat-cut-brief').value, text)
  assert.equal(findById('chat-cut-seconds').value, 40)
  assert.equal(findById('chat-cut-keywords').value, '')
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN')
  assert.ok(findById('course-replay-pending'))
  findById('quick-cut-apply').props.onClick()
  await flushHost()
  assert.ok(findById('quick-cut-replace'))
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN')
})

test('a pending manual change made while loading examples always needs confirmation and survives undo', async t => {
  const { findById, load } = fixture(t)
  load.mock.mockImplementationOnce(async () => trialCaptions())
  const pending = findById('course-topic-start').props.onClick()
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:19:48.750')
  await pending
  await flushHost()
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  await click('quick-cut-apply')
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  await click('quick-cut-replace')
  await click('chat-cut-undo')
  assert.equal(findById('course-replay-in-0').value, '01:19:48.750')
})

test('scrubbing at the join seeks to the second source interval and pause resumes on the cut clock', async t => {
  const { findById, load, video, emit, document } = fixture(t, undefined, '&cut=1200-4200,23000-26000')
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await findById('course-chat-load').props.onClick()
  await flushHost()
  const slider = findById('course-replay-seek')
  const drag = (ms: number) => slider.props.onInput({ target: { valueAsNumber: ms } })
  drag(2999)
  await flushHost()
  assert.equal(hostText(findById('course-replay-source-time')), '00:04.199')
  drag(3000)
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(hostText(findById('course-replay-source-time')), '00:23.000')
  slider.props.onChange()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 23)
  assert.equal(hostText(findById('course-replay-caption')), 'Sass inheritance.')
  video.currentTime = 24.125
  findById('course-replay-pause').props.onClick()
  await flushHost()
  assert.equal(video.paused, true)
  assert.equal(findById('course-replay-status').props['data-status'], 'paused')
  assert.equal(hostText(findById('course-replay-cut-time')), '00:04.125')
  findById('course-replay-pause').props.onClick()
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 24.125)
  assert.equal(video.paused, false)
  drag(1200)
  document.hidden = true
  document.dispatchEvent(new Event('visibilitychange'))
  document.hidden = false
  slider.props.onChange()
  assert.equal(video.src, undefined)
  assert.equal(video.paused, true)
})

test('scrubbing a pending clip cannot jump to the applied cut, and returning releases the source', async t => {
  const { findById, video, emit, root, load } = fixture(t)
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await findById('course-topic-start').props.onClick()
  await flushHost()
  allHostNodes(root).find(node => node.props['data-quick-cut-seek'] === 1)!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  const slider = findById('course-replay-seek')
  assert.equal(slider.props.max, 3000)
  slider.props.onInput({ target: { valueAsNumber: 1250 } })
  slider.props.onChange()
  assert.equal(video.currentTime, 24.25)
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  findById('course-replay-back').props.onClick()
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(slider.props.max, 113860)
})

test('reviewing a skipped line never applies it or enables sharing the preview', async t => {
  const { findById, video, emit, root, load } = fixture(t)
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await findById('course-topic-start').props.onClick()
  await flushHost()
  findById('chat-cut-exclude').props['onUpdate:modelValue']('Sass')
  await flushHost()
  findById('quick-cut-suggest').props.onClick()
  await flushHost()
  allHostNodes(root).find(node => node.props['data-skipped-start'] === 23000)!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.match(hostText(root), /这句话已被排除/)
  assert.equal(video.currentTime, 23)
  assert.equal(findById('course-replay-seek').props.max, 3000)
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'course-replay-share'))
  findById('course-replay-back').props.onClick()
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  assert.deepEqual(allHostNodes(root).filter(n => n.props['data-start-ms']).map(n => n.props['data-start-ms']), [1200])
})

test('course captions are opt-in, cancellable and retryable without losing the current cut', async t => {
  const { root, findById, load, video } = fixture(t, undefined, '&cut=0-3000')
  assert.equal(load.mock.callCount(), 0)
  const open = () => findById('course-chat-load').props.onClick()
  const pending = open()
  await open()
  await pending
  await flushHost()
  assert.ok(load.mock.calls[0]!.arguments[0].aborted)
  load.mock.mockImplementationOnce(async () => { throw new Error('Bad checksum') })
  await open()
  await flushHost()
  assert.match(hostText(root), /未能读取或核验/)
  await open()
  await flushHost()
  assert.ok(findById('chat-cut-prepare'))
  assert.equal(new URL(location.href).searchParams.get('cut'), '0-3000')
  assert.equal(video.src, undefined)
})

test('a local topic cut can be auditioned, trimmed and undone without sending a prompt or sharing the query', async t => {
  const { root, findById, video, emit, load, downloads } = fixture(t, undefined, '&cut=0-3000')
  load.mock.mockImplementationOnce(async () => [
    { id: 1, start_ms: 0, end_ms: 1000, text: 'Start.' },
    { id: 2, start_ms: 1000, end_ms: 3000, text: 'Watercolor.' },
    { id: 3, start_ms: 3000, end_ms: 5000, text: 'Next.' },
    { id: 4, start_ms: 20000, end_ms: 22000, text: 'Watercolor.' },
  ])
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const data = (key: string, value: string | number) => allHostNodes(root).find(node => node.props[(key === 'start-ms' ? 'data-' : 'data-quick-cut-') + key] === value)!
  const cut = () => new URL(location.href).searchParams.get('cut')
  await click('course-chat-load')
  findById('chat-cut-brief').props['onUpdate:modelValue']('Watercolor')
  await click('quick-cut-suggest')
  assert.equal(video.src, undefined)
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'chat-cut-prompt'))
  assert.ok(data('start-ms', 0))
  data('seek', 0).props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  await click('quick-cut-apply')
  const stale = findById('quick-cut-replace').props.onClick
  data('next', 0).props.onClick()
  await flushHost()
  await stale()
  assert.equal(video.src, undefined)
  assert.equal(cut(), '0-3000')
  assert.ok(data('start-ms', 20000))
  data('next', 0).props.onClick()
  await flushHost()
  await click('quick-cut-apply')
  data('edge', 'trimFirst').props.onClick()
  await flushHost()
  assert.equal(data('edge', 'trimFirst').props.disabled, true)
  assert.equal(data('next', 0).props.disabled, true)
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'quick-cut-replace'))
  await click('quick-cut-apply')
  await click('quick-cut-replace')
  assert.equal(cut(), '1000-5000')
  assert.ok(!location.href.includes('Watercolor'))
  assert.equal(downloads.length, 0)
  await click('chat-cut-undo')
  assert.equal(cut(), '0-3000')
  await click('quick-cut-reset')
  assert.ok(data('start-ms', 0))
})

test('course chat previews separately and applies, exports and undoes an edit preserving unsaved points', async t => {
  const { root, findById, video, emit, downloads } = fixture(t)
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const input = (id: string, value: string) => findById(id).props['onUpdate:modelValue'](value)
  await click('course-chat-load')
  input('course-replay-in-0', '01:19:42.250')
  await click('chat-cut-prepare')
  const id = findById('chat-cut-prompt').props.value.match(/[a-f0-9]{24}/)[0]
  input('chat-cut-answer', JSON.stringify({ id, ranges: [[1, 2]] }))
  await click('chat-cut-review')
  allHostNodes(root).find(node => node.props['data-chat-cut-seek'] === 0)!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 1.5)
  assert.equal(allHostNodes(root).find(node => node.type === 'progress')!.props.max, 4500)
  await click('chat-cut-apply')
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  await click('chat-cut-replace')
  assert.equal(new URL(location.href).searchParams.get('cut'), '1500-6000')
  assert.equal(video.src, undefined)
  await click('course-replay-srt')
  assert.match(await downloads[0]!.text(), /00:00:03,000 --> 00:00:04,500\nflip these around/)
  await click('chat-cut-undo')
  assert.equal(new URL(location.href).searchParams.has('cut'), false)
  assert.equal(findById('course-replay-in-0').value, '01:19:42.250')
  await click('chat-cut-apply')
  await click('chat-cut-replace')
  input('course-replay-in-0', '00:00:02.000')
  await flushHost()
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'chat-cut-undo'))
})

test('the recorded cut only loads the fixed source on request and cannot restart after cancellation', async t => {
  const { document, root, findById, video, emit } = fixture(t)
  assert.equal(document.documentElement.lang, 'zh-CN')
  assert.equal(video.src, undefined)
  assert.equal(video.playCalls, 0)
  assert.match(hostText(root), /02:03:31\.625 → 01:53\.860/)
  assert.match(hostText(root), /01:19:41\.000–01:20:31\.890/)
  assert.match(hostText(root), /02:00:17\.360–02:01:20\.330/)

  findById('course-replay-play').props.onClick()
  assert.equal(video.src, officialVideo)
  await flushHost()
  assert.equal(findById('course-replay-status').props['data-status'], 'loading')
  findById('course-replay-stop').props.onClick()
  assert.equal(video.src, undefined)
  const callsAfterStop = video.playCalls
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  assert.equal(video.playCalls, callsAfterStop)
  assert.equal(video.paused, true)
  await flushHost()
  assert.equal(findById('course-replay-status').props['data-status'], 'stopped')

  video.readyState = 0
  const second = allHostNodes(root).find(node => node.props['data-replay-part'] === 1)!
  second.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 7217.36)
  const progress = allHostNodes(root).find(node => node.type === 'progress')!
  assert.equal(progress.props.max, 113860)
  assert.equal(progress.props.value, 50890)
  document.hidden = true
  document.dispatchEvent(new Event('visibilitychange'))
  assert.equal(video.src, undefined)
  assert.equal(video.paused, true)
})

test('slow connections reveal the correct caption, offer a local sample and time out once', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { root, findById, video, emit, load } = fixture(t, undefined, '&cut=1200-4200,23000-26000&at=3000')
  const present = (id: string) => allHostNodes(root).some(node => node.props.id === id)
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await findById('course-lines-open').props.onClick()
  await flushHost()
  await findById('course-lines-open').props.onClick()
  findById('course-replay-play').props.onClick()
  await flushHost()
  assert.equal(findById('course-replay-play').props.disabled, true)
  assert.match(hostText(findById('course-buffer')), /连接 CS50.*00:23.000/)
  assert.equal(hostText(findById('course-buffer-line')), 'Sass inheritance.')
  t.mock.timers.tick(4499)
  await flushHost()
  assert.equal(present('course-slow'), false)
  t.mock.timers.tick(1)
  await flushHost()
  const fallback = allHostNodes(findById('course-slow')).find(node => node.type === 'a')!
  assert.equal(fallback.props.target, '_blank')
  assert.match(fallback.props.href, /local\.html.*sample=lesson/)
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onWaiting', 'waiting')
  await flushHost()
  assert.match(hostText(findById('course-buffer')), /缓冲选段/)
  assert.equal(present('course-slow'), true)
  t.mock.timers.tick(35_000)
  emit('onWaiting', 'waiting')
  t.mock.timers.tick(500)
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(findById('course-replay-status').props['data-status'], 'failed')
  assert.match(hostText(findById('course-replay-play')), /中断处重试/)
  assert.equal(present('course-buffer'), false)
  assert.equal(present('course-replay-restart'), false)
  assert.equal(present('course-replay-start'), true)
  assert.equal(load.mock.callCount(), 1)
})

test('manual retry resumes an isolated clip and stale loading messages cannot replace another selection', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { root, findById, video, emit } = fixture(t, undefined, '&cut=1200-4200,23000-26000,30000-33000')
  const select = (part: number) => allHostNodes(root).find(n => n.props['data-replay-part'] === part)!.props.onClick()
  select(0)
  t.mock.timers.tick(4000)
  select(1)
  t.mock.timers.tick(1000)
  await flushHost()
  assert.ok(!allHostNodes(root).some(n => n.props.id === 'course-slow'))
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  video.currentTime = 24.25
  emit('onTimeupdate', 'timeupdate')
  emit('onWaiting', 'waiting')
  await flushHost()
  assert.match(hostText(findById('course-buffer')), /00:24.250/)
  emit('onError', 'error')
  await flushHost()
  const calls = video.playCalls
  t.mock.timers.tick(45_000)
  assert.equal(video.playCalls, calls)
  assert.equal(video.src, undefined)
  assert.equal(findById('course-replay-status').props['data-status'], 'failed')
  findById('course-replay-play').props.onClick()
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 24.25)
  video.currentTime = 26
  emit('onTimeupdate', 'timeupdate')
  t.mock.timers.tick(50_000)
  await flushHost()
  assert.equal(findById('course-replay-status').props['data-status'], 'finished')
  assert.equal(video.paused, true)
  assert.ok(video.currentTime < 26)
})

test('stopping while captions arrive cancels both buffering timers without starting a new request', async t => {
  t.mock.timers.enable({ apis: ['setTimeout'] })
  const { root, findById, video, load } = fixture(t, undefined, '&cut=' + courseExamples.quickCut)
  let finish!: (cues: LocalCue[]) => void
  load.mock.mockImplementationOnce(() => new Promise(resolve => { finish = resolve }))
  findById('course-replay-play').props.onClick()
  await flushHost()
  t.mock.timers.tick(4600)
  await flushHost()
  assert.ok(findById('course-slow'))
  findById('course-replay-stop').props.onClick()
  const calls = video.playCalls
  finish(trialCaptions())
  t.mock.timers.tick(48_000)
  await flushHost()
  assert.equal(findById('course-replay-status').props['data-status'], 'stopped')
  assert.equal(video.src, undefined)
  assert.equal(video.playCalls, calls)
  assert.ok(!allHostNodes(root).some(n => n.props.id === 'course-buffer'))
})

test('the replay exports only applied points and preserves the recorded source fingerprint', async t => {
  const { findById, root, video, downloads, start, source } = fixture(t)
  const editPanel = findById('course-replay-editor')
  editPanel.focus = () => {}
  editPanel.scrollIntoView = () => {}
  const form = allHostNodes(editPanel).find(node => node.type === 'form')!
  const apply = () => form.props.onSubmit({ preventDefault() {} })
  const setPoint = (id: string, value: string) => {
    const input = findById(id)
    input.props['onUpdate:modelValue'](value)
  }
  findById('course-replay-edit').props.onClick()
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(source.mock.callCount(), 0)
  setPoint('course-replay-in-0', '02:00:30.000')
  apply()
  await flushHost()
  assert.match(hostText(root), /不重叠/)
  assert.match(hostText(root), /01:19:41\.000–01:20:31\.890/)
  setPoint('course-replay-in-0', '01:19:42.250')
  apply()
  await flushHost()
  assert.match(hostText(root), /01:19:42\.250–01:20:31\.890/)
  const otio = allHostNodes(editPanel).find(node => node.type === 'button' && hostText(node) === '导出当前 OTIO')!
  otio.props.onClick()
  const imported = parseLocalOtio(await downloads[0]!.text())
  assert.equal(imported.source.sha256, parseLocalOtio(bundledTimeline).source.sha256)
  assert.equal(imported.parts[0]?.start_ms, 4_782_250)
  findById('course-replay-mp4').props.onClick()
  assert.equal(source.mock.callCount(), 1)
  assert.deepEqual((start.mock.calls[0]?.arguments as unknown[])[0], {
    source: {}, parts: imported.parts, includeAudio: true, filename: 'cs50-web-cut.mp4',
    metadata: {
      title: 'CS50 Web Week 0 — edited excerpts', artist: 'Brian Yu',
      comment: 'Trimmed and joined using LiveCut AI. Source: https://cs50.harvard.edu/web/weeks/0/ · CC BY-NC-SA 4.0: https://cs50.harvard.edu/web/license/',
    },
  })
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.match(hostText(root), /01:19:41\.000–01:20:31\.890/)
})

test('playing an offscreen interval focuses and reveals the monitor', async t => {
  const { root, video } = fixture(t)
  const monitor = allHostNodes(root).find(node => node.type === 'section' && node.props.tabindex === '-1')!
  const calls: string[] = []
  monitor.focus = () => calls.push('focus')
  monitor.scrollIntoView = () => calls.push('scroll')
  const second = allHostNodes(root).find(node => node.props['data-replay-part'] === 1)!
  video.getBoundingClientRect = () => ({ top: -390, bottom: -160 })
  second.props.onClick()
  assert.deepEqual(calls, ['focus', 'scroll'])
  video.getBoundingClientRect = () => ({ top: 100, bottom: 480 })
  second.props.onClick()
  assert.deepEqual(calls, ['focus', 'scroll'])
})

test('the replay copies the localized public URL without passing along query and fragment data', async t => {
  const links: string[] = []
  const { root, findById, video } = fixture(t, { async writeText(url) { links.push(url) } })
  await findById('course-replay-share').props.onClick()
  await flushHost()
  assert.deepEqual(links, ['https://test.invalid/replay.html?lang=zh-CN'])
  assert.match(hostText(root), /已复制回放链接/)
  assert.equal(video.src, undefined)
})

test('a shared edit restores exact clocks and hands the same verified selection to the local editor', async t => {
  const cut = '4782250-4831890,7217360-7280330'
  const links: string[] = []
  const { root, findById, video } = fixture(t, { async writeText(text) { links.push(text) } }, '&cut=' + cut)
  assert.equal(video.src, undefined)
  assert.match(hostText(root), /01:19:42\.250–01:20:31\.890/)
  assert.match(hostText(root), /01:52\.610/)
  assert.equal(findById('course-replay-in-0').value, '01:19:42.250')
  const editor = allHostNodes(root).find(node => node.props.href?.startsWith('./local.html?'))!
  const staged = readCs50Timeline(new URL(editor.props.href, location.href).href)
  assert.ok(staged)
  const imported = parseLocalOtio(await staged.text())
  assert.deepEqual(imported.source, parseLocalOtio(bundledTimeline).source)
  assert.deepEqual(imported.parts, [{ start_ms: 4782250, end_ms: 4831890 }, { start_ms: 7217360, end_ms: 7280330 }])
  assert.equal(imported.includeAudio, true)
  allHostNodes(root).find(node => node.props.lang === 'en')!.props.onClick()
  await flushHost()
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:19:43.000')
  await findById('course-replay-share').props.onClick()
  assert.equal(links[0], 'https://test.invalid/replay.html?lang=en&cut=' + encodeURIComponent(cut))
  assert.equal(location.href, links[0])
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=en')
  assert.equal(editor.props.href, './local.html?lang=en&timeline=cs50')
  assert.doesNotMatch(hostText(root), /Replay link copied/)
})

test('an edit link only accepts one canonical millisecond inside the cut', () => {
  const read = (query: string) => cs50Cut.readCourseMoment(new URLSearchParams(query), 6000)
  assert.equal(read('at=0'), 0)
  assert.equal(read('at=5999'), 5999)
  for (const query of ['', 'at=', 'at=6000', 'at=-1', 'at=00', 'at=12.0', 'at=5e2', 'at=1&at=2',
    'at=1234567', 'at=0%0A', 'at=%2B1', 'at=one']) assert.equal(read(query), null, query)
})

test('transcript clips crossing lines to each retained interval on the edit clock', () => {
  const groups = cs50Cut.courseTranscript([
    { id: 1, start_ms: 1, end_ms: 30, text: 'spans both' },
    { id: 2, start_ms: 3, end_ms: 5, text: 'kept' },
    { id: 3, start_ms: 5, end_ms: 20, text: 'omitted' },
  ], [{ start_ms: 2, end_ms: 5 }, { start_ms: 20, end_ms: 35 }, { start_ms: 36, end_ms: 37 }])
  assert.deepEqual(groups.map(g => g.lines.map(l => [l.id, l.sourceMs, l.editMs, l.untilMs, l.partial])), [
    [[1, 2, 0, 3, true], [2, 3, 1, 3, false]], [[1, 20, 3, 13, true]], [],
  ])
})

test('a small overlap never hides a complete short cue or a meaningful fraction of a caption', () => {
  const span = { start_ms: 4000, end_ms: 8000 }
  const cues = [
    { id: 1, start_ms: 0, end_ms: 4190, text: 'tail' },
    { id: 2, start_ms: 4190, end_ms: 4210, text: 'OK' },
    { id: 3, start_ms: 7750, end_ms: 10000, text: 'exactly 250' },
    { id: 4, start_ms: 7790, end_ms: 8200, text: 'more than a quarter' },
    { id: 5, start_ms: 7800, end_ms: 8600, text: 'exact quarter' },
    { id: 6, start_ms: 7920, end_ms: 11500, text: 'head' },
  ]
  const groups = cs50Cut.courseTranscript(cues, [span])
  const clean = cs50Cut.courseCaptions(groups, false)
  assert.equal(clean.edges, 3)
  assert.deepEqual(clean.shown.map(line => line.id), [2, 3, 4])
  assert.deepEqual(groups[0]!.lines.map(line => line.id), [1, 2, 3, 4, 5, 6])
  assert.equal(clean.srt, localSrtForParts(cues.slice(1, 4), [span]))
  assert.equal(cs50Cut.courseCaptions(groups, true).srt, localSrtForParts(cues, [span]))
  const twice = cs50Cut.courseTranscript([cues[0]!], [{ start_ms: 100, end_ms: 3600 }, span])
  assert.equal(cs50Cut.courseCaptions(twice, false).shown.length, 1)
})

test('the course video, loading message and SRT follow one edge setting while the original lines stay inspectable', async t => {
  const { root, findById, video, emit, load, downloads } = fixture(t, undefined, '&cut=4000-8000')
  const points = location.href
  const cues = [
    { id: 1700, start_ms: 0, end_ms: 4190, text: 'Before' },
    { id: 1701, start_ms: 4190, end_ms: 7920, text: 'Inside' },
    { id: 1702, start_ms: 7920, end_ms: 11500, text: 'After' },
  ]
  load.mock.mockImplementationOnce(async () => cues)
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const subtitle = () => allHostNodes(root).find(node => node.props.id === 'course-replay-caption')
  await click('course-lines-open')
  assert.match(hostText(root), /仅供核对 · 190 msBefore/)
  assert.match(hostText(root), /仅供核对 · 80 msAfter/)
  await click('course-lines-srt')
  assert.equal(await downloads[0]!.text(), '1\n00:00:00,190 --> 00:00:03,920\nInside\n\n')
  await click('course-replay-play')
  assert.equal(hostText(findById('course-buffer-line')), 'Inside')
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(subtitle(), undefined)
  video.currentTime = 4.25
  emit('onTimeupdate', 'timeupdate')
  await flushHost()
  assert.equal(hostText(subtitle()!), 'Inside')
  video.currentTime = 7.93
  emit('onTimeupdate', 'timeupdate')
  await flushHost()
  assert.equal(subtitle(), undefined)
  findById('course-lines-edges').props['onUpdate:modelValue'](true)
  await flushHost()
  assert.equal(hostText(subtitle()!), 'After')
  await click('course-replay-srt')
  assert.equal(await downloads[1]!.text(), localSrtForParts(cues, [{ start_ms: 4000, end_ms: 8000 }]))
  findById('course-editor-edges').props['onUpdate:modelValue'](false)
  await flushHost()
  assert.equal(subtitle(), undefined)
  assert.equal(location.href, points)
  assert.equal(load.mock.callCount(), 1)
})

test('a shared moment shows both clocks before connecting and starts at the second source interval', async t => {
  const links: string[] = []
  const { root, findById, video, emit, downloads, load, source, start } = fixture(t, {
    async writeText(text) { links.push(text) },
  }, '&cut=1200-4200,23000-26000&at=3000')
  load.mock.mockImplementationOnce(async () => trialCaptions())
  const url = 'https://test.invalid/replay.html?lang=zh-CN&cut=1200-4200%2C23000-26000'
  assert.equal(location.href, url + '&at=3000')
  assert.equal(hostText(findById('course-replay-cut-time')), '00:03.000')
  assert.equal(hostText(findById('course-replay-source-time')), '00:23.000')
  assert.equal(load.mock.callCount(), 0)
  await findById('course-lines-open').props.onClick()
  await flushHost()
  assert.equal(video.src, undefined)
  assert.equal(source.mock.callCount() + start.mock.callCount(), 0)
  assert.equal(load.mock.callCount(), 1)
  const line = (at: number) => allHostNodes(root).find(node => node.props['data-line-ms'] === at)!
  assert.equal(line(3000).props['aria-current'], 'time')
  assert.match(hostText(line(3000)), /Sass inheritance/)
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'chat-cut-brief'))
  findById('course-lines-srt').props.onClick()
  assert.equal(await downloads[0]!.text(), localSrtForParts(trialCaptions(), [
    { start_ms: 1200, end_ms: 4200 }, { start_ms: 23000, end_ms: 26000 },
  ]))
  allHostNodes(root).find(node => node.props['data-share-ms'] === 3000)!.props.onClick()
  await flushHost()
  assert.match(hostText(root), /已复制带播放位置的链接/)
  await findById('course-replay-share').props.onClick()
  await flushHost()
  assert.deepEqual(links, [url + '&at=3000', url])
  assert.doesNotMatch(hostText(root), /已复制带播放位置的链接/)
  findById('course-replay-play').props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 23)
  line(0).props.onClick()
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 1.2)
  assert.equal(line(0).props['aria-current'], 'time')
  allHostNodes(root).find(node => node.props.lang === 'en')!.props.onClick()
  await flushHost()
  assert.equal(location.href, url.replace('zh-CN', 'en') + '&at=3000')
  findById('course-replay-stop').props.onClick()
  await findById('course-topic-start').props.onClick()
  await flushHost()
  assert.equal(load.mock.callCount(), 1)
  assert.equal(findById('chat-cut-brief').value, 'nested lists\nSass inheritance')
  assert.ok(!allHostNodes(root).some(node => node.props['data-share-ms'] !== undefined))
})

test('manual line links follow applied edits and cannot outlive a changed cut', async t => {
  const { root, findById, load } = fixture(t, undefined, '&cut=1200-4200,23000-26000&at=3000')
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await findById('course-lines-open').props.onClick()
  await flushHost()
  const share = async (ms: number) => {
    allHostNodes(root).find(node => node.props['data-share-ms'] === ms)!.props.onClick()
    await flushHost()
    return findById('course-line-share-url').props.value
  }
  assert.equal(await share(0), 'https://test.invalid/replay.html?lang=zh-CN&cut=1200-4200%2C23000-26000&at=0')
  assert.equal(findById('course-line-share-url').selectCalls, 1)
  findById('course-replay-in-0').props['onUpdate:modelValue']('00:00:01.250')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'course-line-share-url' || node.props.id === 'course-replay-start'))
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN&cut=1250-4200%2C23000-26000')
  assert.match(hostText(root), /部分保留/)
  assert.equal(await share(2950), location.href + '&at=2950')
})

test('a bad playback position preserves the valid cut and caption failure leaves playback available', async t => {
  const { root, findById, video, load } = fixture(t, undefined, '&cut=1200-4200&at=3000')
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN&cut=1200-4200')
  assert.match(hostText(root), /播放位置无效/)
  load.mock.mockImplementationOnce(async () => { throw new Error('Bad checksum') })
  await findById('course-lines-open').props.onClick()
  await flushHost()
  assert.match(hostText(findById('course-lines-open')), /重试读取字幕/)
  assert.equal(video.src, undefined)
  findById('course-replay-play').props.onClick()
  assert.equal(video.src, officialVideo)
  await findById('course-lines-open').props.onClick()
  await flushHost()
  assert.equal(load.mock.callCount(), 2)
  assert.equal(findById('course-lines-open').props['aria-expanded'], true)
})

for (const [page, cut, lang, seconds] of [
  ['course.html', courseExamples.quickCut, 'zh-CN', '01:56.990'],
  ['course.en.html', courseExamples.quickCut, 'en', '01:56.990'],
  ['minute.html', courseExamples.speechCut, 'zh-CN', '00:59.650'],
  ['minute.en.html', courseExamples.speechCut, 'en', '00:59.650'],
] as const) {
  test(page + ' shares only the published cut, preserves the playback offset and strips unrelated fields', async t => {
    const links: string[] = []
    const target = 'https://test.invalid/' + page
    const { root, document, findById, load, video } = fixture(t,
      { async writeText(text) { links.push(text) } }, '?at=900&src=private&brief=private', page)
    assert.equal(document.documentElement.lang, lang)
    assert.ok(hostText(root).includes(seconds))
    assert.equal(location.href, target + '?at=900')
    assert.equal(video.src, undefined)
    assert.equal(load.mock.callCount(), 0)
    await findById('course-replay-share').props.onClick()
    assert.equal(links[0], target)
    const editor = allHostNodes(root).find(node => node.props.href?.includes('&timeline=cs50'))!
    assert.equal(new URL(editor.props.href, location.href).searchParams.get('cut'), cut)
    const other = lang === 'zh-CN' ? 'en' : 'zh-CN'
    allHostNodes(root).find(node => node.props.lang === other)!.props.onClick()
    await flushHost()
    assert.equal(location.href, new URL(courseExamples.replayPath(cut, other) + '?at=900', target).href)
  })
}

test('custom edits and older links round-trip through the same validated player', async t => {
  const { root, findById } = fixture(t, undefined, '?cut=1200-4200&at=50', 'minute.html')
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN&cut=1200-4200&at=50')
  assert.match(hostText(root), /00:03.000/)
  assert.doesNotMatch(hostText(root), /本机转写粗剪/)
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN')
})

test('the five-clip demo describes only its recorded ranges and reset restores these ranges after editing', async t => {
  const { root, findById, document, load, video, emit } = fixture(t, undefined, '&cut=' + courseExamples.quickCut)
  const joins = () => allHostNodes(root).filter(node => node.props['data-review-join'] !== undefined)
  assert.match(document.title, /两小时/)
  assert.equal(location.href, 'https://test.invalid/course.html')
  assert.match(hostText(root), /01:56.990/)
  assert.match(hostText(root), /Make one beginner-friendly recap/)
  assert.ok(allHostNodes(root).some(node => node.props.href === courseExamples.quickDoc))
  assert.deepEqual(joins().map(node => node.props['data-review-join']), [1, 4])
  assert.equal(video.src, undefined)
  assert.equal(load.mock.callCount(), 0)
  joins()[0]!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 4748.05)
  assert.equal(load.mock.callCount(), 1)
  assert.equal(findById('course-lines-open').props['aria-expanded'], false)
  assert.equal(findById('course-caption-toggle').props['aria-pressed'], true)
  joins()[1]!.props.onClick()
  await flushHost()
  assert.equal(video.currentTime, 7223.21)
  assert.equal(load.mock.callCount(), 1)
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:18:50.611')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.doesNotMatch(hostText(root), /Make one beginner-friendly recap|Agent 初剪/)
  assert.ok(location.href.startsWith('https://test.invalid/replay.html?lang=zh-CN&cut=4730611-'))
  assert.equal(joins().length, 0)
  assert.equal(allHostNodes(root).some(node => node.props.href === courseExamples.quickDoc), false)
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.match(hostText(root), /01:56.990/)
  assert.equal(joins().length, 2)
  assert.equal(location.href, 'https://test.invalid/course.html')
})

test('the assistant edit replays the inspected color change and drops attribution when trimmed', async t => {
  const { root, findById, load, video, emit } = fixture(t, undefined, '&cut=' + courseExamples.responsiveCut)
  const record = () => allHostNodes(root).some(node => node.props.href === courseExamples.assistantDoc)
  assert.ok(record())
  assert.match(hostText(root), /00:56.850/)
  assert.match(hostText(root), /600 和 599 像素/)
  assert.doesNotMatch(hostText(root), /Make one beginner-friendly recap/)
  assert.equal(video.src, undefined)
  assert.equal(load.mock.callCount(), 0)
  allHostNodes(root).find(node => node.props['data-review-join'] === 2)!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 5363.46)
  assert.equal(load.mock.callCount(), 1)
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:28:29.761')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.equal(record(), false)
  assert.doesNotMatch(hostText(root), /Codex|助手选段/)
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.ok(record())
  assert.match(hostText(root), /00:56.850/)
})

test('the paired ASR replay points to the real join and can be compared to the frame-checked cut', async t => {
  const { root, findById, load, video, emit } = fixture(t, undefined, '&cut=' + courseExamples.speechCut)
  const hrefs = () => allHostNodes(root).map(node => node.props.href).filter(Boolean)
  const record = courseExamples.quickDoc + '#video-only'
  assert.ok(hrefs().includes(record))
  assert.ok(hrefs().includes('./replay.html?lang=zh-CN&cut=' + encodeURIComponent(courseExamples.responsiveCut)))
  assert.match(hostText(root), /00:59.650/)
  assert.match(hostText(root), /2 个选段 · 原片时间/)
  assert.match(hostText(root), /回放字幕来自 CS50/)
  assert.doesNotMatch(hostText(root), /Codex|Sass|5 个选段/)
  assert.equal(video.src, undefined)
  assert.equal(load.mock.callCount(), 0)
  allHostNodes(root).find(node => node.props['data-review-join'] === 1)!.props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 5363.14)
  assert.equal(load.mock.callCount(), 1)
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:28:48.151')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.ok(!hrefs().includes(record))
  assert.doesNotMatch(hostText(root), /本机转写粗剪/)
  findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.ok(hrefs().includes(record))
})

test('restoring a gap previews both clocks, exports only the applied interval and undoes the shared moment', async t => {
  const { root, findById, video, emit, start, downloads, load } = fixture(t, undefined, '', 'minute.html?at=49000')
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const present = (id: string) => allHostNodes(root).some(node => node.props.id === id)
  const progress = () => findById('course-replay-seek').props.max
  const original = location.href
  const exportOld = findById('course-replay-mp4').props.onClick
  assert.equal(load.mock.callCount(), 0)
  assert.equal(video.src, undefined)
  assert.match(hostText(root), /00:37\.990 · 剪掉了 8\.4 s/)
  await click('course-join-start')
  assert.equal(video.src, officialVideo)
  assert.equal(present('course-replay-share'), false)
  assert.equal(present('course-replay-mp4'), false)
  assert.match(hostText(findById('course-join-impact')), /01:08\.050.*8\.05 s/)
  assert.ok(!present('course-cut-over'))
  assert.equal(location.href, original)
  exportOld()
  assert.equal(start.mock.callCount(), 0)
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.equal(video.currentTime, 5363.14)
  assert.equal(progress(), 14400)
  video.currentTime = 5368.24
  emit('onTimeupdate', 'timeupdate')
  await flushHost()
  assert.equal(hostText(findById('course-replay-cut-time')), '00:05.100')
  await click('course-join-current')
  assert.equal(progress(), 6000)
  assert.equal(video.currentTime, 5363.14)
  assert.equal(findById('course-join-current').props['aria-pressed'], true)
  video.currentTime = 5366.15
  emit('onTimeupdate', 'timeupdate')
  await flushHost()
  assert.equal(video.currentTime, 5374.54)
  assert.equal(location.href, original)
  await click('course-join-with')
  assert.equal(progress(), 14400)
  await click('course-join-apply')
  assert.equal(video.src, undefined)
  assert.equal(progress(), 68050)
  assert.match(hostText(findById('course-cut-over')), /超出原要求 8\.05 秒（上限 60 秒）/)
  assert.equal(findById('course-replay-mp4').props['aria-describedby'], 'course-cut-over')
  const alternative = allHostNodes(findById('course-cut-over')).find(node => node.type === 'a')!
  assert.equal(alternative.props.target, '_blank')
  assert.equal(alternative.props.href, courseExamples.replayPath(courseExamples.refinedCut, 'zh-CN'))
  assert.deepEqual([...new URL(location.href).searchParams], [['lang', 'zh-CN'], ['cut', '5328150-5396200']])
  assert.ok(!present('course-join-compare'))
  assert.ok(!present('course-replay-in-1'))
  assert.doesNotMatch(hostText(root), /本机转写粗剪/)
  await click('course-replay-mp4')
  const expected = [{ start_ms: 5328150, end_ms: 5396200 }]
  assert.deepEqual((start.mock.calls[0]!.arguments as unknown as [{ parts: unknown }])[0].parts, expected)
  const otio = allHostNodes(findById('course-replay-editor')).find(node => node.type === 'button' && hostText(node) === '导出当前 OTIO')!
  otio.props.onClick()
  assert.deepEqual(parseLocalOtio(await downloads[0]!.text()).parts, expected)
  await click('course-join-undo')
  assert.equal(progress(), 59650)
  assert.ok(!present('course-cut-over'))
  assert.equal(findById('course-replay-mp4').props['aria-describedby'], undefined)
  assert.equal(location.href, original)
  assert.equal(hostText(findById('course-replay-cut-time')), '00:49.000')
  assert.match(hostText(root), /本机转写粗剪/)
})

test('reopening the continuous lecture example remembers the brief but timing changes lose the curated explanation', async t => {
  const { root, findById, video, load } = fixture(t, undefined, '&cut=' + courseExamples.continuousCut)
  const notice = () => allHostNodes(root).find(n => n.props.id === 'course-cut-over')
  assert.match(hostText(notice()!), /8\.05 秒/)
  const applyEnd = async (at: string) => {
    findById('course-replay-out-0').props['onUpdate:modelValue'](at)
    allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
    await flushHost()
  }
  allHostNodes(root).find(n => n.props.lang === 'en')!.props.onClick()
  await flushHost()
  assert.match(hostText(notice()!), /60s brief by 8\.05s/)
  await applyEnd('01:29:48.151')
  assert.match(hostText(notice()!), /60s brief by 0\.001s/)
  assert.doesNotMatch(hostText(root), /59\.03s|Continuous take/)
  await applyEnd('01:29:48.150')
  assert.equal(notice(), undefined)
  await findById('course-replay-reset').props.onClick()
  await flushHost()
  assert.match(hostText(notice()!), /8\.05s/)
  assert.equal(load.mock.callCount(), 0)
  assert.equal(video.src, undefined)
})

test('the 59.03 second manual alternative keeps the operation and offers the uncut take without claiming AI selection', async t => {
  const { root, findById, video, load } = fixture(t, undefined, '&cut=' + courseExamples.refinedCut)
  assert.equal(findById('course-replay-seek').props.max, 59030)
  assert.match(hostText(root), /人工精剪/)
  assert.doesNotMatch(hostText(root), /助手选段|本机转写粗剪|超出原要求|Sass/)
  const hrefs = () => allHostNodes(root).map(n => n.props.href)
  assert.ok(hrefs().includes('./minute.html'))
  assert.ok(hrefs().includes(courseExamples.replayPath(courseExamples.continuousCut, 'zh-CN')))
  assert.equal(load.mock.callCount(), 0)
  assert.equal(video.src, undefined)
  await findById('course-join-start').props.onClick()
  await flushHost()
  assert.match(hostText(findById('course-join-impact')), /01:00\.400.*0\.4 s/)
  await findById('course-join-apply').props.onClick()
  await flushHost()
  assert.match(hostText(findById('course-cut-over')), /0\.4 秒/)
  assert.doesNotMatch(hostText(root), /人工精剪|59\.03 秒人工版/)
  await findById('course-join-undo').props.onClick()
  await flushHost()
  assert.match(hostText(root), /人工精剪/)
  assert.doesNotMatch(hostText(root), /超出原要求/)
})

test('restoring a join cannot overwrite dirty time fields, and closing or retrying has no edit side effects', async t => {
  const { root, findById, emit, video } = fixture(t, undefined, '', 'course.en.html')
  const original = location.href
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:18:50.611')
  const join = allHostNodes(root).find(node => node.props['data-compare-gap'] === 4)!
  join.props.onClick()
  await flushHost()
  assert.equal(findById('course-join-apply').props.disabled, true)
  assert.match(hostText(root), /02:08\.870.*8\.87 s/)
  await click('course-join-apply')
  assert.equal(location.href, original)
  assert.equal(findById('course-replay-in-0').value, '01:18:50.611')
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  video.currentTime = 7228.01
  emit('onTimeupdate', 'timeupdate')
  emit('onError', 'error')
  await flushHost()
  assert.equal(findById('course-replay-status').props['data-status'], 'failed')
  await click('course-replay-play')
  emit('onLoadedmetadata', 'loadedmetadata')
  await flushHost()
  assert.equal(video.currentTime, 7228.01)
  await click('course-join-back')
  assert.equal(location.href, original)
  assert.equal(findById('course-replay-in-0').value, '01:18:50.611')
  assert.equal(findById('course-replay-seek').props.max, 116990)
  assert.equal(video.src, undefined)
  assert.equal(allHostNodes(root).some(node => node.props.id === 'course-join-undo'), false)
})

test('an applied topic cut can compare its join, undo the restored gap and still undo the topic cut', async t => {
  const { root, findById, load } = fixture(t)
  const original = location.href
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const option = () => allHostNodes(root).find(n => n.props['data-compare-gap'] === 1)
  load.mock.mockImplementationOnce(async () => trialCaptions())
  await click('course-topic-start')
  assert.equal(option(), undefined)
  await click('quick-cut-apply')
  const saved = location.href
  option()!.props.onClick()
  await flushHost()
  await click('course-join-apply')
  assert.equal(new URL(location.href).searchParams.get('cut'), '1200-26000')
  await click('course-join-undo')
  assert.equal(location.href, saved)
  await click('chat-cut-undo')
  assert.equal(location.href, original)
})

test('successive restores keep the original budget and undo in reverse order', async t => {
  const { root, findById } = fixture(t, undefined, '', 'course.html')
  const click = async (id: string) => { await findById(id).props.onClick(); await flushHost() }
  const compare = async (index: number) => {
    allHostNodes(root).find(node => node.props['data-compare-gap'] === index)!.props.onClick()
    await flushHost()
  }
  const original = location.href
  await compare(4)
  await click('course-join-apply')
  const first = location.href
  await compare(1)
  assert.match(hostText(findById('course-join-impact')), /02:31\.680.*31\.68 s/)
  await click('course-join-apply')
  assert.equal(findById('course-replay-seek').props.max, 151680)
  await click('course-join-undo')
  assert.equal(location.href, first)
  await click('course-join-undo')
  assert.equal(location.href, original)
  await compare(1)
  await click('course-join-apply')
  await click('course-replay-reset')
  assert.ok(!allHostNodes(root).some(node => node.props.id === 'course-join-undo'))
})

test('course join options use exact gap boundaries and never let review bypass the remote delivery cap', () => {
  const span = (start_ms: number, end_ms: number) => ({ start_ms, end_ms })
  const rows = (parts: ReturnType<typeof span>[]) => courseJoins.courseJoins(parts, 250_000, 60000)
  const current = [span(35, 99), span(30099, 31000)]
  const row = rows(current).get(1)!
  assert.deepEqual(row.current, current)
  assert.deepEqual(row.restored, [span(35, 31000)])
  assert.equal(row.total, 30965)
  assert.equal(row.over, 0)
  assert.equal(row.canApply, true)
  assert.equal(rows([span(0, 1000), span(31001, 32000)]).size, 0)
  assert.equal(rows([span(0, 1000), span(1000, 32000)]).size, 0)
  assert.equal(rows([span(0, 1000), span(999, 32000)]).size, 0)
  assert.equal(rows([span(0, 0), span(1000, 1200)]).size, 0)
  assert.equal(rows([span(0, 50000), span(51000, 180001)]).get(1)!.canApply, false)
  assert.equal(rows([span(0, 50000), span(51000, 180000)]).get(1)!.canApply, true)
})

test('caption failure never blocks the five-clip player or forces an automatic retry', async t => {
  const { root, findById, load, video, emit } = fixture(t, undefined, '&cut=' + courseExamples.quickCut)
  load.mock.mockImplementationOnce(async () => { throw new Error('offline') })
  findById('course-replay-play').props.onClick()
  video.readyState = 1
  emit('onLoadedmetadata', 'loadedmetadata')
  emit('onPlaying', 'playing')
  await flushHost()
  assert.match(hostText(root), /未能读取英文字幕/)
  assert.equal(findById('course-replay-status').props['data-status'], 'playing')
  assert.equal(findById('course-replay-mp4').props.disabled, false)
  findById('course-replay-play').props.onClick()
  await flushHost()
  assert.equal(load.mock.callCount(), 1)
  await findById('course-lines-open').props.onClick()
  await flushHost()
  assert.equal(load.mock.callCount(), 2)
  assert.equal(findById('course-lines-open').props['aria-expanded'], true)
})

test('only the exact published Sass cut can claim its brief and measured result', async t => {
  const { root, findById, document, load } = fixture(t, undefined, '&cut=7205610-7233950,7245950-7271730&at=28340')
  assert.match(document.title, /Sass/)
  assert.match(hostText(root), /DeepSeek Flash/)
  assert.match(hostText(root), /Skip Bootstrap/)
  assert.equal(hostText(findById('course-replay-source-time')), '02:00:45.950')
  findById('course-replay-in-0').props['onUpdate:modelValue']('02:00:05.611')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.doesNotMatch(hostText(root), /DeepSeek Flash|Skip Bootstrap/)
  assert.doesNotMatch(document.title, /Sass/)
  assert.equal(load.mock.callCount(), 0)
})

test('only the four recorded CSS intervals show the specific explanation and its provenance', async t => {
  const cut = '4518980-4524510,4533930-4548320,4553270-4561670,4570580-4597380'
  const { root, findById, load } = fixture(t, undefined, '&cut=' + cut)
  assert.match(hostText(root), /57 条英文字幕/)
  assert.match(hostText(root), /交换顺序/)
  assert.equal(load.mock.callCount(), 0)
  const editor = allHostNodes(root).find(node => node.props.href?.startsWith('./local.html?'))!
  const staged = readCs50Timeline(new URL(editor.props.href, location.href).href)!
  const imported = parseLocalOtio(await staged.text())
  assert.equal(imported.parts.map(p => p.start_ms + '-' + p.end_ms).join(','), cut)
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:15:19.000')
  allHostNodes(root).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  assert.doesNotMatch(hostText(root), /57 条英文字幕|交换顺序/)
  assert.match(hostText(root), /选段 4/)
})

test('the original selection is clearly identified when a shared cut is invalid', async t => {
  const { root, video, source } = fixture(t, undefined, '&cut=1-100,99-200&at=100')
  assert.match(hostText(root), /链接中的剪点无效/)
  assert.match(hostText(root), /01:19:41\.000–01:20:31\.890/)
  assert.equal(location.href, 'https://test.invalid/replay.html?lang=zh-CN')
  assert.equal(source.mock.callCount(), 0)
  assert.equal(video.src, undefined)
})

test('an old clipboard result cannot claim a newly applied cut was shared', async t => {
  let finish!: () => void
  const { root, findById } = fixture(t, { writeText: () => new Promise(resolve => { finish = resolve }) })
  const copying = findById('course-replay-share').props.onClick()
  findById('course-replay-in-0').props['onUpdate:modelValue']('01:19:42.250')
  allHostNodes(findById('course-replay-editor')).find(node => node.type === 'form')!.props.onSubmit({ preventDefault() {} })
  await flushHost()
  finish()
  await copying
  await flushHost()
  assert.doesNotMatch(hostText(root), /已复制回放链接/)
  assert.equal(new URL(location.href).searchParams.get('cut'), '4782250-4831890,7217360-7280330')
})

test('course edits of one to twelve ranges must be unambiguous and valid on the same original clock', () => {
  const duration = 7411625
  const ranges = Array.from({ length: 12 }, (_, i) => `${i * 2000}-${i * 2000 + 1000}`).join(',')
  assert.equal(cs50Cut.readCourseCut(new URLSearchParams({ cut: ranges }), duration)?.length, 12)
  assert.equal(cs50Cut.readCourseCut(new URLSearchParams({ cut: '1-2' }), duration)?.length, 1)
  for (const query of [
    'cut=', 'cut=0-1,', 'cut=0-1,,2-3', 'cut=' + ranges + ',25000-26000', 'cut=1-2,3-4&cut=0-1,2-3',
    'cut=0-100,99-120', 'cut=1-1,2-3', 'cut=0-1,2-7411626', 'cut=0-179999,200000-200002',
    'cut=-1-1,2-3', 'cut=0-1.5,2-3', 'cut=0-1,2-3%0A', 'cut=https://remote.invalid/clip',
  ]) {
    assert.equal(cs50Cut.readCourseCut(new URLSearchParams(query), duration), null, query)
  }
  assert.deepEqual(cs50Cut.readCourseCut(new URLSearchParams('cut=0-90000,7321625-7411625'), duration),
    [{ start_ms: 0, end_ms: 90000 }, { start_ms: 7321625, end_ms: 7411625 }])
})

test('clipboard denial provides a plain link without stealing focus after the viewer has moved away', async t => {
  let deny!: () => void
  const { document, root, findById } = fixture(t, {
    writeText: () => new Promise((_resolve, reject) => { deny = () => reject(new Error('denied')) }),
  })
  const copy = findById('course-replay-share').props.onClick()
  Object.assign(document, { activeElement: findById('course-replay-play') })
  deny()
  await copy
  await flushHost()
  const url = findById('course-replay-share-url')
  assert.equal(url.props.value, 'https://test.invalid/replay.html?lang=zh-CN')
  const close = allHostNodes(root).find(node => node.type === 'button' && hostText(node) === '关闭链接')!
  close.props.onClick()
  await flushHost()
  assert.equal(allHostNodes(root).some(node => node.props.id === url.props.id), false)
})
