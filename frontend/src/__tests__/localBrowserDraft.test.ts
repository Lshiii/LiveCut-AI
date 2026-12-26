import assert from 'node:assert/strict'
import test from 'node:test'
import { MAX_DRAFT_DOWNLOAD_BYTES } from '../browserDrafts.ts'
import {
  decodeLocalBrowserDraft, draftFitsDuration, encodeLocalBrowserDraft, maxLocalDraftBytes, maxLocalDraftRanges,
  type LocalBrowserDraft, type LocalDraftEdit,
} from '../../preview/localBrowserDraft.ts'

const source: LocalBrowserDraft['source'] = {
  filename: '原片: #100% 示例😀.MP4', sizeBytes: 337_102_766, sha256: '01'.repeat(32), durationMs: 3000,
}
const srt = [
  '7\r\n00:00:01,800 --> 00:00:03,100\r\n保留字幕 😀\r\n原句第二行',
  '7\r\n00:00:00,200 --> 00:00:01,400\r\nLiteral <i>cue</i>',
  '3\r\n00:00:03,000 --> 00:00:04,000\r\nOutside the source',
].join('\r\n\r\n')
const edit: LocalDraftEdit = {
  mode: 'manual',
  ranges: [{ start_ms: 900, end_ms: 1100 }, { start_ms: 100, end_ms: 1800 }, { start_ms: 900, end_ms: 1100 }],
  kept: [2, 1], subtitles: { filename: '原句.SRT', text: srt },
  includeAudio: false, showSubtitles: true, sourceMs: 3000,
}

function fixture() {
  return { kind: 'livecut-local-cut', version: 1, source: { ...source }, edit: structuredClone(edit) }
}

test('version two preserves the initial planning notes but never implies approval', () => {
  const review = { status: 'NEEDS_REVIEW' as const, brief: '保留版本检查。', reason: '开头有剪点。' }
  const text = encodeLocalBrowserDraft(source, edit, review)
  const { draft } = decodeLocalBrowserDraft(text)
  assert.equal(draft.version, 2)
  assert.deepEqual(draft.review, review)
  assert.equal(encodeLocalBrowserDraft(draft.source, draft.edit, draft.review), text)
  for (const bad of [{ ...review, status: 'APPROVED' }, { ...review, reason: '' }, { ...review, brief: 'a'.repeat(2001) },
    { ...review, approved: true }, { ...review, reason: '\0' }]) {
    assert.throws(() => decodeLocalBrowserDraft(JSON.stringify({ ...draft, review: bad })))
  }
  assert.throws(() => decodeLocalBrowserDraft(JSON.stringify({ ...draft, version: 1 })))
})

test('portable local drafts preserve editable ranges, subtitle text and preferences without embedding media', () => {
  const entries = edit.ranges.map((part, id) => ({ ...part, id }))
  const text = encodeLocalBrowserDraft(source, { ...edit, ranges: entries })
  const { draft, cues } = decodeLocalBrowserDraft(text)
  assert.deepEqual(draft, { ...fixture(), edit: { ...edit, kept: [1, 2] } })
  assert.deepEqual(cues.map(cue => cue.id), [2, 1, 3])
  assert.equal(draft.edit.subtitles?.text, srt)
  assert.deepEqual(draft.edit.ranges, edit.ranges)
  assert.deepEqual(Object.keys(draft.source), ['filename', 'sizeBytes', 'sha256', 'durationMs'])
  assert.deepEqual(Object.keys(draft.edit.ranges[0]!), ['start_ms', 'end_ms'])
  assert.match(text, /\n$/)
  assert.equal(encodeLocalBrowserDraft(draft.source, draft.edit), text)

  const noAttachment = { ...edit, mode: 'subtitles' as const, kept: [], subtitles: null, showSubtitles: false }
  const empty = decodeLocalBrowserDraft(encodeLocalBrowserDraft(source, noAttachment))
  assert.equal(empty.draft.edit.mode, 'subtitles')
  assert.deepEqual(empty.cues, [])
  assert.deepEqual(empty.draft.edit.ranges, edit.ranges)
})

test('MOV and WebM drafts retain the exact original identity and the existing version-one edit shape', () => {
  for (const filename of ['手机录制 #100%.MOV', 'Screen capture 😀.WebM']) {
    const original = { ...source, filename }
    const text = encodeLocalBrowserDraft(original, edit)
    const parsed = decodeLocalBrowserDraft(text)
    assert.deepEqual(parsed.draft.source, original)
    assert.equal(parsed.draft.version, 1)
    assert.deepEqual(parsed.draft.edit, { ...edit, kept: [1, 2] })
    assert.equal(parsed.draft.edit.subtitles?.filename, '原句.SRT')
    assert.equal(encodeLocalBrowserDraft(parsed.draft.source, parsed.draft.edit), text)
    assert.equal(draftFitsDuration(parsed, source.durationMs), true)
  }
})

