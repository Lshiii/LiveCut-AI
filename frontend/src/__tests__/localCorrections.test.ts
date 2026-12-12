import assert from 'node:assert/strict'
import test from 'node:test'
import { correctSource, difference, numberLines, previewText } from '../../preview/localCorrections.ts'
import { parseLocalSrt, localCutSrt, maxSrtBytes, srtBlock } from '../../preview/localCut.ts'

function fixture(...texts: string[]) {
  const text = texts.map((line, i) => srtBlock(i + 1, 1000 * (i + 1), 1000 * (i + 2), line)).join('')
  return { filename: 'sample.srt', text, cues: parseLocalSrt(text) }
}

test('literal replacement covers every page and respects a per-line selection', () => {
  const source = fixture(...Array(12).fill('A. [A.] a.'), 'A', 'A.\nSecond line')
  const changes = previewText(source.cues, 'A.', '$&')
  assert.equal(changes.length, 13)
  assert.equal(changes[0]?.count, 2)
  assert.equal(changes[0]?.after, '$& [$&] a.')
  const fixed = correctSource(source, changes.slice(11))
  assert.deepEqual(fixed.cues.slice(-3).map(c => c.text), ['$& [$&] a.', 'A', '$&\nSecond line'])
  assert.equal(fixed.cues[0]?.text, source.cues[0]?.text)
  assert.equal(source.cues.at(-1)?.text, 'A.\nSecond line')
  assert.deepEqual(previewText(source.cues, '', 'text'), [])
  assert.deepEqual(previewText(source.cues, 'A.', 'A.'), [])
  assert.throws(() => correctSource(fixed, changes), /stale/)
  assert.throws(() => correctSource(source, [changes[0]!, changes[0]!]), /stale/)
})

test('a spelling suggestion only replaces the exact source tokens included in its count', () => {
  const source = fixture('verison verison42 verison_name Verison 原verison。')
  const [change] = previewText(source.cues, 'verison', 'version', true)
  assert.equal(change!.count, 2)
  assert.equal(change!.after, 'version verison42 verison_name Verison 原version。')
})

test('changed spans preserve matching text and never split a surrogate pair', () => {
  for (const [before, after] of [['old', 'older'], ['before', 'fore'], ['试🎉试', '试🎈试'], ['a字', 'b字']] as const) {
    const cue = fixture(before).cues[0]!
    const parts = difference({ cue, after, count: 1 })
    assert.equal(parts.start + parts.old + parts.end, before)
    assert.equal(parts.start + parts.revised + parts.end, after)
    for (const part of Object.values(parts)) assert.doesNotMatch(part, /\p{Cs}/u)
  }
})

test('unsorted overlapping captions retain their original identities, times and cut selections', () => {
  const text = srtBlock(7, 9300, 13000, 'other') + srtBlock(2, 300, 12000, 'before') + srtBlock(1, 300, 400, 'early')
  const source = { filename: 'mixed.srt', cues: parseLocalSrt(text), text }
  const fixed = correctSource(source, previewText(source.cues, 'before', 'new\nname'))
  assert.deepEqual(fixed.cues, [{ ...source.cues[0]!, text: 'new\nname' }, ...source.cues.slice(1)])
  assert.deepEqual(fixed.cues.map(c => c.id), [2, 3, 1])
  assert.deepEqual(parseLocalSrt(fixed.text), fixed.cues)
  assert.deepEqual(parseLocalSrt(localCutSrt(fixed.cues, new Set([2]), 10_000)),
    [{ id: 1, start_ms: 0, end_ms: 9700, text: 'new\nname' }])
})

test('an invalid edit cannot delete a cue, inject timing rows or inflate the file past the SRT limit', () => {
  const source = fixture('first', 'second')
  for (const after of ['', '  ', 'a\n \nb', 'a\r\n00:00:01,000 --> 00:00:02,000', 'a\0b', '\ud800']) {
    assert.throws(() => correctSource(source, [{ cue: source.cues[1]!, after, count: 1 }]))
  }
  assert.throws(() => previewText(fixture('a'.repeat(30_000)).cues, 'a', 'b'.repeat(200)), /size/)
  assert.throws(() => previewText(fixture('a'.repeat(180_000)).cues, 'a', '汉字'), /size/)
  assert.throws(() => correctSource(source, [{ cue: source.cues[1]!, after: 'b'.repeat(maxSrtBytes - 10), count: 1 }]), /size/)
  assert.equal(source.cues[1]?.text, 'second')
})

test('number review surfaces the exact and nearby values without changing or discarding other numbers', () => {
  const source = fixture('title', '3.75 L', '12.8', '１２.８８', '112.88', '12.78', '12.8888')
  assert.deepEqual(numberLines(source.cues, '').map(c => c.id), [2, 3, 4, 5, 6, 7])
  assert.deepEqual(numberLines(source.cues, '12.88元').map(c => c.id), [4, 3, 5, 6, 2, 7])
  assert.equal(source.cues[4]?.text, '112.88')
})
