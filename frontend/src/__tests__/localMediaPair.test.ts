import assert from 'node:assert/strict'
import test from 'node:test'
import { readLocalSubtitles, selectLocalMediaPair } from '../../preview/localMediaPair.ts'

const file = (name: string, content = 'content') => new File([content], name)

test('the local picker accepts one playable file extension with an optional SRT or VTT in either order', () => {
  const caption = file('lecture.EN.VTT')
  for (const name of ['video.MP4', 'video.mov', 'video.webm']) {
    const video = file(name)
    assert.deepEqual(selectLocalMediaPair([video]), { video, subtitle: null })
    assert.deepEqual(selectLocalMediaPair([video, caption]), { video, subtitle: caption })
    assert.deepEqual(selectLocalMediaPair([caption, video]), { video, subtitle: caption })
  }
})

test('the whole selection is rejected for unknown, missing, duplicated, or empty video files', () => {
  const video = file('video.mp4'), caption = file('subtitles.srt')
  for (const files of [[], [caption], [video, file('file.txt')], [video, file('duplicate.mov')],
    [video, caption, file('duplicate.vtt')], [video, file('empty.webm', '')], [file('empty.mp4', ''), caption]]) {
    assert.equal(selectLocalMediaPair(files), null)
  }
})

test('paired and individual subtitle reads share precise WebVTT conversion and distinguish invalid reads', async () => {
  const caption = file('lecture.EN.VTT', 'WEBVTT\n\n00:01.225 --> 00:03.057\n<c.green>First</c>\n')
  const result = await readLocalSubtitles(caption)
  assert.deepEqual('value' in result && result.value.cues, [{ id: 1, start_ms: 1225, end_ms: 3057, text: 'First' }])
  assert.equal('value' in result && result.value.filename, 'lecture.EN.srt')
  const invalid = await readLocalSubtitles(file('broken.srt'))
  assert.equal('issue' in invalid && invalid.issue.code, 'SRT_INVALID_CUE')
  assert.deepEqual(await readLocalSubtitles(file('notes.txt')), { issue: { code: 'SRT_WRONG_TYPE' } })
  assert.deepEqual(await readLocalSubtitles(new File([Uint8Array.of(0xff)], 'broken.srt')), { issue: { code: 'SRT_READ_ERROR' } })
})

test('10,000 WebVTT cues fit the local SRT round trip, with a separate byte limit on conversion', async () => {
  const clock = (ms: number) => new Date(ms).toISOString().slice(11, 23)
  const fixture = (word: string, count: number) => file('long.vtt', 'WEBVTT\n\n' +
    Array.from({ length: count }, (_, i) => clock(i * 900) + ' --> ' + clock(i * 900 + 900)
      + '\n' + word + (i + 1) + '\n\n').join(''))
  const result = await readLocalSubtitles(fixture('讲解', 10_000))
  assert.ok('value' in result)
  assert.equal(result.value.cues.length, 10_000)
  assert.deepEqual(result.value.cues.at(-1), { id: 10_000, start_ms: 8999100, end_ms: 9000000, text: '讲解10000' })
  const reread = await readLocalSubtitles(file(result.value.filename, result.value.text))
  assert.ok('value' in reread)
  assert.deepEqual(reread.value.cues.at(-1), result.value.cues.at(-1))
  const extra = await readLocalSubtitles(fixture('x', 10_001))
  assert.ok('issue' in extra)
  assert.deepEqual(extra.issue, { code: 'SRT_TOO_MANY_CUES', block: 10_001 })
  const oversizeSrt = fixture('a'.repeat(66), 10_000)
  assert.ok(oversizeSrt.size < 1024 * 1024)
  const overflow = await readLocalSubtitles(oversizeSrt)
  assert.ok('issue' in overflow && overflow.issue.code === 'SRT_TOO_LARGE')
})
