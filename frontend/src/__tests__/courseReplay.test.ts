import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { h } from 'vue'
import * as editTimeline from '../editTimeline.ts'
import { SequencePreview } from '../sequencePreview.ts'
import { topicTime } from '../topics.ts'
import { transcriptTime } from '../transcriptSearch.ts'
import { parseLocalOtio } from '../../preview/localOtio.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const officialVideo = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4'
const bundledTimeline = readFileSync(new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url), 'utf8')

test('the recorded cut only loads the fixed source on request and cannot restart after cancellation', async t => {
  const document = Object.assign(new EventTarget(), { documentElement: { lang: '' }, title: '', hidden: false })
  const globals = { document, location: { href: 'https://test.invalid/replay.html?lang=zh-CN&src=https://test.invalid/injected.mp4' },
    history: { replaceState() {} }, __CS50_ROUGH_CUT_OTIO__: bundledTimeline }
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
  const component = compileHostComponent(new URL('../../preview/CourseReplay.vue', import.meta.url), {
    '../src/editTimeline': editTimeline, '../src/sequencePreview': { SequencePreview }, '../src/topics': { topicTime },
    '../src/transcriptSearch': { transcriptTime },
    './localOtio': { parseLocalOtio }, './replay.css': {},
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
  })
  const emit = (prop: string, type: string) => video.props[prop]({ target: video, type })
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
