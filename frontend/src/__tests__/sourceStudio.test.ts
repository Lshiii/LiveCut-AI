import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { h } from 'vue'
import * as topics from '../topics.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, type HostNode } from './support/vueHost.ts'

const component = compileHostComponent(new URL('../SourceStudio.vue', import.meta.url), {
  './topics': topics, './FrameStrip.vue': { render: () => null },
})
const firstVideo = { id: 'first', content_url: '/api/videos/first/content', original_filename: 'first.mp4' }
const sourceDuration = 7_411_625

function setup(t: TestContext) {
  const timers = new Map<number, () => void>()
  const windowListeners = new Map<string, (event: { type: string; pointerId: number }) => void>()
  const documentListeners = new Map<string, () => void>()
  const document = { hidden: false, addEventListener: documentListeners.set.bind(documentListeners), removeEventListener: documentListeners.delete.bind(documentListeners) }
  let timerId = 0
  const window = { addEventListener: windowListeners.set.bind(windowListeners), removeEventListener: windowListeners.delete.bind(windowListeners),
    setTimeout(callback: () => void) { timers.set(++timerId, callback); return timerId }, clearTimeout: timers.delete.bind(timers) }
  const globals = Object.entries({ window, document }).map(([key, value]) => {
    const previous = Object.getOwnPropertyDescriptor(globalThis, key)
    Object.defineProperty(globalThis, key, { value, configurable: true })
    return [key, previous] as const
  })
  const root = hostNode('root'), playheads = new Map<string, number>()
  let props = { active: true, video: firstVideo, playheads }
  const render = () => hostRenderer.render(h(component, props), root)
  const node = (select: (element: HostNode) => boolean) => allHostNodes(root).find(select)!
  const video = () => node(el => el.type === 'video')
  const range = () => node(el => el.props['aria-label'] === '原片播放位置')
  const transportClock = () => node(el => el.props['aria-label'] === '跳到原片时间')
  function metadata() {
    const el = video(), seeks: number[] = []
    let time = 0
    Object.assign(el, { getAttribute: (name: string) => el.props[name] ?? null, duration: sourceDuration / 1000, videoWidth: 640, videoHeight: 360 })
    Object.defineProperty(el, 'currentTime', { get: () => time, set: (next: number) => { time = next; seeks.push(next) }, configurable: true })
    el.props.onLoadedmetadata({ currentTarget: el })
    // Initial native monitor positioning is separate from drag seeks.
    seeks.length = 0
    return seeks
  }
  const input = (ms: number) => { const el = range(); el.valueAsNumber = ms; el.props.onInput({ currentTarget: el }) }
  const begin = (pointerId = 1) => { const el = range(); el.props.onPointerdown({ currentTarget: el, pointerId, button: 0, isPrimary: true }) }
  const release = (pointerId = 1, type = 'pointerup') => windowListeners.get(type)?.({ type, pointerId })
  const runTimers = () => { for (const [id, callback] of [...timers]) { if (timers.delete(id)) callback() } }
  render()
  const cleanup = () => hostRenderer.render(null, root)
  t.after(() => {
    if (root.children.length) cleanup()
    for (const [key, previous] of globals) {
      if (previous) Object.defineProperty(globalThis, key, previous)
      else Reflect.deleteProperty(globalThis, key)
    }
  })
  return { video, range, transportClock, node, input, begin, release, metadata, timers, runTimers, playheads, cleanup,
    update: async (patch: Partial<typeof props>) => { props = { ...props, ...patch }; render(); await flushHost() },
    hidden: (hidden: boolean) => { document.hidden = hidden; documentListeners.get('visibilitychange')?.() },
    windowListeners,
  }
}

