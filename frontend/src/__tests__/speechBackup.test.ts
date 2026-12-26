import assert from 'node:assert/strict'
import test from 'node:test'
import { decodeSpeechBackup, encodeSpeechBackup, type SpeechProgress } from '../../preview/speechBackup.ts'

const video = { durationMs: 90_000, sha256: 'b'.repeat(64) }
const speech: SpeechProgress = {
  language: 'zh', startMs: 10_000, endMs: 72_000, completed: 2, lines: [
    { id: 1, start_ms: 10_000, end_ms: 15_000, text: '价  50' },
    { id: 2, start_ms: 15_000, end_ms: 40_000, text: '' },
    { id: 3, start_ms: 40_000, end_ms: 67_000, text: '最后' },
  ],
}
const raw = encodeSpeechBackup(video, speech)

test('a completed range uses the adjusted last boundary and keeps blank edits and silence', () => {
  assert.deepEqual(decodeSpeechBackup(video, raw), speech)
  const silent = { ...speech, lines: [], completed: 3 }
  assert.deepEqual(decodeSpeechBackup(video, encodeSpeechBackup(video, silent)), silent)
  assert.throws(() => encodeSpeechBackup(video, { ...speech, lines: [
    { id: 1, start_ms: 66_000, end_ms: 69_500, text: 'past the committed boundary at 67 s' },
  ] }))
})

test('wrong video, decoder revision, unexpected model and malformed snapshots cannot be resumed', () => {
  const other = { ...video, sha256: 'a'.repeat(64) }
  assert.throws(() => decodeSpeechBackup(other, raw))
  assert.throws(() => decodeSpeechBackup({ ...video, durationMs: 90001 }, raw))
  for (const bad of ['', '{', 'null', ' '.repeat(4 * 1024 * 1024), '{}']) {
    assert.throws(() => decodeSpeechBackup(video, bad))
  }
  for (const patch of [{ version: 2 }, { model: 'unknown' }, { progress: undefined }]) {
    assert.throws(() => decodeSpeechBackup(video, JSON.stringify({ ...JSON.parse(raw), ...patch })))
  }
  for (const patch of [{ startMs: -1 }, { endMs: 90001 }, { completed: 0 }, { completed: 1 },
    { completed: 4 }, { completed: 2.1 }, { language: 'fr' }, { lines: null }, { lines: Array(10001).fill(null) }]) {
    assert.throws(() => decodeSpeechBackup(video, JSON.stringify({ ...JSON.parse(raw), progress: { ...speech, ...patch } })))
  }
})

test('an individual cue cannot escape its window, overlap, alter offsets or violate the SRT budget', () => {
  for (const bad of [{ start_ms: 9_900 }, { start_ms: 11_000.5 }, { end_ms: 10_000 }, { start_ms: '10000' },
    { end_ms: 42_000 }, { id: 2 }, { text: 'hello\nworld' }, { text: '多'.repeat(350000) }, { text: {} }]) {
    const lines = [{ ...speech.lines[0], ...bad }, ...speech.lines.slice(1)]
    assert.throws(() => decodeSpeechBackup(video, JSON.stringify({ ...JSON.parse(raw), progress: { ...speech, lines } })))
  }
})
