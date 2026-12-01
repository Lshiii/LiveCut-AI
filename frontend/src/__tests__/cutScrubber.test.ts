import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import * as mapping from '../editTimeline.ts'
import { topicTime } from '../topics.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const component = compileHostComponent(new URL('../CutScrubber.vue', import.meta.url), {
  './editTimeline': mapping, './topics': { topicTime }, './FrameStrip.vue': { render: () => null },
})

test('only explicit scrubbing emits seeks, with a stable zoom window during a drag and keyboard millisecond precision', async () => {
  const root = hostNode('root'), events: number[] = []
  let positionMs: number | null = 7000, disabled = false
  const render = async () => {
    hostRenderer.render(h(component, { parts: [{start_ms: 1000,end_ms: 11000}, {start_ms: 20000,end_ms: 30000}],
      positionMs, disabled, onSeek: (value: number) => { events.push(value) } }), root)
    await flushHost()
  }
  try {
    await render()
    const nodes = () => allHostNodes(root)
    const slider = nodes().find(node => node.props.role === 'slider')!
    const zoom = nodes().find(node => node.props['aria-label'] === '放大时间轴')!
    zoom.props.onClick()
    await flushHost()
    assert.deepEqual(events, [])
    let captured: number | null = null
    Object.assign(slider, { getBoundingClientRect: () => ({ left: 10, width: 100 }),
      setPointerCapture: (id: number) => { captured = id }, hasPointerCapture: (id: number) => captured === id,
      releasePointerCapture: () => { captured = null } })
    const pointer = { pointerId: 7, button: 0, isPrimary: true, clientX: 90, preventDefault() {} }
    slider.props.onPointerdown(pointer)
    assert.equal(events.at(-1), 10000)
    slider.props.onPointermove({ ...pointer, clientX: 110 })
    assert.equal(events.at(-1), 12000)
    slider.props.onPointerup({ ...pointer, clientX: 110, type: 'pointerup' })
    assert.equal(captured, null)
    assert.equal(events.length, 2)
    positionMs = 10000
    await render()
    assert.match(slider.props['aria-valuetext'], /原片 00:20.000/)
    for (const [key, shiftKey, ms] of [['ArrowLeft', false, 9999], ['ArrowRight', true, 10100], ['End', false, 20000]] as const) {
      slider.props.onKeydown({ key, shiftKey, preventDefault() {} })
      assert.equal(events.at(-1), ms)
    }
    positionMs = null
    disabled = true
    await render()
    assert.match(slider.props['aria-valuetext'], /保留区间外/)
    slider.props.onKeydown({key: 'Home', preventDefault() {}})
    slider.props.onPointerdown(pointer)
    assert.equal(events.length, 5)
  } finally { hostRenderer.render(null, root) }
})

test('switching to English translates visible and accessible text without resetting timeline zoom', async () => {
  const root = hostNode('root')
  const parts = [{ start_ms: 1000, end_ms: 11000 }, { start_ms: 20000, end_ms: 30000 }]
  const withLabel = (label: string) => allHostNodes(root).find(node => node.props['aria-label'] === label)!
  const render = async (positionMs: number | null, locale?: 'en') => {
    hostRenderer.render(h(component, { parts, positionMs, locale }), root)
    await flushHost()
  }
  try {
    await render(10000)
    assert.equal(withLabel('成片时间轴').props.lang, 'zh-CN')
    assert.equal(withLabel('放大时间轴').props.title, '放大时间轴')
    withLabel('放大时间轴').props.onClick()
    await flushHost()
    assert.match(hostText(root), /显示全片/)

    await render(10000, 'en')
    assert.equal(withLabel('Cut timeline').props.lang, 'en')
    const slider = withLabel('Cut playback position')
    assert.equal(slider.props['aria-valuetext'], 'Cut 00:10.000, source 00:20.000')
    const hint = allHostNodes(root).find(node => node.props.id === slider.props['aria-describedby'])!
    assert.match(hostText(hint), /Arrow keys move 1 ms\. Hold Shift for 100 ms/)
    for (const label of ['Zoom out', 'Zoom in', 'Previous time window', 'Next time window']) {
      assert.equal(withLabel(label).props.title, label)
    }
    assert.equal(withLabel('Timeline zoom').props.role, 'group')
    assert.equal(withLabel('Move timeline window').props.role, 'group')
    assert.match(hostText(root), /Show full cut/)
    assert.match(hostText(withLabel('Jump to retained segment')), /Segment 1Segment 2/)

    await render(null, 'en')
    assert.equal(slider.props['aria-valuetext'], 'Source position is outside the retained segments')
    assert.match(hostText(withLabel('Jump to retained segment')), /Choose/)
  } finally { hostRenderer.render(null, root) }
})
