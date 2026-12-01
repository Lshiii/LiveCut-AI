import { editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { demoDurationMs, demoMediaFilename } from './demoFixture.ts'

function time(value: number) {
  return { OTIO_SCHEMA: 'RationalTime.1', value, rate: 1000 }
}

function range(startMs: number, endMs: number) {
  return { OTIO_SCHEMA: 'TimeRange.1', start_time: time(startMs), duration: time(endMs - startMs) }
}

function item(schema: 'Stack.1' | 'Track.1' | 'Clip.1', name: string) {
  return { OTIO_SCHEMA: schema, name, enabled: true, source_range: null, metadata: {}, markers: [], effects: [] }
}

/** Serialize hard cuts of the bundled picture-only sample using its original source clock. */
export function demoOtio(parts: readonly SequencePreviewPart[], title: string): string {
  if (typeof title !== 'string' || !title.trim()) throw new TypeError('A demo timeline title is required.')
  const spans = editSpans(parts)
  const last = spans.at(-1)
  if (!last || last.end_ms > demoDurationMs) throw new RangeError('Invalid demo timeline intervals.')

  const reference = {
    OTIO_SCHEMA: 'ExternalReference.1', name: demoMediaFilename, target_url: './' + demoMediaFilename,
    available_range: range(0, demoDurationMs), available_image_bounds: null, metadata: {},
  }
  const clips = spans.map(span => ({
    ...item('Clip.1', `${title} · ${span.partIndex + 1}`),
    source_range: range(span.start_ms, span.end_ms), media_reference: reference,
  }))
  const video = { ...item('Track.1', 'V1'), kind: 'Video', children: clips }
  const timeline = {
    OTIO_SCHEMA: 'Timeline.1', name: title, metadata: {}, global_start_time: time(0),
    tracks: { ...item('Stack.1', 'tracks'), children: [video] },
  }
  return JSON.stringify(timeline, null, 2) + '\n'
}
