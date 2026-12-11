import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import * as vue from 'vue'
import * as browserDrafts from '../browserDrafts.ts'
import * as deferredRoughCut from '../deferredRoughCut.ts'
import * as waitingRoughCutBrief from '../waitingRoughCutBrief.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText, type HostNode } from './support/vueHost.ts'

const source = {
  jobId: '11111111-1111-4111-8111-111111111111',
  videoId: '22222222-2222-4222-8222-222222222222',
  generation: 1,
  videoHash: 'a'.repeat(64),
}
const requestId = '33333333-3333-4333-8333-333333333333'
const clipRequestId = '44444444-4444-4444-8444-444444444444'
const originalInstruction = '保留结论和示例。'
const localInstruction = '也留下一段对照。'
const accepted = {
  id: requestId, job_id: source.jobId, video_id: source.videoId, video_sha256: source.videoHash,
  generation: source.generation, instruction: originalInstruction, max_text_calls: 2, clip_request_id: null, error_code: null,
}
type Reservation = Omit<typeof accepted, 'clip_request_id'> & {
  status: 'WAITING' | 'SUBMITTED' | 'CANCELLED' | 'FAILED'
  clip_request_id: string | null
}

test('the asset reservation response uses the original analysis generation and exact clip ID', () => {
  const request = { ...accepted, generation: 4, status: 'SUBMITTED', clip_request_id: clipRequestId }
  assert.deepEqual(deferredRoughCut.parseAssetRoughCut({ request, analysis_status: 'REVIEW_READY' }, source),
    { request, analysisStatus: 'REVIEW_READY' })
  assert.equal(deferredRoughCut.parseAssetRoughCut({ request: null, analysis_status: null }, source), null)
})

test('the asset reservation rejects malformed, cancelled, and foreign responses', () => {
  const request = { ...accepted, status: 'WAITING' }
  for (const invalid of [
    { request: null, analysis_status: 'REVIEW_READY' },
    { request, analysis_status: null },
    { request: { ...request, video_id: clipRequestId }, analysis_status: 'RUNNING' },
    { request: { ...request, video_sha256: 'b'.repeat(64) }, analysis_status: 'RUNNING' },
    { request: { ...request, generation: 0 }, analysis_status: 'RUNNING' },
    { request: { ...request, status: 'CANCELLED' }, analysis_status: 'CANCELLED' },
    { request: { ...request, status: 'SUBMITTED' }, analysis_status: 'REVIEW_READY' },
  ]) assert.throws(() => deferredRoughCut.parseAssetRoughCut(invalid, source), /INVALID_DEFERRED_ROUGH_CUT_RESPONSE/)
})

function fixture(t: TestContext) {
  const root = hostNode('root')
  const calls: [string, ...unknown[]][] = []
  const textareaDirective = {
    mounted(node: HostNode, { value }: { value: unknown }) { node.value = value },
    updated(node: HostNode, { value }: { value: unknown }) { node.value = value },
  }
  const state = {
    request: vue.ref<Reservation | null>(null),
    pending: vue.ref(false), unavailable: vue.ref(false), error: vue.ref(''), checking: vue.ref(true), reconcile: vue.ref(false),
  }
  const component = compileHostComponent(new URL('../WaitingRoughCutBrief.vue', import.meta.url), {
    './browserDrafts': browserDrafts,
    './DraftBackupPanel.vue': { render: () => null },
    './deferredRoughCut': deferredRoughCut,
    './waitingRoughCutBrief': waitingRoughCutBrief,
    './useDeferredRoughCut': { useDeferredRoughCut: (value: typeof source) => {
      assert.deepEqual(value, source)
      return { ...state,
        arm: async (...args: unknown[]) => { calls.push(['arm', ...args]) },
        cancel: async () => { calls.push(['cancel']) },
        refresh: async () => { calls.push(['refresh']) },
      }
    } },
    vue: { ...vue, vModelText: textareaDirective },
  })
  function render(status = 'RUNNING', overrides: Record<string, unknown> = {}) {
    hostRenderer.render(vue.h(component, { source, status, blocked: false, active: true, online: true,
      onOpenScheduled: (id: string) => calls.push(['open', id]), onContinue: (value: unknown) => calls.push(['continue', value]),
      ...overrides,
    }), root)
  }
  const find = (id: string) => allHostNodes(root).find(node => node.props.id === id)
  const button = (title: string) => allHostNodes(root).find(node => node.type === 'button' && hostText(node) === title)
  const draft = () => find('waiting-rough-cut-brief')!
  const budget = () => find('deferred-rough-cut-budget')!
  function fill(node: HostNode, value: unknown) {
    node.props['onUpdate:modelValue'](value)
    node.props.onInput?.()
  }
  t.after(() => hostRenderer.render(null, root))
  render()
  return { root, state, calls, render, find, button, draft, budget, fill }
}

