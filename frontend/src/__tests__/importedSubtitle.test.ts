import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { parseImportedSubtitle, readImportedSubtitle, type ImportedSubtitle } from '../importedSubtitle.ts'
import { MAX_ANALYSIS_SRT_BYTES } from '../srtAnalysis.ts'

const video = { id: '11111111-1111-4111-8111-111111111111', content_hash: 'a'.repeat(64) }
const sha256 = (text: string) => createHash('sha256').update(text).digest('hex')
const srt = '\uFEFF1\r\n00:00:01,000 --> 00:00:02,000\r\n一句 🎬\r\n'
function descriptor(text: string, format: ImportedSubtitle['format'] = 'srt'): ImportedSubtitle {
  return { video_id: video.id, video_sha256: video.content_hash, format, language: 'zh-hans', sha256: sha256(text), size_bytes: Buffer.byteLength(text) }
}

test('optional linked subtitle discovery only adopts exact information for the selected video ID and hash', () => {
  const subtitle = descriptor(srt)
  assert.equal(parseImportedSubtitle({ subtitle: null }, video), null)
  assert.deepEqual(parseImportedSubtitle({ subtitle }, video), subtitle)
  for (const invalid of [
    { ...subtitle, video_id: '22222222-2222-4222-8222-222222222222' },
    { ...subtitle, video_sha256: 'b'.repeat(64) }, { ...subtitle, sha256: 'x'.repeat(64) },
    { ...subtitle, format: 'ass' }, { ...subtitle, language: 'zh_CN' }, { ...subtitle, language: 'z' },
    { ...subtitle, language: 'z'.repeat(36) }, { ...subtitle, size_bytes: 0 },
    { ...subtitle, size_bytes: MAX_ANALYSIS_SRT_BYTES + 1 }, { ...subtitle, text: srt },
  ]) assert.throws(() => parseImportedSubtitle({ subtitle: invalid }, video), /INVALID_IMPORTED_SUBTITLE/)
  assert.throws(() => parseImportedSubtitle({ subtitle, extra: false }, video), /INVALID_IMPORTED_SUBTITLE/)
})

test('linked SRT keeps exact raw UTF-8, including BOM, and rejects substituted content or descriptors', async () => {
  const subtitle = descriptor(srt)
  const staged = await readImportedSubtitle({ ...subtitle, text: srt }, subtitle)
  assert.deepEqual(staged, { name: '随链接导入的字幕-zh-hans.srt', text: srt, sha256: subtitle.sha256 })
  for (const invalid of [
    { ...subtitle, text: srt.replace('一句', '两句') },
    { ...subtitle, text: srt.slice(1) },
    { ...subtitle, text: srt, language: 'en' },
    { ...subtitle, text: srt, size_bytes: subtitle.size_bytes + 1 },
    { ...subtitle, text: srt, unknown: true },
  ]) await assert.rejects(readImportedSubtitle(invalid, subtitle), /INVALID_IMPORTED_SUBTITLE/)
  const replacement = srt.replace('🎬', '\uFFFD')
  const invalid = { ...descriptor(replacement), text: replacement.replace('\uFFFD', '\uD800') }
  await assert.rejects(readImportedSubtitle(invalid, descriptor(replacement)), /INVALID_IMPORTED_SUBTITLE/)
})

test('linked VTT is first verified as raw bytes, then bound to converted SRT for analysis receipts', async () => {
  const vtt = '\uFEFFWEBVTT\r\n\r\n00:01.000 --> 00:02.000\r\n一句。\r\n'
  const subtitle = descriptor(vtt, 'vtt')
  const staged = await readImportedSubtitle({ ...subtitle, text: vtt }, subtitle)
  assert.equal(staged.name, '随链接导入的字幕-zh-hans.vtt')
  assert.equal(staged.text, '1\n00:00:01,000 --> 00:00:02,000\n一句。\n\n')
  assert.equal(staged.sha256, sha256(staged.text))
  assert.notEqual(staged.sha256, subtitle.sha256)
  const overlap = vtt + '\r\n00:01.500 --> 00:03.000\r\n重叠。\r\n'
  await assert.rejects(readImportedSubtitle({ ...descriptor(overlap, 'vtt'), text: overlap }, descriptor(overlap, 'vtt')), /重叠/)
})
