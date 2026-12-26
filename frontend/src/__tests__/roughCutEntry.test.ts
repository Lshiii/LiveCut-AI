import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import { parse } from '@vue/compiler-sfc'
import * as ts from 'typescript'
import { computed, h, nextTick, ref } from 'vue'
import * as receipts from '../intentCreate.ts'
import { answerClipBinding } from '../answerClip.ts'
import { canPrefillClipInstruction } from '../videoAgent.ts'
import { intentPayload, WHOLE_VIDEO_ROUGH_CUT } from '../intentClips.ts'
import { workbenchSampleRoughCutBrief } from '../workbenchSample.ts'
import { WAITING_ROUGH_CUT_LIMIT } from '../waitingRoughCutBrief.ts'
import { allHostNodes, compileHostComponent, flushHost, hostNode, hostRenderer, hostText } from './support/vueHost.ts'

const source = readFileSync(new URL('../IntentClipPanel.vue', import.meta.url), 'utf8')
const script = parse(source).descriptor.scriptSetup!.content
const ast = ts.createSourceFile('intent.ts', script, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS)
const names = ['aiRequestsAllowed', 'inputAnswerBinding', 'pending', 'emptyRoughCutMode', 'hasUnsubmittedInput', 'planDirty', 'planRevisionConflict', 'dirty']
const declarations = names.map(name => {
  const declaration = ast.statements.filter(ts.isVariableStatement).flatMap(node => [...node.declarationList.declarations])
    .find(node => node.name.getText(ast) === name)
  assert.ok(declaration, name)
  return `const ${declaration.getText(ast)};`
}).join('\n')
const methods = ['reviseBrief', 'canChangeRequest', 'readCreateReceipt', 'openComposer', 'openRoughCutComposer', 'openSampleRoughCutComposer', 'openPreparedRoughCutComposer', 'openReview', 'openNewComposer',
  'prefillInstruction', 'prefillAnswerClip', 'bindingMatchesCurrent'].map(name => {
  const fn = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === name)
  assert.ok(fn, name)
  return fn.getText(ast)
}).join('\n')

