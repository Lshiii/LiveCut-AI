import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parse } from '@vue/compiler-sfc'
import * as ts from 'typescript'
import { computed, ref } from 'vue'
import { intentCanConfirm, intentCanExport, WHOLE_VIDEO_ROUGH_CUT, type IntentOutput, type IntentSnapshot, type IntentUtterance } from '../intentClips.ts'
import { intentPreviewParts } from '../intentPreviewParts.ts'

const script = parse(readFileSync(new URL('../IntentClipPanel.vue', import.meta.url), 'utf8')).descriptor.scriptSetup!.content
const ast = ts.createSourceFile('IntentClipPanel.ts', script, ts.ScriptTarget.ES2022, true, ts.ScriptKind.TS)
const declarations = ['sequenceOptions', 'selectedDuration', 'overInitialDurationLimit'].map(name => {
  const statement = ast.statements.find(node => ts.isVariableStatement(node)
    && node.declarationList.declarations.some(declaration => declaration.name.getText(ast) === name))
  assert.ok(statement, name)
  return statement.getText(ast)
}).join('\n')
const methods = ['partsForPreview', 'duration', 'durationOverInitialLimit'].map(name => {
  const method = ast.statements.find(node => ts.isFunctionDeclaration(node) && node.name?.text === name)
  assert.ok(method, name)
  return method.getText(ast)
}).join('\n')
const code = ts.transpileModule(`${declarations}\n${methods}\nreturn { duration, durationOverInitialLimit, selectedDuration, overInitialDurationLimit };`,
  { compilerOptions: { target: ts.ScriptTarget.ES2022 } }).outputText

function fixture(cap: unknown = 5000) {
  const ids = ['u10', 'u2', 'u1', 'u30', 'u3', 'u20']
  const times = [[0, 900], [1000, 1900], [2000, 2900], [3100, 3900], [4000, 4900], [5000, 6000]]
  const utterances: IntentUtterance[] = ids.map((utterance_id, index) => ({ utterance_id,
    start_ms: times[index]![0]!, end_ms: times[index]![1]!, text: `Source sentence ${index}` }))
  const output: IntentOutput = { output_id: 'output-1', goal_id: 'goal-1', title: 'Original explanation',
    status: 'FOUND', reason: 'Retain the original setup and conclusion.', enabled: true,
    parts: [
      { start_utterance_id: 'u10', end_utterance_id: 'u2', start_ms: 0, end_ms: 1900 },
      { start_utterance_id: 'u30', end_utterance_id: 'u20', start_ms: 3100, end_ms: 6000 },
    ], excluded: [{ utterance_id: 'u1', reason: 'An excluded detour.' }], evidence_utterance_ids: ['u10', 'u2', 'u30', 'u3', 'u20'] }
  const snapshot = ref({ revision: 1, status: 'PLAN_READY', plan_hash: 'a'.repeat(64), confirmed_revisions: [1], output_policy: WHOLE_VIDEO_ROUGH_CUT,
    utterances, source: { duration_ms: 6500 },
    plan: { goals: [{ goal_id: output.goal_id, description: 'Original explanation' }],
      constraints: { keep_explanation_complete: true, exclude: [], max_duration_ms: cap }, outputs: [output] },
  })
  const outputs = ref([output]), selectedOutputs = ref([output])
  const timing = new Function('computed', 'outputs', 'snapshot', 'selectedOutputs', 'intentPreviewParts', code)(
    computed, outputs, snapshot, selectedOutputs, intentPreviewParts)
  return { ...timing, outputs, snapshot, selectedOutputs }
}

test('review timing uses the retained source spans, including internal pauses but excluding cut-away gaps', () => {
  const ui = fixture(), output = ui.outputs.value[0]!
  const original = JSON.parse(JSON.stringify(output))
  assert.equal(ui.duration(output), 4800)
  assert.equal(ui.selectedDuration.value, 4800)
  assert.deepEqual(output, original)
  assert.notEqual(ui.duration(output), 6000, 'The span from first start to last end includes removed material')
  assert.notEqual(ui.duration(output), 900 + 900 + 800 + 900 + 1000, 'Speech durations omit retained pauses inside a part')
})

test('touching source ranges preserve both exact integer durations', () => {
  const ui = fixture()
  ui.snapshot.value.utterances = [
    { utterance_id: 'a', start_ms: 0, end_ms: 1000, text: 'Setup' },
    { utterance_id: 'b', start_ms: 1000, end_ms: 2000, text: 'Result' },
  ]
  const output = ui.outputs.value[0]!
  output.parts = [
    { start_utterance_id: 'a', end_utterance_id: 'a', start_ms: 0, end_ms: 1000 },
    { start_utterance_id: 'b', end_utterance_id: 'b', start_ms: 1000, end_ms: 2000 },
  ]
  output.excluded = []; output.evidence_utterance_ids = ['a', 'b']
  assert.equal(ui.duration(output), 2000)
  assert.equal(ui.selectedDuration.value, 2000)
})