test('draft validation rejects unexpected fields, malformed source identities and invalid editable state', () => {
  for (const bad of [
    { ...fixture(), version: 2 }, { ...fixture(), kind: 'caption' }, { ...fixture(), rawMp4: 'bytes' },
    { ...fixture(), source: { ...source, filename: '../source.mp4' } },
    { ...fixture(), source: { ...source, filename: 'C:\\Users\\Administrator\\source.mp4' } },
    { ...fixture(), source: { ...source, filename: 'wrong.srt' } },
    { ...fixture(), source: { ...source, sizeBytes: 0 } },
    { ...fixture(), source: { ...source, durationMs: 3000.1 } },
    { ...fixture(), source: { ...source, sha256: 'A'.repeat(64) } },
    { ...fixture(), source: { ...source, sha256: '01'.repeat(31) } },
    { ...fixture(), source: { ...source, url: 'https://example.test/source.mp4' } },
    { ...fixture(), edit: { ...edit, mode: 'automatic' } },
    { ...fixture(), edit: { ...edit, sourceMs: 3001 } },
    { ...fixture(), edit: { ...edit, includeAudio: 0 } },
    { ...fixture(), edit: { ...edit, showSubtitles: 'true' } },
    { ...fixture(), edit: { ...edit, ranges: [{ start_ms: 0, end_ms: 100, id: 1 }] } },
    { ...fixture(), edit: { ...edit, ranges: [{ start_ms: 10, end_ms: 10 }] } },
    { ...fixture(), edit: { ...edit, ranges: [{ start_ms: -1, end_ms: 50 }] } },
    { ...fixture(), edit: { ...edit, ranges: [{ start_ms: 2900, end_ms: 3100 }] } },
    { ...fixture(), edit: { ...edit, ranges: [{ start_ms: 0, end_ms: 1.5 }] } },
    { ...fixture(), edit: { ...edit, kept: [1, 1] } },
    { ...fixture(), edit: { ...edit, kept: [3] } },
    { ...fixture(), edit: { ...edit, kept: [99] } },
    { ...fixture(), edit: { ...edit, subtitles: null } },
    { ...fixture(), edit: { ...edit, subtitles: { filename: '../source.srt', text: srt } } },
    { ...fixture(), edit: { ...edit, subtitles: { filename: 'source.srt', text: '<script></script>' } } },
    { ...fixture(), edit: { ...edit, subtitles: { filename: 'source.srt', text: srt + '\uD800' } } },
  ]) assert.throws(() => decodeLocalBrowserDraft(JSON.stringify(bad)))

  assert.throws(() => decodeLocalBrowserDraft('null'))
  assert.throws(() => decodeLocalBrowserDraft('[]'))
  assert.throws(() => decodeLocalBrowserDraft('{invalid'))
  assert.throws(() => encodeLocalBrowserDraft({ ...source, sha256: 'bad' }, edit))
  assert.throws(() => encodeLocalBrowserDraft(source, { ...edit, kept: [3] }))
})

test('the portable schema bounds UTF-8 draft bytes, subtitle bytes and editable range counts', () => {
  assert.equal(maxLocalDraftBytes, MAX_DRAFT_DOWNLOAD_BYTES)
  assert.throws(() => decodeLocalBrowserDraft('字'.repeat(Math.floor(maxLocalDraftBytes / 3) + 1)), /16 MiB/)
  assert.throws(() => decodeLocalBrowserDraft(' '.repeat(maxLocalDraftBytes + 1)), /16 MiB/)
  const ranges = Array<LocalDraftEdit['ranges'][number]>(maxLocalDraftRanges).fill({ start_ms: 0, end_ms: 1 })
  assert.equal(decodeLocalBrowserDraft(encodeLocalBrowserDraft(source, { ...edit, ranges })).draft.edit.ranges.length, maxLocalDraftRanges)
  const tooMany = [...ranges, ranges[0]!]
  assert.throws(() => encodeLocalBrowserDraft(source, { ...edit, ranges: tooMany }))
  assert.throws(() => decodeLocalBrowserDraft(JSON.stringify({ ...fixture(), edit: { ...edit, ranges: tooMany } })))
  assert.throws(() => encodeLocalBrowserDraft(source, { ...edit, subtitles: { filename: 'large.srt', text: 'x'.repeat(1024 * 1024 + 1) } }), /1 MiB/)
})

test('restore revalidates both edits against actual duration and permits an existing clipped cue tail', () => {
  const parsed = decodeLocalBrowserDraft(encodeLocalBrowserDraft(source, edit))
  assert.equal(draftFitsDuration(parsed, 1801), true)
  assert.equal(draftFitsDuration(parsed, 1800), false)
  assert.equal(draftFitsDuration(parsed, NaN), false)
  assert.equal(draftFitsDuration(parsed, 1801.5), false)

  const subtitleMode = { ...edit, mode: 'subtitles' as const, kept: [2] }
  const parsedSubtitleMode = decodeLocalBrowserDraft(encodeLocalBrowserDraft(source, subtitleMode))
  assert.equal(draftFitsDuration(parsedSubtitleMode, 1799), false)
  assert.equal(draftFitsDuration(parsedSubtitleMode, 1800), true)
})
