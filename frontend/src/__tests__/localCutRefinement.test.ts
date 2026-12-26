import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test, { type TestContext } from 'node:test'
import { defineComponent, h, ref, shallowRef } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import * as cutJoins from '../../preview/cutJoins.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { topicTime } from '../topics.ts'
import * as demoOtio from '../../preview/demoOtio.ts'
import { decodeLocalBrowserDraft, encodeLocalBrowserDraft, type LocalDraftEdit } from '../../preview/localBrowserDraft.ts'
import * as localCut from '../../preview/localCut.ts'
import * as localChatCut from '../../preview/localChatCut.ts'
import * as chatOutline from '../../preview/chatOutline.ts'
import * as localCorrections from '../../preview/localCorrections.ts'
import * as soundAlikes from '../../preview/soundAlikes.ts'
import * as spellingHints from '../../preview/spellingHints.ts'
import * as quickCut from '../../preview/quickCut.ts'
import { transcriptTime } from '../transcriptSearch.ts'
import * as localMediaPair from '../../preview/localMediaPair.ts'
import { localVideoMime } from '../localVideo.ts'
import { manualCutParts, type ManualCutEntry } from '../../preview/manualCut.ts'
import { useLocalOtioImport } from '../../preview/useLocalOtioImport.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const SRT = '1\n00:00:04,500 --> 00:00:08,500\nFirst\n\n'
  + '2\n00:00:08,000 --> 00:00:10,500\nOverlapping\n\n'
  + '3\n00:00:13,500 --> 00:00:26,500\nClipped at the source end\n'
const PARTS = [{ start_ms: 4500, end_ms: 10500 }, { start_ms: 13500, end_ms: 25000 }]
const OLD_RANGES = [{ id: 7, start_ms: 1000, end_ms: 2500 }]
const labels = {
  en: { refine: 'Refine cut by time', time: 'By time', subtitles: 'By subtitles', keep: 'Keep subtitle ',
    source: 'Play source', copied: 'Subtitle ranges copied to time editing.' },
  'zh-CN': { refine: '按时间微调', time: '按时间', subtitles: '按字幕', keep: '保留第 ',
    source: '播放原片', copied: '已将字幕选段复制到按时间剪辑。' },
}

class ControlledPreview extends SequencePreview {
  constructor(changed: ConstructorParameters<typeof SequencePreview>[0]) {
    super(changed, { setTimeout: () => 1, clearTimeout: () => {} })
  }
}

