import type { AnalysisJob, VideoAsset } from './api.ts'
import { CHUNKED_ASR_STRATEGY, cloudAnalysisSettings } from './chunkedAsr.ts'
import { parseDeferredRoughCutList, validDeferredRoughCut } from './deferredRoughCut.ts'
import { localWhisperResponseMatches, localWhisperSettings, type LocalWhisperReceipt } from './localWhisper.ts'
import { newAnalysisConfig } from './sampling.ts'
import { srtAnalysisResponseMatches, type SrtAnalysisReceipt } from './srtAnalysis.ts'
import { waitingRoughCutSource } from './waitingRoughCutBrief.ts'

export const ANALYSIS_WITH_ROUGH_CUT = '/api/jobs/with-rough-cut'
export const QUICK_CUT_CAPABILITY = '/api/job-capabilities/quick-cut'
export const TRANSCRIPT_INDEX = 'transcript_index_v1'

export function quickCutAvailable(value: unknown) {
  return record(value) && Object.keys(value).length === 2
    && value.topic_strategy === TRANSCRIPT_INDEX && value.worker_available === true
}

export function quickCutConfig() {
  return { ...newAnalysisConfig('none', 0), topic_strategy: TRANSCRIPT_INDEX } as const
}
type Source = Pick<VideoAsset, 'id' | 'content_hash'>
type Analysis =
  | { mode: 'asr'; config: ReturnType<typeof cloudAnalysisSettings> }
  | { mode: 'local'; config: LocalWhisperReceipt['config']; after_generation: number }
  | { mode: 'srt'; config: SrtAnalysisReceipt['config']; subtitle_sha256: string }

export type AnalysisRoughCutReceipt = {
  key: string
  video_id: string
  video_sha256: string
  analysis: Analysis
  rough_cut: { instruction: string; max_text_calls: number }
}

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const sha256 = /^[a-f0-9]{64}$/
function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}
function sameConfig(value: Record<string, unknown>, expected: Record<string, unknown>) {
  return Object.keys(value).length === Object.keys(expected).length
    && Object.entries(expected).every(([key, field]) => value[key] === field)
}

export function analysisRoughCutStorageKey(videoId: string) {
  return `livecut-analysis-with-rough-cut:${videoId}`
}

export function parseAnalysisRoughCutReceipt(value: unknown, source: Source): AnalysisRoughCutReceipt | null {
  if (!uuid.test(source.id) || !sha256.test(source.content_hash) || !record(value) || Object.keys(value).length !== 5
    || value.video_id !== source.id || value.video_sha256 !== source.content_hash
    || typeof value.key !== 'string' || !uuid.test(value.key) || !record(value.analysis) || !record(value.rough_cut)
    || Object.keys(value.rough_cut).length !== 2
    || !validDeferredRoughCut(value.rough_cut.instruction, value.rough_cut.max_text_calls)) return null
  const { key, rough_cut } = value
  const { config, mode, subtitle_sha256, after_generation } = value.analysis
  if (!record(config) || (config.visual_provider !== 'ocr' && config.visual_provider !== 'none')
    || typeof config.max_text_calls !== 'number' || !Number.isInteger(config.max_text_calls)
    || config.max_text_calls < (config.topic_strategy === TRANSCRIPT_INDEX ? 0 : 1) || config.max_text_calls > 100) return null
  let analysis: Analysis
  try {
    const base = config.topic_strategy === TRANSCRIPT_INDEX ? quickCutConfig()
      : newAnalysisConfig(config.visual_provider, config.max_text_calls, config.ocr_max_frames)
    const fields = Object.keys(value.analysis).length
    if (mode === 'asr' && fields === 2) analysis = { mode, config: cloudAnalysisSettings(base, config.asr_strategy === CHUNKED_ASR_STRATEGY) }
    else if (mode === 'srt' && fields === 3 && typeof subtitle_sha256 === 'string' && sha256.test(subtitle_sha256)) {
      analysis = { mode, config: { ...base, max_asr_submissions: 0 }, subtitle_sha256 }
    } else if (mode === 'local' && fields === 3 && typeof after_generation === 'number'
      && Number.isSafeInteger(after_generation) && after_generation >= 0) {
      analysis = { mode, config: localWhisperSettings(base), after_generation }
    } else return null
  } catch { return null }
  if (!sameConfig(config, analysis.config)) return null
  return { key, video_id: source.id, video_sha256: source.content_hash, analysis,
    rough_cut: { instruction: rough_cut.instruction as string, max_text_calls: rough_cut.max_text_calls as number } }
}

export function analysisRoughCutSubmission(receipt: AnalysisRoughCutReceipt, subtitle?: { text: string; sha256: string } | null) {
  const { analysis, video_id, rough_cut } = receipt
  if (analysis.mode === 'srt' && (!subtitle || subtitle.sha256 !== analysis.subtitle_sha256)) return null
  return { video_id, config: analysis.config, rough_cut, ...(analysis.mode === 'srt' ? { subtitle_srt: subtitle!.text } : {}) }
}

export function analysisRoughCutSnapshotMatches(job: AnalysisJob, receipt: AnalysisRoughCutReceipt) {
  const { key, video_id, video_sha256, analysis } = receipt
  if (job.config?.topic_strategy !== ('topic_strategy' in analysis.config ? analysis.config.topic_strategy : undefined)) return false
  if (analysis.mode === 'srt') return srtAnalysisResponseMatches(job, { key, video_id, video_sha256,
    config: analysis.config, subtitle_sha256: analysis.subtitle_sha256 })
  if (analysis.mode === 'local') return localWhisperResponseMatches(job, { key, video_id, video_sha256,
    config: analysis.config, after_generation: analysis.after_generation })
  return job.video_id === video_id && !job.resumed_from_job_id && job.config?.asr_strategy === analysis.config.asr_strategy
    && job.config?.transcript_source === undefined && job.config?.subtitle_sha256 === undefined
    && job.budget.max_text_calls === analysis.config.max_text_calls
    && job.budget.max_asr_submissions === (analysis.config.max_asr_submissions ?? 1)
    && Object.entries(analysis.config).every(([field, expected]) => job.config?.[field] === expected)
}

export function analysisRoughCutReservation(raw: unknown, job: AnalysisJob, source: Source, receipt: AnalysisRoughCutReceipt) {
  const scope = waitingRoughCutSource(job, source)
  const reservation = scope && source.id === receipt.video_id && source.content_hash === receipt.video_sha256
    && parseDeferredRoughCutList(raw, scope)
  if (!reservation || reservation.instruction !== receipt.rough_cut.instruction
    || reservation.max_text_calls !== receipt.rough_cut.max_text_calls) throw new Error('INVALID_ANALYSIS_ROUGH_CUT_RECEIPT')
  return reservation
}
