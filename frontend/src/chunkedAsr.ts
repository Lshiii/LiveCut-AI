import type { AnalysisJob } from './api'
import type { newAnalysisConfig } from './sampling'

export const CHUNKED_ASR_STRATEGY = 'fixed_15min_v1'
export const CHUNKED_ASR_MAX_SUBMISSIONS = 10
export const CHUNKED_ASR_CAPABILITY = '/api/job-capabilities/chunked-asr'
export const CHUNKED_ASR_SEGMENT_MS = 15 * 60 * 1000
export const CHUNKED_ASR_MAX_MINUTES = CHUNKED_ASR_SEGMENT_MS / 60_000 * CHUNKED_ASR_MAX_SUBMISSIONS

type AnalysisSettings = ReturnType<typeof newAnalysisConfig>
export type CloudAnalysisSettings = AnalysisSettings & { asr_strategy?: typeof CHUNKED_ASR_STRATEGY; max_asr_submissions?: typeof CHUNKED_ASR_MAX_SUBMISSIONS }

/** The player knows the video clock only. The worker may find a shorter audio track. */
export function estimateChunkedAsr(durationMs: number) {
  if (!Number.isSafeInteger(durationMs) || durationMs <= 0) return null
  const chunks = Math.ceil(durationMs / CHUNKED_ASR_SEGMENT_MS)
  return chunks > CHUNKED_ASR_MAX_SUBMISSIONS ? { overLimit: true } as const
    : { overLimit: false, chunks, replacementSlots: CHUNKED_ASR_MAX_SUBMISSIONS - chunks } as const
}

export function cloudAnalysisSettings(config: AnalysisSettings, split: boolean): CloudAnalysisSettings {
  return split ? { ...config, asr_strategy: CHUNKED_ASR_STRATEGY, max_asr_submissions: CHUNKED_ASR_MAX_SUBMISSIONS } : config
}

export function chunkedAsrReceiptKey(videoId: string, input: string): string {
  return `livecut-pending-chunked-asr:${videoId}:${input}`
}

export function supportsChunkedAsr(value: unknown): boolean {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const row = value as Record<string, unknown>
  return Object.keys(row).length === 2 && row.chunked_asr_supported === true && row.worker_protocol === 31
}

export function cloudAnalysisResponseMatches(job: AnalysisJob, videoId: string, config: CloudAnalysisSettings): boolean {
  if (job.video_id !== videoId || job.config?.asr_strategy !== config.asr_strategy) return false
  if (!config.asr_strategy) return true
  return !job.resumed_from_job_id && job.budget.max_asr_submissions === CHUNKED_ASR_MAX_SUBMISSIONS
    && job.budget.max_text_calls === config.max_text_calls
    && Object.entries(config).every(([key, value]) => job.config?.[key] === value)
}
