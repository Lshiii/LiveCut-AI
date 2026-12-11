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
