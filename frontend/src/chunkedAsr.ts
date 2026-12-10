import type { AnalysisJob } from './api'
import type { newAnalysisConfig } from './sampling'

export const CHUNKED_ASR_STRATEGY = 'fixed_15min_v1'
export const CHUNKED_ASR_MAX_SUBMISSIONS = 10
export const CHUNKED_ASR_CAPABILITY = '/api/job-capabilities/chunked-asr'

type AnalysisSettings = ReturnType<typeof newAnalysisConfig>
export type CloudAnalysisSettings = AnalysisSettings & { asr_strategy?: typeof CHUNKED_ASR_STRATEGY; max_asr_submissions?: typeof CHUNKED_ASR_MAX_SUBMISSIONS }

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
