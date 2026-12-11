import assert from 'node:assert/strict'
import test from 'node:test'
import type { AnalysisJob } from '../api.ts'
import type { DeferredRoughCut } from '../deferredRoughCut.ts'
import {
  parseResumeRoughCutReceipt, parseResumedRoughCutAnalysis, resumeRoughCutBody, resumeRoughCutReceipt,
  resumeRoughCutStorageKey, verifyResumedRoughCutReservation,
} from '../resumeRoughCut.ts'
import { SRT_ASR_MODEL, SRT_TRANSCRIPT_SOURCE } from '../srtAnalysis.ts'

const id = (value: number) => `00000000-0000-4000-8000-${String(value).padStart(12, '0')}`
const scope = { jobId: id(1), videoId: id(2), videoHash: 'a'.repeat(64), generation: 4 }
const original: DeferredRoughCut = {
  id: id(3), job_id: scope.jobId, video_id: scope.videoId, video_sha256: scope.videoHash, generation: scope.generation,
  instruction: '保留结论和完整示例。\n结束前留出一秒。', max_text_calls: 3, status: 'WAITING', clip_request_id: null, error_code: null,
}
const key = id(4)
const newLimit = 15
const receipt = resumeRoughCutReceipt(scope, original, newLimit, key)
const source: AnalysisJob = {
  id: scope.jobId, video_id: scope.videoId, generation: scope.generation, status: 'FAILED',
  state_version: 9, created_at: '2026-12-02T06:00:00Z',
  stages: ['MEDIA', 'ASR', 'SEGMENT', 'TIMELINE'].map((stage_type, index) => ({
    id: id(30 + index), stage_type, status: ['SUCCEEDED', 'SUCCEEDED', 'FAILED', 'BLOCKED'][index]!,
    attempt: index < 3 ? 1 : 0, error_code: index === 2 ? 'TEXT_RETRIES_EXHAUSTED' : null,
  })),
  config: { analysis_mode: 'topics', transcript_source: SRT_TRANSCRIPT_SOURCE, asr_model: SRT_ASR_MODEL,
    subtitle_sha256: 'b'.repeat(64) },
  actions: { can_cancel: false, can_retry: false, retry_block_reason: 'TEXT_RECOVERY_EXHAUSTED', max_attempts: 3,
    can_resume_from_asr: true, resume_from_asr_block_reason: null },
  budget: { max_text_calls: 2, text_calls_reserved: 2, max_asr_submissions: 0, asr_calls_reserved: 0 },
}
const resumed: AnalysisJob = {
  ...source, id: id(5), generation: 7, resumed_from_job_id: source.id,
  stages: source.stages.map((stage, index) => ({ ...stage, id: id(40 + index), status: index === 0 ? 'READY' : 'BLOCKED',
    attempt: 0, error_code: null })),
  status: 'QUEUED', state_version: 1,
  actions: { can_cancel: true, can_retry: false, retry_block_reason: 'JOB_NOT_RETRYABLE', max_attempts: 3,
    can_resume_from_asr: false, resume_from_asr_block_reason: 'JOB_NOT_RESUMABLE' },
  budget: { max_text_calls: newLimit, text_calls_reserved: 0, max_asr_submissions: 0, asr_calls_reserved: 0 },
}
const newReservation = { ...original, id: id(6), job_id: resumed.id, generation: resumed.generation }

test('the durable receipt binds the original waiting reservation and separate budgets to one source job and key', () => {
  assert.equal(resumeRoughCutStorageKey(scope.jobId), `livecut-resume-rough-cut:${scope.jobId}`)
  const expected = { version: 1, key, source_job_id: scope.jobId, source_generation: scope.generation,
    video_id: scope.videoId, video_sha256: scope.videoHash, reservation_id: original.id,
    instruction: original.instruction, rough_cut_max_text_calls: original.max_text_calls, max_text_calls: newLimit }
  assert.deepEqual(receipt, expected)
  const restored = parseResumeRoughCutReceipt(JSON.parse(JSON.stringify(receipt)), scope)
  assert.deepEqual(restored, receipt)
  assert.deepEqual(resumeRoughCutBody(restored!), { max_text_calls: newLimit, reservation_id: original.id })
})

