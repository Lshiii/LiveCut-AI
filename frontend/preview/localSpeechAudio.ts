import type { AudioSample, InputAudioTrack } from 'mediabunny'
import { editSpans } from '../src/editTimeline.ts'

const speechRate = 16_000
type SpeechAudioIssue = 'NO_AUDIO' | 'UNSUPPORTED_AUDIO' | 'INVALID_RANGE' | 'AUDIO_READ'

export class SpeechAudioError extends Error {
  readonly code: SpeechAudioIssue

  constructor(code: SpeechAudioIssue, cause?: unknown) {
    super(code, { cause })
    this.name = 'SpeechAudioError'
    this.code = code
  }
}

// Decode the same half-open source clock as MP4 export (including delayed
// tracks and sparse AAC). Only the current window's mono PCM is retained.
async function decodeWindow(track: InputAudioTrack, startMs: number, endMs: number, signal: AbortSignal) {
  const [rate, channels, supported] = await Promise.all([
    track.getSampleRate(), track.getNumberOfChannels(), track.canDecode(),
  ])
  signal.throwIfAborted()
  if (!supported || !Number.isInteger(rate) || rate < 8_000 || rate > 192_000
    || (channels !== 1 && channels !== 2) || (rate !== speechRate && typeof OfflineAudioContext !== 'function')) {
    throw new SpeechAudioError('UNSUPPORTED_AUDIO')
  }
  const { writeLocalMp4Audio } = await import('../src/localMp4Audio.ts')
  signal.throwIfAborted()
  const samples = Math.ceil((endMs - startMs) * rate / 1000)
  const length = (endMs - startMs) * (speechRate / 1000)
  // Resample the continuous, time-aligned signal once. Independent resampling
  // per packet would round every packet duration and introduce drift.
  const context = rate === speechRate ? null : new OfflineAudioContext(1, length, speechRate)
  const buffer = context?.createBuffer(1, samples, rate)
  const mono = buffer?.getChannelData(0) ?? new Float32Array(samples)
  const right = channels === 2 ? new Float32Array(4096) : null
  const writer = {
    async add(sample: AudioSample) {
      const offset = Math.round(sample.timestamp * rate)
      const slice = mono.subarray(offset, offset + sample.numberOfFrames)
      sample.copyTo(slice, { format: 'f32-planar', planeIndex: 0 })
      if (!right) return
      for (let i = 0; i < slice.length; i += right.length) {
        const count = Math.min(slice.length - i, right.length)
        sample.copyTo(right, { format: 'f32-planar', planeIndex: 1, frameOffset: i, frameCount: count })
        for (let j = 0; j < count; j++) slice[i + j] = (slice[i + j]! + right[j]!) / 2
      }
    },
  }
  await writeLocalMp4Audio(track, writer, editSpans([{ start_ms: startMs, end_ms: endMs }]), signal)
  if (!context || !buffer) return mono
  const source = context.createBufferSource()
  source.buffer = buffer
  source.connect(context.destination)
  source.start()
  try {
    const rendered = await context.startRendering()
    signal.throwIfAborted()
    // Hand the caller an owned, transferrable array for the recognition worker.
    return rendered.getChannelData(0).slice()
  } finally { source.disconnect() }
}

/** Read [startMs, endMs) as 16 kHz mono Float32 PCM, preserving silent gaps. */
export async function readSpeechAudio(
  file: Blob, startMs: number, endMs: number, signal: AbortSignal,
): Promise<Float32Array> {
  signal.throwIfAborted()
  if (!Number.isSafeInteger(startMs) || !Number.isSafeInteger(endMs) || startMs < 0
    || endMs <= startMs || endMs - startMs > 60_000 || !Number.isSafeInteger(endMs * 192_000)) {
    throw new SpeechAudioError('INVALID_RANGE')
  }
  try {
    const { Input, MP4, QTFF, WEBM, BlobSource } = await import('mediabunny')
    signal.throwIfAborted()
    const input = new Input({ formats: [MP4, QTFF, WEBM], source: new BlobSource(file) })
    const dispose = () => input.dispose()
    signal.addEventListener('abort', dispose, { once: true })
    try {
      const track = await input.getPrimaryAudioTrack()
      if (!track) throw new SpeechAudioError('NO_AUDIO')
      const pcm = await decodeWindow(track, startMs, endMs, signal)
      signal.throwIfAborted()
      for (let i = 0; i < pcm.length; i++) {
        const value = pcm[i]!
        if (!Number.isFinite(value)) throw new SpeechAudioError('AUDIO_READ')
        pcm[i] = Math.max(-1, Math.min(1, value))
      }
      return pcm
    } finally {
      signal.removeEventListener('abort', dispose)
      dispose()
    }
  } catch (cause) {
    signal.throwIfAborted()
    if (cause instanceof SpeechAudioError) throw cause
    throw new SpeechAudioError('AUDIO_READ', cause)
  }
}