test('drag updates the local clock but only seeks the final native range value on release', async t => {
  const ui = setup(t), seeks = ui.metadata()
  await flushHost()
  ui.begin()
  ui.input(1_055_500)
  ui.input(7_300_201)
  await flushHost()
  assert.deepEqual(seeks, [])
  assert.equal(ui.transportClock().props.value, topics.topicTime(7_300_201))
  assert.equal(ui.range().props['aria-valuetext'], topics.topicTime(7_300_201))
  assert.equal(ui.playheads.get(firstVideo.content_url), 1000, 'Only actual/committed source positions are remembered')
  ui.release(99)
  ui.runTimers()
  assert.deepEqual(seeks, [])
  ui.release()
  ui.input(7_600_000) // Final input may be delivered by the release default action.
  ui.range().props.onLostpointercapture({ type: 'lostpointercapture', pointerId: 1 })
  ui.runTimers()
  assert.deepEqual(seeks, [sourceDuration / 1000])
  assert.equal(ui.playheads.get(firstVideo.content_url), sourceDuration)
  ui.input(sourceDuration - 1) // Native keyboard/AT input without a pointer is immediate.
  assert.deepEqual(seeks, [sourceDuration / 1000, (sourceDuration - 1) / 1000])
})

test('cancel, hide, rebind and unmount discard gestures even with late release', async t => {
  const ui = setup(t), seeks = ui.metadata()
  await flushHost()
  for (const stop of [
    () => ui.release(1, 'pointercancel'),
    () => ui.range().props.onLostpointercapture({ type: 'lostpointercapture', pointerId: 1 }),
    () => { ui.release(); ui.hidden(true); ui.hidden(false) },
    async () => { ui.release(); await ui.update({ active: false }); await ui.update({ active: true }) },
  ]) {
    ui.begin(); ui.input(3000); await stop(); ui.release(); ui.runTimers(); await flushHost()
    assert.deepEqual(seeks, [])
    assert.equal(ui.range().props.value, 1000)
  }
  ui.begin(); ui.input(4000); ui.release()
  const late = [...ui.timers.values()][0]!
  await ui.update({ video: { ...firstVideo, content_url: '/api/videos/replaced/content' } })
  const newSeeks = ui.metadata()
  await flushHost()
  ui.begin(); ui.input(5000); late(); ui.release(); ui.runTimers()
  assert.deepEqual(seeks, [])
  assert.deepEqual(newSeeks, [5], 'The old callback cannot touch the replacement gesture')
  ui.begin(); ui.input(6000); ui.release(); ui.cleanup(); ui.runTimers()
  assert.deepEqual(newSeeks, [5])
  assert.equal(ui.windowListeners.size, 0)
})

test('metadata in a hidden active tab preserves the saved playhead', async t => {
  const ui = setup(t)
  ui.playheads.set(firstVideo.content_url, 2255)
  ui.hidden(true)
  ui.metadata()
  await flushHost()
  assert.equal(ui.video().currentTime, 2.255)
  assert.equal(ui.playheads.get(firstVideo.content_url), 2255)
})

test('play failures are scoped to the active attempt and late success cannot pause newer playback', async t => {
  const ui = setup(t)
  ui.metadata(); await flushHost()
  const video = ui.video()
  const deferred: { resolve: () => void; reject: (error: unknown) => void }[] = []
  video.play = () => new Promise<void>((resolve, reject) => { deferred.push({ resolve, reject }) })
  const play = () => ui.node(el => el.type === 'button' && el.props['aria-label'] === '播放原片').props.onClick()
  const error = () => ui.node(el => el.props.class === 'monitor-error')

  const aborted = play()
  ui.input(2000)
  deferred[0]!.reject(new DOMException('interrupted', 'AbortError'))
  await aborted; await flushHost()
  assert.equal(error(), undefined)

  const stale = play()
  ui.input(2500)
  const latest = play()
  video.paused = false
  deferred[2]!.resolve()
  await latest
  const calls = video.pauseCalls
  deferred[1]!.resolve()
  await stale
  assert.equal(video.pauseCalls, calls)
  assert.equal(video.paused, false)

  ui.input(2600)
  const failed = play()
  deferred[3]!.reject(new DOMException('decoder failed', 'NotSupportedError'))
  await failed; await flushHost()
  assert.equal(error().text, '暂时无法播放原片，请重试。')
})
