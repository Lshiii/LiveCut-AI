import type { AnalysisJob } from './api.ts'
import { newAnalysisConfig } from './sampling.ts'
import { webVttToSrt, WebVttError } from './webVtt.ts'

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
  if (!/\.(?:srt|vtt)$/i.test(file.name)) throw new Error('请选择 .srt 或 .vtt 字幕文件。')
  if (file.size === 0 || file.size > MAX_ANALYSIS_SRT_BYTES) throw new Error('请选择非空且不超过 1 MiB 的字幕文件。')
  const bytes = await file.arrayBuffer()
  let text: string
  try {
    // Preserve a BOM in the wire string so the server hashes the original UTF-8 bytes.
    text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes)
  } catch { throw new Error('字幕文件须为 UTF-8 编码。') }
  if (!text.trim()) throw new Error('字幕文件没有内容。')
  const isVtt = /\.vtt$/i.test(file.name)
  if (isVtt) {
    try { text = webVttToSrt(text, { maxCues: 10_000, nonOverlapping: true }) }
    catch (error) {
      if (!(error instanceof WebVttError)) throw error
      const cue = error.block ? `第 ${error.block} 条字幕` : '这份字幕'
      throw new Error({
        VTT_TOO_LARGE: '转换后的字幕文件不能超过 1 MiB。',
        VTT_EMPTY: 'WebVTT 文件没有字幕条目。',
        VTT_TOO_MANY_CUES: '分析最多支持 10,000 条字幕。',
        VTT_INVALID_CUE: `${cue}的时间码或内容格式不受支持，请检查 WebVTT 文件。`,
        VTT_OVERLAP: `${cue}与前一条重叠或顺序有误。用于分析的字幕需按时间顺序排列，且各条互不重叠。`,
      }[error.code])
    }
  }
  // Bind receipts to the exact SRT bytes sent to the existing API in either case.
  const hash = await crypto.subtle.digest('SHA-256', isVtt ? new TextEncoder().encode(text) : bytes)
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
