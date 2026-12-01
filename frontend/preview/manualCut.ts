import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { mergeSortedCutRanges } from './localCut.ts'

export interface ManualCutEntry extends SequencePreviewPart { id: number }

type ManualCutIssue = 'missing' | 'invalid' | 'reversed' | 'outOfDuration'
type ManualCutRange = { part: SequencePreviewPart; issue: null } | { part: null; issue: ManualCutIssue }

export function manualCutRange(startMs: number | null, endMs: number | null, durationMs: number): ManualCutRange {
  if (startMs === null || endMs === null) return { part: null, issue: 'missing' }
  if (!Number.isSafeInteger(startMs) || !Number.isSafeInteger(endMs)
    || !Number.isSafeInteger(durationMs) || durationMs <= 0) return { part: null, issue: 'invalid' }
  if (Math.min(startMs, endMs) < 0 || Math.max(startMs, endMs) > durationMs) return { part: null, issue: 'outOfDuration' }
  if (startMs >= endMs) return { part: null, issue: 'reversed' }
  return { part: { start_ms: startMs, end_ms: endMs }, issue: null }
}

/** Keep the user's entries independent; only playback and export consume their chronological union. */
export function manualCutParts(ranges: readonly SequencePreviewPart[], durationMs: number): SequencePreviewPart[] {
  const bounds: SequencePreviewPart[] = []
  for (const { start_ms, end_ms } of ranges) {
    const { part } = manualCutRange(start_ms, end_ms, durationMs)
    if (!part) return []
    bounds.push(part)
  }
  return mergeSortedCutRanges(bounds.sort((left, right) => left.start_ms - right.start_ms))
}
