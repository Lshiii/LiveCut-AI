import assert from 'node:assert/strict'
import test from 'node:test'
import { maxSrtBytes, maxSrtCues, type LocalCue } from '../../preview/localCut.ts'
import { adjustQuickRange, selectQuickRanges, suggestQuickCut, type QuickTopic } from '../../preview/quickCut.ts'

function cue(id: number, start_ms: number, end_ms: number, text: string): LocalCue {
  return { id, start_ms, end_ms, text }
}

test('reject invalid, empty or unplayable sources, malformed budgets and excessive briefs', () => {
  const line = cue(1, 1000, 3000, 'Sketch.')
  for (const bad of [
    [], [line, line], [{ ...line, text: ' ' }], [{ ...line, start_ms: -1 }], [{ ...line, end_ms: 1000 }],
    [{ ...line, text: '字'.repeat(Math.ceil(maxSrtBytes / 3)) }],
    Array.from({ length: maxSrtCues + 1 }, (_, i) => ({ ...line, id: i + 1 })),
  ]) assert.equal(suggestQuickCut(bad, 5000, 'Sketch', 10), null)
  for (const duration of [0, 1000, 2000.5, Infinity]) {
    assert.equal(suggestQuickCut([line], duration, 'Sketch', 10), null)
  }
  for (const budget of [0, 1.5, 181, NaN]) assert.equal(suggestQuickCut([line], 5000, 'Sketch', budget), null)
  for (const brief of [' \r\n\t', 'alpha\nbeta\ngamma\ndelta\nepsilon\nzeta', 'x'.repeat(2001)]) {
    assert.equal(suggestQuickCut([line], 5000, brief, 10), null)
  }
})

test('a topic mentioned only in the 10,000th cue can still anchor a short cut', () => {
  const source = Array.from({ length: 10_000 }, (_, i) =>
    cue(i + 1, i * 800, (i + 1) * 800, i === 9999 ? 'Graphite.' : 'Brush.'))
  const duration = source.at(-1)!.end_ms
  const cut = suggestQuickCut(source, duration, 'Graphite', 15)!
  const [range] = selectQuickRanges(cut)
  assert.equal(range!.topics[0]!.clip.evidence.id, 10_000)
  assert.equal(range!.end_ms, duration)
  assert.ok(range!.end_ms - range!.start_ms <= 15_000)
})

test('sort by source clock and retain topic identities, even with reversed input, repeated topics and clipped cues', () => {
  const source = [
    cue(20, 12_000, 16_000, 'Varnish.'),
    cue(11, 15_000, 17_000, 'Archive.'),
    cue(45, 1000, 4000, 'Sketch.'),
  ]
  const cut = suggestQuickCut(source, 15_000, ' Varnish \r\n\nSketch\nVarnish', 6)!
  assert.deepEqual(cut.topics.map(t => t.text), ['Varnish', 'Sketch'])
  assert.deepEqual(cut.cues.map(c => c.id), [45, 20])
  assert.deepEqual(source.map(c => c.id), [20, 11, 45])
  assert.equal(source[0]!.end_ms, 16_000)
  source[0]!.text = 'Replaced.'
  const ranges = selectQuickRanges(cut)
  assert.deepEqual(ranges.map(r => [r.start_ms, r.end_ms, r.first, r.last, r.topics[0]!.index]),
    [[1000, 4000, 1, 1, 1], [12_000, 15_000, 2, 2, 0]])
  assert.equal(ranges[1]!.topics[0]!.clip.evidence.text, 'Varnish.')
})

test('keep complete sentences including internal pauses, or report too short instead of truncating an explanation', () => {
  const source = [
    cue(1, 0, 1500, 'To prepare the surface,'),
    cue(2, 2000, 4000, 'apply primer'),
    cue(3, 4000, 6000, 'and let it dry.'),
  ]
  const complete = suggestQuickCut(source, 8000, 'primer', 6)!
  const [range] = selectQuickRanges(complete)
  assert.deepEqual([range!.first, range!.last, range!.start_ms, range!.end_ms], [1, 3, 0, 6000])
  assert.equal(range!.topics[0]!.clip.evidence.id, 2)
  const short = suggestQuickCut(source, 8000, 'primer', 5)!
  assert.equal(short.topics[0]!.tooShort, true)
  assert.deepEqual(selectQuickRanges(short), [])
})

