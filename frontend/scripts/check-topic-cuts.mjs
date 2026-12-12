// Optional regression check against a local copy of CS50 Web 2020 Lecture 0.
// Never downloads media, sends captions, runs a model or writes a draft.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import { parseLocalSrt } from '../preview/localCut.ts'
import { suggestQuickCut, selectQuickRanges } from '../preview/quickCut.ts'

const file = process.argv[2]
assert.ok(file, 'Pass the path to lecture0.srt as the only argument.')
assert.equal(statSync(file).size, 219102, 'Expected the original English SRT with UTF-8 BOM.')
const bytes = readFileSync(file)
assert.equal(createHash('sha256').update(bytes).digest('hex'), '28bfbb9b65d69f4c11fb57e70c211ce6f17b50cf54d3ec472be77c6958994d32')
const cues = parseLocalSrt(bytes.toString('utf8'))
assert.equal(cues.length, 2350)
const durationMs = 7411625

// One-based caption positions. Only the topics and limit go into search.
// These developer-selected examples are known to the algorithm's authors.
const cases = [
  {
    topics: ['nested lists', 'Sass inheritance'], limit: 120,
    // Nested list example and the introduction to inheritance with alert messages.
    keep: [[1496, 1498], [1500, 1501], [2259, 2261], [2266, 2269]],
    exclude: [[1, 1450], [1550, 2200], [2310, 2350]],
  },
  {
    topics: ['alternative text'], limit: 60,
    // Fallback text, the screen reader use case and the cat example.
    keep: [[363, 365], [368, 369], [371, 375]],
    exclude: [[1, 335], [400, 2350]],
  },
  {
    topics: ['flex wrap', 'grid template columns'], limit: 90,
    // Wrapping, two fixed-width columns and the automatically sized third.
    keep: [[1786, 1790], [1846, 1854]],
    exclude: [[1, 1735], [1883, 2350]],
  },
  {
    topics: ['largest heading', 'unordered list', 'anchor tag'], limit: 120,
    // Heading levels, ol vs ul, the anchor and its destination.
    keep: [[238, 240], [309, 312], [430, 434]],
    exclude: [[1, 213], [336, 414], [462, 2350]],
  },
]

for (const { topics, limit, keep, exclude } of cases) {
  const cut = suggestQuickCut(cues, durationMs, topics.join('\n'), limit)
  assert.ok(cut)
  const ranges = selectQuickRanges(cut)
  const totalMs = ranges.reduce((sum, part) => sum + part.end_ms - part.start_ms, 0)
  console.log(topics.join(' + '), totalMs + ' ms', ranges.map(r => [r.first, r.last]))
  assert.ok(totalMs > 0 && totalMs <= limit * 1000)
  assert.ok(ranges.every((r, i) => r.start_ms >= (ranges[i - 1]?.end_ms ?? 0)
    && r.end_ms > r.start_ms && r.end_ms <= durationMs))
  function checkCoverage([first, last], required) {
    const start = cues[first - 1].start_ms
    const end = Math.max(...cues.slice(first - 1, last).map(c => c.end_ms))
    const overlap = ranges.reduce((sum, part) =>
      sum + Math.max(0, Math.min(end, part.end_ms) - Math.max(start, part.start_ms)), 0)
    assert.equal(overlap, required ? end - start : 0, 'Unexpected coverage of cues ' + first + '–' + last)
  }
  for (const pair of keep) checkCoverage(pair, true)
  for (const pair of exclude) checkCoverage(pair, false)
}
