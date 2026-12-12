import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test, { type TestContext } from 'node:test'
import { defineComponent, h, ref } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { topicTime } from '../topics.ts'
import * as demoFixture from '../../preview/demoFixture.ts'
import { searchDemoScreenText } from '../../preview/demoScreenText.ts'
import { localDemoTransferUrl, practiceCues, readCs50Timeline, readLocalDemoTransfer } from '../../preview/localDemoTransfer.ts'
import { previewText, correctSource } from '../../preview/localCorrections.ts'
import { suggestQuickCut, selectQuickRanges } from '../../preview/quickCut.ts'
import { previewCopy } from '../../preview/previewCopy.ts'
import { usePreviewLocation } from '../../preview/previewLocation.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText, type HostNode } from './support/vueHost.ts'

function mountPreview(t: TestContext, locale: 'en' | 'zh-CN') {
  const root = hostNode('root')
  const initialUrl = `https://demo.test/?lang=${locale}&case=short`
  let href = initialUrl
  const globals = {
    location: { get href() { return href } },
    history: {
      replaceState(_state: unknown, _title: string, url: string) { href = url },
      pushState(_state: unknown, _title: string, url: string) { href = url },
    },
    window: new EventTarget(),
    document: { documentElement: {}, title: '' },
  }
  const beforeGlobals = new Map(Object.keys(globals).map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)]))
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, name, { value, configurable: true })
  }
  t.after(() => {
    try { hostRenderer.render(null, root) }
    finally {
      for (const [name, before] of beforeGlobals) {
        if (before) Object.defineProperty(globalThis, name, before)
        else Reflect.deleteProperty(globalThis, name)
      }
    }
  })
  const scrubber = defineComponent({ props: ['parts'], setup: props => () =>
    h('div', { 'data-parts': JSON.stringify(props.parts) }) })
  const startEncoding = t.mock.fn()
  const downloadTimeline = t.mock.fn()
  const shareFeedback = compileHostComponent(new URL('../../preview/PreviewShareFeedback.vue', import.meta.url), {})
  const component = compileHostComponent(new URL('../../preview/PreviewApp.vue', import.meta.url), {
    '../src/CutScrubber.vue': { default: scrubber, __esModule: true },
    './PreviewShareFeedback.vue': { default: shareFeedback, __esModule: true },
    '../src/editTimeline': editTimeline, '../src/sequencePreview': { SequencePreview }, '../src/topics': { topicTime },
    './demoFixture': demoFixture, './demoScreenText': { searchDemoScreenText }, './previewCopy': { previewCopy },
    './previewLocation': { usePreviewLocation }, './preview.css': {},
    './demoHandoff': { loadVerifiedDemoVideo: t.mock.fn(), prepareDemoHandoff: downloadTimeline },
    './localDemoTransfer': { localDemoTransferUrl },
    '../src/useMp4Export': { downloadBlob: t.mock.fn(), useMp4Export: () => ({
      supported: true, progress: ref(null), loadingSource: ref(false), stopping: ref(false), feedback: ref(null),
      start: startEncoding, cancel: () => {},
    }) },
  })
  hostRenderer.render(h(component), root)

  function find(findNode: (node: HostNode) => boolean, parent = root) {
    return allHostNodes(parent).find(findNode)
  }
  function node(findNode: (node: HostNode) => boolean, parent = root) {
    const match = find(findNode, parent)
    assert.ok(match, 'Expected control in the rendered preview')
    return match
  }
  return { find, node, initialUrl, location: () => href, startEncoding, downloadTimeline }
}

const labels = [
  { locale: 'en', keep: 'Keep this sentence', duration: 'Cut duration 00:14', export: 'Go to export', reset: 'Reset demo' },
  { locale: 'zh-CN', keep: '保留这条原句', duration: '成片时长 00:14', export: '前往导出', reset: '重置演示' },
] as const

test('a handoff link only resolves exact ordered cue IDs in the bundled sample', () => {
  const base = 'https://demo.test/local.html?'
  assert.deepEqual(readLocalDemoTransfer(base + 'sample=lesson&chat=1'), [])
  assert.deepEqual(readLocalDemoTransfer(base + 'sample=lesson&proof=1'), [])
  for (const invalid of [
    'proof=1', 'sample=lesson&proof=0', 'sample=lesson&proof=1&chat=1', 'sample=lesson&proof=1&proof=1',
    'sample=lesson&proof=1&keep=cache-hit', 'sample=lesson&proof=1&timeline=cs50',
    'sample=lesson&chat=0', 'sample=other&chat=1', 'chat=1', 'sample=lesson&chat=1&chat=1',
    'sample=lesson&keep=cache-hit&chat=1', 'sample=lesson&chat=1&timeline=cs50',
    'sample=other&keep=cache-hit', 'sample=lesson&keep=cache-hit,cache-hit',
    'sample=lesson&keep=same-schema,cache-hit', 'sample=lesson&keep=https://remote.invalid/media.mp4',
    'sample=lesson&keep=4500-9000', 'sample=lesson&sample=lesson&keep=cache-hit',
    'sample=lesson&keep=cache-hit&keep=background', 'sample=lesson&keep=',
  ]) assert.equal(readLocalDemoTransfer(base + invalid), null, invalid)
  assert.deepEqual(readLocalDemoTransfer(base + 'sample=lesson&keep=cache-hit,same-schema')?.map(cue => [cue.start_ms, cue.end_ms]),
    [[0, 4500], [13_500, 18_500]])
})