async function fixture(t: TestContext, locale: keyof typeof labels = 'en', timeline?: File) {
  const root = hostNode('root'), text = labels[locale]
  const nodes = () => allHostNodes(root)
  const findButton = (label: string) => nodes().find(node => node.type === 'button' && hostText(node).trim() === label)
  const button = (label: string) => { const node = findButton(label); assert.ok(node, `Expected button: ${label}`); return node }
  const drafts: { file: File; duration: number; edit: LocalDraftEdit }[] = []
  const exports: { blob: Blob; filename: string }[] = []
  const renders: { source: File; parts: typeof PARTS; includeAudio: boolean }[] = []
  class TestDocument {}
  const globals = {
    window: { setTimeout, clearTimeout, requestAnimationFrame: () => 0, cancelAnimationFrame: () => {} },
    location: { href: `http://test/local.html?lang=${locale}${timeline ? '&timeline=cs50-rough-cut' : ''}` },
    HTMLMediaElement: { HAVE_CURRENT_DATA: 2 },
    Document: TestDocument,
    document: Object.assign(new TestDocument(), {
      documentElement: {},
      getElementById: (id: string) => nodes().find(node => node.props.id === id) ?? null,
      createElement: () => {
        const listeners = new Map<string, () => void>()
        return { src: '', duration: 25, videoHeight: 180, videoWidth: 320, readyState: 2,
          addEventListener: (name: string, listener: () => void) => listeners.set(name, listener),
          removeEventListener: (name: string) => listeners.delete(name),
          removeAttribute() { this.src = '' },
          load() { if (this.src) queueMicrotask(() => listeners.get('loadeddata')?.()) } }
      },
    }),
  }
  for (const [key, value] of Object.entries(globals)) {
    const descriptor = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { value, configurable: true })
    t.after(() => descriptor ? Object.defineProperty(globalThis, key, descriptor) : Reflect.deleteProperty(globalThis, key))
  }
  const scrubber = defineComponent({ props: ['parts', 'positionMs'], emits: ['seek'],
    setup: (props, { emit }) => () => h('button', { 'data-cut-parts': JSON.stringify(props.parts),
      'data-cut-position': props.positionMs, onClick: () => emit('seek', 4500) }, 'Seek cut by test') })
  const manual = defineComponent({ props: ['ranges'], emits: ['update:ranges'],
    setup: (props, { emit }) => () => h('button', { 'data-manual-ranges': JSON.stringify(props.ranges),
      onClick: (event: { ranges: ManualCutEntry[] }) => emit('update:ranges', event.ranges) }, 'Set ranges by test') })
  const draft = defineComponent({ emits: ['save'], setup: (_props, { emit }) => () =>
    h('button', { onClick: () => emit('save') }, 'Save draft by test') })
  const empty = defineComponent({ render: () => null })
  const joinReview = compileHostComponent(new URL('../../preview/LocalJoinReview.vue', import.meta.url), {
    '../src/topics': { topicTime }, './local-join-review.css': {},
  })
  const chat = compileHostComponent(new URL('../../preview/LocalChatCut.vue', import.meta.url), {
    './quickCut': quickCut, './soundAlikes': soundAlikes, './spellingHints': spellingHints,
    '../src/transcriptSearch': { transcriptTime }, './localChatCut': localChatCut, './chatOutline': chatOutline, './ChatOutlinePicker.vue': { default: { render: () => null }, __esModule: true }, './local-chat-cut.css': {},
    '../src/useMp4Export': { downloadBlob: (blob: Blob, filename: string) => exports.push({ blob, filename }) },
  })
  const proof = compileHostComponent(new URL('../../preview/LocalProofPanel.vue', import.meta.url), {
    './spellingHints': spellingHints,
    '../src/topics': { topicTime }, './localCorrections': localCorrections, './local-proof.css': {},
    '../src/useMp4Export': { downloadBlob: (blob: Blob, filename: string) => exports.push({ blob, filename }) },
  })
  const otio = compileHostComponent(new URL('../../preview/LocalOtioPanel.vue', import.meta.url), {
    '../src/topics': { topicTime }, './local-otio-panel.css': {},
  })
  const component = compileHostComponent(new URL('../../preview/LocalCutApp.vue', import.meta.url), {
    '../src/CutScrubber.vue': { default: scrubber, __esModule: true },
    '../src/editTimeline': editTimeline, '../src/sequencePreview': { SequencePreview: ControlledPreview },
    '../src/topics': { topicTime },
    './LocalDraftPanel.vue': { default: draft, __esModule: true },
    './LocalChatCut.vue': { default: chat, __esModule: true },
    './LocalProofPanel.vue': { default: proof, __esModule: true },
    './LocalSpeechPanel.vue': { default: empty, __esModule: true },
    './LocalManualRanges.vue': { default: manual, __esModule: true },
    './LocalJoinReview.vue': { default: joinReview, __esModule: true }, './cutJoins': cutJoins,
    './LocalOfflinePanel.vue': { default: empty, __esModule: true },
    './LocalOtioPanel.vue': { default: otio, __esModule: true },
    './demoOtio': demoOtio, './localCut': localCut, './localMediaPair': localMediaPair,
    './manualCut': { manualCutParts }, '../src/localVideo': { localVideoMime },
    './localDemoTransfer': {
      readCs50Timeline: (href: string) => {
        assert.equal(href, globals.location.href)
        return timeline ?? null
      },
      readLocalDemoTransfer: () => null,
    },
    '../src/localMp4': { bufferedLimitMs: 180_000, maxLocalMp4Ms: 600_000, prepareLocalMp4: async () => {} },
    './useLocalOtioImport': { useLocalOtioImport },
    './useLocalBrowserDraft': { useLocalBrowserDraft: () => ({
      pending: shallowRef(null), reading: ref(false), feedback: shallowRef(null), progress: ref(null), cancel: () => {},
      save: (file: File, duration: number, edit: LocalDraftEdit) => drafts.push({ file, duration, edit: structuredClone(edit) }),
    }) },
    '../src/useMp4Export': { downloadBlob: (blob: Blob, filename: string) => exports.push({ blob, filename }),
      useMp4Export: () => ({ supported: true, progress: ref(null), stopping: ref(false), feedback: ref(null),
        cancel: () => {}, start: (request: typeof renders[number]) => renders.push(request) }) },
    './preview.css': {}, './local-cut.css': {},
  })
  hostRenderer.render(h(component), root)
  t.after(() => hostRenderer.render(null, root))
  const choose = (id: string, file: File) => nodes().find(node => node.props.id === id)!.props.onChange({
    currentTarget: { files: { item: () => file }, value: file.name } })
  let video: ReturnType<typeof hostNode>
  const patchVideo = () => {
    video = nodes().find(node => node.type === 'video')!
    Object.assign(video, { duration: 25, videoHeight: 180, videoWidth: 320, load: () => {},
      getAttribute: (name: string) => video.props[name], removeAttribute: (name: string) => { delete video.props[name] } })
  }
  const mediaEvent = (type: string) => video.props['on' + type[0]!.toUpperCase() + type.slice(1)]({ currentTarget: video, type })
  const openVideo = async (file: File) => {
    await choose('local-video', file)
    await flushHost()
    patchVideo()
    mediaEvent('loadedmetadata')
    await flushHost()
  }
  const keep = async (number: number, checked: boolean) => {
    const label = text.keep + number + (locale === 'zh-CN' ? ' 条字幕' : '')
    nodes().find(node => node.props['aria-label'] === label)!.props.onChange({ currentTarget: { checked } })
    await flushHost()
  }
  const file = new File(['same local source bytes'], 'source.mp4', { type: 'video/mp4' })
  if (!timeline) {
    await openVideo(file)
    await choose('local-subtitles', new File([SRT], 'same.srt'))
    await flushHost()
    for (const number of [1, 2, 3]) await keep(number, true)
  }
  const click = async (label: string) => { await button(label).props.onClick(); await flushHost() }
  const ranges = () => JSON.parse(button('Set ranges by test').props['data-manual-ranges']) as ManualCutEntry[]
  const parts = () => {
    const value = findButton('Seek cut by test')?.props['data-cut-parts']
    return value ? JSON.parse(value) : []
  }
  const setRanges = async (ranges: ManualCutEntry[]) => {
    button('Set ranges by test').props.onClick({ ranges }); await flushHost()
  }
  const existingRanges = async () => {
    await click(text.time); await setRanges(OLD_RANGES); await click(text.subtitles)
  }
  const isSubtitleMode = () => button(text.subtitles).props['aria-pressed'] === true
  const byId = (id: string) => nodes().find(node => node.props.id === id)
  const search = async (query: string) => {
    byId('local-subtitle-query')!.props['onUpdate:modelValue'](query)
    await flushHost()
  }
  const rangeBoundary = async (id: number) => {
    const control = nodes().find(node => node.props['data-cue-range'] === id)
    assert.ok(control && !control.props.disabled)
    control.props.onClick()
    await flushHost()
  }
  return { root, nodes, get video() { return video }, patchVideo, openVideo, file, text, button, findButton, click, choose, keep,
    ranges, parts, setRanges, existingRanges, isSubtitleMode, mediaEvent, drafts, exports, renders, byId, search, rangeBoundary }
}

async function chatEdit(t: TestContext, locale: keyof typeof labels = 'en') {
  const ui = await fixture(t, locale)
  const control = (name: string) => {
    const node = ui.byId('chat-cut-' + name)
    assert.ok(node, `Expected chat control: ${name}`)
    return node
  }
  const input = async (name: string, value: string | number) => {
    control(name).props['onUpdate:modelValue'](value)
    await flushHost()
  }
  const press = async (name: string) => {
    const { disabled, onClick } = control(name).props
    assert.ok(!disabled, `Disabled chat control: ${name}`)
    await onClick()
    await flushHost()
  }
  const prepare = async () => {
    await press('prepare')
    const prompt: string = control('prompt').props.value
    const example = prompt.split('\n').find(line => line.startsWith('{'))
    assert.ok(example)
    const { id } = JSON.parse(example)
    assert.ok(id)
    return JSON.stringify({ id, ranges: [[3, 3]] })
  }
  await press('open')
  await input('brief', 'Keep the last explanation.')
  const reply = await prepare()
  const review = async (answer = reply) => {
    await input('answer', answer)
    await press('review')
  }
  return Object.assign(ui, { control, input, press, prepare, reply, review })
}