test('only an explicit click can reserve a valid brief and model-call budget', async t => {
  const ui = fixture(t)
  assert.equal(ui.budget().value, 2)
  assert.equal(ui.find('deferred-rough-cut-arm')!.props.disabled, true)
  ui.fill(ui.draft(), `  ${originalInstruction}  `)
  assert.deepEqual(ui.calls, [])
  ui.state.checking.value = false
  for (const invalid of ['', 1, 25, 2.5]) {
    ui.fill(ui.budget(), invalid)
    await flushHost()
    assert.equal(ui.find('deferred-rough-cut-arm')!.props.disabled, true)
    ui.find('deferred-rough-cut-arm')!.props.onClick()
  }
  assert.deepEqual(ui.calls, [])
  ui.fill(ui.budget(), 3)
  await flushHost()
  assert.equal(ui.find('deferred-rough-cut-arm')!.props.disabled, false)
  ui.find('deferred-rough-cut-arm')!.props.onClick()
  assert.deepEqual(ui.calls, [['arm', originalInstruction, 3]])
})

test('accepted requirements stay frozen and only the submitted clip is opened', async t => {
  const ui = fixture(t)
  ui.state.request.value = { ...accepted, status: 'WAITING' }
  ui.state.checking.value = false
  ui.fill(ui.draft(), localInstruction)
  await flushHost()
  assert.match(hostText(ui.root), /预约已保存/)
  assert.match(hostText(ui.root), /最多 2 次文本模型调用/)
  assert.ok(hostText(ui.root).includes(originalInstruction))
  assert.equal(ui.draft().value, localInstruction)
  assert.equal(ui.find('deferred-rough-cut-arm'), undefined)
  ui.button('取消预约')!.props.onClick()
  assert.deepEqual(ui.calls, [['cancel']])

  ui.render('FAILED')
  await flushHost()
  assert.match(hostText(ui.root), /重试同一次分析/)
  ui.state.request.value = { ...accepted, status: 'SUBMITTED', clip_request_id: clipRequestId }
  ui.render('REVIEW_READY')
  await flushHost()
  assert.equal(ui.find('waiting-rough-cut-continue'), undefined)
  ui.button('查看粗剪请求')!.props.onClick()
  assert.deepEqual(ui.calls, [['cancel'], ['open', clipRequestId]])
})

test('an unknown result can be reconciled after analysis settles without resending the current draft', async t => {
  const ui = fixture(t)
  ui.state.reconcile.value = true
  ui.state.checking.value = false
  ui.fill(ui.draft(), localInstruction)
  ui.render('REVIEW_READY')
  await flushHost()
  assert.equal(ui.find('waiting-rough-cut-continue'), undefined)
  assert.equal(ui.find('deferred-rough-cut-arm'), undefined)
  assert.equal(ui.draft().value, localInstruction)
  ui.button('重试原预约')!.props.onClick()
  assert.deepEqual(ui.calls, [['arm']])
})

test('offline, hidden and pending entry states disable writes without discarding the local draft', async t => {
  const ui = fixture(t)
  ui.state.checking.value = false
  ui.fill(ui.draft(), localInstruction)
  for (const disabled of [{ online: false }, { active: false }, { blocked: true }]) {
    ui.render('RUNNING', disabled)
    await flushHost()
    assert.equal(ui.find('deferred-rough-cut-arm')!.props.disabled, true)
    ui.find('deferred-rough-cut-arm')!.props.onClick()
    assert.equal(ui.draft().value, localInstruction)
  }
  ui.render()
  ui.state.reconcile.value = true
  ui.state.pending.value = true
  await flushHost()
  assert.equal(ui.draft().props.disabled, true)
  assert.equal(ui.button('重试原预约')!.props.disabled, true)
  assert.equal(ui.draft().value, localInstruction)
  ui.button('重试原预约')!.props.onClick()
  assert.deepEqual(ui.calls, [])
})

test('a missing appointment route keeps passive draft available and cancelled requests can be reserved again', async t => {
  const ui = fixture(t)
  ui.fill(ui.draft(), localInstruction)
  ui.state.unavailable.value = true
  ui.state.checking.value = false
  await flushHost()
  assert.equal(ui.find('deferred-rough-cut-arm'), undefined)
  ui.render('REVIEW_READY')
  await flushHost()
  ui.find('waiting-rough-cut-continue')!.props.onClick()
  assert.deepEqual(ui.calls, [['continue', { version: 1, ...source, instruction: localInstruction }]])

  ui.state.unavailable.value = false
  ui.state.request.value = { ...accepted, status: 'CANCELLED' }
  ui.render('RUNNING')
  await flushHost()
  assert.match(hostText(ui.root), /粗剪预约已取消/)
  assert.equal(ui.find('deferred-rough-cut-arm')!.props.disabled, false)
})
