import type { AnalysisJob, VideoAsset } from './api.ts'
import type { BrowserDraftStore } from './browserDrafts.ts'

export interface WaitingRoughCutSource {
  jobId: string
  videoId: string
  generation: number
  videoHash: string
}

export interface WaitingRoughCutBrief extends WaitingRoughCutSource {
  version: 1
  instruction: string
}

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i
export const WAITING_ROUGH_CUT_LIMIT = 2000

export function waitingRoughCutSource(
  job: Pick<AnalysisJob, 'id' | 'video_id' | 'generation' | 'config'> | null | undefined,
  video: Pick<VideoAsset, 'id' | 'content_hash'> | null | undefined,
): WaitingRoughCutSource | null {
  if (job?.config?.analysis_mode !== 'topics' || !video || job.video_id !== video.id
    || typeof job.id !== 'string' || typeof video.id !== 'string' || typeof video.content_hash !== 'string'
    || !uuid.test(job.id) || !uuid.test(video.id) || !/^[a-f0-9]{64}$/.test(video.content_hash)
    || !Number.isSafeInteger(job.generation) || job.generation < 1) return null
  return { jobId: job.id, videoId: video.id, generation: job.generation, videoHash: video.content_hash }
}

export function waitingRoughCutText(raw: unknown, source: WaitingRoughCutSource): string | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw) || Object.keys(raw).length !== 6) return null
  const brief = raw as Partial<WaitingRoughCutBrief>
  if (brief.version !== 1 || brief.jobId !== source.jobId || brief.videoId !== source.videoId
    || brief.generation !== source.generation || brief.videoHash !== source.videoHash
    || typeof brief.instruction !== 'string' || brief.instruction.length > WAITING_ROUGH_CUT_LIMIT
    || (brief.instruction.length !== 0 && !brief.instruction.trim())) return null
  return brief.instruction
}

export function latestWaitingRoughCutBrief(store: BrowserDraftStore, source: WaitingRoughCutSource): string {
  for (const entry of store.list('rough-cut-brief', source.jobId).entries) {
    const instruction = waitingRoughCutText(entry.data, source)
    // An explicit clear also has a saved version, so an older brief cannot reappear after refresh.
    if (instruction !== null) return instruction
  }
  return ''
}
