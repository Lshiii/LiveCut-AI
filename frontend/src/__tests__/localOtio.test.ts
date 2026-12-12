import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { buildFineCutProject, type FineCutOwner } from '../fineCutProject.ts'
import { demoOtio, localOtio } from '../../preview/demoOtio.ts'
import { maxLocalOtioBytes, parseLocalOtio } from '../../preview/localOtio.ts'

const HASH = 'a'.repeat(64), PARTS = [{ start_ms: 1010, end_ms: 4010 }, { start_ms: 7000, end_ms: 9000 }]
const time = (value: number) => ({ OTIO_SCHEMA: 'RationalTime.1', value, rate: 1000 })
const range = (start: number, end: number) => ({ OTIO_SCHEMA: 'TimeRange.1',
  start_time: time(start), duration: time(end - start) })
const plain = (parts = PARTS, includeAudio = true) => JSON.parse(localOtio(parts, '课程', {
  filename: '课程 #1.mp4', durationMs: 12_000, includeAudio,
}))
const parse = (document: unknown) => parseLocalOtio(JSON.stringify(document))

/** The actual EditTimeline.java shape, including source-clock markers and optional export origin. */
function confirmed(exported = false) {
  const document = plain()
  document.metadata.livecut = { source_sha256: HASH, source_filename: '课程 #1.mp4', approved_revision: 3,
    plan_hash: 'b'.repeat(64), manual_review_hash: 'c'.repeat(64), clip_request_id: 'request-1', video_id: 'video-1',
    transcript_hash: 'd'.repeat(64), output_id: 'output-1', goal_id: 'explanation', evidence_utterance_ids: ['u1', 'u2', 'u3'],
    ...(exported && { export_id: 'export-1', clip_id: 'clip-1', snapshot_hash: 'e'.repeat(64) }) }
  for (const track of document.tracks.children) {
    for (const [index, clip] of track.children.entries()) {
      clip.metadata.livecut = { start_utterance_id: index ? 'u3' : 'u1', end_utterance_id: index ? 'u3' : 'u2' }
      clip.media_reference.metadata.livecut = { source_sha256: HASH }
      if (track.kind === 'Video') {
        const cues = index ? [['u3', 7000, 9000]] : [['u1', 1010, 2000], ['u2', 2000, 4010]]
        clip.markers = cues.map(([id, start, end]) => ({ OTIO_SCHEMA: 'Marker.2', name: id, color: 'GREEN',
          marked_range: range(start as number, end as number), metadata: { livecut: { utterance_id: id } } }))
      }
    }
  }
  return document
}

test('actual browser demo and local MP4/MOV/WebM exports retain exact source clocks and optional audio', () => {
  const demo = parseLocalOtio(demoOtio([{ start_ms: 4500, end_ms: 9000 }, { start_ms: 13_500, end_ms: 25_000 }], 'Demo'))
  assert.deepEqual(demo, { source: { filename: 'lesson.mp4', durationMs: 25_000, sha256: null },
    parts: [{ start_ms: 4500, end_ms: 9000 }, { start_ms: 13_500, end_ms: 25_000 }], includeAudio: false })
  for (const filename of ['课程 #1.mp4', '片段 😀 #100%.MOV', 'Screen recording.WebM', 'a%2Fb.mp4', '.hidden.mp4']) {
    for (const includeAudio of [false, true]) {
      const text = localOtio(PARTS, 'Local cut', { filename, durationMs: 12_000, includeAudio })
      const imported = parseLocalOtio('\uFEFF' + text.replace(/\n/g, '\r\n'))
      assert.deepEqual(imported, { source: { filename, durationMs: 12_000, sha256: null }, parts: PARTS, includeAudio })
      assert.deepEqual(parseLocalOtio(localOtio(imported.parts, 'Another cut', { ...imported.source, includeAudio })), imported)
    }
  }
})

test('the published CS50 timeline imports both recorded source ranges and verifies the official MP4', () => {
  const asset = new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url)
  assert.deepEqual(parseLocalOtio(readFileSync(asset, 'utf8')), {
    source: {
      filename: 'lecture0-360p.mp4', durationMs: 7_411_625,
      sha256: 'd3b800666a68563c4918373671642acbf6cd213c8bf0afcba672df4bfbb0e542',
    },
    parts: [{ start_ms: 4_781_000, end_ms: 4_831_890 }, { start_ms: 7_217_360, end_ms: 7_280_330 }],
    includeAudio: true,
  })
})

test('refining and exporting a verified CS50 timeline retains its original file identity', () => {
  const asset = new URL('../../preview/public/sample/cs50-rough-cut.otio', import.meta.url)
  const imported = parseLocalOtio(readFileSync(asset, 'utf8'))
  const parts = imported.parts.map(({ start_ms, end_ms }) => ({ start_ms: start_ms + 90, end_ms: end_ms - 50 }))
  const source = { ...imported.source, filename: 'CS50 renamed.mp4' }
  const exported = localOtio(parts, 'CS50 refined', { ...source, includeAudio: imported.includeAudio })
  assert.deepEqual(parseLocalOtio(exported), { source, parts, includeAudio: true })

  const contradictory = JSON.parse(exported)
  contradictory.tracks.children[1].children[0].media_reference.metadata.livecut.source_sha256 = HASH
  assert.throws(() => parse(contradictory), TypeError)
})

