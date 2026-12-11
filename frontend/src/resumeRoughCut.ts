import { parseResumedAnalysisSnapshot } from './analysisResume.ts'
import type { AnalysisJob } from './api.ts'
import { parseDeferredRoughCutList, validDeferredRoughCut, type DeferredRoughCut } from './deferredRoughCut.ts'
import { SnapshotError } from './snapshotStream.ts'
import { waitingRoughCutSource, type WaitingRoughCutSource } from './waitingRoughCutBrief.ts'

export interface ResumeRoughCutReceipt {
  readonly version: 1
  readonly key: string
  readonly source_job_id: string
  readonly source_generation: number
  readonly video_id: string
  readonly video_sha256: string
  readonly reservation_id: string
  readonly instruction: string
  readonly rough_cut_max_text_calls: number
  readonly max_text_calls: number
}

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const sha256 = /^[a-f0-9]{64}$/

export function resumeRoughCutStorageKey(jobId: string) {
  return `livecut-resume-rough-cut:${jobId}`
}

export function parseResumeRoughCutReceipt(value: unknown, source: WaitingRoughCutSource): ResumeRoughCutReceipt | null {
  if (!value || typeof value !== 'object' || Array.isArray(value) || Object.keys(value).length !== 10) return null
  const receipt = value as Partial<ResumeRoughCutReceipt>
  if (receipt.version !== 1 || typeof receipt.key !== 'string' || !uuid.test(receipt.key)
    || receipt.source_job_id !== source.jobId || !uuid.test(source.jobId)
    || receipt.source_generation !== source.generation || !Number.isSafeInteger(source.generation) || source.generation < 1
    || receipt.video_id !== source.videoId || !uuid.test(source.videoId)
    || receipt.video_sha256 !== source.videoHash || !sha256.test(source.videoHash)
    || typeof receipt.reservation_id !== 'string' || !uuid.test(receipt.reservation_id)
    || typeof receipt.instruction !== 'string' || typeof receipt.rough_cut_max_text_calls !== 'number'
    || !validDeferredRoughCut(receipt.instruction, receipt.rough_cut_max_text_calls)
    || typeof receipt.max_text_calls !== 'number' || !Number.isInteger(receipt.max_text_calls)
    || receipt.max_text_calls < 1 || receipt.max_text_calls > 100) return null
  return {
    version: 1, key: receipt.key, source_job_id: source.jobId, source_generation: source.generation,
    video_id: source.videoId, video_sha256: source.videoHash, reservation_id: receipt.reservation_id,
    instruction: receipt.instruction, rough_cut_max_text_calls: receipt.rough_cut_max_text_calls, max_text_calls: receipt.max_text_calls,
  }
}

export function resumeRoughCutReceipt(source: WaitingRoughCutSource, original: DeferredRoughCut,
  maxTextCalls: number, key: string): ResumeRoughCutReceipt {
  if (original.status !== 'WAITING' || original.clip_request_id !== null || original.error_code !== null) throw new SnapshotError()
  const receipt = parseResumeRoughCutReceipt({
    version: 1, key, source_job_id: original.job_id, source_generation: original.generation,
    video_id: original.video_id, video_sha256: original.video_sha256, reservation_id: original.id,
    instruction: original.instruction, rough_cut_max_text_calls: original.max_text_calls, max_text_calls: maxTextCalls,
  }, source)
  if (!receipt) throw new SnapshotError()
  return receipt
}

export function resumeRoughCutBody(receipt: ResumeRoughCutReceipt) {
  return { max_text_calls: receipt.max_text_calls, reservation_id: receipt.reservation_id }
}

export function parseResumedRoughCutAnalysis(raw: unknown, source: AnalysisJob, receipt: ResumeRoughCutReceipt): AnalysisJob {
  if (source.id !== receipt.source_job_id || source.video_id !== receipt.video_id
    || source.generation !== receipt.source_generation || source.config?.analysis_mode !== 'topics') throw new SnapshotError()
  return parseResumedAnalysisSnapshot(raw, source, receipt.max_text_calls)
}

/** `raw` must be the initial reservation read using the same analysis submission key. */
export function verifyResumedRoughCutReservation(raw: unknown, job: AnalysisJob, receipt: ResumeRoughCutReceipt): DeferredRoughCut {
  const scope = waitingRoughCutSource(job, { id: receipt.video_id, content_hash: receipt.video_sha256 })
  if (!scope || job.id === receipt.source_job_id || job.resumed_from_job_id !== receipt.source_job_id
    || job.generation <= receipt.source_generation) throw new SnapshotError()
  const reservation = parseDeferredRoughCutList(raw, scope)
  if (!reservation || reservation.id === receipt.reservation_id || reservation.instruction !== receipt.instruction
    || reservation.max_text_calls !== receipt.rough_cut_max_text_calls) throw new SnapshotError()
  return reservation
}
