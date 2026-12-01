import type { AnalysisJob } from './api.ts'
import { newAnalysisConfig } from './sampling.ts'

export const SRT_TRANSCRIPT_SOURCE = 'uploaded_srt_v1'
export const SRT_ASR_MODEL = 'uploaded-srt-v1'
export const MAX_ANALYSIS_SRT_BYTES = 1024 * 1024
export type AnalysisSrt = { name: string; text: string; sha256: string }
export type SrtAnalysisSettings = ReturnType<typeof newAnalysisConfig> & { max_asr_submissions: 0 }
type Source = { id: string; content_hash: string }
export interface SrtAnalysisReceipt {
  key: string
  video_id: string
  video_sha256: string
  subtitle_sha256: string
  config: SrtAnalysisSettings
}

const UUID = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const SHA256 = /^[a-f0-9]{64}$/
const row = (value: unknown): value is Record<string, unknown> => value !== null && typeof value === 'object' && !Array.isArray(value)
const matches = (value: unknown, pattern: RegExp): value is string => typeof value === 'string' && pattern.test(value)
export function srtAnalysisStorageKey(videoId: string): string { return `livecut-srt-analysis-${videoId}` }
export function supportsSrtAnalysis(value: unknown): boolean {
  return row(value) && Object.keys(value).length === 2 && Object.hasOwn(value, 'srt_transcript_supported')
    && Object.hasOwn(value, 'worker_protocol') && value.srt_transcript_supported === true && value.worker_protocol === 12
}

export async function readAnalysisSrt(file: File): Promise<AnalysisSrt> {
  if (!/\.srt$/i.test(file.name)) throw new Error('请选择 .srt 字幕文件。')
  if (file.size === 0 || file.size > MAX_ANALYSIS_SRT_BYTES) throw new Error('请选择非空且不超过 1 MiB 的 SRT 文件。')
  const bytes = await file.arrayBuffer()
  let text: string
  try {
    // Preserve a BOM in the wire string so the server hashes the original UTF-8 bytes.
    text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
  } catch { throw new Error('字幕文件须为 UTF-8 编码。') }
  if (!text.trim()) throw new Error('字幕文件没有内容。')
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  const sha256 = [...new Uint8Array(hash)].map(value => value.toString(16).padStart(2, '0')).join('')
  return { name: file.name, text, sha256 }
}

export function parseSrtAnalysisReceipt(value: unknown, source: Source): SrtAnalysisReceipt | null {
  if (!row(value) || Object.keys(value).length !== 5 || !matches(value.key, UUID) || value.video_id !== source.id
    || !matches(value.video_id, UUID) || value.video_sha256 !== source.content_hash || !matches(value.video_sha256, SHA256)
    || !matches(value.subtitle_sha256, SHA256) || !row(value.config)) return null
  const config = value.config, maxCalls = config.max_text_calls
  if ((config.visual_provider !== 'ocr' && config.visual_provider !== 'none') || config.analysis_mode !== 'topics'
    || config.ocr_sampling !== 'uniform' || config.max_asr_submissions !== 0
    || typeof maxCalls !== 'number' || !Number.isInteger(maxCalls) || maxCalls < 1 || maxCalls > 100
    || (config.visual_provider === 'ocr' && !Object.hasOwn(config, 'ocr_max_frames'))) return null
  let normalized: SrtAnalysisSettings
  try { normalized = { ...newAnalysisConfig(config.visual_provider, maxCalls, config.ocr_max_frames), max_asr_submissions: 0 } }
  catch { return null }
  if (Object.keys(config).length !== Object.keys(normalized).length
    || Object.entries(normalized).some(([key, field]) => config[key] !== field)) return null
  return { key: value.key, video_id: value.video_id, video_sha256: value.video_sha256, subtitle_sha256: value.subtitle_sha256, config: normalized }
}

export function srtAnalysisResponseMatches(job: AnalysisJob, receipt: SrtAnalysisReceipt): boolean {
  return job.video_id === receipt.video_id && !job.resumed_from_job_id && job.config?.transcript_source === SRT_TRANSCRIPT_SOURCE
    && job.config.subtitle_sha256 === receipt.subtitle_sha256 && job.config.asr_model === SRT_ASR_MODEL
    && job.budget.max_text_calls === receipt.config.max_text_calls && job.budget.max_asr_submissions === 0 && job.budget.asr_calls_reserved === 0
    && Object.entries(receipt.config).every(([key, value]) => job.config?.[key] === value)
}
