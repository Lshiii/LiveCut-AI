import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import { clipVisualFrameUrl, type IntentVisualComparison, type IntentVisualReview } from '../intentVisualReview.ts'
import { topicTime } from '../topics.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const component = compileHostComponent(new URL('../IntentVisualReview.vue', import.meta.url),
  { './intentVisualReview': { clipVisualFrameUrl }, './topics': { topicTime } })
const requestId = '11111111-1111-4111-8111-111111111111'

test('the original visual review links verified frame ids to their actual source times and retains seeking if a JPEG is unavailable', async () => {
  const root = hostNode('root'), locates: number[] = []
  const frames = [1200, 1500, 1850, 2100].map((ms, index) => ({ frame_id: `f000${index + 1}`, requested_ms: ms - 10, timestamp_ms: ms,
    source_pts: ms, source_time_base: '1/1000', sha256: 'c'.repeat(64), bytes: 600, width: 320, height: 180 }))
  const report: IntentVisualReview = { status: 'INSUFFICIENT', question: '流程图中有两个分支吗？', summary: '文字模糊。',
    candidate: { start_ms: 1000, end_ms: 2500 }, frames }
  const render = async (review: IntentVisualReview, active: boolean) => {
    hostRenderer.render(h(component, { requestId, active, review, onLocate: (ms: number) => { locates.push(ms) } }), root)
    await flushHost()
  }
  const nodes = () => allHostNodes(root)
  try {
    await render(report, true)
    assert.match(hostText(root), /初稿 · 抽样证据不足/)
    assert.match(hostText(root), /核验问题 · 流程图中有两个分支吗？/)
    assert.match(hostText(root), /原片核验区间 00:01.000 → 00:02.500/)
    assert.match(hostText(root), /本次视觉核验使用了 4 张原片截图/)
    assert.match(hostText(root), /成片保留区间以剪辑方案为准/)
    assert.deepEqual(nodes().filter(node => node.type === 'img').map(node => node.props.src),
      frames.map(frame => `/api/clip-requests/${requestId}/visual-frames/${frame.frame_id}`))
    const image = nodes().find(node => node.type === 'img')!
    assert.equal(image.props.src, `/api/clip-requests/${requestId}/visual-frames/f0001`)
    image.props.onError()
    await flushHost()
    assert.match(hostText(root), /截图暂不可用/)
    const locate = nodes().find(node => node.props['aria-label'] === '回看画面 00:01.200')!
    locate.props.onClick()
    assert.deepEqual(locates, [1200])
    await render(report, false)
    assert.equal(locate.props.disabled, true)
    await render({ ...report, status: 'SUPPORTED' }, true)
    assert.match(hostText(root), /初稿 · 画面问题有截图支持/)
    await render({ status: 'SKIPPED', question: null, summary: null, candidate: null, frames: [] }, true)
    assert.match(hostText(root), /本次未发起视觉模型请求/)
    assert.equal(nodes().some(node => node.type === 'img'), false)
  } finally { hostRenderer.render(null, root) }
})

test('comparison shows two initial evidence groups and scrubs to the actual frames from either one', async () => {
  const root = hostNode('root'), locates: number[] = []
  const frames = (milliseconds: number[], first: number) => milliseconds.map((ms, index) => ({
    frame_id: `f000${first + index}`, requested_ms: ms - 5, timestamp_ms: ms, source_pts: ms,
    source_time_base: '1/1000', sha256: 'c'.repeat(64), bytes: 600, width: 320, height: 180,
  }))
  const question = '哪一段包含第二次颜色变化？'
  const comparison: IntentVisualComparison = {
    primary: { status: 'MISMATCH', question, summary: '第一次变化。', candidate: { start_ms: 1000, end_ms: 2400 }, frames: frames([1250, 2000], 1) },
    alternative: { status: 'SUPPORTED', question, summary: '第二次变化。', candidate: { start_ms: 3000, end_ms: 4500 }, frames: frames([3350, 4125], 3) },
    selected: 'ALTERNATIVE',
  }
  try {
    hostRenderer.render(h(component, { requestId, active: true, review: comparison.alternative, comparison,
      onLocate: (ms: number) => { locates.push(ms) } }), root)
    await flushHost()
    const nodes = allHostNodes(root)
    assert.match(hostText(root), /初稿 · 两个候选对照/)
    assert.match(hostText(root), /首选候选.*抽样画面与核验问题不符.*备选候选.*优先核对结果.*画面问题有截图支持/s)
    assert.match(hostText(root), /本次视觉核验使用了 4 张原片截图，集中在一次模型请求中/)
    assert.match(hostText(root), /原片核验区间 00:01.000 → 00:02.400.*原片核验区间 00:03.000 → 00:04.500/s)
    assert.deepEqual(nodes.filter(node => node.type === 'img').map(node => node.props.src),
      [1, 2, 3, 4].map(id => `/api/clip-requests/${requestId}/visual-frames/f000${id}`))
    nodes.find(node => node.props['aria-label'] === '回看画面 00:01.250')!.props.onClick()
    nodes.find(node => node.props['aria-label'] === '回看画面 00:04.125')!.props.onClick()
    assert.deepEqual(locates, [1250, 4125])
  } finally { hostRenderer.render(null, root) }
})
