import { WAITING_ROUGH_CUT_LIMIT, type WaitingRoughCutSource } from './waitingRoughCutBrief.ts'

export const DEFERRED_ROUGH_CUT_MIN_CALLS = 2
export const DEFERRED_ROUGH_CUT_MAX_CALLS = 24

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const statuses = ['WAITING', 'SUBMITTED', 'CANCELLED', 'FAILED'] as const
type Status = typeof statuses[number]

type SourceFields = Pick<DeferredRoughCut, 'video_id' | 'video_sha256' | 'generation'>
export type DeferredRoughCutInput = SourceFields & { instruction: string; max_text_calls: number }
export type DeferredRoughCutReceipt = { key: string; input: DeferredRoughCutInput }
export interface DeferredRoughCut {
  id: string; job_id: string; video_id: string; video_sha256: string; generation: number
  instruction: string; max_text_calls: number; status: Status; clip_request_id: string | null; error_code: string | null
}

export type AssetRoughCut = {
  request: DeferredRoughCut
  analysisStatus: 'QUEUED' | 'RUNNING' | 'REVIEW_READY' | 'FAILED' | 'CANCELLED'
}

function record(value: unknown): value is Record<string, unknown> {
  return !!value && typeof value === 'object' && !Array.isArray(value)
}

function bound(value: Record<string, unknown>, source: WaitingRoughCutSource) {
  return value.video_id === source.videoId && value.video_sha256 === source.videoHash && value.generation === source.generation
}

export function validDeferredRoughCut(instruction: unknown, budget: unknown) {
  return typeof instruction === 'string' && !!instruction.trim() && instruction.length <= WAITING_ROUGH_CUT_LIMIT
    && typeof budget === 'number' && Number.isInteger(budget)
    && budget >= DEFERRED_ROUGH_CUT_MIN_CALLS && budget <= DEFERRED_ROUGH_CUT_MAX_CALLS
}

export function deferredRoughCutInput(instruction: string, budget: number, source: WaitingRoughCutSource): DeferredRoughCutInput {
  if (!validDeferredRoughCut(instruction, budget)) throw new Error('INVALID_DEFERRED_ROUGH_CUT')
  return { instruction, max_text_calls: budget, video_id: source.videoId, video_sha256: source.videoHash, generation: source.generation }
}

export function parseDeferredRoughCutReceipt(value: unknown, source: WaitingRoughCutSource): DeferredRoughCutReceipt | null {
  if (!record(value) || Object.keys(value).length !== 2 || typeof value.key !== 'string' || !uuid.test(value.key)
    || !record(value.input) || Object.keys(value.input).length !== 5 || !bound(value.input, source)
    || !validDeferredRoughCut(value.input.instruction, value.input.max_text_calls)) return null
  return { key: value.key, input: deferredRoughCutInput(value.input.instruction as string, value.input.max_text_calls as number, source) }
}

export function parseDeferredRoughCut(value: unknown, source: WaitingRoughCutSource): DeferredRoughCut {
  if (!record(value) || !bound(value, source) || value.job_id !== source.jobId || typeof value.id !== 'string' || !uuid.test(value.id)
    || !statuses.includes(value.status as Status) || !validDeferredRoughCut(value.instruction, value.max_text_calls)
    || !(value.status === 'SUBMITTED' ? typeof value.clip_request_id === 'string' && uuid.test(value.clip_request_id)
      : value.clip_request_id === null)
    || !(value.status === 'FAILED' ? typeof value.error_code === 'string' && /^[A-Z][A-Z0-9_]{0,79}$/.test(value.error_code)
      : value.error_code === null)) throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
  const { id, job_id, video_id, video_sha256, generation, instruction, max_text_calls, status, clip_request_id, error_code } = value
  return { id, job_id, video_id, video_sha256, generation, instruction, max_text_calls, status, clip_request_id, error_code } as DeferredRoughCut
}

export function parseDeferredRoughCutList(value: unknown, source: WaitingRoughCutSource): DeferredRoughCut | null {
  if (!record(value) || !Object.hasOwn(value, 'request')) throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
  return value.request === null ? null : parseDeferredRoughCut(value.request, source)
}

export function parseAssetRoughCut(value: unknown, source: Pick<WaitingRoughCutSource, 'videoId' | 'videoHash'>): AssetRoughCut | null {
  if (!record(value)) throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
  if (value.request === null && value.analysis_status === null) return null
  const status = value.analysis_status
  const request = value.request
  if (status !== 'QUEUED' && status !== 'RUNNING' && status !== 'REVIEW_READY' && status !== 'FAILED' && status !== 'CANCELLED'
    || !record(request) || typeof request.job_id !== 'string' || !uuid.test(request.job_id)
    || typeof request.generation !== 'number' || !Number.isSafeInteger(request.generation) || request.generation < 1) {
    throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
  }
  const verified = parseDeferredRoughCut(request, { ...source, jobId: request.job_id, generation: request.generation })
  if (verified.status === 'CANCELLED') throw new Error('INVALID_DEFERRED_ROUGH_CUT_RESPONSE')
  return { request: verified, analysisStatus: status }
}
