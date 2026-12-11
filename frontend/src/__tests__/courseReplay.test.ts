import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test, { type TestContext } from 'node:test'
import { h } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { topicTime } from '../topics.ts'
import { transcriptTime } from '../transcriptSearch.ts'
import { parseLocalOtio } from '../../preview/localOtio.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const officialVideo = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4'
const bundledTimeline = readFileSync(new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url), 'utf8')

function fixture(t: TestContext, clipboard?: { writeText(url: string): Promise<void> }) {
  const document = Object.assign(new EventTarget(), { documentElement: { lang: '' }, title: '', hidden: false, activeElement: null })
  const globals = { document, location: { href: 'https://test.invalid/replay.html?lang=zh-CN&src=https://test.invalid/injected.mp4#fragment' },
    history: { replaceState() {} }, __CS50_ROUGH_CUT_OTIO__: bundledTimeline, window: { innerHeight: 800 }, navigator: { clipboard } }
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
  const component = compileHostComponent(new URL('../../preview/CourseReplay.vue', import.meta.url), {
    '../src/editTimeline': editTimeline, '../src/sequencePreview': { SequencePreview }, '../src/topics': { topicTime },
    '../src/transcriptSearch': { transcriptTime },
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
  return { document, root, findById, video, emit }
}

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
