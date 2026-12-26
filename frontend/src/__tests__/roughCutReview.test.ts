import { test } from 'node:test'
import assert from 'node:assert/strict'
import { canCueFirstFrame, reviewEntries } from '../roughCutReview.ts'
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
