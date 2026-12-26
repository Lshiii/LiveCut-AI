import assert from 'node:assert/strict'
import test from 'node:test'
import {
  analysisRoughCutReservation, analysisRoughCutSnapshotMatches, analysisRoughCutStorageKey, analysisRoughCutSubmission,
  parseAnalysisRoughCutReceipt, quickCutAvailable, quickCutConfig, type AnalysisRoughCutReceipt,
} from '../analysisRoughCut.ts'
import type { AnalysisJob } from '../api.ts'
import { CHUNKED_ASR_MAX_SUBMISSIONS, cloudAnalysisSettings } from '../chunkedAsr.ts'
import { LOCAL_WHISPER_ASR_MODEL, localWhisperSettings } from '../localWhisper.ts'
import { newAnalysisConfig } from '../sampling.ts'
import { SRT_ASR_MODEL, SRT_TRANSCRIPT_SOURCE } from '../srtAnalysis.ts'

const id = (n: number) => '11111111-1111-4111-8111-' + String(n).padStart(12, '0')
const video = { id: id(1), content_hash: 'a'.repeat(64) }
const subtitle = { sha256: 'b'.repeat(64), text: '1\n00:00:00,000 --> 00:00:01,000\nOriginal words.\n' }
const base = newAnalysisConfig('ocr', 16, 40)
const input = { key: id(2), video_id: video.id, video_sha256: video.content_hash,
  rough_cut: { instruction: '保留原片的完整示例。', max_text_calls: 3 } }
const modes: AnalysisRoughCutReceipt['analysis'][] = [
  { mode: 'asr', config: cloudAnalysisSettings(base, false) },
  { mode: 'asr', config: cloudAnalysisSettings(base, true) },
  { mode: 'local', config: localWhisperSettings(base), after_generation: 1 },
  { mode: 'srt', config: { ...base, max_asr_submissions: 0 }, subtitle_sha256: subtitle.sha256 },
  { mode: 'asr', config: quickCutConfig() },
  { mode: 'asr', config: cloudAnalysisSettings(quickCutConfig(), true) },
  { mode: 'local', config: localWhisperSettings(quickCutConfig()), after_generation: 1 },
  { mode: 'srt', config: { ...quickCutConfig(), max_asr_submissions: 0 }, subtitle_sha256: subtitle.sha256 },
]

test('a quick cut cannot be upgraded to paid chapters by a response or restored as an OCR job', () => {
  const config = quickCutConfig()
  const analysis = { mode: 'asr' as const, config }
  const receipt = { ...input, analysis }
  assert.equal(quickCutAvailable({ topic_strategy: config.topic_strategy, worker_available: true }), true)
  assert.equal(quickCutAvailable({ topic_strategy: config.topic_strategy, worker_available: false }), false)
  assert.equal(quickCutAvailable({ topic_strategy: 'other', worker_available: true }), false)
  for (const override of [{ max_text_calls: 1 }, { topic_strategy: 'other' }, { visual_provider: 'ocr' }]) {
    const changed = { ...config, ...override }
    assert.equal(parseAnalysisRoughCutReceipt({ ...receipt, analysis: { ...analysis, config: changed } }, video), null)
    assert.equal(analysisRoughCutSnapshotMatches({ ...snapshot(analysis), config: changed }, receipt), false)
  }
})

function snapshot(analysis: AnalysisRoughCutReceipt['analysis']): AnalysisJob {
  const config = { ...analysis.config, text_model: 'server-model', asr_model: 'server-asr',
    ...(analysis.mode === 'srt' && { transcript_source: SRT_TRANSCRIPT_SOURCE, asr_model: SRT_ASR_MODEL,
      subtitle_sha256: analysis.subtitle_sha256 }),
    ...(analysis.mode === 'local' && { asr_model: LOCAL_WHISPER_ASR_MODEL }) }
  return { id: id(3), video_id: video.id, generation: 2, status: 'QUEUED', created_at: '2026-12-02T06:00:00Z', state_version: 1,
    config, stages: [], budget: { text_calls_reserved: 0, max_text_calls: config.max_text_calls, asr_calls_reserved: 0,
      max_asr_submissions: config.max_asr_submissions ?? 1 } }
}

test('a combined create receipt locks exact analysis settings and a separate rough-cut budget for every source', () => {
  assert.equal(analysisRoughCutStorageKey(video.id), 'livecut-analysis-with-rough-cut:' + video.id)
  for (const analysis of modes) {
    const receipt = { ...input, analysis }
    assert.deepEqual(parseAnalysisRoughCutReceipt(JSON.parse(JSON.stringify(receipt)), video), receipt)
    assert.equal(analysisRoughCutSnapshotMatches(snapshot(analysis), receipt), true)
    assert.deepEqual(analysisRoughCutSubmission(receipt, subtitle), {
      video_id: video.id, config: analysis.config, rough_cut: input.rough_cut,
      ...(analysis.mode === 'srt' && { subtitle_srt: subtitle.text }),
    })
  }
})