const JOIN_LINES = '1\n00:00:02,000 --> 00:00:06,000\nA full sentence.\n\n'
  + '2\n00:00:08,000 --> 00:00:11,000\nIf the screen is red,\n\n'
  + '3\n00:00:11,000 --> 00:00:13,500\nwe can see the warning.\n\n'
  + '4\n00:00:13,500 --> 00:00:20,000\nBut some people may miss it.\n'
const JOIN_RANGES = [{ id: 41, start_ms: 2000, end_ms: 6000 }, { id: 68, start_ms: 13500, end_ms: 20000 }]

test('compare a join without mutating the cut, confirm a longer in point and restore the exact edit', async t => {
  const ui = await fixture(t)
  await ui.choose('local-subtitles', new File([JOIN_LINES], 'context.srt'))
  await flushHost()
  await ui.click(ui.text.time)
  await ui.setRanges(JOIN_RANGES)
  await ui.click('Seek cut by test')
  const position = () => ui.button('Seek cut by test').props['data-cut-position']
  const join = async (id: string) => { await ui.byId('join-' + id)!.props.onClick(); await flushHost() }
  assert.equal(position(), 4500)
  assert.match(hostText(ui.byId('join-warning')!), /transition/)
  await join('play')
  assert.equal(ui.video.paused, false)
  assert.equal(ui.video.currentTime, 3)
  ui.video.currentTime = 6.02
  ui.mediaEvent('timeupdate')
  await flushHost()
  assert.equal(ui.video.currentTime, 13.5)
  await join('toggle')
  assert.match(hostText(ui.byId('join-proposal')!), /If the screen is red, we can see the warning\./)
  await join('compare')
  ui.video.currentTime = 6.01
  ui.mediaEvent('timeupdate')
  await flushHost()
  assert.equal(ui.video.currentTime, 8)
  assert.deepEqual(ui.ranges(), JOIN_RANGES)
  await join('compare')
  assert.equal(ui.video.paused, true)
  assert.equal(position(), 4500)
  await join('add')
  assert.equal(ui.video.currentTime, 8)
  assert.equal(position(), 4000)
  assert.deepEqual(ui.ranges(), [JOIN_RANGES[0], { ...JOIN_RANGES[1], start_ms: 8000 }])
  await ui.click('Save draft by test')
  assert.deepEqual(ui.drafts[0]!.edit.ranges, [{ start_ms: 2000, end_ms: 6000 }, { start_ms: 8000, end_ms: 20000 }])
  await join('undo')
  assert.equal(position(), 4500)
  assert.deepEqual(ui.ranges(), JOIN_RANGES)
  await join('toggle')
  await join('add')
  const oldUndo = ui.byId('join-undo')!.props.onClick
  await ui.setRanges(OLD_RANGES)
  await oldUndo()
  await flushHost()
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.equal(ui.byId('join-undo'), undefined)
})

test('compare against the applied chat limit and preserve chat undo after undoing an addition', async t => {
  const ui = await chatEdit(t)
  await ui.choose('local-subtitles', new File([JOIN_LINES], 'context.srt'))
  await flushHost()
  if (!ui.control('open').props['aria-expanded']) await ui.press('open')
  await ui.input('brief', 'Explain the warning in at most 12 seconds.')
  const answer = JSON.parse(await ui.prepare())
  await ui.review(JSON.stringify({ ...answer, ranges: [[1, 1], [4, 4]] }))
  await ui.press('apply')
  assert.ok(ui.byId('join-toggle'))
  await ui.byId('join-toggle')!.props.onClick()
  await flushHost()
  assert.match(hostText(ui.byId('join-over')!), /4 s/)
  assert.equal(ui.byId('local-cut-over'), undefined)
  await ui.byId('join-add')!.props.onClick()
  await flushHost()
  assert.match(hostText(ui.byId('local-cut-over')!), /12s brief by 4s/)
  assert.equal(ui.byId('chat-cut-undo'), undefined)
  await ui.byId('join-undo')!.props.onClick()
  await flushHost()
  assert.equal(ui.byId('local-cut-over'), undefined)
  assert.equal(ui.ranges()[1]!.start_ms, 13500)
  await ui.press('undo')
  assert.deepEqual(ui.ranges(), [])
})

test('local topics share the existing timeline undo, keep a pending AI reply and fail closed on a missing subject', async t => {
  const ui = await chatEdit(t)
  const quick = async (action: string) => {
    const control = ui.byId('quick-cut-' + action)
    assert.ok(control && !control.props.disabled)
    await control.props.onClick()
    await flushHost()
  }
  await ui.existingRanges()
  await ui.input('brief', 'Overlapping\nUnicorn')
  await ui.input('seconds', 12)
  await ui.review(await ui.prepare())
  const original = ui.control('answer').value
  assert.ok(original.includes('ranges'))
  await quick('suggest')
  assert.equal(ui.byId('chat-cut-answer'), undefined)
  assert.match(hostText(ui.root), /Unicorn/)
  assert.match(hostText(ui.byId('quick-cut-apply')!), /matched clips only/)
  await quick('apply')
  const stale = ui.byId('quick-cut-replace')!.props.onClick
  await ui.press('prepare')
  assert.equal(ui.control('answer').value, original)
  await stale()
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  await quick('suggest')
  await quick('apply')
  await quick('replace')
  assert.deepEqual(ui.parts(), [PARTS[0]])
  await ui.press('undo')
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.deepEqual(ui.parts(), PARTS)
  await ui.input('brief', 'Unicorn')
  await quick('suggest')
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.equal(ui.exports.length, 0)
  assert.equal(ui.renders.length, 0)
})

test('chat replies require the current prompt id and valid JSON, even after a successful review', async t => {
  const ui = await chatEdit(t)
  await ui.input('seconds', 20)
  assert.equal(ui.byId('chat-cut-answer'), undefined)
  const current = await ui.prepare()
  assert.notEqual(current, ui.reply)
  await ui.review(ui.reply)
  assert.match(hostText(ui.control('error')), /different prompt/)
  assert.equal(ui.control('answer').props['aria-invalid'], true)
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  await ui.review(current)
  const staleApply = ui.control('apply').props.onClick
  await ui.input('answer', 'Keep the last line, please')
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  await ui.press('review')
  assert.match(hostText(ui.control('error')), /JSON/)
  await staleApply()
  await flushHost()
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.ranges(), [])
  assert.deepEqual(ui.parts(), PARTS)
})

