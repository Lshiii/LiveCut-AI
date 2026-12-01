import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { newestAnalysisSnapshot, parseResumedAnalysisSnapshot } from '../analysisResume.ts'
import { parseAnalysisSnapshot, SnapshotError } from '../snapshotStream.ts'
import { newAnalysisConfig } from '../sampling.ts'
import { MAX_ANALYSIS_SRT_BYTES, parseSrtAnalysisReceipt, readAnalysisSrt, srtAnalysisResponseMatches, srtAnalysisStorageKey,
  SRT_ASR_MODEL, SRT_TRANSCRIPT_SOURCE, supportsSrtAnalysis, type SrtAnalysisReceipt } from '../srtAnalysis.ts'
import type { AnalysisJob } from '../api.ts'

const id = (n: number) => '11111111-1111-4111-8111-' + String(n).padStart(12, '0')
const video = { id: id(1), content_hash: 'a'.repeat(64) }
const sha = 'b'.repeat(64)
const config = { ...newAnalysisConfig('ocr', 12, 40), max_asr_submissions: 0 as const }
const receipt: SrtAnalysisReceipt = { key: id(2), video_id: video.id, video_sha256: video.content_hash, subtitle_sha256: sha, config }
function snapshot(): AnalysisJob {
  return { id: id(3), video_id: video.id, generation: 1, status: 'QUEUED', created_at: '2026-12-02T06:00:00Z', state_version: 1,
    config: { ...config, text_model: 'server-default', asr_model: SRT_ASR_MODEL, transcript_source: SRT_TRANSCRIPT_SOURCE, subtitle_sha256: sha },
    stages: ['MEDIA','ASR','SEGMENT','TIMELINE'].map((stage_type, index) => ({ id: id(10+index), stage_type,
      status: index === 0 ? 'READY' : 'BLOCKED', attempt: 0, error_code: null })),
    budget: { text_calls_reserved: 0, max_text_calls: 12, asr_calls_reserved: 0, max_asr_submissions: 0 },
    actions: { can_cancel: true, can_retry: false, retry_block_reason: null, max_attempts: 3 } }
}

test('analysis SRT reads strict UTF-8 and keeps raw-byte identity including BOM and CRLF', async () => {
  const original = '\uFEFF1\r\n00:00:00,000 --> 00:00:03,000\r\n原句。\r\n'
  const bytes = new TextEncoder().encode(original)
  const selected = await readAnalysisSrt(new File([bytes], '课件.SRT'))
  assert.equal(selected.name, '课件.SRT')
  assert.equal(selected.text, original)
  assert.equal(selected.sha256, createHash('sha256').update(bytes).digest('hex'))
  await assert.rejects(readAnalysisSrt(new File([new Uint8Array([0xff])], 'broken.srt')), /UTF-8/)
  await assert.rejects(readAnalysisSrt(new File([new Uint8Array(MAX_ANALYSIS_SRT_BYTES + 1)], 'large.srt')), /1 MiB/)
  await assert.rejects(readAnalysisSrt(new File(['text'], 'other.txt')), /.srt/)
})

test('WebVTT jobs bind the receipt to converted SRT bytes and keep non-overlapping original timecodes', async () => {
  const source = '\uFEFFWEBVTT\r\nKind: captions\r\nLanguage: en\r\n\r\nfragment-1\r\n01:02:03.456 --> 01:02:05.789 align:start\r\n<v Narrator>Start &amp; finish</v>\r\n'
  const selected = await readAnalysisSrt(new File([source], 'lesson.VTT'))
  assert.equal(selected.name, 'lesson.VTT')
  assert.equal(selected.text, '1\n01:02:03,456 --> 01:02:05,789\nStart & finish\n\n')
  assert.equal(selected.sha256, createHash('sha256').update(selected.text).digest('hex'))
  assert.notEqual(selected.sha256, createHash('sha256').update(source).digest('hex'))
  const reselected = await readAnalysisSrt(new File([source.replaceAll('\r\n', '\n')], 'lesson.VTT'))
  assert.deepEqual(reselected, selected)
  const overlap = source + '\r\n01:02:05.000 --> 01:02:08.000\r\nOverlap\r\n'
  await assert.rejects(readAnalysisSrt(new File([overlap], 'lesson.vtt')), /第 2 条字幕.*重叠/)
})

test('only metadata persists in a source-bound SRT receipt and response settings must match its original values', () => {
  assert.equal(srtAnalysisStorageKey(video.id), 'livecut-srt-analysis-' + video.id)
  assert.deepEqual(parseSrtAnalysisReceipt(JSON.parse(JSON.stringify(receipt)), video), receipt)
  for (const invalid of [
    { ...receipt, subtitle_srt: 'should never be stored' }, { ...receipt, subtitle_sha256: 'forged' },
    { ...receipt, video_sha256: 'c'.repeat(64) }, { ...receipt, video_id: id(4) },
    { ...receipt, config: { ...config, max_asr_submissions: 1 } }, { ...receipt, config: { ...config, asr_model: 'foreign' } },
    { ...receipt, config: { ...config, ocr_max_frames: undefined } },
  ]) assert.equal(parseSrtAnalysisReceipt(invalid, video), null)
  assert.equal(srtAnalysisResponseMatches(parseAnalysisSnapshot(snapshot(), id(3)), receipt), true)
  for (const updated of [
    { ...config, subtitle_sha256: 'f'.repeat(64) }, { ...config, ocr_max_frames: 30 },
    { ...config, max_text_calls: 24 }, { ...config, visual_provider: 'none' },
  ]) {
    const value = snapshot()
    value.config = { ...value.config, ...updated }
    assert.equal(srtAnalysisResponseMatches(value, receipt), false)
  }
  assert.equal(supportsSrtAnalysis({ srt_transcript_supported: true, worker_protocol: 12 }), true)
  assert.equal(supportsSrtAnalysis({ srt_transcript_supported: true, worker_protocol: 11 }), false)
  assert.equal(supportsSrtAnalysis({ srt_transcript_supported: true, worker_protocol: 13 }), false)
  assert.equal(supportsSrtAnalysis({ srt_transcript_supported: true, worker_protocol: 12, extra: true }), false)
})

test('SRT jobs keep the original transcript across same-job refresh and a resumed analysis', () => {
  const first = snapshot(), incoming = { ...first, state_version: 2, config: { ...first.config, subtitle_sha256: 'd'.repeat(64) } }
  assert.throws(() => newestAnalysisSnapshot(first, parseAnalysisSnapshot(incoming,id(3))), SnapshotError)
  const invalid = { ...first, budget: { ...first.budget, max_asr_submissions: 1 } }
  assert.throws(() => parseAnalysisSnapshot(invalid,id(3)), SnapshotError)
  const resumed = { ...first, id: id(4), generation: 2, resumed_from_job_id: first.id }
  assert.equal(parseResumedAnalysisSnapshot(resumed, first, 12).config?.subtitle_sha256, sha)
  assert.throws(() => parseResumedAnalysisSnapshot({ ...resumed, config: incoming.config }, first, 12), SnapshotError)
})