test('long silence cannot connect separated words into evidence for one topic', () => {
  const source = [
    cue(1, 0, 2000, 'Watch the solar eclipse.'),
    cue(2, 30_000, 32_000, 'Connect the panel.'),
  ]
  const cut = suggestQuickCut(source, 33_000, 'solar panel', 60)!
  assert.deepEqual(selectQuickRanges(cut), [])
  const single = suggestQuickCut(source, 33_000, 'solar', 60)!
  assert.deepEqual(selectQuickRanges(single).map(r => [r.first, r.last]), [[1, 1]])
})

test('whole-word matches ignore case and width but never use a word fragment or an absent subject', () => {
  const source = [cue(1, 0, 2000, 'Start.'), cue(2, 15_000, 17_000, 'Art.')]
  const cut = suggestQuickCut(source, 20_000, 'ＡＲＴ\nOcean', 10)!
  assert.equal(cut.topics[0]!.choices[0]!.evidence.id, 2)
  assert.deepEqual(cut.topics[1]!.choices, [])
  assert.equal(cut.topics[1]!.tooShort, false)
  assert.deepEqual(selectQuickRanges(cut).map(r => [r.first, r.last]), [[2, 2]])
})

test('Chinese requests match unspaced subtitles, while related spellings require an explicit new choice', () => {
  const source = [cue(1, 0, 3000, '水彩画需要画纸。'), cue(2, 20_000, 23_000, '水彩颜料先用水化开。')]
  const cut = suggestQuickCut(source, 24_000, '请帮我讲解水彩颜料', 15)!
  assert.equal(cut.topics[0]!.choices[0]!.evidence.id, 2)
  const missing = suggestQuickCut(source, 24_000, '水粉', 15)!
  assert.ok(missing.topics[0]!.related.includes('水彩'))
  assert.equal(missing.topics[0]!.tooShort, false)
  assert.deepEqual(selectQuickRanges(missing), [])
  const confirmed = suggestQuickCut(source, 24_000, '水彩', 15)!
  assert.ok(selectQuickRanges(confirmed).length > 0)
})

test('overlapping captions form an indivisible group and shared topics play that time only once', () => {
  const source = [
    cue(5, 0, 7000, 'Canvas.'),
    cue(3, 1000, 3000, 'Brush.'),
    cue(8, 6500, 8000, 'Water.'),
  ]
  const cut = suggestQuickCut(source, 9000, 'Brush\nCanvas', 16)!
  const ranges = selectQuickRanges(cut)
  assert.equal(ranges.length, 1)
  const range = ranges[0]!
  assert.deepEqual([range.start_ms, range.end_ms, range.first, range.last], [0, 8000, 1, 3])
  assert.deepEqual(range.topics.map(t => [t.index, t.clip.evidence.id]), [[0, 3], [1, 5]])
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 9000, 'Brush', 7)!), [])
})

test('a partial overlap and a touching tail merge in source order without mutating each topic clip', () => {
  const cues = ['Tint', 'Shade', 'Mix', 'Dry'].map((text, i) => cue(i + 1, i * 2000, (i + 1) * 2000, text))
  function topic(first: number, last: number): QuickTopic {
    const evidence = cues[first - 1]!
    return {
      text: evidence.text, tooShort: false, related: [],
      choices: [{
        evidence, first, last, start_ms: evidence.start_ms, end_ms: cues[last - 1]!.end_ms, terms: [evidence.text],
      }],
    }
  }
  const topics = [topic(4, 4), topic(2, 3), topic(1, 2)]
  const initial = structuredClone(topics)
  const ranges = selectQuickRanges({ cues, topics })
  assert.deepEqual(ranges.map(r => [r.start_ms, r.end_ms, r.first, r.last, r.topics.map(t => t.index)]),
    [[0, 8000, 1, 4, [2, 1, 0]]])
  assert.deepEqual(topics, initial)
})

