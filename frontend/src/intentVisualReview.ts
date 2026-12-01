import { parseAgentVisualFrames, visualFrameId, visualFrameInRange, type AgentVisualFrame } from './agentVisualEvidence.ts'
import { manualReviewCanonical } from './intentManualReview.ts'

type Candidate = { start_ms: number; end_ms: number }
export const MAX_VISUAL_REVIEW_MS = 15_000
type IntentVisualObservation = {
  status: 'SUPPORTED' | 'MISMATCH' | 'INSUFFICIENT' | 'UNAVAILABLE'; question: string; summary: string;
  candidate: Candidate; frames: AgentVisualFrame[]
}
export type IntentVisualReview =
  | { status: 'SKIPPED'; question: null; summary: null; candidate: null; frames: AgentVisualFrame[] }
  | IntentVisualObservation
export interface IntentVisualComparison {
  primary: IntentVisualObservation
  alternative: IntentVisualObservation
  selected: 'PRIMARY' | 'ALTERNATIVE'
}

function exact(value: unknown, keys: string[]): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key))
}
function integer(value: unknown): value is number { return Number.isSafeInteger(value) }
function text(value: unknown, maximum: number): value is string {
  return typeof value === 'string' && !!value.trim() && value.length <= maximum
}
function invalid(): never { throw new Error('INVALID_CLIP_VISUAL_REVIEW') }

export function parseIntentVisualReview(raw: unknown, duration: number, firstFrameNumber: 1 | 3 = 1): IntentVisualReview {
  if (!exact(raw, ['status', 'question', 'summary', 'candidate', 'frames']) || !Array.isArray(raw.frames)) invalid()
  if (raw.status === 'SKIPPED') {
    if (raw.question !== null || raw.summary !== null || raw.candidate !== null || raw.frames.length) invalid()
    return { status: raw.status, question: null, summary: null, candidate: null, frames: [] }
  }
  if (raw.status !== 'SUPPORTED' && raw.status !== 'MISMATCH' && raw.status !== 'INSUFFICIENT' && raw.status !== 'UNAVAILABLE') invalid()
  if (!text(raw.question, 300) || !text(raw.summary, 400) || !exact(raw.candidate, ['start_ms', 'end_ms'])) invalid()
  const { start_ms, end_ms } = raw.candidate
  if (!integer(start_ms) || !integer(end_ms) || start_ms < 0 || end_ms <= start_ms || end_ms > duration || end_ms - start_ms > MAX_VISUAL_REVIEW_MS) invalid()
  if (raw.status === 'UNAVAILABLE' ? raw.frames.length !== 0 : raw.frames.length < 2 || raw.frames.length > 4) invalid()
  const frames = parseAgentVisualFrames(raw.frames, duration, firstFrameNumber)
  let previousRequested = -1, previousNumerator = -1n, previousDenominator = 1n
  for (const frame of frames) {
    const [num, den] = frame.source_time_base.split('/').map(value => BigInt(value)) as [bigint, bigint]
    const numerator = BigInt(frame.source_pts) * num
    if (frame.requested_ms < start_ms || frame.requested_ms <= previousRequested || !visualFrameInRange(frame, start_ms, end_ms)
      || numerator * previousDenominator <= previousNumerator * den) invalid()
    previousRequested = frame.requested_ms; previousNumerator = numerator; previousDenominator = den
  }
  return { status: raw.status, question: raw.question, summary: raw.summary, candidate: { start_ms, end_ms }, frames }
}

export function parseIntentVisualComparison(raw: unknown, review: unknown, duration: number): IntentVisualComparison {
  if (!exact(raw, ['primary', 'alternative', 'selected'])) invalid()
  const primary = parseIntentVisualReview(raw.primary, duration)
  const alternative = parseIntentVisualReview(raw.alternative, duration, 3)
  if (primary.status === 'SKIPPED' || alternative.status === 'SKIPPED' || primary.question !== alternative.question
    || (primary.candidate.start_ms < alternative.candidate.end_ms && alternative.candidate.start_ms < primary.candidate.end_ms)
    || (primary.status === 'UNAVAILABLE') !== (alternative.status === 'UNAVAILABLE')
    || (primary.status !== 'UNAVAILABLE' && (primary.frames.length !== 2 || alternative.frames.length !== 2))) invalid()
  const selected = primary.status !== 'SUPPORTED' && alternative.status === 'SUPPORTED' ? 'ALTERNATIVE' : 'PRIMARY'
  if (raw.selected !== selected || manualReviewCanonical(review) !== manualReviewCanonical(selected === 'ALTERNATIVE' ? alternative : primary)) invalid()
  return { primary, alternative, selected }
}

export function clipVisualFrameUrl(requestId: string, frameId: string): string {
  if (!/^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/i.test(requestId) || !visualFrameId(frameId)) invalid()
  return `/api/clip-requests/${requestId}/visual-frames/${frameId}`
}
