import assert from 'node:assert/strict'
import test from 'node:test'
import { demoOtio } from '../../preview/demoOtio.ts'

const time = (value: number) => ({ OTIO_SCHEMA: 'RationalTime.1', value, rate: 1000 })
const range = (startMs: number, durationMs: number) => ({
  OTIO_SCHEMA: 'TimeRange.1', start_time: time(startMs), duration: time(durationMs),
})

test('demo OTIO uses one picture track with portable sample references and exact source cuts', () => {
  const title = '条件与例外 · Condition and exception'
  const timeline = JSON.parse(demoOtio([{ start_ms: 4500, end_ms: 9000 }, { start_ms: 13500, end_ms: 25000 }], title))
  assert.equal(timeline.OTIO_SCHEMA, 'Timeline.1')
  assert.equal(timeline.name, title)
  assert.deepEqual(timeline.global_start_time, time(0))
  assert.deepEqual(timeline.metadata, {})
  assert.equal(timeline.tracks.OTIO_SCHEMA, 'Stack.1')
  assert.equal(timeline.tracks.children.length, 1)

  const [video] = timeline.tracks.children
  assert.equal(video.OTIO_SCHEMA, 'Track.1')
  assert.equal(video.kind, 'Video')
  assert.deepEqual(video.children.map((clip: { source_range: unknown }) => clip.source_range),
    [range(4500, 4500), range(13500, 11500)])
  for (const [index, clip] of video.children.entries()) {
    assert.equal(clip.OTIO_SCHEMA, 'Clip.1')
    assert.equal(clip.name, `${title} · ${index + 1}`)
    assert.deepEqual(clip.metadata, {})
    assert.deepEqual(clip.media_reference, {
      OTIO_SCHEMA: 'ExternalReference.1', name: 'lesson.mp4', target_url: './lesson.mp4',
      available_range: range(0, 25000), available_image_bounds: null, metadata: {},
    })
  }
})

test('demo OTIO rejects empty, out-of-bounds, noninteger and disordered cuts', () => {
  const invalid = [
    [],
    [{ start_ms: -1, end_ms: 500 }],
    [{ start_ms: 0, end_ms: 25001 }],
    [{ start_ms: 25000, end_ms: 26000 }],
    [{ start_ms: 1000, end_ms: 1000 }],
    [{ start_ms: 10.5, end_ms: 1000 }],
    [{ start_ms: 9000, end_ms: 12000 }, { start_ms: 2500, end_ms: 4500 }],
    [{ start_ms: 4000, end_ms: 9000 }, { start_ms: 8500, end_ms: 12000 }],
  ]
  for (const parts of invalid) assert.throws(() => demoOtio(parts, 'Trial'), RangeError)
  assert.doesNotThrow(() => demoOtio([{ start_ms: 0, end_ms: 1 }, { start_ms: 1, end_ms: 25000 }], 'Trial'))
  assert.throws(() => demoOtio([{ start_ms: 0, end_ms: 25000 }], ' '), TypeError)
})