test('a changed source or malformed local receipt is not eligible for exact replay', () => {
  for (const candidate of [
    { ...receipt, key: 'malformed' }, { ...receipt, version: 2 }, { ...receipt, source_job_id: id(7) },
    { ...receipt, source_generation: 3 }, { ...receipt, video_id: id(8) }, { ...receipt, video_sha256: 'b'.repeat(64) },
    { ...receipt, reservation_id: 'foreign' }, { ...receipt, instruction: '   ' },
    { ...receipt, instruction: 'x'.repeat(2001) }, { ...receipt, rough_cut_max_text_calls: 25 },
    { ...receipt, max_text_calls: 0 }, { ...receipt, max_text_calls: 101 }, { ...receipt, max_text_calls: 3.1 },
    { ...receipt, extra: true }, null,
  ]) assert.equal(parseResumeRoughCutReceipt(candidate, scope), null)
  assert.equal(parseResumeRoughCutReceipt(receipt, { ...scope, generation: 5 }), null)
  assert.equal(parseResumeRoughCutReceipt(receipt, { ...scope, videoHash: 'c'.repeat(64) }), null)
})

test('only a scoped waiting reservation can produce a new authority to submit', () => {
  for (const invalid of [
    { ...original, status: 'CANCELLED' as const }, { ...original, status: 'SUBMITTED' as const, clip_request_id: id(7) },
    { ...original, status: 'FAILED' as const, error_code: 'ARTIFACT_NOT_FOUND' },
    { ...original, clip_request_id: id(7) }, { ...original, error_code: 'ARTIFACT_NOT_FOUND' },
    { ...original, job_id: id(9) }, { ...original, generation: 5 }, { ...original, video_sha256: 'c'.repeat(64) },
  ]) assert.throws(() => resumeRoughCutReceipt(scope, invalid, newLimit, key), /INVALID_SERVER_RESPONSE/)
})

test('the exact resumption snapshot validates the parent, source, transcript and separate analysis budget', () => {
  assert.deepEqual(parseResumedRoughCutAnalysis(resumed, source, receipt), resumed)
  for (const candidate of [
    { ...resumed, video_id: id(8) }, { ...resumed, resumed_from_job_id: id(9) },
    { ...resumed, id: source.id }, { ...resumed, generation: source.generation },
    { ...resumed, config: { ...resumed.config, subtitle_sha256: 'c'.repeat(64) } },
    { ...resumed, budget: { ...resumed.budget, max_text_calls: original.max_text_calls } },
    { ...resumed, budget: { ...resumed.budget, max_asr_submissions: 1 } },
  ]) assert.throws(() => parseResumedRoughCutAnalysis(candidate, source, receipt), /INVALID_SERVER_RESPONSE/)
  for (const wrongSource of [{ ...source, id: id(9) }, { ...source, generation: 2 }, { ...source, video_id: id(8) }]) {
    assert.throws(() => parseResumedRoughCutAnalysis(resumed, wrongSource, receipt), /INVALID_SERVER_RESPONSE/)
  }
})

test('receipt acknowledgement requires a distinct exact initial reservation and recognizes later terminal status', () => {
  for (const candidate of [newReservation, { ...newReservation, status: 'CANCELLED' as const },
    { ...newReservation, status: 'FAILED' as const, error_code: 'DEFERRED_ROUGH_CUT_DISPATCH_FAILED' },
    { ...newReservation, status: 'SUBMITTED' as const, clip_request_id: id(7) },
  ]) assert.deepEqual(verifyResumedRoughCutReservation({ request: candidate }, resumed, receipt), candidate)
  for (const candidate of [
    null, { ...newReservation, id: original.id }, { ...newReservation, job_id: id(9) },
    { ...newReservation, video_id: id(8) }, { ...newReservation, video_sha256: 'c'.repeat(64) },
    { ...newReservation, generation: original.generation }, { ...newReservation, instruction: '其他任务要求。' },
    { ...newReservation, max_text_calls: newLimit }, { ...newReservation, clip_request_id: id(6) },
  ]) assert.throws(() => verifyResumedRoughCutReservation({ request: candidate }, resumed, receipt))
  assert.throws(() => verifyResumedRoughCutReservation({ request: newReservation }, { ...resumed, resumed_from_job_id: id(9) }, receipt))
})
