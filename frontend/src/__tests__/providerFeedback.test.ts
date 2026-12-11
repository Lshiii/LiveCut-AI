import assert from 'node:assert/strict'
import test from 'node:test'
import { h } from 'vue'
import * as textProgress from '../textProgress.ts'
import * as diagnostics from '../diagnostics.ts'
import * as mediaCompatibility from '../mediaCompatibility.ts'
import { allHostNodes, compileHostComponent, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const recovery = compileHostComponent(new URL('../TextRequestProgress.vue', import.meta.url), { './textProgress': textProgress })
const failure = compileHostComponent(new URL('../FailureDiagnostic.vue', import.meta.url), { './textProgress': textProgress, './diagnostics': diagnostics, './mediaCompatibility': mediaCompatibility })

for (const code of ['PROVIDER_UNAUTHORIZED', 'PROVIDER_REQUEST_INVALID', 'PROVIDER_RATE_LIMITED']) {
  test(`terminal ${code} has bounded visible feedback and safe next steps`, t => {
    const root = hostNode('root')
    t.after(() => hostRenderer.render(null, root))
    const progress = textProgress.parseTextProgress({ state: 'EXHAUSTED', attempt_number: 1, max_attempts: 3,
      provider: 'primary', model_id: 'example-model', timeout_seconds: 90, elapsed_seconds: 2, retry_in_seconds: 0,
      error_code: code, message: 'private provider response', api_key: 'private credential' })!
    for (const [component, props] of [[recovery, { progress, terminal: true, textConfiguration: true }],
      [failure, { attempt: 1, errorCode: code, textConfiguration: true }]] as const) {
      hostRenderer.render(h(component, props), root)
      assert.match(hostText(root), new RegExp(textProgress.textRecoveryFailureCopy(code)!.title))
      assert.doesNotMatch(hostText(root), /private|模型服务额度不足/)
      const links = allHostNodes(root).filter(node => node.type === 'a')
      assert.equal(links.length, code === 'PROVIDER_RATE_LIMITED' ? 0 : 1)
      if (links.length) {
        assert.equal(links[0]!.props.href, 'https://github.com/Lshiii/LiveCut-AI#test-text-model')
        assert.match(links[0]!.props.rel, /noopener/)
      }
      hostRenderer.render(h(component, { ...props, textConfiguration: false }), root)
      assert.equal(allHostNodes(root).filter(node => node.type === 'a').length, 0,
        'Visual or unknown service configuration must not be sent to the text-only connection test')
    }
    hostRenderer.render(h(recovery, { progress: { ...progress, state: 'SWITCHING_PROVIDER' }, terminal: false }), root)
    assert.match(hostText(root), /正在切换备用文本服务/)
    assert.equal(allHostNodes(root).filter(node => node.type === 'a').length, 0)
  })
}

test('a generic legacy failure cannot be labeled as an authentication or model rejection', t => {
  const root = hostNode('root')
  t.after(() => hostRenderer.render(null, root))
  hostRenderer.render(h(failure, { attempt: 1, errorCode: 'PROVIDER_ERROR' }), root)
  assert.match(hostText(root), /此记录没有详细诊断/)
  assert.doesNotMatch(hostText(root), /拒绝了凭证|未接受这次请求|测试文本模型连接/)
})
