import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import * as diagnostics from '../diagnostics.ts'
import * as textProgress from '../textProgress.ts'
import * as media from '../mediaCompatibility.ts'
import { allHostNodes, compileHostComponent, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const component = compileHostComponent(new URL('../FailureDiagnostic.vue', import.meta.url), {
  './diagnostics': diagnostics, './textProgress': textProgress, './mediaCompatibility': media,
})

test('MEDIA incompatibility shows the shared non-overwriting command and rechecks subtitle alignment', t => {
  const root = hostNode('root')
  t.after(() => hostRenderer.render(null, root))
  hostRenderer.render(h(component, { attempt: 1, stageType: 'MEDIA', errorCode: 'UNSUPPORTED_MEDIA',
    diagnostic: { message: 'private upstream response', path: 'private source path', codec: '<script>unsafe</script>' } }), root)
  const text = hostText(root), nodes = allHostNodes(root)
  assert.match(text, /H\.264.*音轨若有须为 AAC.*最多 1 条/)
  assert.match(text, /内封字幕不会自动用于分析/)
  assert.doesNotMatch(text, /private|unsafe|不支持内封字幕/)
  assert.equal(nodes.filter(n => n.type === 'details').length, 1)
  assert.equal(nodes.find(n => n.type === 'details')!.props.open, undefined)
  assert.ok(nodes.some(n => n.type === 'code' && hostText(n) === media.WORKBENCH_MP4_CONVERSION_COMMAND))
  assert.match(text, /转码后.*原声和已有字幕时间.*导入新文件并创建分析/)
  assert.match(media.WORKBENCH_MP4_CONVERSION_COMMAND, /^ffmpeg -n -i 'input\.mp4' .*'compatible\.mp4'$/)
  assert.match(media.WORKBENCH_MP4_CONVERSION_COMMAND, /-map 0:v:0 -map '0:a:0\?'/)
  assert.equal(nodes.filter(n => n.type === 'button').length, 0, 'The example never executes a conversion')
})

test('generic MEDIA failures offer checks without claiming a specific codec rejection', t => {
  const root = hostNode('root')
  t.after(() => hostRenderer.render(null, root))
  hostRenderer.render(h(component, { attempt: 1, stageType: 'MEDIA', errorCode: 'WORKER_EXECUTION_FAILED' }), root)
  assert.match(hostText(root), /不足以确定具体编码或故障原因/)
  assert.match(hostText(root), /Worker.*FFmpeg.*ffprobe/)
  assert.doesNotMatch(hostText(root), /HEVC|模型服务请求失败/)
})

test('missing audio, missing tools and offset timelines do not promise that the codec command fixes them', t => {
  const root = hostNode('root')
  t.after(() => hostRenderer.render(null, root))
  for (const [errorCode, expected] of [
    ['NO_AUDIO', /转码无法补出缺失的讲话/],
    ['TOOL_NOT_FOUND', /Worker 是否能启动 FFmpeg 和 ffprobe/],
    ['UNSUPPORTED_TIMELINE', /共同零起点.*音画同步.*相对位置/],
  ] as const) {
    hostRenderer.render(h(component, { attempt: 1, stageType: 'MEDIA', errorCode }), root)
    assert.match(hostText(root), expected)
    assert.equal(allHostNodes(root).filter(n => n.type === 'pre').length, 0)
  }
})

test('media suggestions are scoped to the MEDIA stage and exact known stable codes', t => {
  const root = hostNode('root')
  t.after(() => hostRenderer.render(null, root))
  for (const stageType of [undefined, 'ASR', 'SEGMENT', 'EXPORT_CLIP']) {
    hostRenderer.render(h(component, { attempt: 1, stageType, errorCode: 'UNSUPPORTED_MEDIA' }), root)
    assert.doesNotMatch(hostText(root), /compatible\.mp4|HEVC/)
  }
  for (const errorCode of ['__proto__', 'UNKNOWN_MEDIA_ERROR', 'unsafe upstream text']) {
    assert.equal(media.mediaCompatibilityFailure(errorCode, 'MEDIA'), undefined)
  }
})
