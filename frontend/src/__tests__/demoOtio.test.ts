import assert from 'node:assert/strict'
import test from 'node:test'
import { demoOtio, localOtio } from '../../preview/demoOtio.ts'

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

test('local OTIO preserves the MP4 basename and aligns video and optional audio', () => {
  const filename = '片段 😀 #100%.MP4'
  const targetUrl = './%E7%89%87%E6%AE%B5%20%F0%9F%98%80%20%23100%25.MP4'
  const parts = [{ start_ms: 151, end_ms: 1201 }, { start_ms: 2100, end_ms: 5237 }]
  const source = { filename, durationMs: 5237, includeAudio: true }
  const timeline = JSON.parse(localOtio(parts, 'Local trial', source))
  const [video, audio] = timeline.tracks.children
  assert.equal(timeline.OTIO_SCHEMA, 'Timeline.1')
  assert.equal(timeline.name, 'Local trial')
  assert.deepEqual(timeline.global_start_time, time(0))
  assert.deepEqual(timeline.metadata, {})
  assert.deepEqual(timeline.tracks.children.map((track: { name: string; kind: string }) => [track.name, track.kind]),
    [['V1', 'Video'], ['A1', 'Audio']])
  assert.deepEqual(video.children, audio.children)
  assert.deepEqual(video.children.map((clip: { source_range: unknown }) => clip.source_range),
    [range(151, 1050), range(2100, 3137)])
  for (const clip of video.children) {
    assert.equal(clip.OTIO_SCHEMA, 'Clip.1')
    assert.deepEqual(clip.media_reference, {
      OTIO_SCHEMA: 'ExternalReference.1', name: filename, target_url: targetUrl,
      available_range: range(0, source.durationMs), available_image_bounds: null, metadata: {},
    })
  }
  const silent = JSON.parse(localOtio(parts, 'Local trial', { ...source, includeAudio: false }))
  assert.deepEqual(silent.tracks.children, [video])
})

test('local OTIO preserves a known source hash at the timeline and every media reference', () => {
  const filename = 'Renamed file.mp4'
  const sha256 = 'ab01'.repeat(16)
  const parts = [{ start_ms: 151, end_ms: 1201 }, { start_ms: 2100, end_ms: 5237 }]
  const source = { filename, durationMs: 5237, includeAudio: true }
  const timeline = JSON.parse(localOtio(parts, 'Verified local cut', { ...source, sha256: sha256.toUpperCase() }))
  assert.deepEqual(timeline.metadata, { livecut: { source_filename: filename, source_sha256: sha256 } })
  for (const track of timeline.tracks.children) {
    for (const clip of track.children) {
      assert.deepEqual(clip.media_reference.metadata, { livecut: { source_sha256: sha256 } })
    }
  }
  assert.equal(localOtio(parts, 'Unverified local cut', { ...source, sha256: null }),
    localOtio(parts, 'Unverified local cut', source))
  for (const invalid of ['', 'f'.repeat(63), 'f'.repeat(65), 'g'.repeat(64), sha256 + '\n']) {
    assert.throws(() => localOtio(parts, 'Invalid local cut', { ...source, sha256: invalid }), TypeError)
  }
})

test('local OTIO rejects invalid media and cuts against the selected source duration', () => {
  const parts = [{ start_ms: 0, end_ms: 1000 }]
  const source = { filename: 'source.mp4', durationMs: 1000, includeAudio: false }
  const invalidFilenames = [
    'source.mkv', 'source.mp4.exe', '.mp4', '.mov', '.webm', '../source.mp4', 'dir/source.mp4', 'dir\\source.mp4',
    'C:source.mp4', 'https://example.test/source.mp4', 'bad\u0000.mp4', 'bad\n.mp4', 'bad\u009f.mp4', 'bad\uD800.mp4',
  ]
  for (const filename of invalidFilenames) {
    assert.throws(() => localOtio(parts, 'Local trial', { ...source, filename }), TypeError)
  }
  for (const durationMs of [0, NaN, Infinity, -1, 1000.5, Number.MAX_SAFE_INTEGER + 1, 999]) {
    assert.throws(() => localOtio(parts, 'Local trial', { ...source, durationMs }), RangeError)
  }
  const invalidCuts = [
    [], [{ start_ms: -1, end_ms: 500 }], [{ start_ms: 100.1, end_ms: 500 }],
    [{ start_ms: 100, end_ms: 500 }, { start_ms: 499, end_ms: 1000 }],
    [{ start_ms: 500, end_ms: 900 }, { start_ms: 0, end_ms: 400 }],
  ]
  for (const cuts of invalidCuts) assert.throws(() => localOtio(cuts, 'Local trial', source), RangeError)
  assert.throws(() => localOtio(parts, ' ', source), TypeError)
})

test('local MOV and WebM OTIO reference original filenames and source milliseconds without renaming to MP4', () => {
  for (const filename of ['手机素材 😀 #100%.MOV', 'Screen recording.WebM']) {
    const timeline = JSON.parse(localOtio([{ start_ms: 107, end_ms: 1234 }], 'Local source', {
      filename, durationMs: 2000, includeAudio: true,
    }))
    for (const track of timeline.tracks.children) {
      const clip = track.children[0]
      assert.deepEqual(clip.source_range, range(107, 1127))
      assert.equal(clip.media_reference.name, filename)
      assert.equal(clip.media_reference.target_url, './' + encodeURIComponent(filename))
      assert.deepEqual(clip.media_reference.available_range, range(0, 2000))
    }
  }
})