/** Execute the production entry methods and computed guards, without mounting unrelated export editors. */
function fixture() {
  const operations: string[] = []
  const forbidden = (kind: string) => (..._args: unknown[]) => { operations.push(kind); assert.fail('Prefill must not dispatch any API request') }
  const context: Record<string, any> = {
    document: { hidden: false }, WHOLE_VIDEO_ROUGH_CUT,
    computed, nextTick, intentPayload, ...receipts, canPrefillClipInstruction, answerClipBinding, workbenchSampleRoughCutBrief, WAITING_ROUGH_CUT_LIMIT,
    post: forbidden('POST'), api: forbidden('API'), fetch: forbidden('FETCH'),
    props: { active: true, jobId: '11111111-1111-4111-8111-111111111111', videoId: '33333333-3333-4333-8333-333333333333', videoHash: 'a'.repeat(64) }, stopped: false,
    instruction: ref(''), maxCalls: ref(6), wholeVideoRoughCut: ref(false), visualRoughCut: ref(false), visualRange: ref(null), independentReview: ref(false),
    answerSelection: ref(null), pendingCreate: ref(null), action: ref(''), manualReviewEditor: ref(null), captionEditor: ref(null),
    fineCutTarget: ref(null), rangePickerTarget: ref(null), rangePickerEditor: ref(null), saveNeedsCheck: ref(false),
    snapshot: ref(null), outputs: ref([]), baseline: ref(JSON.stringify({ outputs: [] })), draftRevision: ref(null), error: ref(''), notice: ref(''),
    localStorage: { getItem: () => stored },
    intentView: ref('review'), focusVersion: 0, closeRangePicker: () => {},
    setView: (value: string) => { view = value; context.intentView.value = value }, closeHistory: () => {}, mediaActive: () => context.props.active,
    instructionInput: ref({ focus: () => { focusCalls++ }, setSelectionRange: () => {}, scrollTop: 0 }),
  }
  let stored: string | null = null, view = 'review', focusCalls = 0
  context.submittedInstruction = computed(() => ({ instruction: context.instruction.value, issue: null }))
  const code = ts.transpileModule(`${declarations}\n${methods}\nreturn { reviseBrief, openComposer, openRoughCutComposer, openSampleRoughCutComposer, openPreparedRoughCutComposer, openReview, prefillInstruction, prefillAnswerClip, dirty, hasUnsubmittedInput };`,
    { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const entry = new Function(...Object.keys(context), code)(...Object.values(context))
  const content = () => JSON.stringify(Object.fromEntries(['instruction', 'maxCalls', 'wholeVideoRoughCut', 'visualRoughCut', 'visualRange', 'independentReview',
    'answerSelection', 'pendingCreate', 'snapshot', 'outputs', 'baseline', 'draftRevision'].map(key => [key, context[key].value])))
  return { ...entry, context, content, operations, view: () => view, focusCalls: () => focusCalls,
    setStored: (value: string) => { stored = value }, stored: () => stored }
}

test('revising a rough cut copies the original budget and brief without submitting or replacing edits', () => {
  const ui = fixture()
  const { snapshot, maxCalls, instruction } = ui.context
  snapshot.value = { instruction: '比较两种方法，保留结论。', output_policy: WHOLE_VIDEO_ROUGH_CUT, budget: { max_text_calls: 2 } }
  ui.reviseBrief()
  assert.equal(ui.view(), 'compose')
  assert.equal(ui.context.wholeVideoRoughCut.value, true)
  assert.equal(maxCalls.value, 2)
  assert.equal(instruction.value, snapshot.value.instruction)
  instruction.value = '我的新要求'
  ui.reviseBrief()
  assert.equal(instruction.value, '我的新要求')
  assert.deepEqual(ui.operations, [])
})

test('revising a rough cut retains a different local limit and accepts an identical one', () => {
  const ui = fixture()
  const { snapshot, maxCalls, instruction } = ui.context
  snapshot.value = { instruction: '保留结论。', output_policy: WHOLE_VIDEO_ROUGH_CUT, budget: { max_text_calls: 3 } }
  maxCalls.value = 2
  ui.reviseBrief()
  assert.equal(ui.view(), 'review')
  assert.equal(maxCalls.value, 2)
  assert.equal(instruction.value, '')
  snapshot.value.budget.max_text_calls = 2
  ui.reviseBrief()
  assert.equal(ui.view(), 'compose')
  assert.equal(maxCalls.value, 2)
  assert.deepEqual(ui.operations, [])
})

test('completed-analysis choices expose a distinct primary rough cut, ordinary search and manual route', async t => {
  const component = compileHostComponent(new URL('../EditStartPanel.vue', import.meta.url), {})
  const root = hostNode('root'), emitted: string[] = []
  const render = (disabled: boolean) => hostRenderer.render(h(component, { disabled,
    onRoughCut: () => emitted.push('rough'), onDescribe: () => emitted.push('ordinary'), onRange: () => emitted.push('manual') }), root)
  t.after(() => hostRenderer.render(null, root))
  render(false)
  const routes = () => allHostNodes(root).filter(node => node.type === 'button' && node.props.class?.includes('edit-path'))
  assert.deepEqual(routes().map(node => hostText(node).replace(/›$/, '').trim()), [
    '生成一条粗剪描述要保留的内容，按原片顺序拼成一条', '按需求找片段查找具体内容，核对独立的候选片段', '按原句选片段自己选起句和止句，保留中间原音画',
  ])
  assert.match(routes()[0]!.props.class, /edit-path-primary/)
  routes().forEach(node => node.props.onClick())
  assert.deepEqual(emitted, ['rough', 'ordinary', 'manual'])
  render(true); await flushHost()
  assert.ok(routes().every(node => node.props.disabled))
})

test('a ready waiting brief replaces only the primary rough-cut path', async t => {
  const component = compileHostComponent(new URL('../EditStartPanel.vue', import.meta.url), {})
  const root = hostNode('root'), emitted: string[] = []
  const render = (preparedRoughCut: boolean, disabled = false) => hostRenderer.render(h(component, {
    disabled, preparedRoughCut, onRoughCut: () => emitted.push('blank'), onPreparedRoughCut: () => emitted.push('prepared'),
  }), root)
  const primary = () => allHostNodes(root).find(node => node.type === 'button' && node.props.class?.includes('edit-path-primary'))!
  t.after(() => hostRenderer.render(null, root))
  render(true)
  assert.match(hostText(primary()), /带入已暂存的粗剪要求/)
  primary().props.onClick()
  render(false)
  await flushHost()
  assert.match(hostText(primary()), /生成一条粗剪/)
  primary().props.onClick()
  assert.deepEqual(emitted, ['prepared', 'blank'])
  render(true, true)
  await flushHost()
  assert.equal(primary().props.disabled, true)
})

test('a blank explicit rough-cut entry only presets policy and focus; ordinary entry can undo it', async () => {
  const ui = fixture()
  assert.equal(ui.openRoughCutComposer(), true)
  await nextTick()
  assert.equal(ui.context.wholeVideoRoughCut.value, true)
  assert.equal(ui.context.visualRoughCut.value, false)
  assert.equal(ui.context.instruction.value, '')
  assert.equal(ui.context.maxCalls.value, 6)
  assert.equal(ui.view(), 'compose')
  assert.equal(ui.focusCalls(), 1)
  assert.equal(ui.dirty.value, false, 'A blank policy choice does not prevent changing jobs/history')
  assert.equal(ui.hasUnsubmittedInput.value, false)
  assert.match(ui.context.notice.value, /填写要求后/)
  assert.equal(ui.openComposer(), true)
  assert.equal(ui.context.wholeVideoRoughCut.value, false)
  assert.equal(ui.context.visualRoughCut.value, false)
})

test('only an eligible analysis offers the explicit sample action, leaving normal routes unchanged', async t => {
  const component = compileHostComponent(new URL('../EditStartPanel.vue', import.meta.url), {})
  const root = hostNode('root'), emitted: string[] = []
  const render = (sampleRoughCut: boolean, disabled = false) => hostRenderer.render(h(component, {
    disabled, sampleRoughCut, onSampleRoughCut: () => emitted.push('sample'),
  }), root)
  const button = () => allHostNodes(root).find(node => node.type === 'button' && hostText(node) === '用样片要求试跑')
  t.after(() => hostRenderer.render(null, root))
  render(false); assert.equal(button(), undefined)
  render(true); await flushHost()
  assert.ok(button()); assert.equal(button()!.props.disabled, false)
  button()!.props.onClick(); assert.deepEqual(emitted, ['sample'])
  assert.equal(allHostNodes(root).filter(node => node.type === 'button' && node.props.class?.includes('edit-path')).length, 3)
  render(true, true); await flushHost(); assert.equal(button()!.props.disabled, true)
  render(false); await flushHost(); assert.equal(button(), undefined)
})

test('an explicit sample entry fills the exact ordinary text rough-cut draft without dispatch or budget changes', async () => {
  const ui = fixture()
  ui.context.props.sampleRoughCut = true
  ui.context.snapshot.value = { revision: 2, plan: { outputs: [] } }
  const saved = JSON.stringify(ui.context.snapshot.value), baseline = ui.context.baseline.value
  assert.equal(ui.openSampleRoughCutComposer(), true)
  await nextTick()
  assert.equal(ui.context.instruction.value, workbenchSampleRoughCutBrief)
  assert.equal(ui.context.wholeVideoRoughCut.value, true)
  assert.equal(ui.context.visualRoughCut.value, false)
  assert.equal(ui.context.maxCalls.value, 6)
  assert.equal(ui.context.independentReview.value, false)
  assert.equal(ui.context.answerSelection.value, null)
  assert.equal(ui.context.pendingCreate.value, null)
  assert.equal(JSON.stringify(ui.context.snapshot.value), saved)
  assert.equal(ui.context.baseline.value, baseline)
  assert.equal(ui.view(), 'compose'); assert.equal(ui.focusCalls(), 1)
  assert.equal(ui.dirty.value, true, 'The prefilled requirement now needs explicit submission or discard')
  assert.deepEqual(ui.operations, [])
  const pendingDraft = ui.content()
  assert.equal(ui.openSampleRoughCutComposer(), false, 'A duplicate preset click cannot replace its unsent draft')
  assert.equal(ui.content(), pendingDraft)
})

test('a prepared waiting brief enters whole-video mode with its own notice and no automatic request', async () => {
  const ui = fixture(), instruction = '  保留问题的前提。\n再保留完整解决过程。  '
  ui.context.snapshot.value = { revision: 2, plan: { outputs: [] } }
  const saved = JSON.stringify(ui.context.snapshot.value), baseline = ui.context.baseline.value
  assert.equal(ui.openPreparedRoughCutComposer(instruction), true)
  await nextTick()
  assert.equal(ui.context.instruction.value, instruction, 'The handoff preserves the exact saved user text')
  assert.equal(ui.context.wholeVideoRoughCut.value, true)
  assert.equal(ui.context.visualRoughCut.value, false)
  assert.equal(ui.context.independentReview.value, false)
  assert.equal(ui.context.maxCalls.value, 6)
  assert.equal(ui.context.answerSelection.value, null)
  assert.equal(ui.context.pendingCreate.value, null)
  assert.equal(JSON.stringify(ui.context.snapshot.value), saved)
  assert.equal(ui.context.baseline.value, baseline)
  assert.equal(ui.view(), 'compose'); assert.equal(ui.focusCalls(), 1)
  assert.equal(ui.dirty.value, true)
  assert.match(ui.context.notice.value, /暂存的粗剪要求/)
  assert.doesNotMatch(ui.context.notice.value, /样片/)
  assert.deepEqual(ui.operations, [])
})

test('a prepared handoff refuses invalid text, dirty input and UNKNOWN receipts without replacing their bodies', () => {
  const storedReceipt = JSON.stringify({ key: '22222222-2222-4222-8222-222222222222',
    input: JSON.stringify({ instruction: '另一页面的原始要求', max_text_calls: 6 }) })
  const cases = [
    { name: 'empty', instruction: '', prepare: (_c: Record<string, any>) => {} },
    { name: 'whitespace', instruction: ' \n ', prepare: (_c: Record<string, any>) => {} },
    { name: 'overlong', instruction: 'x'.repeat(WAITING_ROUGH_CUT_LIMIT + 1), prepare: (_c: Record<string, any>) => {} },
    { name: 'dirty', instruction: '暂存的新要求', prepare: (c: Record<string, any>) => { c.instruction.value = '本页原始要求' } },
    { name: 'unknown', instruction: '暂存的新要求', prepare: (c: Record<string, any>) => { c.pendingCreate.value = { key: 'original', input: 'exact original body' } } },
    { name: 'cross-tab unknown', instruction: '暂存的新要求', prepare: (_c: Record<string, any>) => {} },
  ]
  for (const entry of cases) {
    const ui = fixture(); entry.prepare(ui.context)
    if (entry.name === 'cross-tab unknown') ui.setStored(storedReceipt)
    const before = ui.content()
    assert.equal(ui.openPreparedRoughCutComposer(entry.instruction), false, entry.name)
    assert.equal(ui.content(), before, entry.name)
    assert.equal(ui.view(), 'review', entry.name)
    if (entry.name === 'cross-tab unknown') assert.equal(ui.stored(), storedReceipt)
    assert.deepEqual(ui.operations, [], entry.name)
  }
})

test('sample prefill fails closed when its source prop disappears or the editor is inactive', () => {
  for (const state of ['absent', 'revoked', 'inactive', 'demo'] as const) {
    const ui = fixture()
    if (state !== 'absent') ui.context.props.sampleRoughCut = true
    if (state === 'revoked') ui.context.props.sampleRoughCut = false
    if (state === 'inactive') ui.context.props.active = false
    if (state === 'demo') ui.context.props.allowAiRequests = false
    const before = ui.content()
    assert.equal(ui.openSampleRoughCutComposer(), false, state)
    assert.equal(ui.content(), before, state)
    assert.deepEqual(ui.operations, [])
  }
})

test('demo restriction blocks composer and agent handoff while preserving review access', () => {
  const ui = fixture()
  ui.context.props.allowAiRequests = false
  ui.context.intentView.value = 'deliveries'
  ui.context.snapshot.value = { plan: null }
  const before = ui.content()
  assert.equal(ui.openRoughCutComposer(), false)
  assert.equal(ui.openComposer(), false)
  assert.equal(ui.prefillInstruction('保留原片示例'), false)
  assert.equal(ui.content(), before)
  assert.equal(ui.openReview(), true)
  assert.equal(ui.view(), 'review')
})

test('only an exact affirmative workbench marker activates demo guidance', async () => {
  const workbench = readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')
  const script = parse(workbench).descriptor.scriptSetup!.content
  const ast = ts.createSourceFile('workbench.ts', script, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS)
  const method = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'checkWorkbenchMode')
  assert.ok(method)
  const code = ts.transpileModule(`${method.getText(ast)}\nreturn checkWorkbenchMode();`,
    { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  const run = new Function('window', 'api', 'workbenchModeRequest', 'stopped', 'demoMode', code)
  for (const [marker, expected] of [[{ demo: true }, true], [{ demo: false }, false], [{ demo: 'true' }, false],
    [{ demo: true, extra: 1 }, false], [[], false], [new Error('HTTP_404'), false], [new Error('NETWORK_UNAVAILABLE'), false]] as const) {
    const mode = ref<boolean | null>(null), controller = new AbortController()
    const api = async (path: string, init: RequestInit) => {
      assert.equal(mode.value, null)
      assert.equal(path, '/api/workbench-mode'); assert.equal(init.method, undefined)
      assert.equal(init.signal, controller.signal)
      if (marker instanceof Error) throw marker
      return marker
    }
    await run({ setTimeout, clearTimeout }, api, controller, false, mode)
    assert.equal(mode.value, expected)
  }
})

const protectedStates: Record<string, (context: Record<string, any>) => void> = {
  'typed requirement': c => { c.instruction.value = '保留例子，不超过三分钟' },
  'untrimmed blank input': c => { c.instruction.value = '  ' },
  'changed budget': c => { c.maxCalls.value = 8 },
  'invalid budget text': c => { c.maxCalls.value = '6' },
  'visual opt-in': c => { c.wholeVideoRoughCut.value = true; c.visualRoughCut.value = true },
  'independent review': c => { c.independentReview.value = true },
  'answer anchor': c => { c.answerSelection.value = { binding: { turn_id: 'same-source' } } },
  'unknown create': c => { c.pendingCreate.value = { key: 'original', input: 'original body' } },
  'in-flight action': c => { c.action.value = 'create' },
  'dirty plan': c => { c.snapshot.value = { plan: { outputs: [] } }; c.baseline.value = 'original saved bytes' },
  'unknown save': c => { c.saveNeedsCheck.value = true },
  'manual review': c => { c.manualReviewEditor.value = { opened: true, needsCheck: true } },
  'fine cut': c => { c.fineCutTarget.value = {} },
  'caption edit': c => { c.captionEditor.value = { dirty: true } },
  'range selection': c => { c.rangePickerTarget.value = {} },
}
for (const [name, prepare] of Object.entries(protectedStates)) {
  test(`all explicit entry modes preserve ${name} and explain why`, () => {
    for (const method of ['openComposer', 'openRoughCutComposer', 'openSampleRoughCutComposer']) {
      const ui = fixture(); prepare(ui.context)
      ui.context.props.sampleRoughCut = true
      const before = ui.content()
      assert.equal(ui[method](), false)
      assert.equal(ui.content(), before)
      assert.equal(ui.view(), 'review')
      assert.ok(ui.context.error.value, 'Protection is visible instead of silently ignoring the click')
      assert.deepEqual(ui.operations, [])
    }
  })
}

test('a cross-tab unknown receipt is not replaced by a new policy or request identity', () => {
  for (const method of ['openRoughCutComposer', 'openSampleRoughCutComposer']) {
    const ui = fixture()
    ui.context.props.sampleRoughCut = true
    const receipt = JSON.stringify({ key: '22222222-2222-4222-8222-222222222222',
      input: JSON.stringify({ instruction: '原页面的要求', max_text_calls: 6 }) })
    ui.setStored(receipt)
    assert.equal(ui[method](), false)
    assert.equal(ui.context.wholeVideoRoughCut.value, false)
    assert.equal(ui.context.pendingCreate.value, null, 'A different page receipt must not replace this page input')
    assert.equal(ui.stored(), receipt)
    assert.match(ui.context.error.value, /原提交.*核对/)
    assert.deepEqual(ui.operations, [])
  }
})

test('a saved clean plan remains intact and inactive stale entry performs no operation', () => {
  const ui = fixture()
  ui.context.snapshot.value = { revision: 2, plan: { outputs: [] } }
  const saved = JSON.stringify(ui.context.snapshot.value)
  assert.equal(ui.openRoughCutComposer(), true)
  assert.equal(JSON.stringify(ui.context.snapshot.value), saved)
  ui.context.props.active = false
  const before = ui.content()
  assert.equal(ui.openComposer(), false)
  assert.equal(ui.content(), before)
})

test('assistant ordinary and anchored prefills clear only an empty rough preset', () => {
  for (const anchored of [false, true]) {
    const ui = fixture()
    assert.equal(ui.openRoughCutComposer(), true)
    const selection = { instruction: '保留这段解释', question: '它如何工作？', citations: [], binding: {
      turn_id: '44444444-4444-4444-8444-444444444444', session_id: '55555555-5555-4555-8555-555555555555',
      job_id: ui.context.props.jobId, video_id: ui.context.props.videoId, source_hash: ui.context.props.videoHash,
      answer_hash: 'b'.repeat(64), transcript_hash: 'c'.repeat(64), duration_ms: 10000, utterance_ids: ['u1'],
    } }
    assert.equal(anchored ? ui.prefillAnswerClip(selection) : ui.prefillInstruction(selection.instruction), true)
    assert.equal(ui.context.wholeVideoRoughCut.value, false)
    assert.equal(ui.context.visualRoughCut.value, false)
    assert.equal(ui.context.instruction.value, selection.instruction)
    const payload = receipts.intentCreatePayload(selection.instruction, 6, ui.context.answerSelection.value?.binding ?? null)
    assert.equal(payload.output_policy, undefined)
    assert.equal(!!payload.source_answer, anchored)
    if (anchored) assert.deepEqual(ui.context.answerSelection.value.binding, selection.binding)
  }
})

test('assistant prefill still refuses a rough draft with text or manually enabled vision', () => {
  for (const existingText of [false, true]) {
    const ui = fixture(); ui.openRoughCutComposer()
    if (existingText) ui.context.instruction.value = '原有粗剪要求'
    else ui.context.visualRoughCut.value = true
    const before = ui.content()
    assert.equal(ui.prefillInstruction('另一条视频助手建议'), false)
    assert.equal(ui.content(), before)
  }
})

test('Workbench routes distinct lazy entries through its existing source and navigation guards', () => {
  const workbench = readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')
  assert.match(workbench, /@rough-cut="setTab\('clips', 'rough-cut'\)"/)
  assert.match(workbench, /@prepared-rough-cut="waitingBriefPanel\?\.continueRoughCut\(\)"/)
  assert.match(workbench, /<WaitingRoughCutBriefPanel[^>]*ref="waitingBriefPanel"[\s\S]*?@continue="brief => setTab\('clips', brief\)"/)
  assert.match(workbench, /@describe="setTab\('clips', 'compose'\)"/)
  assert.match(workbench, /if \(!current\(\) \|\| entry.request !== requestedTab\) return\s+if \(entry.mode === 'rough-cut'\) intentEditor.value\?\.openRoughCutComposer\(\)/)
})

test('a delayed sample entry revalidates source, navigation and visibility before any prefill or request', async () => {
  const script = parse(readFileSync(new URL('../Workbench.vue', import.meta.url), 'utf8')).descriptor.scriptSetup!.content
  const ast = ts.createSourceFile('Workbench.ts', script, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS)
  const method = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === 'openVisibleEditor')
  assert.ok(method)
  const code = ts.transpileModule(`${method.getText(ast)}
    return { run: openVisibleEditor, changeSelection() { selectionVersion++ }, newerRequest() { requestedTab++ }, stop() { stopped = true } };`,
    { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText
  function deferred() { let resolve!: (value: boolean) => void; const promise = new Promise<boolean>(done => { resolve = done }); return { promise, resolve } }
  for (const phase of ['load', 'mount'] as const) {
    for (const change of ['none', 'job', 'selection', 'request', 'tab', 'eligibility', 'hidden', 'stopped', 'load-failed'] as const) {
      const loaded = deferred(), mounted = deferred(), operations: string[] = []
      const context: Record<string, any> = {
        activeEditor: ref('clips'), selectedJob: ref({ id: 'job-1' }), selectionVersion: 1, stopped: false,
        openedEditors: ref({}), editorEntry: { id: 'job-1', request: 4, selection: 1, mode: 'sample-rough-cut' }, requestedTab: 4,
        loadEditor: () => loaded.promise, nextTick: () => mounted.promise,
        sampleRoughCutAvailable: ref(true), document: { hidden: false },
        intentEditor: ref({ openSampleRoughCutComposer: () => operations.push('prefill') }),
        post: () => assert.fail('No POST on prefill'), api: () => assert.fail('No API call on prefill'),
        fetch: () => assert.fail('No fetch on prefill'),
      }
      const action = new Function(...Object.keys(context), code)(...Object.values(context))
      const pending = action.run()
      if (phase === 'mount') { loaded.resolve(true); await Promise.resolve() }
      if (change === 'job') context.selectedJob.value = { id: 'job-2' }
      else if (change === 'selection') action.changeSelection()
      else if (change === 'request') action.newerRequest()
      else if (change === 'tab') context.activeEditor.value = 'task'
      else if (change === 'eligibility') context.sampleRoughCutAvailable.value = false
      else if (change === 'hidden') context.document.hidden = true
      else if (change === 'stopped') action.stop()
      if (phase === 'load') loaded.resolve(change !== 'load-failed')
      mounted.resolve(true)
      await pending
      // Once loading already succeeded, a later synthetic load failure is irrelevant.
      assert.deepEqual(operations, change === 'none' || phase === 'mount' && change === 'load-failed' ? ['prefill'] : [], `${phase}: ${change}`)
    }
  }
})
