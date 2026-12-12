import assert from 'node:assert/strict'
import test from 'node:test'
import { maxSrtBytes } from '../../preview/localCut.ts'
import { spellingHints, spellingOffsets } from '../../preview/spellingHints.ts'

function cues(...lines: string[]) {
  return lines.map((text, id) => ({ id: id + 1, text, start_ms: id * 1000, end_ms: id * 1000 + 900 }))
}

test('suggests exactly one substitution, insertion, deletion or adjacent transposition in either direction', () => {
  for (const alternative of ['verson', 'ersion', 'versio', 'versions', 'aversion', 'verssion',
    'versionx', 'verxion', 'Persion', 'verison', 'evrsion', 'versino']) {
    assert.deepEqual(spellingHints(cues(alternative), 'version'), [{ word: alternative, count: 1 }])
    assert.deepEqual(spellingHints(cues('version'), alternative), [{ word: 'version', count: 1 }])
  }
  assert.deepEqual(spellingHints(cues('VERSION, Version. version vresionx evsrion vreiso vesiRon'), 'version'), [])
})

test('counts literal variants separately, ranking by frequency then source order and keeping three', () => {
  const lines = cues('veRsion, verison, VERISON! verson', 'verison Verison VERISON Verison Verison')
  const before = structuredClone(lines)
  assert.deepEqual(spellingHints(lines, ' Version '), [
    { word: 'Verison', count: 3 }, { word: 'verison', count: 2 }, { word: 'VERISON', count: 2 },
  ])
  assert.deepEqual(lines, before)
})

test('accepts 5–32 ASCII letters only, for both the query and the full source word', () => {
  for (const invalid of ['abcd', 'abcde1', 'a_bcd', 'AB-CD', 'a.bcd', 'abc dé', 'Ａbcde', 'Kelvin', 'a'.repeat(33)]) {
    assert.deepEqual(spellingHints(cues('abcde', 'kelvin', 'a'.repeat(32)), invalid), [])
    assert.deepEqual(spellingOffsets(invalid, invalid), [])
  }
  assert.deepEqual(spellingHints(cues('abcd!'), 'abcde'), [])
  assert.deepEqual(spellingHints(cues('a'.repeat(33)), 'a'.repeat(32)), [])
  for (const length of [5, 32]) {
    const word = 'A'.repeat(length)
    assert.deepEqual(spellingHints(cues(word), 'b' + 'a'.repeat(length - 1)), [{ word, count: 1 }])
  }
})

test('never joins punctuation or cues or extracts a fragment from an identifier', () => {
  const text = 'ver.ison ver-ison ver ison ver_ison AVerison123 verison_2 verison2 2verison ２verison verison３ '
    + '_verison verison_ verisonZ verisoné üverison verison\u0301'
  assert.deepEqual(spellingHints(cues(text, 'ver', 'ison'), 'version'), [])
  assert.deepEqual(spellingOffsets(text, 'verison'), [])
})

test('case-sensitive offsets match hint counts across repeated words, punctuation and bilingual captions', () => {
  const text = '📌verison,verison！VERISON 中文verison示例 verison_1 verison2'
  const hints = spellingHints(cues(text), 'version')
  assert.deepEqual(hints, [{ word: 'verison', count: 3 }, { word: 'VERISON', count: 1 }])
  assert.deepEqual(spellingOffsets(text, 'verison'), [2, 10, 28])
  for (const { word, count } of hints) {
    const starts = spellingOffsets(text, word)
    assert.equal(starts.length, count)
    for (const i of starts) assert.equal(text.slice(i, i + word.length), word)
  }
})

test('scans a full-size cue, including a final match and one very long non-word', () => {
  const repeated = 'verison '.repeat(maxSrtBytes / 8)
  assert.deepEqual(spellingHints(cues(repeated), 'version'), [{ word: 'verison', count: maxSrtBytes / 8 }])
  const tail = 'a'.repeat(maxSrtBytes - 8) + ' verison'
  assert.deepEqual(spellingHints(cues(tail), 'version'), [{ word: 'verison', count: 1 }])
  assert.deepEqual(spellingOffsets(tail, 'verison'), [maxSrtBytes - 7])
})
