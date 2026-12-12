import { editSpans } from '../src/editTimeline.ts'
import { maxLocalMp4Ms } from '../src/localMp4.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { localOtio } from './demoOtio.ts'
import type { LocalOtioTimeline } from './localOtio.ts'

export function validCourseCut(parts: readonly SequencePreviewPart[], durationMs: number): boolean {
  const last = editSpans(parts).at(-1)
  return parts.length === 2 && !!last && last.end_ms <= durationMs && last.editEndMs <= maxLocalMp4Ms
}

/** A shared cut can specify four source times in milliseconds, never a video URL. */
export function readCourseCut(search: URLSearchParams, durationMs: number): SequencePreviewPart[] | null {
  const values = search.getAll('cut')
  if (values.length !== 1) return null
  const text = values[0]!
  if (text.length > 31 || !/^\d{1,7}-\d{1,7},\d{1,7}-\d{1,7}$/.test(text)) return null
  const parts = text.split(',').map(range => {
    const [start, end] = range.split('-')
    return { start_ms: Number(start), end_ms: Number(end) }
  })
  return validCourseCut(parts, durationMs) ? parts : null
}

export function courseCutOtio(timeline: LocalOtioTimeline, parts: readonly SequencePreviewPart[]): string {
  return localOtio(parts, 'CS50 Web Week 0', { ...timeline.source, includeAudio: timeline.includeAudio })
}