test('applying a chat cut cues its opening and undo returns to the previous source position', async t => {
  const ui = await chatEdit(t)
  ui.video.currentTime = 9.25
  await ui.review()
  await ui.press('apply')
  assert.equal(ui.video.currentTime, 13.5)
  await ui.press('undo')
  assert.equal(ui.video.currentTime, 9.25)
})

test('chat suggests and previews the clipped source range without editing until explicit apply', async t => {
  const ui = await chatEdit(t)
  assert.equal(ui.control('review').props.disabled, true)
  await ui.input('answer', ui.reply)
  assert.equal(ui.byId('chat-cut-apply'), undefined)
  assert.deepEqual(ui.parts(), PARTS)
  await ui.press('review')
  assert.match(hostText(ui.root), /1 clip · 00:11\.500 total/)
  await ui.click('Check clip 1')
  assert.equal(ui.video.currentTime, 13.5)
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.ranges(), [])
  assert.deepEqual(ui.parts(), PARTS)
  await ui.press('apply')
  assert.equal(ui.isSubtitleMode(), false)
  assert.deepEqual(ui.parts(), [PARTS[1]])
  assert.deepEqual(ui.ranges(), [{ id: 1, ...PARTS[1] }])
  assert.equal(ui.control('open').props['aria-expanded'], false)
  assert.deepEqual(ui.renders, [])
  await ui.press('undo')
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.parts(), PARTS)
  assert.deepEqual(ui.ranges(), [])
  assert.equal(ui.byId('chat-cut-undo'), undefined)
})

test('chat asks before replacing time ranges and undo restores both drafts', async t => {
  const ui = await chatEdit(t, 'zh-CN')
  await ui.existingRanges()
  await ui.review()
  await ui.press('apply')
  const staleReplace = ui.control('replace').props.onClick
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  await ui.click('取消')
  await staleReplace()
  await flushHost()
  assert.equal(ui.byId('chat-cut-replace'), undefined)
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.deepEqual(ui.parts(), PARTS)
  await ui.press('apply')
  await ui.press('replace')
  assert.deepEqual(ui.parts(), [PARTS[1]])
  await ui.press('undo')
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.deepEqual(ui.parts(), PARTS)
})

test('manual changes invalidate both pending chat replacement and undo', async t => {
  const ui = await chatEdit(t)
  await ui.click(ui.text.time)
  await ui.setRanges(OLD_RANGES)
  await ui.review()
  await ui.press('apply')
  const staleReplace = ui.control('replace').props.onClick
  const edited = [{ id: 8, start_ms: 1000, end_ms: 3000 }]
  await ui.setRanges(edited)
  assert.equal(ui.byId('chat-cut-replace'), undefined)
  await staleReplace()
  await flushHost()
  assert.deepEqual(ui.ranges(), edited)
  await ui.press('apply')
  await ui.press('replace')
  assert.deepEqual(ui.parts(), [PARTS[1]])
  const staleUndo = ui.control('undo').props.onClick
  await ui.setRanges(OLD_RANGES)
  assert.equal(ui.byId('chat-cut-undo'), undefined)
  await staleUndo()
  await flushHost()
  assert.deepEqual(ui.ranges(), OLD_RANGES)
})

for (const changed of ['duration', 'subtitles', 'media'] as const) {
  test(`a reviewed chat edit cannot apply after changing ${changed} and restoring the same cue times`, async t => {
    const ui = await chatEdit(t)
    await ui.review()
    const staleApply = ui.control('apply').props.onClick
    if (changed === 'duration') {
      ui.video.duration = 24; ui.mediaEvent('loadedmetadata'); await flushHost()
      ui.video.duration = 25; ui.mediaEvent('loadedmetadata'); await flushHost()
    } else {
      if (changed === 'media') await ui.openVideo(new File(['replacement'], 'source.mp4', { type: 'video/mp4' }))
      const file = new File([SRT], 'same.srt')
      let complete!: (value: ArrayBuffer) => void
      file.arrayBuffer = () => new Promise<ArrayBuffer>(resolve => { complete = resolve })
      const reading = ui.choose('local-subtitles', file)
      await flushHost()
      if (changed === 'subtitles') {
        assert.equal(ui.control('apply').props.disabled, true)
        await staleApply()
        await flushHost()
        assert.deepEqual(ui.ranges(), [])
        assert.deepEqual(ui.parts(), PARTS)
      }
      complete(new TextEncoder().encode(SRT).buffer)
      await reading
      await flushHost()
      for (const number of [1, 2, 3]) await ui.keep(number, true)
    }
    assert.equal(ui.byId('chat-cut-prompt'), undefined)
    assert.equal(ui.byId('chat-cut-apply'), undefined)
    await staleApply()
    await flushHost()
    assert.equal(ui.isSubtitleMode(), true)
    assert.deepEqual(ui.ranges(), [])
    assert.deepEqual(ui.parts(), PARTS)
    assert.equal(ui.byId('chat-cut-undo'), undefined)
  })
}

async function proofEdit(t: TestContext) {
  const ui = await chatEdit(t)
  function node(id: string) {
    const element = ui.byId(id)
    assert.ok(element, id)
    return element
  }
  async function pressId(id: string) {
    const control = node(id)
    assert.ok(!control.props.disabled, id)
    await control.props.onClick()
    await flushHost()
  }
  async function replacement(before: string, after: string) {
    if (!ui.byId('proof-find')) await pressId('proof-open')
    node('proof-find').props['onUpdate:modelValue'](before)
    node('proof-replace').props['onUpdate:modelValue'](after)
    await flushHost()
    await pressId('proof-preview')
  }
  return Object.assign(ui, { node, pressId, replacement })
}

test('a caption correction keeps the brief, selected cues and timeline but rejects obsolete AI replies', async t => {
  const ui = await proofEdit(t)
  await ui.existingRanges()
  await ui.review()
  await ui.press('apply')
  const staleApply = ui.control('replace').props.onClick
  await ui.replacement('First', 'Revised')
  assert.ok(ui.byId('chat-cut-replace'))
  await ui.pressId('proof-apply')
  await staleApply()
  await flushHost()
  assert.equal(ui.byId('chat-cut-prompt'), undefined)
  assert.equal(ui.byId('chat-cut-replace'), undefined)
  assert.equal(ui.control('brief').value, 'Keep the last explanation.')
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.deepEqual(ui.parts(), PARTS)
  await ui.click('Save draft by test')
  const saved = ui.drafts.at(-1)!.edit
  assert.deepEqual(saved.kept, [1, 2, 3])
  assert.match(saved.subtitles!.text, /Revised/)
  const newReply = await ui.prepare()
  assert.notEqual(newReply, ui.reply)
  await ui.review(ui.reply)
  assert.match(hostText(ui.control('error')), /different prompt/)
  await ui.pressId('proof-undo')
  await ui.pressId('proof-download')
  assert.equal(await ui.exports.at(-1)!.blob.text(), SRT)
  assert.equal(ui.byId('proof-undo'), undefined)
})

