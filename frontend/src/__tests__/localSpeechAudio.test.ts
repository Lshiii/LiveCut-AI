import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { AudioSample, AudioSampleSource, BufferTarget, MovOutputFormat, Mp4OutputFormat, Output } from 'mediabunny'
import { readSpeechAudio, SpeechAudioError } from '../../preview/localSpeechAudio.ts'

// Use real PCM containers. Mediabunny can decode these in Node without an audio device.
async function makeClip(planes: Float32Array[], startMs = 0, mov = false) {
  const target = new BufferTarget()
  const output = new Output({ format: mov ? new MovOutputFormat() : new Mp4OutputFormat({ fastStart: false }), target })
  const track = new AudioSampleSource({ codec: 'pcm-f32' })
  output.addAudioTrack(track)
  await output.start()
  const data = new Float32Array(planes.length * planes[0]!.length)
  planes.forEach((plane, i) => data.set(plane, i * plane.length))
  const sample = new AudioSample({
    data, timestamp: startMs / 1000, sampleRate: 16000, numberOfChannels: planes.length, format: 'f32-planar',
  })
  try { await track.add(sample) } finally { sample.close() }
  track.close()
  await output.finalize()
  return new Blob([target.buffer!])
}

const signal = new AbortController().signal
const isIssue = (code: SpeechAudioError['code']) => (error: unknown) => error instanceof SpeechAudioError && error.code === code

test('speech windows reject invalid clocks before starting media reads, and allow exactly one minute', async () => {
  const file = await makeClip([new Float32Array(1600)])
  for (const [start, end] of [
    [-100, 0], [0, 0], [3, 2], [0.5, 10], [0, 1.2], [0, Infinity], [NaN, 0], [5, 60_006],
    [Number.MAX_SAFE_INTEGER - 1, Number.MAX_SAFE_INTEGER],
  ] as const) {
    await assert.rejects(readSpeechAudio(file, start, end, signal), isIssue('INVALID_RANGE'))
  }
  const silent = await readSpeechAudio(file, 0, 60_000, signal)
  assert.equal(silent.length, 960_000)
  assert.ok(silent.every(v => v === 0))
})

test('a mono window preserves the half-open clock down to a single millisecond and can transfer to a worker', async () => {
  const mono = Float32Array.from({ length: 24000 }, (_, i) => (i % 128 - 64) / 64)
  const file = await makeClip([mono])
  const a = await readSpeechAudio(file, 1, 820, signal)
  const b = await readSpeechAudio(file, 820, 821, signal)
  assert.deepEqual(a, mono.slice(16, 820 * 16))
  const transferred = structuredClone(b, { transfer: [b.buffer] })
  assert.equal(b.byteLength, 0)
  assert.deepEqual(transferred, mono.slice(820 * 16, 821 * 16))
})

test('MOV stereo is averaged in place, clipped to speech range and padded on both sides of the track', async () => {
  const left = new Float32Array(16000).fill(.75), right = new Float32Array(16000).fill(-.25)
  left.fill(2, 6500, 7000)
  right.fill(1, 6500, 7000)
  const file = await makeClip([left, right], 250, true)
  const pcm = await readSpeechAudio(file, 150, 1350, signal)
  const expected = new Float32Array(1200 * 16)
  expected.fill(.25, 1600, 17600).fill(1, 1600 + 6500, 1600 + 7000)
  assert.deepEqual(pcm, expected)
})

test('no audio track is distinguished from bad media and unsupported channel layouts', async () => {
  const silent = new Blob([readFileSync(new URL('../../preview/public/sample/lesson.mp4', import.meta.url))])
  await assert.rejects(readSpeechAudio(silent, 0, 1000, signal), isIssue('NO_AUDIO'))
  await assert.rejects(readSpeechAudio(new Blob(['broken']), 0, 1000, signal), isIssue('AUDIO_READ'))
  const surround = await makeClip(Array.from({ length: 6 }, () => new Float32Array(16000)))
  await assert.rejects(readSpeechAudio(surround, 0, 1000, signal), isIssue('UNSUPPORTED_AUDIO'))
})

test('canceled reads retain the original abort reason, and a new read of the same source succeeds', async () => {
  const file = await makeClip([new Float32Array(16000).fill(.25)])
  const controller = new AbortController()
  const pending = readSpeechAudio(file, 0, 50, controller.signal)
  controller.abort(new DOMException('Source changed.', 'AbortError'))
  await assert.rejects(pending, error => error === controller.signal.reason)
  await assert.rejects(readSpeechAudio(file, 0, 50, controller.signal), error => error === controller.signal.reason)
  assert.equal((await readSpeechAudio(file, 0, 50, signal))[0], .25)
})
