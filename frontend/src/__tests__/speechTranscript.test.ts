import assert from 'node:assert/strict'
import test from 'node:test'
import { appendSpeech, cleanSpeechText, speechCues, speechSubtitles, speechWindows } from '../../preview/speechTranscript.ts'
import { localSrtForParts, maxSrtCues, parseLocalSrt } from '../../preview/localCut.ts'

test('source intervals are bounded, contiguous and do not leave a tiny final fragment', () => {
  const limit = 150 * 60_000
  for (const duration of [1, 5000, 30_000, 30_001, 34_999, 35_000, 60_001, 73_470, limit]) {
    const windows = speechWindows({ startMs: 501, endMs: 501 + duration }, limit + 501)
    assert.equal(windows.length, Math.ceil(duration / 30_000))
    assert.equal(windows.at(-1)?.endMs, 501 + duration)
    for (const [i, span] of windows.entries()) {
      assert.equal(span.startMs, windows[i - 1]?.endMs ?? 501)
      assert.ok(span.endMs - span.startMs <= 30_000)
      assert.ok(span.endMs - span.startMs >= Math.min(duration, 5000))
    }
  }
  for (const [startMs, endMs] of [[-1, 1], [1, 1], [3, 2], [NaN, 3], [1.2, 6], [0, limit + 1], [limit, 2 * limit + 1]] as const) {
    assert.deepEqual(speechWindows({ startMs, endMs }, 2 * limit), [])
  }
})

const range = { startMs: 80_000, endMs: 84_123 }
test('window-relative times become non-overlapping original timecodes and silence does not consume IDs', () => {
  const lines = speechCues(range, [
    { startMs: 0, endMs: 99, text: '[BLANK_AUDIO]' },
    { startMs: 0, endMs: 99, text: ' [_SILENCE_] ' },
    { startMs: 100, endMs: 2500, text: '   name\r\n and\tvalue ' },
    { startMs: 2000, endMs: 4600, text: ' price 14 ' },
    { startMs: 4700, endMs: 5700, text: 'past end' },
  ], 10)
  assert.deepEqual(lines, [
    { id: 11, start_ms: 80100, end_ms: 82500, text: 'name and value' },
    { id: 12, start_ms: 82500, end_ms: 84123, text: 'price 14' },
  ])
  assert.deepEqual(speechCues(range, [], 12), [])
  assert.equal(cleanSpeechText('  \u0000中\n文  '), '中 文')
})

test('a malformed reply or overflow fails the entire chunk without changing prior lines', () => {
  const cue = { startMs: 0, endMs: 100, text: 'valid' }
  for (const endMs of [-10, 3.25, Infinity]) {
    assert.throws(() => speechCues(range, [cue, { ...cue, endMs }], 1), /INFERENCE/)
  }
  assert.equal(speechCues(range, [cue], 3000)[0]?.id, 3001)
  assert.equal(speechCues(range, [cue], maxSrtCues - 1)[0]?.id, 10_000)
  assert.throws(() => speechCues(range, [cue, { ...cue, startMs: 100, endMs: 200 }], maxSrtCues - 1), /LIMIT/)
  const prior = speechCues(range, [cue], 0)
  const huge = { id: 2, start_ms: 80100, end_ms: 80500, text: '字'.repeat(350_000) }
  assert.throws(() => appendSpeech(prior, [huge], range.endMs), /LIMIT/)
  assert.equal(speechSubtitles(prior, range.endMs).cues[0]?.text, 'valid')
})

test('edited SRT keeps source time while the exported cut starts at zero', () => {
  const a = { id: 1, start_ms: 80200, end_ms: 81600, text: '' }
  const b = { id: 2, start_ms: 81600, end_ms: 84000, text: '  商品  154.9  ' }
  const { text, cues } = speechSubtitles([a, b], range.endMs)
  assert.deepEqual(parseLocalSrt(text), [{ ...b, id: 1, text: '商品 154.9' }])
  const cut = localSrtForParts(cues, [{ start_ms: 82000, end_ms: 83000 }])
  assert.deepEqual(parseLocalSrt(cut), [{ id: 1, start_ms: 0, end_ms: 1000, text: '商品 154.9' }])
  assert.throws(() => speechSubtitles([a], range.endMs), /EMPTY/)
  assert.throws(() => speechSubtitles([{ ...b, text: '00:00:00,500 --> 00:00:00,750' }], range.endMs))
  assert.throws(() => speechSubtitles([b], 83999), /INVALID/)
})