for (const [name, change] of [
  ['unknown cue', (output: IntentOutput) => { output.parts[0]!.start_utterance_id = 'missing' }],
  ['unresolved start sentinel', (output: IntentOutput) => { output.parts[0]!.start_ms = -1 }],
  ['reversed range', (output: IntentOutput) => { output.parts[0]!.end_ms = 0 }],
  ['beyond source', (output: IntentOutput) => { output.parts[1]!.end_ms = 6501 }],
  ['timestamp differs from original cue', (output: IntentOutput) => { output.parts[0]!.end_ms = 1800 }],
  ['fractional timestamp', (output: IntentOutput) => { output.parts[0]!.start_ms = 0.5 }],
  ['nonfinite timestamp', (output: IntentOutput) => { output.parts[0]!.end_ms = Number.NaN }],
  ['source order changed', (output: IntentOutput) => { output.parts.reverse() }],
  ['excluded cue restored', (output: IntentOutput) => { output.parts[0]!.end_utterance_id = 'u1'; output.parts[0]!.end_ms = 2900 }],
  ['no retained range', (output: IntentOutput) => { output.parts = [] }],
] as const) {
  test(`an unfinished ${name} has unknown timing instead of a reassuring zero or partial total`, () => {
    const ui = fixture(3000), output = ui.outputs.value[0]!
    change(output)
    const original = JSON.stringify(output)
    assert.equal(ui.duration(output), null)
    assert.equal(ui.selectedDuration.value, null)
    assert.equal(ui.durationOverInitialLimit(output), null)
    assert.equal(ui.overInitialDurationLimit.value, null)
    assert.equal(JSON.stringify(output), original)
  })
}

test('timing without a bound source snapshot remains unknown', () => {
  const ui = fixture(), output = ui.outputs.value[0]!
  ui.snapshot.value = null
  assert.equal(ui.duration(output), null)
  assert.equal(ui.selectedDuration.value, null)
  assert.equal(ui.durationOverInitialLimit(output), null)
})

test('selected independent exports sum all their durations even when they retain the same source interval', () => {
  const ui = fixture(), first = ui.outputs.value[0]!
  const second = { ...JSON.parse(JSON.stringify(first)), output_id: 'output-2', goal_id: 'goal-2' }
  ui.outputs.value.push(second); ui.selectedOutputs.value = [...ui.outputs.value]
  assert.equal(ui.selectedDuration.value, 9600, 'These are two independent MP4s, not a deduplicated montage')
  ui.outputs.value[1]!.parts[0]!.start_ms = -1
  assert.equal(ui.selectedDuration.value, null, 'One invalid selected target invalidates the total')
  ui.selectedOutputs.value = [first]
  assert.equal(ui.selectedDuration.value, 4800)
  ui.selectedOutputs.value = []
  assert.equal(ui.selectedDuration.value, 0)
})

test('only a valid duration above the frozen initial cap reports an excess', () => {
  const ui = fixture(4800), output = ui.outputs.value[0]!
  assert.equal(ui.durationOverInitialLimit(output), null, 'Equality is within the original cap')
  ui.snapshot.value.plan.constraints.max_duration_ms = 5000
  assert.equal(ui.durationOverInitialLimit(output), null)
  ui.snapshot.value.plan.constraints.max_duration_ms = 3000
  assert.equal(ui.durationOverInitialLimit(output), 1800)
  assert.equal(ui.overInitialDurationLimit.value, 1800)
  assert.equal(ui.snapshot.value.plan.constraints.max_duration_ms, 3000)
  assert.equal(ui.duration(output), 4800, 'Presentation does not trim the manual source ranges')
})

for (const cap of [undefined, null, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY, '3000']) {
  test(`an absent or unsupported frozen cap ${String(cap)} is not guessed from the brief`, () => {
    const ui = fixture(cap)
    ui.snapshot.value.plan.constraints.max_duration_ms = cap
    ui.snapshot.value.instruction = '不超过1分30秒。'
    assert.equal(ui.durationOverInitialLimit(ui.outputs.value[0]!), null)
    assert.equal(ui.duration(ui.outputs.value[0]!), 4800)
  })
}

test('duration feedback preserves NEEDS_REVIEW and does not grant selection or confirmation', () => {
  const ui = fixture(3000), output = ui.outputs.value[0]!
  output.status = 'NEEDS_REVIEW'; output.enabled = false
  const original = JSON.parse(JSON.stringify(output))
  assert.equal(ui.duration(output), 4800)
  assert.equal(ui.durationOverInitialLimit(output), 1800)
  assert.deepEqual(output, original)
  assert.equal(intentCanConfirm(ui.snapshot.value as unknown as IntentSnapshot, [output], false, false), false)
})

test('manual revision timing above the initial cap remains compatible with explicit confirm and export', () => {
  const ui = fixture(3000), output = ui.outputs.value[0]!, snapshot = ui.snapshot.value as unknown as IntentSnapshot
  const original = JSON.stringify(snapshot)
  assert.equal(ui.durationOverInitialLimit(output), 1800)
  assert.equal(intentCanConfirm(snapshot, [output], false, false), true)
  assert.equal(intentCanExport(snapshot, false, false), true)
  assert.equal(JSON.stringify(snapshot), original)
})
