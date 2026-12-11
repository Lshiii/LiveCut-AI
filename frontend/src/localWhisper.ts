import type { AnalysisJob, VideoAsset } from './api'
import type { newAnalysisConfig } from './sampling'

export const LOCAL_WHISPER_CAPABILITY = '/api/job-capabilities/local-whisper'
export const LOCAL_WHISPER_STRATEGY = 'local_whisper_v1'
export const LOCAL_WHISPER_ASR_MODEL = 'whisper.cpp'
export const LOCAL_WHISPER_PROTOCOL = 32
export const LOCAL_WHISPER_MAX_CHUNKS = 10

export type LocalWhisperSource = Pick<VideoAsset, 'id' | 'content_hash'>
export type LocalWhisperSettings = ReturnType<typeof newAnalysisConfig> & {
  asr_strategy: typeof LOCAL_WHISPER_STRATEGY
  max_asr_submissions: 0
}
export interface LocalWhisperReceipt {
  key: string
  video_id: string
  video_sha256: string
  after_generation: number
  config: LocalWhisperSettings
}

const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
const sha256 = /^[0-9a-f]{64}$/
const row = (value: unknown): value is Record<string, unknown> => !!value && typeof value === 'object' && !Array.isArray(value)
function boundedInteger(value: unknown, min: number, max: number): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= min && value <= max
}

export function parseLocalWhisperCapability(value: unknown): { workerAvailable: boolean } | null {
  if (!row(value) || Object.keys(value).length !== 3 || value.local_whisper_supported !== true
    || value.worker_protocol !== LOCAL_WHISPER_PROTOCOL || typeof value.worker_available !== 'boolean') return null
  return { workerAvailable: value.worker_available }
}

export function localWhisperSettings(config: ReturnType<typeof newAnalysisConfig>): LocalWhisperSettings {
  return { ...config, asr_strategy: LOCAL_WHISPER_STRATEGY, max_asr_submissions: 0 }
}

export function localWhisperStorageKey(videoId: string): string {
  return `livecut-pending-local-whisper:${videoId}`
}

export function parseLocalWhisperReceipt(value: unknown, video: LocalWhisperSource): LocalWhisperReceipt | null {
  if (!uuid.test(video.id) || !sha256.test(video.content_hash) || !row(value) || Object.keys(value).length !== 5
    || value.video_id !== video.id || value.video_sha256 !== video.content_hash
    || typeof value.key !== 'string' || !uuid.test(value.key)
    || !boundedInteger(value.after_generation, 0, Number.MAX_SAFE_INTEGER)) return null
  const config = value.config
  if (!row(config) || config.analysis_mode !== 'topics' || config.ocr_sampling !== 'uniform'
    || config.asr_strategy !== LOCAL_WHISPER_STRATEGY || config.max_asr_submissions !== 0
    || !boundedInteger(config.max_text_calls, 1, 100)) return null
  const { visual_provider } = config
  if (visual_provider === 'ocr') {
    if (Object.keys(config).length !== 7 || !boundedInteger(config.ocr_max_frames, 1, 120)) return null
  } else if (visual_provider !== 'none' || Object.keys(config).length !== 6 || 'ocr_max_frames' in config) return null
  const settings = localWhisperSettings({ analysis_mode: 'topics', visual_provider, ocr_sampling: 'uniform',
    max_text_calls: config.max_text_calls, ...(visual_provider === 'ocr' && { ocr_max_frames: config.ocr_max_frames as number }) })
  if (Object.keys(settings).some(key => !Object.hasOwn(config, key))) return null
  return { key: value.key, video_id: video.id, video_sha256: video.content_hash, after_generation: value.after_generation, config: settings }
}

export function localWhisperResponseMatches(job: AnalysisJob, receipt: LocalWhisperReceipt): boolean {
  const config = job.config
  return job.video_id === receipt.video_id && job.generation > receipt.after_generation && !job.resumed_from_job_id
    && config?.asr_model === LOCAL_WHISPER_ASR_MODEL && config.transcript_source === undefined && config.subtitle_sha256 === undefined
    && job.budget.asr_calls_reserved === 0 && job.budget.max_asr_submissions === 0
    && job.budget.max_text_calls === receipt.config.max_text_calls
    && Object.entries(receipt.config).every(([key, value]) => config[key] === value)
}