test('a correct mention does not hide a second, misheard mention', async t => {
  const ui = await proofEdit(t)
  const text = SRT.replace('First', '银行。').replace('Overlapping', '银航。')
  await ui.choose('local-subtitles', new File([text], 'already-matched.srt'))
  await flushHost()
  await ui.press('open')
  await ui.input('brief', '银行')
  await ui.input('seconds', 12)
  await ui.pressId('quick-cut-suggest')
  await flushHost()
  assert.ok(ui.byId('quick-cut-apply'))
  const hint = () => ui.nodes().find(n => n.props['data-proof-sound'] === '银航')
  assert.ok(hint())
  hint()!.props.onClick()
  await flushHost()
  assert.equal(ui.nodes().filter(n => n.props['data-proof-id']).length, 1)
  await ui.pressId('proof-apply')
  await flushHost()
  assert.equal(hint(), undefined)
  await ui.pressId('proof-download')
  assert.equal(await ui.exports.at(-1)!.blob.text(), text.replace('银航', '银行') + '\n')
  await ui.pressId('proof-undo')
  await flushHost()
  assert.ok(hint())
})

test('an English suggestion keeps word boundaries across preview cancellation and number filters', async t => {
  const ui = await proofEdit(t)
  const text = SRT.replace('First', 'verison 2').replace('Overlapping', 'verison_2')
  await ui.choose('local-subtitles', new File([text], 'word.srt'))
  await flushHost()
  await ui.press('open')
  await ui.input('brief', 'version')
  await ui.pressId('quick-cut-suggest')
  await flushHost()
  ui.nodes().find(n => n.props['data-proof-sound'] === 'verison')!.props.onClick()
  await flushHost()
  await ui.pressId('proof-clear')
  ui.node('proof-numbers').props['onUpdate:modelValue'](true)
  await flushHost()
  assert.equal(ui.nodes().filter(n => n.props['data-proof-id']).length, 1)
  await ui.pressId('proof-preview')
  await ui.pressId('proof-apply')
  await ui.pressId('proof-download')
  assert.equal(await ui.exports.at(-1)!.blob.text(), text.replace('verison 2', 'version 2') + '\n')
})

test('a homophone is a review hint only, and after confirmation the original topics run again', async t => {
  const ui = await proofEdit(t)
  await ui.choose('local-subtitles', new File([SRT.replace('First', '银航。').replace('Overlapping', '银航。')], 'line.srt'))
  await flushHost()
  await ui.press('open')
  await ui.input('brief', '银行')
  await ui.input('seconds', 12)
  await ui.pressId('quick-cut-suggest')
  await flushHost()
  const candidate = ui.nodes().find(n => n.props['data-proof-sound'] === '银航')
  assert.ok(candidate)
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  candidate.props.onClick()
  await flushHost()
  assert.equal(ui.node('proof-find').value, '银航')
  assert.equal(ui.node('proof-replace').value, '银行')
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  assert.equal(ui.nodes().filter(n => n.props['data-proof-id']).length, 2)
  await ui.pressId('proof-apply')
  assert.equal(ui.control('brief').value, '银行')
  assert.equal(ui.control('seconds').value, 12)
  assert.ok(ui.byId('quick-cut-apply'))
  assert.deepEqual(ui.ranges(), [])
  await ui.pressId('quick-cut-apply')
  assert.deepEqual(ui.parts(), [PARTS[0]])
  await ui.pressId('proof-undo')
  assert.equal(ui.byId('quick-cut-apply'), undefined)
  assert.deepEqual(ui.parts(), [PARTS[0]])
  await ui.pressId('chat-cut-undo')
  assert.deepEqual(ui.ranges(), [])
})

test('preview changes expire on input and stale subtitle actions cannot edit a replacement file', async t => {
  const ui = await proofEdit(t)
  await ui.replacement('First', 'Updated')
  const stale = ui.node('proof-apply').props.onClick
  ui.node('proof-replace').props['onUpdate:modelValue']('Another')
  await flushHost()
  assert.equal(ui.byId('proof-apply'), undefined)
  await stale()
  await flushHost()
  assert.equal(ui.byId('proof-undo'), undefined)
  await ui.pressId('proof-preview')
  await ui.choose('local-subtitles', new File([SRT], 'same.srt'))
  await flushHost()
  await stale()
  await flushHost()
  assert.equal(ui.byId('proof-undo'), undefined)
  await ui.pressId('proof-download')
  assert.equal(await ui.exports.at(-1)!.blob.text(), SRT)
})

test('a search hit opens its source page and returns to its own results page without losing the selected range', async t => {
  const ui = await fixture(t)
  const cues = Array.from({ length: 25 }, (_, index) => {
    const at = (ms: number) => '00:' + topicTime(ms).replace('.', ',')
    return `${index + 1}\n${at(index * 1000)} --> ${at((index + 1) * 1000)}\n${index % 2 ? 'other' : 'hit\nphrase'} ${index + 1}\n`
  }).join('\n')
  await ui.choose('local-subtitles', new File([cues], 'long.srt'))
  await flushHost()
  await ui.keep(1, true)
  await ui.search('HiT   phrase')
  await ui.rangeBoundary(11)
  await ui.click('Next page')
  ui.nodes().find(node => node.props['data-cue-context'] === 25)!.props.onClick()
  await flushHost()
  assert.ok(ui.byId('local-cue-25')!.props.class.includes('line-hit'))
  assert.match(hostText(ui.root), /Page 3 of 3/)
  await ui.click('Previous page')
  assert.ok(ui.byId('local-cue-24'))
  await ui.rangeBoundary(24)
  const summary = ui.byId('local-cue-range-summary')!
  assert.match(hostText(summary), /14.*14.*00:15\.000/)
  assert.deepEqual(ui.parts(), [{ start_ms: 0, end_ms: 1000 }])
  await ui.click('Back to search results')
  assert.match(hostText(ui.root), /Page 2 of 2/)
  assert.ok(ui.byId('local-cue-25'))
  assert.equal(ui.byId('local-cue-24'), undefined)
  await ui.click('Keep these subtitles')
  assert.deepEqual(ui.parts(), [{ start_ms: 0, end_ms: 1000 }, { start_ms: 10000, end_ms: 24000 }])
  await ui.click('Download cut SRT')
  assert.equal(localCut.parseLocalSrt(await ui.exports[0]!.blob.text()).length, 15)
})

