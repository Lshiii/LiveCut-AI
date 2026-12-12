import { AudioSample, AudioSampleSink, EncodedPacketSink, type AudioSampleSource, type EncodedPacket, type InputAudioTrack } from 'mediabunny'
import type { EditSpan } from './editTimeline'

interface AudioLayout { sampleRate: number; numberOfChannels: number }
type SampleWriter = Pick<AudioSampleSource, 'add'>
const metadataOnly = { metadataOnly: true }

async function sparseAacStart(
  packets: EncodedPacketSink, start: number, end: number, blockDuration: number, sampleRate: number, signal: AbortSignal,
): Promise<EncodedPacket | null> {
  const anchor = await packets.getPacket(start - blockDuration, metadataOnly) ?? await packets.getFirstPacket(metadataOnly)
  if (!anchor || anchor.timestamp >= end) return null
  const tolerance = 1 / sampleRate
  let previous = anchor.timestamp
  for await (const packet of packets.packets(anchor, undefined, metadataOnly)) {
    signal.throwIfAborted()
    if (packet.timestamp - previous > blockDuration + tolerance) return anchor
    if (packet.timestamp >= end) break
    if (packet.duration > blockDuration + tolerance) return anchor
    previous = packet.timestamp
  }
  return null
}

async function* sparseAacSamples(
  sink: AudioSampleSink, packets: EncodedPacketSink, anchor: EncodedPacket, end: number,
  blockDuration: number, sampleRate: number, signal: AbortSignal,
): AsyncGenerator<AudioSample> {
  // Some native AAC decoders compact packet timestamp gaps. Match the fixed-size decoded blocks back to demux PTS.
  const samples = sink.samples(anchor.timestamp + 0.5 / sampleRate)
  const framesPerPacket = Math.round(blockDuration * sampleRate)
  const tolerance = 1 / sampleRate
  let nextDecodedTimestamp = anchor.timestamp
  let previousPacketTimestamp = -Infinity
  try {
    for await (const packet of packets.packets(anchor, undefined, metadataOnly)) {
      signal.throwIfAborted()
      if (packet.timestamp >= end) return
      const decoded = await samples.next()
      let sample = decoded.value
      if (decoded.done || !sample) throw new Error('An AAC packet could not be aligned to its decoded audio.')
      try {
        const keptPacketTime = Math.abs(sample.timestamp - packet.timestamp) <= tolerance
        const compactedPacketTime = Math.abs(sample.timestamp - nextDecodedTimestamp) <= tolerance
        if (sample.sampleRate !== sampleRate || sample.numberOfFrames !== framesPerPacket
          || packet.timestamp <= previousPacketTimestamp || (!keptPacketTime && !compactedPacketTime)) {
          throw new Error('The decoder could not preserve the discontinuous AAC timeline.')
        }
        previousPacketTimestamp = packet.timestamp
        nextDecodedTimestamp = sample.timestamp + sample.duration
        const packetFrames = Math.round(packet.duration * sampleRate)
        if (packetFrames <= 0) {
          sample.close()
          continue
        }
        if (packetFrames < framesPerPacket) {
          const bounded = sample.trim(0, packetFrames)
          sample.close()
          sample = bounded
        }
        sample.setTimestamp(packet.timestamp)
      } catch (error) {
        sample.close()
        throw error
      }
      yield sample
    }
  } finally {
    await samples.return(undefined)
  }
}

async function addSilence(
  source: SampleWriter, layout: AudioLayout, startFrame: number, endFrame: number, signal: AbortSignal,
): Promise<void> {
  for (let frame = startFrame; frame < endFrame;) {
    signal.throwIfAborted()
    const count = Math.min(4096, endFrame - frame)
    const silence = new AudioSample({
      ...layout, format: 'f32-planar', timestamp: frame / layout.sampleRate,
      data: new Float32Array(count * layout.numberOfChannels),
    })
    try { await source.add(silence) } finally { silence.close() }
    frame += count
  }
}

/** Decode only retained ranges and append their PCM on the zero-based cut clock. */
export async function writeLocalMp4Audio(
  track: InputAudioTrack, source: SampleWriter, spans: readonly EditSpan[], signal: AbortSignal,
): Promise<void> {
  signal.throwIfAborted()
  const [sampleRate, numberOfChannels] = await Promise.all([track.getSampleRate(), track.getNumberOfChannels()])
  if (!Number.isSafeInteger(sampleRate) || sampleRate <= 0 || (numberOfChannels !== 1 && numberOfChannels !== 2)) {
    throw new Error('The audio track must have a valid sample rate and one or two channels.')
  }
  const layout = { sampleRate, numberOfChannels }
  const sink = new AudioSampleSink(track)
  const aacBlockDuration = await track.getCodec() === 'aac' ? await track.getPreRollDuration() : null
  const aac = aacBlockDuration ? { packets: new EncodedPacketSink(track), blockDuration: aacBlockDuration } : null
  // The first eligible frame starts at or after each half-open boundary.
  const frameAt = (ms: number) => Math.ceil(ms * sampleRate / 1000)

  for (const span of spans) {
    signal.throwIfAborted()
    const sourceStart = frameAt(span.start_ms)
    const cutStart = frameAt(span.editStartMs), cutEnd = frameAt(span.editEndMs)
    // Source and cut clocks can round a span's duration to different frame counts.
    const sourceEnd = Math.min(frameAt(span.end_ms), sourceStart + cutEnd - cutStart)
    let written = cutStart

    const start = span.start_ms / 1000, finish = span.end_ms / 1000
    const anchor = aac && await sparseAacStart(aac.packets, start, finish, aac.blockDuration, sampleRate, signal)
    const samples = anchor && aac
      ? sparseAacSamples(sink, aac.packets, anchor, finish, aac.blockDuration, sampleRate, signal)
      : sink.samples(start, finish)
    for await (const sample of samples) {
      let audible = sample
      try {
        signal.throwIfAborted()
        if (sample.sampleRate !== sampleRate || sample.numberOfChannels !== numberOfChannels) {
          throw new Error('The decoded audio layout differs from the source track.')
        }
        // Decoder timestamps are quantized to microseconds. Recover their nearest PCM frame.
        const sampleStart = Math.round(sample.timestamp * sampleRate)
        const first = Math.max(sampleStart, sourceStart + written - cutStart)
        const end = Math.min(sampleStart + sample.numberOfFrames, sourceEnd)
        if (first >= end) continue

        const cutFrame = cutStart + first - sourceStart
        await addSilence(source, layout, written, cutFrame, signal)
        signal.throwIfAborted()
        if (first !== sampleStart || end !== sampleStart + sample.numberOfFrames) {
          audible = sample.trim(first - sampleStart, end - sampleStart)
        }
        audible.setTimestamp(cutFrame / sampleRate)
        await source.add(audible)
        written = cutFrame + end - first
        if (written >= cutStart + sourceEnd - sourceStart) break
      } finally {
        if (audible !== sample) audible.close()
        sample.close()
      }
    }
    await addSilence(source, layout, written, cutEnd, signal)
  }
  signal.throwIfAborted()
}