test('caption practice finds the final two lines only after the user confirms the spelling', () => {
  for (const [locale, from, to] of [['zh-CN', '板本', '版本'], ['en', 'verison', 'version']] as const) {
    const cues = practiceCues(locale)
    assert.deepEqual(selectQuickRanges(suggestQuickCut(cues, 25000, to, 12)!), [])
    const changes = previewText(cues, from, to, locale === 'en')
    assert.deepEqual(changes.map(change => change.cue.id), [4, 5])
    const fixed = correctSource({ filename: 'practice.srt', text: '', cues }, changes)
    assert.deepEqual(fixed.cues.map(c => c.text), demoFixture.demoLines.map(c => c.text[locale]))
    const ranges = selectQuickRanges(suggestQuickCut(fixed.cues, 25000, to, 12)!)
    assert.deepEqual(ranges.map(r => [r.start_ms, r.end_ms]), [[13500, 25000]])
  }
})

test('the CS50 handoff stages only the bundled timeline for an exact, unambiguous selector', async t => {
  const base = 'https://demo.test/local.html?'
  for (const invalid of [
    'lang=en', 'timeline=', 'timeline=other', 'timeline=cs50&timeline=cs50', 'timeline=cs50&chat=1',
    'timeline=https://remote.invalid/cut.otio', 'timeline=cs50&sample=lesson', 'timeline=cs50&keep=cache-hit',
  ]) assert.equal(readCs50Timeline(base + invalid), null, invalid)
  assert.equal(readLocalDemoTransfer(base + 'sample=lesson&keep=cache-hit&timeline=cs50'), null)

  const otio = readFileSync(new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url), 'utf8')
  Object.defineProperty(globalThis, '__CS50_ROUGH_CUT_OTIO__', { value: otio, configurable: true })
  t.after(() => Reflect.deleteProperty(globalThis, '__CS50_ROUGH_CUT_OTIO__'))
  const file = readCs50Timeline(base + 'lang=en&timeline=cs50&media=https://remote.invalid/video.mp4')
  assert.equal(file?.name, 'cs50-rough-cut.otio')
  assert.equal(await file?.text(), otio)
  for (const invalid of ['cut=0-9,1-5', 'cut=0-1,2-3&cut=0-1,2-3', 'cut=0-1,2-7411626']) {
    assert.equal(readCs50Timeline(base + 'timeline=cs50&' + invalid), null)
  }
  assert.equal(readLocalDemoTransfer(base + 'sample=lesson&keep=cache-hit&cut=0-1,2-3'), null)
})

for (const words of labels) {
  test(`${words.locale} sample leads from the missing prerequisite to a 14-second cut and explicit export navigation`, async t => {
    const ui = mountPreview(t, words.locale)
    const evidence = () => ui.node(node => node.props.id === 'preview-evidence')
    const continuation = () => ui.find(node => node.type === 'a' && node.props.href === '#preview-export', evidence())
    const keep = () => ui.find(node => node.type === 'button' && hostText(node).trim() === words.keep, evidence())
    const parts = () => JSON.parse(ui.node(node => typeof node.props['data-parts'] === 'string').props['data-parts'])

    assert.deepEqual(parts(), [{ start_ms: 4500, end_ms: 13_500 }])
    assert.equal(continuation(), undefined)

    const video = ui.node(node => node.type === 'video')
    Object.assign(video, { videoHeight: 180, videoWidth: 320 })
    video.props.onLoadedmetadata({ currentTarget: video })
    await flushHost()
    ui.node(node => node.type === 'button' && hostText(node).includes('00:13.500'), evidence()).props.onClick()
    assert.equal(video.currentTime, 13.5)
    assert.equal(continuation(), undefined, 'Seeking should not select the evidence')

    const addEvidence = keep()
    assert.ok(addEvidence)
    addEvidence.props.onClick()
    await flushHost()
    assert.deepEqual(parts(), [{ start_ms: 4500, end_ms: 18_500 }])
    const next = ui.node(node => node.props.id === 'preview-refine-sample')
    assert.deepEqual(readLocalDemoTransfer(new URL(next.props.href, ui.initialUrl).href)?.map(cue => cue.id), [2, 3, 4])
    const link = continuation()
    assert.ok(link)
    assert.equal(hostText(link).trim(), words.export)
    const duration = ui.node(node => node.props.id === link.props['aria-describedby'], evidence())
    assert.equal(hostText(duration).trim(), words.duration)

    const destination = ui.node(node => node.props.id === 'preview-export')
    const focus = t.mock.method(destination, 'focus')
    const scroll = t.mock.method(destination, 'scrollIntoView')
    const preventDefault = t.mock.fn()
    link.props.onClick({ button: 0, preventDefault })
    assert.equal(preventDefault.mock.callCount(), 1)
    assert.deepEqual(focus.mock.calls[0]?.arguments, [{ preventScroll: true }])
    assert.deepEqual(scroll.mock.calls[0]?.arguments, [{ block: 'start' }])
    assert.equal(ui.startEncoding.mock.callCount(), 0)
    assert.equal(ui.downloadTimeline.mock.callCount(), 0)

    ui.node(node => node.type === 'button' && hostText(node).trim() === words.reset).props.onClick()
    await flushHost()
    assert.deepEqual(parts(), [{ start_ms: 4500, end_ms: 13_500 }])
    assert.equal(continuation(), undefined)
    assert.ok(keep())
    assert.equal(ui.location(), ui.initialUrl)
  })
}
