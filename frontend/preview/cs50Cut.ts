import { editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { localOtio } from './demoOtio.ts'
import type { LocalOtioTimeline } from './localOtio.ts'
import { srtBlock, type LocalCue } from './localCut.ts'

export const maxCourseParts = 12
// The official source is remote and has a separate transfer budget.
const maxCourseMs = 180_000

// A link can point into the applied edit. It never alters its boundaries.
export function readCourseMoment(search: URLSearchParams, totalMs: number): number | null {
  const values = search.getAll('at')
  if (values.length !== 1 || !/^(0|[1-9]\d{0,5})$/.test(values[0]!)) return null
  const at = Number(values[0])
  return at < totalMs ? at : null
}

export function courseTranscript(cues: readonly LocalCue[], parts: readonly SequencePreviewPart[]) {
  return editSpans(parts).map(span => ({
    ...span,
    lines: cues.filter(c => c.start_ms < span.end_ms && c.end_ms > span.start_ms).map(c => {
      const start = Math.max(c.start_ms, span.start_ms)
      const end = Math.min(c.end_ms, span.end_ms)
      // A brief overlap with a long neighboring caption can display words
      // entirely outside the edit. Never discard a whole, short utterance.
      const edge = end - start < 250 && (end - start) * 4 <= c.end_ms - c.start_ms
      return {
        id: c.id, text: c.text, sourceMs: start, partial: start !== c.start_ms || end !== c.end_ms, edge,
        editMs: span.editStartMs + (start - span.start_ms), untilMs: span.editStartMs + (end - span.start_ms),
      }
    }),
  }))
}

export function courseCaptions(groups: ReturnType<typeof courseTranscript>, includeEdges: boolean) {
  // Keep the source transcript available for inspection. The player, the
  // buffering hint and both SRT download buttons use the same edit clock.
  const lines = groups.flatMap(group => group.lines)
  const edges = lines.filter(line => line.edge).length
  const shown = includeEdges ? lines : lines.filter(line => !line.edge)
  const srt = shown.map((line, i) => srtBlock(i + 1, line.editMs, line.untilMs, line.text)).join('')
  return { edges, shown, srt }
}

export function validCourseCut(parts: readonly SequencePreviewPart[], durationMs: number): boolean {
  if (!parts.length || parts.length > maxCourseParts) return false
  const last = editSpans(parts).at(-1)
  return !!last && last.end_ms <= durationMs && last.editEndMs <= maxCourseMs
}

/** A shared cut can specify source intervals in milliseconds, never a video URL. */
export function readCourseCut(search: URLSearchParams, durationMs: number): SequencePreviewPart[] | null {
  const values = search.getAll('cut')
  if (values.length !== 1) return null
  const text = values[0]!
  if (text.length >= 16 * maxCourseParts) return null
  const intervals = text.split(',')
  if (intervals.length > maxCourseParts || intervals.some(range => !/^\d{1,7}-\d{1,7}$/.test(range))) return null
  const parts = intervals.map(range => {
    const [start, end] = range.split('-')
    return { start_ms: Number(start), end_ms: Number(end) }
  })
  return validCourseCut(parts, durationMs) ? parts : null
}

export function courseCutOtio(timeline: LocalOtioTimeline, parts: readonly SequencePreviewPart[]): string {
  return localOtio(parts, 'CS50 Web Week 0', { ...timeline.source, includeAudio: timeline.includeAudio })
}