test('distinct alternatives can be selected independently without changing defaults or exceeding the time budget', () => {
  const source = [
    cue(1, 0, 3000, 'Graphite.'),
    cue(2, 12_000, 15_000, 'Ink.'),
    cue(3, 24_000, 27_000, 'Graphite.'),
    cue(4, 36_000, 39_000, 'Graphite.'),
    cue(5, 48_000, 51_000, 'Graphite.'),
  ]
  const cut = suggestQuickCut(source, 52_000, 'Graphite\nInk', 6)!
  const alternatives = cut.topics[0]!.choices
  assert.equal(alternatives.length, 3)
  assert.equal(new Set(alternatives.map(c => c.evidence.id)).size, alternatives.length)
  const original = selectQuickRanges(cut)
  for (const [index, clip] of alternatives.entries()) {
    const ranges = selectQuickRanges(cut, [index])
    assert.equal(ranges.length, 2)
    assert.ok(ranges[0]!.end_ms < ranges[1]!.start_ms)
    assert.ok(ranges.reduce((ms, r) => ms + r.end_ms - r.start_ms, 0) <= 6000)
    assert.deepEqual(ranges.flatMap(r => r.topics.map(t => t.clip.evidence.id)).sort(), [2, clip.evidence.id].sort())
  }
  assert.deepEqual(selectQuickRanges(cut), original)
})

test('require an intact short Chinese label, not scattered fragments from unrelated words', () => {
  const source = [cue(1, 0, 1000, '玉米。'), cue(2, 1000, 2000, '米油。')]
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 2000, '玉米油', 10)!), [])
})

test('sentence edits preserve every matched quote and keep the total budget including pauses', () => {
  const source = [
    cue(1, 0, 1900, 'Lead in.'), cue(2, 1500, 3000, 'Overlap.'),
    cue(3, 3500, 5000, 'Pencils.'), cue(4, 5500, 7000, 'Outro.'),
    cue(5, 7200, 8000, 'More.'), cue(6, 18000, 19000, 'Marker.'),
  ]
  const cut = suggestQuickCut(source, 19000, 'Pencils\nMarker', 8)!
  const raw = selectQuickRanges(cut)
  const single = raw.map((r, i) => i === 0 ? { ...r, first: 3, last: 3, start_ms: 3500, end_ms: 5000 } : r)
  const left = adjustQuickRange(cut, single, 0, 'addBefore')!
  assert.equal(left[0]!.first, 1)
  assert.deepEqual(adjustQuickRange(cut, left, 0, 'trimFirst'), single)
  const both = adjustQuickRange(cut, left, 0, 'addAfter')!
  assert.deepEqual(adjustQuickRange(cut, both, 0, 'trimLast'), left)
  assert.equal(adjustQuickRange(cut, both, 0, 'addAfter'), null)
  assert.equal(adjustQuickRange(cut, left, 0, 'addBefore'), null)
  assert.equal(adjustQuickRange(cut, left, 0, 'trimLast'), null)
  assert.equal(adjustQuickRange(cut, single, 1, 'trimFirst'), null)
  assert.equal(adjustQuickRange(cut, single, 2, 'addBefore'), null)
  assert.deepEqual(selectQuickRanges(cut), raw)
})

test('sentence edits cannot spill into a neighbor or drop another topic in a merged range', () => {
  const source = [cue(1, 0, 1000, 'Oak.'), cue(2, 1000, 2000, 'Elm.'), cue(3, 15000, 16000, 'Pine.')]
  const cut = suggestQuickCut(source, 16000, 'Oak\nElm\nPine', 60)!
  const ranges = selectQuickRanges(cut)
  assert.equal(ranges.length, 2)
  for (const action of ['trimFirst', 'trimLast', 'addAfter'] as const) assert.equal(adjustQuickRange(cut, ranges, 0, action), null)
  assert.equal(adjustQuickRange(cut, ranges, 1, 'addBefore'), null)
})
