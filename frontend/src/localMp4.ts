import type { CanvasSink, MetadataTags, Output, VideoSample, VideoSampleSource } from 'mediabunny'
import { editSpans, type EditSpan } from './editTimeline.ts'
import type { SequencePreviewPart } from './sequencePreview'
import { webmTailContainsEnd } from './localVideo.ts'
import { mp4Parts } from './mp4Parts.ts'

export const maxLocalMp4Ms = 600_000
export const bufferedLimitMs = 180_000

const framesPerSecond = 30
const videoBitrate = 4_000_000
const audioBitrate = 128_000

type LocalMp4ErrorCode = 'MP4_UNSUPPORTED_VIDEO' | 'MP4_UNSUPPORTED_AUDIO' | 'MP4_INVALID_CUT' | 'MP4_SOURCE_ERROR'

export interface RangedMp4Source {
  getSize(signal: AbortSignal): Promise<number>
  read(start: number, end: number, signal: AbortSignal): Promise<Uint8Array>
}

export class LocalMp4Error extends Error {
  readonly code: LocalMp4ErrorCode

  constructor(code: LocalMp4ErrorCode, message: string, options?: ErrorOptions) {
    super(message, options)
    this.name = 'LocalMp4Error'
    this.code = code
  }
}

export function localMp4Available(): boolean {
  return typeof VideoEncoder === 'function' && typeof VideoDecoder === 'function'
    && typeof VideoFrame === 'function'
    && (typeof OffscreenCanvas === 'function' || typeof document !== 'undefined')
}

type LocalMp4Modules = [typeof import('mediabunny'), typeof import('./localMp4Audio')]
let modules: Promise<LocalMp4Modules> | undefined

function loadModules(): Promise<LocalMp4Modules> {
  modules ??= Promise.all([import('mediabunny'), import('./localMp4Audio')]).catch((error: unknown) => {
    modules = undefined
    throw error
  })
  return modules
}

export async function prepareLocalMp4(): Promise<void> {
  if (localMp4Available()) await loadModules()
}

function outputSize(width: number, height: number): { width: number; height: number } {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width < 2 || height < 2) {
    throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'The source video size is invalid.')
  }
  const scale = Math.min(1, 1920 / Math.max(width, height), 1080 / Math.min(width, height))
  return {
    width: Math.max(2, Math.floor(width * scale / 2) * 2),
    height: Math.max(2, Math.floor(height * scale / 2) * 2),
  }
}

async function writeVideo(
  Sample: typeof VideoSample,
  sink: CanvasSink,
  source: VideoSampleSource,
  spans: readonly EditSpan[],
  signal: AbortSignal,
  onFrame: (endMs: number) => void,
): Promise<void> {
  for (const span of spans) {
    signal.throwIfAborted()
    const lengthMs = span.end_ms - span.start_ms
    const frameCount = Math.ceil(lengthMs * framesPerSecond / 1000)
    const timestamps = Array.from({ length: frameCount }, (_, index) => span.start_ms / 1000 + index / framesPerSecond)
    let index = 0
    // A separate iterator seeks to the first retained timestamp without decoding the discarded gap.
    for await (const frame of sink.canvasesAtTimestamps(timestamps)) {
      signal.throwIfAborted()
      if (!frame) {
        throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'A retained range has no playable video frame.')
      }
      const offsetMs = 1000 * index / framesPerSecond
      const endMs = Math.min(lengthMs, 1000 * (index + 1) / framesPerSecond)
      const sample = new Sample(frame.canvas, {
        timestamp: (span.editStartMs + offsetMs) / 1000,
        duration: (endMs - offsetMs) / 1000,
      })
      try { await source.add(sample) } finally { sample.close() }
      index++
      onFrame(span.editStartMs + endMs)
    }
    if (index !== frameCount) throw new Error('The source video ended during rendering.')
  }
}

