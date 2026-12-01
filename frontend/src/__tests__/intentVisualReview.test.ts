import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import { clipVisualFrameUrl, type IntentVisualReview } from '../intentVisualReview.ts'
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
    assert.match(hostText(root), /本次视觉核验使用了 4 张原片截图/)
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
