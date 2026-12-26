import { test } from 'node:test'
import assert from 'node:assert/strict'
import { canCueFirstFrame, reviewEntries } from '../roughCutReview.ts'
import { rangeOpenings } from '../clipReviewHints.ts'
import type { IntentOutput, IntentUtterance } from '../intentClips.ts'

function timeline(lines: string[], keep: number[]) {
  const cues: IntentUtterance[] = lines.map((text, i) => ({
    utterance_id: 'u' + (100 - i), start_ms: 1000 + i * 10000, end_ms: 11000 + i * 10000, text,
  }))
  const parts = keep.map(i => {
    const c = cues[i]!
    return { start_utterance_id: c.utterance_id, end_utterance_id: c.utterance_id, start_ms: c.start_ms, end_ms: c.end_ms }
  })
  const output: IntentOutput = { output_id: 'output', goal_id: 'goal', title: 'demo', status: 'NEEDS_REVIEW',
    reason: 'Check cuts', enabled: false, parts, excluded: [], evidence_utterance_ids: [] }
  return { output, cues }
}

test('cue the first still only after metadata on a paused, untouched player', () => {
  const fresh = { paused: true, currentTime: 0, readyState: 1, seeking: false, error: null }
  assert.equal(canCueFirstFrame(fresh), true)
  for (const state of [{ paused: false }, { seeking: true }, { readyState: 0 }, { currentTime: 0.001 }, { error: {} as MediaError }]) {
    assert.equal(canCueFirstFrame({ ...fresh, ...state }), false)
  }
})

test('separate original context and edited time, even for a deliberately excluded preceding cue', () => {
  const { output, cues } = timeline(['介绍商品。', '第二个特点。', '第三个就是烟点高。'], [0, 2])
  output.excluded.push({ utterance_id: cues[1]!.utterance_id, reason: 'skip' })
  const saved = structuredClone(output)
  const entries = reviewEntries(output, cues)
  assert.deepEqual(entries.map(e => e.offset), [0, 10000])
  assert.equal(entries[0]?.warning, '')
  assert.equal(entries[0]?.listen, null)
  assert.equal(entries[1]?.warning, '开头可能依赖前文')
  assert.equal(entries[1]?.excludedBefore, true)
  assert.deepEqual(entries[1]?.listen, { start_ms: 15000, end_ms: 24500 })
  assert.deepEqual(output, saved)
})

test('flag unfinished sentences at a real cut only, never adjacent retained lines', () => {
  const { output, cues } = timeline(['A thought,', 'continued.', 'Another sentence,', 'the ending.'], [0, 1, 2])
  const entries = reviewEntries(output, cues)
  assert.deepEqual(entries.map(e => e.edge), ['start', 'start', 'end'])
  assert.deepEqual(entries.map(e => e.warning), ['', '', '结尾可能还没说完'])
  const last = timeline(['A thought,', 'continued.'], [1])
  assert.equal(reviewEntries(last.output, last.cues)[0]?.warning, '开头可能接在半句话中间')
})

test('avoid long silent jumps, out-of-order or stale draft ranges', () => {
  const { output, cues } = timeline(['Example.', 'Unused.', 'But another.', 'But again.'], [0, 2])
  cues[1]!.end_ms -= 7000
  const second = reviewEntries(output, cues)[1]!
  assert.equal(second.warning, '')
  assert.equal(second.listen, null)
  output.parts.reverse()
  assert.deepEqual(reviewEntries(output, cues), [])
  output.parts.reverse()
  output.parts[0]!.end_ms += 1
  assert.deepEqual(reviewEntries(output, cues), [])
})

test('suggest listening to a short isolated re-introduction without deleting the first introduction', () => {
  const line = '很荣幸今天能有机会和大家一起分享我们最新发布的模型。'
  const { output, cues } = timeline(['大家好，欢迎收看。', '广告。', line, 'Hello everyone, I am back.', '成果。'], [0, 2, 3])
  const saved = structuredClone(output)
  const entries = reviewEntries(output, cues)
  assert.deepEqual(entries.map(e => e.intro), [false, true, true])
  assert.ok(entries[1]?.warning.includes('开场介绍'))
  assert.equal(entries[1]?.firstLine, line)
  assert.deepEqual(output, saved)
  assert.deepEqual(rangeOpenings(cues, output.parts).map(e => e?.intro), [false, true, true])
  output.parts[2]!.end_ms = cues[4]!.end_ms
  output.parts[2]!.end_utterance_id = cues[4]!.utterance_id
  assert.equal(reviewEntries(output, cues)[2]?.intro, false)
  assert.equal(rangeOpenings(cues, output.parts)[2]?.intro, false)
})

test('local range snippets skip silent gaps and handle overlapping cues, partial edits and exact ends', () => {
  const { cues } = timeline(['First\nspeaker.', 'Second.', 'Hello everyone, welcome.', 'End.'], [])
  cues[0]!.end_ms = 21500
  const ranges = [[0, 1000], [20500, 21000], [21500, 30500], [31000, 31500], [42000, 45000]]
    .map(([a, b]) => ({ start_ms: a!, end_ms: b! }))
  const captions = rangeOpenings(cues, ranges)
  assert.deepEqual(captions.map(e => e?.text), [undefined, 'First speaker.', 'Hello everyone, welcome.', 'End.', undefined])
  assert.equal(captions.filter(e => e?.intro).length, 0)
})
