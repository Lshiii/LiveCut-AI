import assert from 'node:assert/strict'
import test from 'node:test'
import { localSrtForParts, parseLocalSrt, type LocalCue } from '../../preview/localCut.ts'
import { manualCutParts, manualCutRange, type ManualCutEntry } from '../../preview/manualCut.ts'
import { editSpans } from '../editTimeline.ts'

test('manual marks require positive integer-millisecond ranges within the source', () => {
  assert.deepEqual(manualCutRange(0, 1, 5000), { part: { start_ms: 0, end_ms: 1 }, issue: null })
  assert.deepEqual(manualCutRange(4999, 5000, 5000), { part: { start_ms: 4999, end_ms: 5000 }, issue: null })
  const rejected = [
    [null, 100, 5000, 'missing'], [0, null, 5000, 'missing'],
    [0, Number.NaN, 5000, 'invalid'], [0.5, 100, 5000, 'invalid'],
    [0, 100, Number.POSITIVE_INFINITY, 'invalid'], [0, 0, 0, 'invalid'],
    [0, Number.MAX_SAFE_INTEGER + 1, 5000, 'invalid'],
    [-1, 100, 5000, 'outOfDuration'], [0, 5001, 5000, 'outOfDuration'],
    [5001, 4999, 5000, 'outOfDuration'],
    [100, 100, 5000, 'reversed'], [200, 100, 5000, 'reversed'],
  ] as const
  for (const [start, end, duration, issue] of rejected) {
    assert.deepEqual(manualCutRange(start, end, duration), { part: null, issue })
  }
})

test('manual playback and export use a chronological union while the chosen entries stay independent', () => {
  const ranges: readonly ManualCutEntry[] = [
    { id: 1, start_ms: 7000, end_ms: 9000 },
    { id: 2, start_ms: 1000, end_ms: 1900 },
    { id: 3, start_ms: 1400, end_ms: 2000 },
    { id: 4, start_ms: 2000, end_ms: 2100 },
    { id: 5, start_ms: 1000, end_ms: 1900 },
    { id: 6, start_ms: 0, end_ms: 1 },
  ]
  const original = structuredClone(ranges)
  const parts = manualCutParts(ranges, 9000)
  assert.deepEqual(parts, [{ start_ms: 0, end_ms: 1 }, { start_ms: 1000, end_ms: 2100 }, { start_ms: 7000, end_ms: 9000 }])
  assert.equal(editSpans(parts).at(-1)?.editEndMs, 3101)
  assert.deepEqual(ranges, original)
  const afterRemoval = manualCutParts(ranges.filter(range => range.id !== 3), 9000)
  assert.deepEqual(afterRemoval, [
    { start_ms: 0, end_ms: 1 }, { start_ms: 1000, end_ms: 1900 },
    { start_ms: 2000, end_ms: 2100 }, { start_ms: 7000, end_ms: 9000 },
  ])
  assert.deepEqual(manualCutParts(ranges, 8999), [])
  assert.deepEqual(manualCutParts([...ranges, { start_ms: 300, end_ms: 100 }], 9000), [])
  assert.deepEqual(manualCutParts([], 9000), [])
})

test('manual exports clip and split attached subtitles across deleted source gaps', () => {
  const parts = [{ start_ms: 1000, end_ms: 2500 }, { start_ms: 4250, end_ms: 5000 }, { start_ms: 6250, end_ms: 7000 }]
  const cues: readonly LocalCue[] = [
    { id: 6, start_ms: 6800, end_ms: 7500, text: 'Clipped tail' },
    { id: 2, start_ms: 1800, end_ms: 6500, text: 'Crosses two\nremoved intervals' },
    { id: 1, start_ms: 499, end_ms: 1200, text: 'Clipped opening' },
    { id: 4, start_ms: 4250, end_ms: 4600, text: 'Overlapping caption' },
    { id: 3, start_ms: 2500, end_ms: 4250, text: 'First gap only' },
    { id: 5, start_ms: 5000, end_ms: 6250, text: 'Second gap only' },
    { id: 7, start_ms: 600, end_ms: 1700, text: ' ' },
  ]
  const original = structuredClone(cues)
  assert.deepEqual(parseLocalSrt(localSrtForParts(cues, parts)), [
    { id: 1, start_ms: 0, end_ms: 200, text: 'Clipped opening' },
    { id: 2, start_ms: 800, end_ms: 1500, text: 'Crosses two\nremoved intervals' },
    { id: 3, start_ms: 1500, end_ms: 2250, text: 'Crosses two\nremoved intervals' },
    { id: 4, start_ms: 1500, end_ms: 1850, text: 'Overlapping caption' },
    { id: 5, start_ms: 2250, end_ms: 2500, text: 'Crosses two\nremoved intervals' },
    { id: 6, start_ms: 2800, end_ms: 3000, text: 'Clipped tail' },
  ])
  assert.deepEqual(cues, original)
  assert.equal(localSrtForParts(cues, []), '')
  assert.equal(localSrtForParts(cues, [{ start_ms: 9000, end_ms: 9500 }]), '')
  assert.equal(localSrtForParts(cues, [parts[1]!, parts[0]!]), '')
  assert.equal(localSrtForParts(cues, [parts[0]!, { start_ms: 2000, end_ms: 4000 }]), '')
})