test('Java confirmed and exported documents share one source and never duplicate the audio cuts', () => {
  for (const exported of [false, true]) {
    const document = confirmed(exported), before = JSON.stringify(document)
    assert.deepEqual(parse(document), { source: { filename: '课程 #1.mp4', durationMs: 12_000, sha256: HASH },
      parts: PARTS, includeAudio: true })
    assert.equal(JSON.stringify(document), before)
  }
  const silent = confirmed()
  silent.tracks.children.pop()
  assert.equal(parse(silent).includeAudio, false, 'Java also exports source videos without an audio track')
})

test('the real fine-cut builder imports current trims rather than its approved_source provenance or marker ranges', () => {
  const owner: FineCutOwner = { requestId: 'request-1', videoId: 'video-1', sourceHash: HASH,
    transcriptHash: 'd'.repeat(64), revision: 3, planHash: 'b'.repeat(64), manualReviewHash: 'c'.repeat(64),
    outputId: 'output-1', goalId: 'explanation', durationMs: 12_000, evidenceIds: ['u1', 'u2', 'u3'] }
  const base = PARTS.map((part, index) => ({ ...part, start_utterance_id: index ? 'u3' : 'u1',
    end_utterance_id: index ? 'u3' : 'u2' }))
  const trims = [{ start_ms: 1511, end_ms: 3001 }, { start_ms: 7999, end_ms: 8000 }]
  const fine = buildFineCutProject(confirmed(), owner, base, trims)
  const result = parse(fine)
  assert.deepEqual(result.parts, trims)
  assert.equal(result.source.sha256, HASH)
  assert.deepEqual(Object.keys(result).sort(), ['includeAudio', 'parts', 'source'])
  assert.deepEqual(Object.keys(result.source).sort(), ['durationMs', 'filename', 'sha256'])
  assert.ok(!JSON.stringify(result).includes('approved_revision'), 'Imported local edits carry no server approval')
})

test('touching intervals and a one-millisecond cut remain separate, ordered parts', () => {
  const touching = [{ start_ms: 0, end_ms: 1 }, { start_ms: 1, end_ms: 42 }, { start_ms: 99, end_ms: 100 }]
  assert.deepEqual(parse(plain(touching)).parts, touching)
})

test('hashes can be absent, root-only or reference-only but all declared identities must agree', () => {
  const document = confirmed()
  for (const track of document.tracks.children) for (const clip of track.children) clip.media_reference.metadata = {}
  assert.equal(parse(document).source.sha256, HASH)
  const refOnly = confirmed()
  refOnly.metadata = {}
  assert.equal(parse(refOnly).source.sha256, HASH)
  const uppercase = confirmed()
  uppercase.metadata.livecut.source_sha256 = HASH.toUpperCase()
  assert.equal(parse(uppercase).source.sha256, HASH)
  for (const mutate of [
    (p: any) => { p.metadata.livecut.source_sha256 = 'f'.repeat(64) },
    (p: any) => { p.metadata.livecut.source_sha256 = null },
    (p: any) => { p.metadata.livecut.source_filename = 'other.mp4' },
    (p: any) => { p.tracks.children[1].children[1].media_reference.metadata.livecut.source_sha256 = 'f'.repeat(64) },
    (p: any) => { p.tracks.children[1].children[1].media_reference.metadata = {} },
  ]) {
    const changed = confirmed(); mutate(changed)
    assert.throws(() => parse(changed), TypeError)
  }
})

test('reject unsupported playback operations instead of flattening their visible ranges', () => {
  for (const mutate of [
    (p: any) => { p.OTIO_SCHEMA = 'Timeline.2' },
    (p: any) => { p.global_start_time.value = 1 },
    (p: any) => { p.tracks.enabled = false },
    (p: any) => { p.tracks.source_range = range(0, 1000) },
    (p: any) => { p.tracks.effects = [{ OTIO_SCHEMA: 'LinearTimeWarp.1', time_scalar: 2 }] },
    (p: any) => { p.tracks.children[0].source_range = range(0, 1000) },
    (p: any) => { p.tracks.children[0].enabled = false },
    (p: any) => { p.tracks.children[0].kind = 'Audio' },
    (p: any) => { p.tracks.children[0].children[0].OTIO_SCHEMA = 'Gap.1' },
    (p: any) => { p.tracks.children[0].children[0].OTIO_SCHEMA = 'Transition.1' },
    (p: any) => { p.tracks.children[0].children[0].OTIO_SCHEMA = 'Clip.2' },
    (p: any) => { p.tracks.children[0].children[0].enabled = false },
    (p: any) => { p.tracks.children[0].children[0].effects = [{ OTIO_SCHEMA: 'FreezeFrame.1' }] },
    (p: any) => { p.tracks.children.push(structuredClone(p.tracks.children[0])) },
    (p: any) => { p.tracks.children[0].children = [] },
  ]) {
    const changed = plain(); mutate(changed)
    assert.throws(() => parse(changed), TypeError)
  }
})