test('a reversed subtitle range uses source order, clips at the video end, and counts overlapping or kept cues once', async t => {
  const ui = await fixture(t, 'zh-CN')
  const reordered = SRT.trim().split('\n\n')
  await ui.choose('local-subtitles', new File([[reordered[2], reordered[0], reordered[1]].join('\n\n')], 'unordered.srt'))
  await flushHost()
  await ui.keep(3, true)
  await ui.search('clipped')
  await ui.rangeBoundary(1)
  await ui.search('first')
  await ui.rangeBoundary(2)
  assert.match(hostText(ui.byId('local-cue-range-summary')!), /共 3 条，新增 2 条。保留后成片 00:17\.500/)
  await ui.click('取消选段')
  assert.deepEqual(ui.parts(), [{ start_ms: 8000, end_ms: 10500 }])
  await ui.search('')
  await ui.rangeBoundary(2)
  await ui.rangeBoundary(1)
  await ui.click('保留这些字幕')
  assert.deepEqual(ui.parts(), PARTS)
  await ui.rangeBoundary(1)
  await ui.rangeBoundary(2)
  assert.equal(ui.byId('local-cue-range-apply')!.props.disabled, true)
})

test('locating playback across 10,000 cues keeps search, selection and source position intact', async t => {
  const ui = await fixture(t)
  const durationMs = 7_200_000
  ui.video.duration = durationMs / 1000
  ui.mediaEvent('loadedmetadata')
  const srt = Array.from({ length: 10_000 }, (_, i) =>
    localCut.srtBlock(i + 1, i * 720, i * 720 + 630, (i < 13 ? 'start ' : 'line ') + (i + 1))).join('')
  await ui.choose('local-subtitles', new File([srt], 'full.srt'))
  await flushHost()
  await ui.search('start')
  await ui.click('Next page')
  await ui.rangeBoundary(13)
  const locate = async (seconds: number, target: number) => {
    ui.video.currentTime = seconds // The video clock can move ahead of the last timeupdate.
    await ui.click('Find playhead')
    assert.ok(ui.byId('local-cue-' + target)!.props.class.includes('line-hit'))
    assert.equal(ui.video.currentTime, seconds)
  }
  await locate(24 * 0.72 - 0.05, 25) // Gap between pages.
  await locate(7199.32, 10_000)
  await locate(7200, 10_000)
  await ui.rangeBoundary(10_000)
  await ui.click('Back to search results')
  assert.match(hostText(ui.root), /Page 2 of 2/)
  assert.equal(ui.byId('local-cue-10000'), undefined)
  assert.ok(ui.byId('local-cue-13'))
  await ui.click('Keep these subtitles')
  assert.equal(ui.parts().length, 9988)
  assert.equal(ui.button('Download OTIO').props.disabled, true)
  assert.equal(ui.button(ui.text.refine).props.disabled, true)
  assert.match(hostText(ui.byId('local-refine-help')!), /3,000 ranges/)
  assert.equal(ui.button('Download cut SRT').props.disabled, false)
  await ui.click('Download cut SRT')
  const exported = localCut.parseLocalSrt(await ui.exports.at(-1)!.blob.text())
  assert.equal(exported.length, 9988)
  assert.equal(exported.at(-1)?.text, 'line 10000')
  assert.equal(exported.at(-1)?.end_ms, 9988 * 630)
  await ui.click('Save draft by test')
  const parsed = decodeLocalBrowserDraft(encodeLocalBrowserDraft({ filename: ui.file.name,
    sizeBytes: ui.file.size, sha256: 'a'.repeat(64), durationMs }, ui.drafts.at(-1)!.edit))
  assert.equal(parsed.cues.length, 10_000)
  assert.equal(parsed.draft.edit.kept.at(-1), 10_000)
  assert.equal(parsed.draft.edit.kept.length, 9988)
  assert.deepEqual(parsed.draft.edit.ranges, [])
})

test('locating an empty result ignores captions beyond the video and can return to no matches', async t => {
  const ui = await fixture(t, 'zh-CN')
  const srt = Array.from({ length: 27 }, (_, i) => localCut.srtBlock(i + 1, i * 1000, i * 1000 + 800, '词条')).join('')
  await ui.choose('local-subtitles', new File([srt], 'extra.srt'))
  await flushHost()
  ui.video.currentTime = 25
  await ui.search('不存在')
  await ui.click('定位到播放处')
  assert.ok(ui.byId('local-cue-25')!.props.class.includes('line-hit'))
  await ui.click('返回搜索结果')
  assert.match(hostText(ui.root), /没有匹配的字幕/)
  assert.deepEqual(ui.parts(), [])
})

test('browser export counts retained time across joins and keeps larger drafts editable', async t => {
  const ui = await fixture(t)
  ui.video.duration = 7200
  ui.mediaEvent('loadedmetadata')
  await flushHost()
  await ui.click(ui.text.time)
  const select = async (ms: number) => ui.setRanges([
    { id: 1, start_ms: 30_000, end_ms: 60_000 },
    { id: 2, start_ms: 900_000, end_ms: 900_000 + ms - 30_000 },
  ])
  await select(180_000)
  assert.doesNotMatch(hostText(ui.root), /encoded in chunks/)
  for (const duration of [180_001, 600_000]) {
    await select(duration)
    assert.match(hostText(ui.root), /encoded in chunks/)
    assert.match(hostText(ui.root), /Local render guide/)
    await ui.click('Render MP4')
    assert.deepEqual(ui.renders.at(-1)!.parts, ui.parts())
  }
  await select(600_001)
  assert.doesNotMatch(hostText(ui.root), /Render MP4|encoded in chunks/)
  await ui.click('Download draft for local rendering')
  assert.equal(ui.drafts.at(-1)!.edit.ranges[1]!.end_ms, 1_470_001)
  assert.equal(ui.renders.length, 2)
})

