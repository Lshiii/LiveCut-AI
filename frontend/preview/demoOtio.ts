import { editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { demoDurationMs, demoMediaFilename } from './demoFixture.ts'
import { localVideoMime } from '../src/localVideo.ts'

function time(value: number) {
  return { OTIO_SCHEMA: 'RationalTime.1', value, rate: 1000 }
}

function range(startMs: number, endMs: number) {
  return { OTIO_SCHEMA: 'TimeRange.1', start_time: time(startMs), duration: time(endMs - startMs) }
}

function item(schema: 'Stack.1' | 'Track.1' | 'Clip.1', name: string) {
  return { OTIO_SCHEMA: schema, name, enabled: true, source_range: null, metadata: {}, markers: [], effects: [] }
}

interface OtioSource { filename: string; durationMs: number; includeAudio: boolean; sha256?: string | null }

function serializeOtio(
  parts: readonly SequencePreviewPart[], title: string, source: OtioSource, label: 'demo' | 'local',
): string {
  if (typeof title !== 'string' || !title.trim()) throw new TypeError(`A ${label} timeline title is required.`)
  const spans = editSpans(parts)
  const last = spans.at(-1)
  if (!last || last.end_ms > source.durationMs) throw new RangeError(`Invalid ${label} timeline intervals.`)

  const sha256 = source.sha256?.toLowerCase()
  const reference = {
    OTIO_SCHEMA: 'ExternalReference.1', name: source.filename, target_url: './' + encodeURIComponent(source.filename),
    available_range: range(0, source.durationMs), available_image_bounds: null,
    metadata: sha256 ? { livecut: { source_sha256: sha256 } } : {},
  }
  const clips = spans.map(span => ({
    ...item('Clip.1', `${title} · ${span.partIndex + 1}`),
    source_range: range(span.start_ms, span.end_ms), media_reference: reference,
  }))
  const tracks = [{ ...item('Track.1', 'V1'), kind: 'Video', children: clips }]
  if (source.includeAudio) tracks.push({ ...item('Track.1', 'A1'), kind: 'Audio', children: clips })
  const timeline = {
    OTIO_SCHEMA: 'Timeline.1', name: title,
    metadata: sha256 ? { livecut: { source_filename: source.filename, source_sha256: sha256 } } : {},
    global_start_time: time(0),
    tracks: { ...item('Stack.1', 'tracks'), children: tracks },
  }
  return JSON.stringify(timeline, null, 2) + '\n'
}

/** Serialize hard cuts of the bundled picture-only sample using its original source clock. */
export function demoOtio(parts: readonly SequencePreviewPart[], title: string): string {
  return serializeOtio(parts, title, { filename: demoMediaFilename, durationMs: demoDurationMs, includeAudio: false }, 'demo')
}

/** Reference the selected video by its basename and preserve its known identity. */
export function localOtio(parts: readonly SequencePreviewPart[], title: string, source: OtioSource): string {
  const { filename, durationMs, includeAudio, sha256 } = source
  if (typeof filename !== 'string' || filename.lastIndexOf('.') < 1 || !localVideoMime(filename)
    || /[/\\:\p{Cc}\uD800-\uDFFF]/u.test(filename)) throw new TypeError('A single local video filename is required.')
  if (!Number.isSafeInteger(durationMs) || durationMs <= 0) throw new RangeError('Invalid local media duration.')
  if (typeof includeAudio !== 'boolean') throw new TypeError('An audio-track selection is required.')
  if (sha256 !== undefined && sha256 !== null && (typeof sha256 !== 'string' || !/^[a-f0-9]{64}$/i.test(sha256))) {
    throw new TypeError('A valid source SHA-256 is required.')
  }
  return serializeOtio(parts, title, source, 'local')
}
