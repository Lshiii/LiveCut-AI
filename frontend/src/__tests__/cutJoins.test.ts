import assert from 'node:assert/strict'
import test from 'node:test'
import { cutLimitMs, joinAudition, restoreLead, reviewJoins } from '../../preview/cutJoins.ts'
import { manualCutParts } from '../../preview/manualCut.ts'

const span = (start_ms: number, end_ms: number) => ({ start_ms, end_ms })
const cue = (a: number, b: number, text = 'continuing') => ({ ...span(a, b), text, id: a })
const parts = [span(1000, 7000), span(18000, 20200), span(28000, 35000)]

test('use edited times for the join list, source times for auditions and read the preceding sentence across lines', () => {
  const rows = reviewJoins([
    cue(8000, 10000, 'A different topic.”'), cue(10100, 14200, 'If the text'),
    cue(14400, 17800, 'is blue.'), cue(18100, 20000, 'But this is different.'),
    cue(27100, 27900, '前提。'), cue(28000, 30000, '所以要选这个。'),
  ], parts)
  const [first, last] = rows
  assert.deepEqual(rows.map(row => [row.index, row.at, row.kind]), [[1, 6000, 'turn'], [2, 8200, 'turn']])
  assert.equal(first!.opening, 'But this is different.')
  assert.deepEqual(first!.lead, { start: 10100, text: 'If the text is blue.', added: 7900, merges: false })
  assert.deepEqual(joinAudition(first!, false), [span(4000, 7000), parts[1]])
  assert.deepEqual(joinAudition(first!, true), [span(4000, 7000), span(10100, 20200)])
  assert.deepEqual(joinAudition(last!, true), [parts[1], span(27100, 31000)])
})

test('use the union for adjacent or overlapping manual entries but move only one saved in point', () => {
  const entries = [
    { ...span(0, 1400), id: 7 }, { ...span(1100, 2000), id: 8 },
    { ...span(4500, 6400), id: 23 }, { ...span(4500, 7400), id: 90 },
    { ...span(7400, 8000), id: 91 },
  ]
  const rows = reviewJoins([cue(2000, 4300, 'If we need the whole thought.')], manualCutParts(entries, 8000))
  assert.equal(rows.length, 1)
  const row = rows[0]!
  assert.equal(row.lead?.merges, true)
  assert.deepEqual(joinAudition(row, true), [span(0, 7500)])
  assert.deepEqual(joinAudition(row, false), [span(0, 2000), span(4500, 7500)])
  const restored = restoreLead(row, entries)!
  assert.deepEqual(manualCutParts(restored, 8000), [span(0, 8000)])
  assert.equal(restored[2]!.id, 23)
  assert.equal(restored[2]!.start_ms, 2000)
  assert.equal(entries[2]!.start_ms, 4500)
  assert.equal(restored[3], entries[3])
  assert.equal(restoreLead(row, entries.slice(0, 2)), null)
})

test('unreliable, partial or overlapping captions still allow a join audition without offering an edit', () => {
  for (const cues of [
    [], [cue(14900, 16600)], [cue(12200, 18200)], [cue(6000, 17500)],
    [cue(12100, 15800), cue(14500, 18000)],
    [cue(12100, 15800, 'Already done.'), cue(15500, 18000)],
    [cue(15600, 17200, 'x'.repeat(1401))],
    Array.from({ length: 17 }, (_, i) => cue(9500 + i * 500, 10000 + i * 500)),
  ]) {
    const row = reviewJoins(cues, parts)[0]!
    assert.equal(row.lead, null)
    assert.deepEqual(joinAudition(row, true), [])
    assert.deepEqual(joinAudition(row, false), [span(4000, 7000), parts[1]])
    assert.equal(restoreLead(row, [{ ...parts[1]!, id: 1 }]), null)
  }
  const row = reviewJoins([cue(12200, 18200), cue(18300, 19600, 'However, ...')], parts)[0]!
  assert.equal(row.kind, 'inside')
  assert.equal(row.opening, '')
  assert.deepEqual(reviewJoins([], [span(0, 2), span(2, 3)]), [])
  assert.deepEqual(reviewJoins([], [span(5, 7), span(1, 3)]), [])
})

test('stop at pauses, avoid arbitrarily shortening long context and ignore transitions outside the right excerpt', () => {
  const left = span(0, 1000), right = span(40000, 40400)
  const full = [cue(2500, 17000), cue(17000, 40000)]
  assert.equal(reviewJoins(full, [left, right])[0]!.lead, null)
  const row = reviewJoins([cue(15000, 20000), cue(22000, 40000, 'new start'), cue(40400, 42000, 'But')], [left, right])[0]!
  assert.equal(row.lead?.text, 'new start')
  assert.equal(row.opening, '')
  assert.equal(row.kind, 'plain')
  const dense = Array.from({ length: 3000 }, (_, i) => cue(i * 1000, (i + 1) * 1000, 'Complete.'))
  assert.equal(reviewJoins(dense, [left, span(2999000, 3000000)])[0]!.lead?.start, 2998000)
})

test('only a recognizable duration target can trigger the overrun warning', () => {
  assert.equal(cutLimitMs('Make one beginner-friendly recap in at most 2 minutes.'), 120000)
  assert.equal(cutLimitMs('用一分钟讲清思路'), 60000)
  assert.equal(cutLimitMs('删掉开头 10 秒'), null)
  assert.equal(cutLimitMs(), null)
})