test('10,000 contiguous subtitle selections refine and export as one playable interval', async t => {
  const ui = await fixture(t)
  const durationMs = 7_200_000
  ui.video.duration = durationMs / 1000
  ui.mediaEvent('loadedmetadata')
  const srt = Array.from({ length: 10_000 }, (_, i) =>
    localCut.srtBlock(i + 1, i * 720, (i + 1) * 720, 'line ' + (i + 1))).join('')
  await ui.choose('local-subtitles', new File([srt], 'continuous.srt'))
  await flushHost()
  await ui.rangeBoundary(1)
  ui.video.currentTime = 7199.5
  await ui.click('Find playhead')
  assert.match(hostText(ui.root), /Page 834 of 834/)
  await ui.rangeBoundary(10_000)
  await ui.click('Keep these subtitles')
  const full = [{ start_ms: 0, end_ms: durationMs }]
  assert.deepEqual(ui.parts(), full)
  assert.equal(ui.button('Download OTIO').props.disabled, false)
  assert.equal(ui.button(ui.text.refine).props.disabled, false)
  assert.doesNotMatch(hostText(ui.root), /Render MP4/)
  assert.match(hostText(ui.root), /exceeds the browser limit/)
  await ui.click('Download draft for local rendering')
  assert.equal(ui.drafts.at(-1)!.edit.mode, 'subtitles')
  assert.equal(ui.drafts.at(-1)!.edit.kept.length, 10_000)
  assert.equal(ui.renders.length, 0)
  await ui.click('Download OTIO')
  const otio = JSON.parse(await ui.exports.at(-1)!.blob.text())
  assert.equal(otio.tracks.children[0].children[0].source_range.duration.value, durationMs)
  await ui.click(ui.text.refine)
  assert.deepEqual(ui.parts(), full)
  await ui.click('Save draft by test')
  const parsed = decodeLocalBrowserDraft(encodeLocalBrowserDraft({ filename: ui.file.name,
    sizeBytes: ui.file.size, sha256: 'a'.repeat(64), durationMs }, ui.drafts.at(-1)!.edit))
  assert.equal(parsed.draft.edit.kept.length, 10_000)
  assert.deepEqual(parsed.draft.edit.ranges, full)
})

test('an unconfirmed subtitle range cannot apply after changing modes, individual selection or subtitle input', async t => {
  const ui = await fixture(t)
  await ui.keep(2, false)
  await ui.keep(3, false)
  const start = async () => {
    await ui.rangeBoundary(1)
    await ui.rangeBoundary(3)
    return ui.byId('local-cue-range-apply')!.props.onClick
  }
  const beforeSwitch = await start()
  await ui.click('By time')
  await ui.click('By subtitles')
  beforeSwitch()
  assert.equal(ui.byId('local-cue-range-summary'), undefined)
  assert.deepEqual(ui.parts(), [{ start_ms: 4500, end_ms: 8500 }])
  const beforeKeep = await start()
  await ui.keep(2, true)
  beforeKeep()
  assert.equal(ui.byId('local-cue-range-summary'), undefined)
  assert.deepEqual(ui.parts(), [PARTS[0]])
  const beforeFile = await start()
  await ui.choose('local-subtitles', new File([SRT], 'new.srt'))
  await flushHost()
  beforeFile()
  assert.deepEqual(ui.parts(), [])
})

test('CS50 handoff stages a fixed timeline and applies it only after explicit approval with verified media', async t => {
  const sourceText = 'source bytes for the CS50 handoff fixture'
  const filename = 'lecture0-360p.mp4'
  const hash = createHash('sha256').update(sourceText).digest('hex')
  const document = JSON.parse(demoOtio.localOtio(PARTS, 'CS50 handoff', { filename, durationMs: 25_000, includeAudio: false }))
  document.metadata.livecut = { source_filename: filename, source_sha256: hash }
  for (const track of document.tracks.children) {
    for (const clip of track.children) clip.media_reference.metadata.livecut = { source_sha256: hash }
  }
  const timeline = new File([JSON.stringify(document)], 'cs50-rough-cut.otio')
  const ui = await fixture(t, 'en', timeline)
  await flushHost()
  const pending = () => ui.nodes().find(node => node.props.id === 'local-otio-name')
  const verifyPending = () => {
    const heading = pending()
    assert.ok(heading)
    assert.equal(hostText(heading), timeline.name)
  }
  const selectedSource = () => ui.nodes().find(node => node.props.id === 'local-video-status')
  verifyPending()
  assert.match(hostText(ui.root), /Choose the original video for this timeline/)
  assert.equal(ui.button('Apply timeline').props.disabled, true)
  assert.equal(ui.nodes().some(node => node.type === 'video'), false)
  assert.deepEqual(ui.parts(), [])

  await ui.openVideo(new File(['different source bytes'], filename, { type: 'video/mp4' }))
  verifyPending()
  assert.equal(ui.button('Apply timeline').props.disabled, false)
  assert.deepEqual(ui.ranges(), [])
  await ui.click('Apply timeline')
  verifyPending()
  assert.match(hostText(ui.root), /does not match the timeline’s source/)
  assert.deepEqual(ui.ranges(), [])
  assert.deepEqual(ui.parts(), [])

  const original = new File([sourceText], 'same-source-renamed.mp4', { type: 'video/mp4' })
  await ui.openVideo(original)
  verifyPending()
  assert.match(hostText(selectedSource()!), /same-source-renamed\.mp4/)
  assert.deepEqual(ui.ranges(), [])
  assert.deepEqual(ui.parts(), [])
  await ui.click('Apply timeline')
  assert.equal(pending(), undefined)
  assert.match(hostText(ui.root), /OTIO timeline applied/)
  assert.deepEqual(ui.ranges().map(({ start_ms, end_ms }) => ({ start_ms, end_ms })), PARTS)
  assert.deepEqual(ui.parts(), PARTS)
  await ui.click('Save draft by test')
  assert.equal(ui.drafts.at(-1)?.file, original)
  assert.equal(ui.drafts.at(-1)?.edit.includeAudio, false)
})