export async function renderLocalMp4(
  file: Blob | RangedMp4Source,
  parts: readonly SequencePreviewPart[],
  { includeAudio, signal, onProgress, metadata }: {
    includeAudio: boolean; signal: AbortSignal; onProgress?: (percent: number) => void; metadata?: MetadataTags
  },
): Promise<Blob> {
  let stop: (() => Promise<void>) | undefined
  let abort: (() => void) | undefined
  let producers: Promise<void>[] = []
  let chunks: ReturnType<typeof mp4Parts> | undefined
  try {
    signal.throwIfAborted()
    const spans = editSpans(parts)
    const last = spans.at(-1)
    if (!last || last.editEndMs > maxLocalMp4Ms) {
      throw new LocalMp4Error('MP4_INVALID_CUT', 'Choose between one millisecond and ten minutes of retained video.')
    }
    if (!localMp4Available()) {
      throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'This browser does not provide the required video codecs.')
    }

    const [media, { writeLocalMp4Audio }] = await loadModules()
    signal.throwIfAborted()
    const reads = new AbortController()
    const input = file instanceof Blob
      ? new media.Input({ formats: [media.MP4, media.QTFF, media.WEBM], source: new media.BlobSource(file) })
      : new media.Input({ formats: [media.MP4], source: new media.CustomSource({
        getSize: () => file.getSize(reads.signal),
        read: (start, end) => file.read(start, end, reads.signal),
        prefetchProfile: 'fileSystem',
        handleUnhandledError: () => reads.abort(),
      }) })
    let output: Output | undefined
    let cleanup: Promise<void> | undefined
    stop = () => {
      reads.abort()
      input.dispose()
      if (!cleanup && output && output.state !== 'finalized') cleanup = output.cancel()
      return cleanup ?? Promise.resolve()
    }
    abort = () => { void stop?.().catch(() => {}) }
    signal.addEventListener('abort', abort, { once: true })

    let videoTrack
    try {
      videoTrack = await input.getPrimaryVideoTrack()
    } catch (error) {
      if (!(error instanceof media.UnsupportedInputFormatError)) throw error
      throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'This file is not a supported MP4, MOV or WebM video.', { cause: error })
    }
    if (!videoTrack || !await videoTrack.canDecode()) {
      throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'This browser cannot decode the source video track.')
    }

    const [width, height, duration, audioTrack] = await Promise.all([
      videoTrack.getDisplayWidth(), videoTrack.getDisplayHeight(), input.computeDuration(),
      includeAudio ? input.getPrimaryAudioTrack() : null,
    ])
    let declaredWebmTail = false
    if (Number.isFinite(duration) && last.end_ms > duration * 1000 + 1e-6 && await input.getFormat() === media.WEBM) {
      declaredWebmTail = webmTailContainsEnd(last.end_ms, duration, await input.getDurationFromMetadata())
    }
    if (!Number.isFinite(duration) || last.end_ms > duration * 1000 + 1e-6 && !declaredWebmTail) {
      throw new LocalMp4Error('MP4_INVALID_CUT', 'A retained range exceeds the media duration.')
    }
    const size = outputSize(width, height)
    if (!await media.canEncodeVideo('avc', { ...size, frameRate: framesPerSecond, bitrate: videoBitrate })) {
      throw new LocalMp4Error('MP4_UNSUPPORTED_VIDEO', 'This browser cannot encode H.264 video at the export size.')
    }
    if (audioTrack) {
      const [sampleRate, numberOfChannels] = await Promise.all([audioTrack.getSampleRate(), audioTrack.getNumberOfChannels()])
      if (!Number.isSafeInteger(sampleRate) || sampleRate <= 0 || (numberOfChannels !== 1 && numberOfChannels !== 2)
        || !await audioTrack.canDecode()
        || !await media.canEncodeAudio('aac', { sampleRate, numberOfChannels, bitrate: audioBitrate })) {
        throw new LocalMp4Error('MP4_UNSUPPORTED_AUDIO', 'This browser cannot decode the original audio or encode it as AAC.')
      }
    }
    signal.throwIfAborted()

    if (last.editEndMs > bufferedLimitMs) chunks = mp4Parts(signal)
    const target = chunks
      ? new media.StreamTarget(chunks.stream, { chunked: true, chunkSize: 2 * 1024 * 1024 })
      : new media.BufferTarget()
    output = new media.Output({ format: new media.Mp4OutputFormat({ fastStart: false }), target })
    if (metadata) output.setMetadataTags(metadata)
    const video = new media.VideoSampleSource({ codec: 'avc', bitrate: videoBitrate })
    const sink = new media.CanvasSink(videoTrack, { ...size, fit: 'contain', poolSize: 1 })
    // Giving the muxer a constant frame rate would round shortened frames at the joins.
    output.addVideoTrack(video)
    const audio = audioTrack && new media.AudioSampleSource({ codec: 'aac', bitrate: audioBitrate })
    if (audio) output.addAudioTrack(audio)
    await output.start()
    signal.throwIfAborted()

    let progress = 0
    onProgress?.(progress)
    const videoProducer = writeVideo(media.VideoSample, sink, video, spans, signal, endMs => {
      const next = Math.min(99, Math.floor(endMs / last.editEndMs * 100))
      if (next > progress) onProgress?.(progress = next)
    }).then(() => { video.close() })
    producers = [videoProducer]
    if (audioTrack && audio) {
      producers.push(writeLocalMp4Audio(audioTrack, audio, spans, signal)
        .then(() => { audio.close() })
        .catch((error: unknown) => {
          if (error instanceof LocalMp4Error && error.code === 'MP4_SOURCE_ERROR') throw error
          throw new LocalMp4Error('MP4_UNSUPPORTED_AUDIO', 'The original audio could not be rendered.', { cause: error })
        }))
    }
    await Promise.all(producers)
    signal.throwIfAborted()
    await output.finalize()
    signal.throwIfAborted()
    const result = target instanceof media.BufferTarget
      ? new Blob(target.buffer ? [target.buffer] : [], { type: 'video/mp4' })
      : chunks!.finish()
    if (!result.size) throw new Error('The rendered MP4 is empty.')
    onProgress?.(100)
    signal.throwIfAborted()
    return result
  } catch (error) {
    if (signal.aborted) throw new DOMException('MP4 rendering was canceled.', 'AbortError')
    throw error
  } finally {
    if (abort) signal.removeEventListener('abort', abort)
    await Promise.allSettled([stop?.(), ...producers])
    chunks?.discard()
  }
}
