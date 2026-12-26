import { editJoins, editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { validCourseCut } from './cs50Cut.ts'

type Parts = readonly SequencePreviewPart[]
export interface CourseJoin {
  base: Parts
  index: number
  at: number
  added: number
  total: number
  over: number
  canApply: boolean
  current: Parts
  restored: Parts
  next: Parts
}

export type JoinPlayback = { join: CourseJoin; restored: boolean }

// The two cuts may use different transcripts. Compare the exact omitted source
// range, including partial captions and pauses, without guessing sentence IDs.
export function courseJoins(parts: Parts, duration: number, limit: number | null) {
  const result = new Map<number, CourseJoin>()
  if (!validCourseCut(parts, duration)) return result
  const length = editSpans(parts).at(-1)!.editEndMs
  for (const [left, row] of editJoins(parts, 3000).entries()) {
    const added = row.to_ms - row.from_ms
    if (added <= 0 || added > 30_000) continue
    const index = left + 1
    // Keep the whole restored span continuous for playback and export. A
    // second seek at the same timestamp can cause an audible gap on the CDN.
    const merged = { start_ms: parts[left]!.start_ms, end_ms: parts[index]!.end_ms }
    const next = [...parts.slice(0, left), merged, ...parts.slice(index + 1)]
    const total = length + added
    result.set(index, {
      base: parts, index, at: row.at_ms, added, total, over: limit ? Math.max(0, total - limit) : 0,
      canApply: validCourseCut(next, duration), current: row.audition,
      restored: [{ start_ms: row.audition[0].start_ms, end_ms: row.audition[1].end_ms }], next,
    })
  }
  return result
}