test('subtitle retries require the matching original subtitle and do not store its body', () => {
  const receipt = { ...input, analysis: modes[3]! }
  assert.equal(analysisRoughCutSubmission(receipt), null)
  assert.equal(analysisRoughCutSubmission(receipt, { ...subtitle, sha256: 'c'.repeat(64) }), null)
  assert.equal(analysisRoughCutSubmission(receipt, subtitle)?.subtitle_srt, subtitle.text)
  assert.equal(parseAnalysisRoughCutReceipt({ ...receipt, subtitle_srt: subtitle.text }, video), null)
  assert.equal(parseAnalysisRoughCutReceipt({ ...receipt, analysis: { ...receipt.analysis, subtitle_sha256: 'wrong' } }, video), null)
})

test('foreign or malformed saved receipts cannot become a fresh submission', () => {
  const receipt = { ...input, analysis: modes[1]! }
  assert.equal(parseAnalysisRoughCutReceipt(receipt, { ...video, content_hash: 'c'.repeat(64) }), null)
  for (const invalid of [
    { ...receipt, key: 'not-a-uuid' },
    { ...receipt, video_id: id(4) },
    { ...receipt, rough_cut: { ...receipt.rough_cut, instruction: '   ' } },
    { ...receipt, rough_cut: { ...receipt.rough_cut, instruction: 'a'.repeat(2001) } },
    { ...receipt, rough_cut: { ...receipt.rough_cut, max_text_calls: 25 } },
    { ...receipt, analysis: { ...receipt.analysis, config: { ...base, asr_strategy: 'unsupported' } } },
    { ...receipt, analysis: { ...receipt.analysis, config: { ...receipt.analysis.config, max_asr_submissions: CHUNKED_ASR_MAX_SUBMISSIONS - 1 } } },
    { ...receipt, analysis: { ...modes[2]!, after_generation: -1 } },
  ]) assert.equal(parseAnalysisRoughCutReceipt(invalid, video), null)
})

test('a fetched analysis must belong to the same source and original analysis and settings', () => {
  for (const analysis of modes) {
    const receipt = { ...input, analysis }
    const job = snapshot(analysis)
    for (const candidate of [
      { ...job, video_id: id(4) },
      { ...job, resumed_from_job_id: id(5) },
      { ...job, config: { ...job.config, max_text_calls: 24 } },
      { ...job, budget: { ...job.budget, max_text_calls: 24 } },
    ]) assert.equal(analysisRoughCutSnapshotMatches(candidate, receipt), false)
  }
  const local = modes[2]!, job = snapshot(local)
  assert.equal(analysisRoughCutSnapshotMatches({ ...job, generation: 1 }, { ...input, analysis: local }), false)
  const srt = modes[3]!, subtitleJob = snapshot(srt)
  assert.equal(analysisRoughCutSnapshotMatches({ ...subtitleJob, config: { ...subtitleJob.config, subtitle_sha256: 'c'.repeat(64) } },
    { ...input, analysis: srt }), false)
})

test('an original combined reservation can be reconciled after cancellation without adopting another brief', () => {
  const receipt = { ...input, analysis: modes[0]! }
  const job = snapshot(receipt.analysis)
  const original = { id: id(6), job_id: job.id, video_id: video.id, video_sha256: video.content_hash,
    generation: job.generation, ...receipt.rough_cut, status: 'CANCELLED', clip_request_id: null, error_code: null }
  assert.deepEqual(analysisRoughCutReservation({ request: original }, job, video, receipt), original)
  for (const changed of [
    { ...original, job_id: id(4) },
    { ...original, video_id: id(5) },
    { ...original, video_sha256: 'c'.repeat(64) },
    { ...original, generation: job.generation + 1 },
    { ...original, instruction: '不同的粗剪要求。' },
    { ...original, max_text_calls: 4 },
    { ...original, clip_request_id: id(7) },
    null,
  ]) assert.throws(() => analysisRoughCutReservation({ request: changed }, job, video, receipt))
  assert.throws(() => analysisRoughCutReservation({ request: original }, job, video, { ...receipt, video_id: id(9) }))
  assert.throws(() => analysisRoughCutReservation({ request: original }, job, video, { ...receipt, video_sha256: 'd'.repeat(64) }))
})