test('reject non-millisecond clocks, unsafe arithmetic, reordered repeats, overlap and unavailable source tails', () => {
  for (const mutate of [
    (p: any) => { p.global_start_time.rate = 24 },
    (p: any) => { p.tracks.children[0].children[0].source_range.start_time.rate = 25 },
    (p: any) => { p.tracks.children[0].children[0].source_range.duration.rate = 1001 },
    (p: any) => { p.tracks.children[0].children[0].source_range.start_time.value = -1 },
    (p: any) => { p.tracks.children[0].children[0].source_range.start_time.value = 0.5 },
    (p: any) => { p.tracks.children[0].children[0].source_range.duration.value = 0 },
    (p: any) => { p.tracks.children[0].children[0].source_range.duration.value = Number.MAX_SAFE_INTEGER },
    (p: any) => { p.tracks.children[0].children[0].source_range.start_time.value = Number.MAX_SAFE_INTEGER + 1 },
    (p: any) => { p.tracks.children[0].children[1].source_range = range(1000, 3000) },
    (p: any) => { p.tracks.children[0].children.reverse() },
    (p: any) => { p.tracks.children[0].children[1].source_range = range(12_000, 12_001) },
    (p: any) => { p.tracks.children[0].children[0].media_reference.available_range.start_time.value = 1 },
  ]) {
    const changed = plain(); mutate(changed)
    assert.throws(() => parse(changed), TypeError)
  }
})

test('audio must match each video cut and every reference must identify the same local source', () => {
  for (const mutate of [
    (p: any) => { p.tracks.children[1].children.pop() },
    (p: any) => { p.tracks.children[1].children.reverse() },
    (p: any) => { p.tracks.children[1].children[0].source_range.duration.value++ },
    (p: any) => { p.tracks.children[1].children[0].media_reference.available_range.duration.value++ },
    (p: any) => { const ref = p.tracks.children[1].children[1].media_reference; ref.name = 'other.mp4'; ref.target_url = './other.mp4' },
    (p: any) => { p.tracks.children[0].children[0].media_reference.OTIO_SCHEMA = 'MissingReference.1' },
    (p: any) => { p.tracks.children[0].children[0].media_reference.available_image_bounds = { width: 10 } },
  ]) {
    const changed = plain(); mutate(changed)
    assert.throws(() => parse(changed), TypeError)
  }
})

test('media references are decoded once as basenames and are never fetched', t => {
  let requests = 0
  const previous = globalThis.fetch
  globalThis.fetch = (async () => { requests++; throw new Error('No network is permitted') }) as typeof fetch
  t.after(() => { globalThis.fetch = previous })
  for (const url of ['https://example.test/a.mp4', 'file:///tmp/a.mp4', 'data:video/mp4;base64,AA',
    '/a.mp4', '../a.mp4', './dir/a.mp4', './a.mp4?x=1', './a.mp4#t=1', './%2Fa.mp4', './%2E%2E%2Fa.mp4',
    './C%3Aa.mp4', './%00a.mp4', './%E0%A4%A', './other.mp4']) {
    const changed = plain()
    changed.tracks.children[0].children[0].media_reference.target_url = url
    assert.throws(() => parse(changed), TypeError)
  }
  assert.equal(requests, 0)
})

test('16 MiB, nesting, structural complexity and 3000-clip limits bound untrusted local files', () => {
  assert.equal(maxLocalOtioBytes, 16 * 1024 * 1024)
  assert.throws(() => parseLocalOtio(' '.repeat(maxLocalOtioBytes + 1)), RangeError)
  assert.throws(() => parseLocalOtio('你'.repeat(Math.floor(maxLocalOtioBytes / 3) + 1)), RangeError)
  assert.throws(() => parseLocalOtio('['.repeat(65) + '0' + ']'.repeat(65)), RangeError)
  assert.throws(() => parseLocalOtio('[' + '{},'.repeat(100_000) + '{}]'), RangeError)
  const many = Array.from({ length: 3000 }, (_, index) => ({ start_ms: index * 2, end_ms: index * 2 + 1 }))
  assert.equal(parse(plain(many)).parts.length, 3000)
  assert.throws(() => parse(plain([...many, { start_ms: 6000, end_ms: 6001 }])), TypeError)
  for (const text of ['', 'null', '[]', '{', '{"OTIO_SCHEMA":"Timeline.1"}']) {
    assert.throws(() => parseLocalOtio(text), TypeError)
  }
})
