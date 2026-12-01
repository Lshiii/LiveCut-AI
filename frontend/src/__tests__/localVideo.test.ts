import assert from 'node:assert/strict'
import test from 'node:test'
import { localVideoMime, webmTailContainsEnd } from '../../preview/localVideo.ts'

test('local native-player MIME hints accept MP4, QuickTime MOV and WebM without changing filenames', () => {
  for (const filename of ['source.mp4', '手机录屏 😀 #100%.MOV', 'untyped.Mp4']) {
    assert.equal(localVideoMime(filename), 'video/mp4')
  }
  assert.equal(localVideoMime('Screen Capture.WebM'), 'video/webm')
  // Existing portable drafts accept literal colons in a basename; OTIO separately rejects path-like names.
  assert.equal(localVideoMime('原片: #100% 示例😀.MP4'), 'video/mp4')
})

test('MIME hints reject unknown types, URLs, paths and malformed filenames rather than treating them as MP4', () => {
  for (const filename of [null, undefined, 1, {}, '', 'source.mkv', 'source.avi', 'source.mov.exe',
    'source.webm?download', 'source.webm ', '../source.mov', 'folder\\source.webm',
    'https://example.test/source.mp4', 'bad\n.mov', 'bad\u009f.webm', 'bad\uD800.mp4']) {
    assert.equal(localVideoMime(filename), null)
  }
})

test('WebM tail needs independent finite metadata containing the end within one 30fps frame of packets', () => {
  assert.equal(webmTailContainsEnd(6008, 6.001, 6.008), true)
  assert.equal(webmTailContainsEnd(6033, 6, 6 + 1 / 30), true)
  assert.equal(webmTailContainsEnd(6034, 6, 6.034), false)
  assert.equal(webmTailContainsEnd(6009, 6.001, 6.008), false)
  assert.equal(webmTailContainsEnd(6008, 6.001, 6.1), false)
  for (const metadata of [null, NaN, Infinity, -1, 0, 6, 6.001]) {
    assert.equal(webmTailContainsEnd(6008, 6.001, metadata), false)
  }
  for (const duration of [NaN, Infinity, -1, 0]) assert.equal(webmTailContainsEnd(6008, duration, 6.008), false)
  for (const end of [NaN, Infinity, 6000, 6001, 6008.1, -1, 0]) assert.equal(webmTailContainsEnd(end, 6.001, 6.008), false)
})