for (const locale of ['en', 'zh-CN'] as const) test(`subtitle refinement copies canonical ranges without moving either cursor (${locale})`, async t => {
  const ui = await fixture(t, locale)
  await ui.click('Seek cut by test')
  await ui.click(ui.text.source)
  ui.video.currentTime = 16.25
  ui.mediaEvent('timeupdate')
  await flushHost()
  const originalSource = ui.video.props.src
  assert.equal(ui.button('Seek cut by test').props['data-cut-position'], 4500)
  assert.equal(ui.video.paused, false)
  let focused = false
  ui.button(ui.text.time).focus = () => { focused = true }
  await ui.click(ui.text.refine)
  assert.equal(ui.isSubtitleMode(), false)
  assert.deepEqual(ui.ranges().map(({ start_ms, end_ms }) => ({ start_ms, end_ms })), PARTS)
  assert.equal(new Set(ui.ranges().map(range => range.id)).size, 2)
  assert.deepEqual(ui.parts(), PARTS)
  assert.equal(ui.video.props.src, originalSource)
  assert.equal(ui.video.currentTime, 16.25)
  assert.equal(ui.button('Seek cut by test').props['data-cut-position'], 4500)
  assert.equal(ui.video.paused, true)
  assert.equal(focused, true)
  assert.ok(hostText(ui.root).includes(ui.text.copied))
  await ui.click('Save draft by test')
  const saved = ui.drafts.at(-1)!
  assert.equal(saved.file, ui.file)
  assert.equal(saved.duration, 25_000)
  assert.deepEqual(saved.edit.ranges, PARTS)
  assert.deepEqual(saved.edit.kept, [1, 2, 3])
  assert.equal(saved.edit.mode, 'manual')
  assert.equal(saved.edit.sourceMs, 16_250)
  const decoded = decodeLocalBrowserDraft(encodeLocalBrowserDraft({ filename: ui.file.name,
    sizeBytes: ui.file.size, sha256: 'a'.repeat(64), durationMs: 25_000 }, saved.edit))
  assert.equal(decoded.draft.version, 1)
  assert.deepEqual(decoded.draft.edit, saved.edit)
  await ui.click(locale === 'en' ? 'Render MP4' : '生成 MP4')
  assert.equal(ui.renders[0]!.source, ui.file)
  assert.deepEqual(ui.renders[0]!.parts, PARTS)
  await ui.click(locale === 'en' ? 'Download OTIO' : '下载 OTIO')
  const otio = JSON.parse(await ui.exports[0]!.blob.text())
  assert.equal(otio.OTIO_SCHEMA, 'Timeline.1')
  assert.deepEqual(otio.tracks.children[0].children.map((clip: any) => [clip.source_range.start_time.value,
    clip.source_range.duration.value]), [[4500, 6000], [13500, 11500]])
  await ui.click(ui.text.subtitles)
  assert.deepEqual(ui.parts(), PARTS, 'Transfer must not change the retained subtitle selection')
})

test('a plain mode switch never copies subtitles into manual ranges', async t => {
  const ui = await fixture(t)
  await ui.click('By time')
  assert.deepEqual(ui.ranges(), [])
  assert.deepEqual(ui.parts(), [])
  await ui.click('By subtitles')
  assert.deepEqual(ui.parts(), PARTS)
})

test('refining during cut playback pauses it without resetting the edit position', async t => {
  const ui = await fixture(t)
  await ui.click('Preview cut')
  ui.video.currentTime = 5.25
  ui.mediaEvent('timeupdate')
  await flushHost()
  assert.equal(ui.button('Seek cut by test').props['data-cut-position'], 750)
  assert.equal(ui.video.paused, false)
  await ui.click(ui.text.refine)
  assert.equal(ui.video.paused, true)
  assert.equal(ui.video.currentTime, 5.25)
  assert.equal(ui.button('Seek cut by test').props['data-cut-position'], 750)
  assert.equal(ui.findButton('Pause cut'), undefined)
  assert.deepEqual(ui.parts(), PARTS)
})

test('existing manual ranges require explicit replacement and cancel leaves both drafts alone', async t => {
  const ui = await fixture(t)
  await ui.existingRanges()
  await ui.click(ui.text.refine)
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.ok(hostText(ui.root).includes('Replace time ranges?'))
  await ui.click('Cancel')
  assert.equal(ui.findButton('Replace time ranges'), undefined)
  assert.equal(ui.isSubtitleMode(), true)
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  await ui.click(ui.text.refine)
  await ui.click('Replace time ranges')
  assert.equal(ui.isSubtitleMode(), false)
  assert.deepEqual(ui.parts(), PARTS)
})

for (const changed of ['kept', 'duration', 'mode', 'manual', 'subtitles', 'media'] as const) {
  test(`a stale replacement cannot apply after ${changed} changes, even if values return`, async t => {
    const ui = await fixture(t)
    await ui.existingRanges()
    await ui.click(ui.text.refine)
    const staleReplace = ui.button('Replace time ranges').props.onClick
    if (changed === 'kept') { await ui.keep(2, false); await ui.keep(2, true) }
    if (changed === 'duration') {
      ui.video.duration = 24; ui.mediaEvent('loadedmetadata'); await flushHost()
      ui.video.duration = 25; ui.mediaEvent('loadedmetadata'); await flushHost()
    }
    if (changed === 'mode' || changed === 'manual') {
      await ui.click('By time')
      if (changed === 'manual') await ui.setRanges([{ id: 9, start_ms: 2000, end_ms: 3000 }])
      await ui.click('By subtitles')
    }
    if (changed === 'subtitles') {
      await ui.choose('local-subtitles', new File([SRT], 'same.srt'))
      await flushHost()
      for (const number of [1, 2, 3]) await ui.keep(number, true)
    }
    if (changed === 'media') {
      await ui.choose('local-video', new File(['replacement source'], 'source.mp4', { type: 'video/mp4' }))
      await flushHost()
      ui.patchVideo()
      ui.mediaEvent('loadedmetadata')
      await ui.choose('local-subtitles', new File([SRT], 'same.srt'))
      await flushHost()
      for (const number of [1, 2, 3]) await ui.keep(number, true)
    }
    assert.equal(ui.findButton('Replace time ranges'), undefined)
    const retainedManual = ui.ranges()
    await staleReplace()
    await flushHost()
    assert.deepEqual(ui.ranges(), retainedManual)
    assert.equal(ui.isSubtitleMode(), true)
  })
}

test('starting a new subtitle read invalidates replacement before its bytes arrive', async t => {
  const ui = await fixture(t)
  await ui.existingRanges()
  await ui.click(ui.text.refine)
  const staleReplace = ui.button('Replace time ranges').props.onClick
  let complete!: (value: ArrayBuffer) => void
  const delayed = new File([SRT], 'delayed.srt')
  delayed.arrayBuffer = () => new Promise<ArrayBuffer>(resolve => { complete = resolve })
  const reading = ui.choose('local-subtitles', delayed)
  await flushHost()
  await staleReplace()
  await flushHost()
  assert.deepEqual(ui.ranges(), OLD_RANGES)
  assert.equal(ui.isSubtitleMode(), true)
  complete(new TextEncoder().encode(SRT).buffer)
  await reading
  await flushHost()
  assert.equal(ui.findButton('Replace time ranges'), undefined)
})
