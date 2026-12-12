import { editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'

export type LocalCue = { id: number; start_ms: number; end_ms: number; text: string }

/** Allow for media clocks that truncate by one microsecond after an exact seek. */
export function localCaptionTimeMs(seconds: number): number {
  return Math.floor(seconds * 1000 + 0.0011)
}

type SrtErrorCode = 'SRT_TOO_LARGE' | 'SRT_EMPTY' | 'SRT_TOO_MANY_CUES' | 'SRT_INVALID_CUE'

export const maxSrtBytes = 1024 * 1024
export const maxSrtCues = 10_000
// Source captions and editable intervals are independent. Contiguous cues
// collapse into one interval, but individual subtitle identities stay intact.
export const maxLocalCutRanges = 3000

/** Source cues are ordered by start time, but overlapping cues may end in any order.
 * Index once on import or correction instead of scanning all lines for every video frame.
 */
export function indexLocalCaptions(cues: readonly LocalCue[]) {
  let end = 0
  const ends = cues.map(cue => (end = Math.max(end, cue.end_ms)))
  return (at: number) => {
    let first = 0, stop = ends.length
    while (first < stop) {
      const mid = first + Math.floor((stop - first) / 2)
      if (ends[mid]! <= at) first = mid + 1
      else stop = mid
    }
    const active: LocalCue[] = []
    for (let index = first; index < cues.length && cues[index]!.start_ms <= at; index++) {
      const cue = cues[index]!
      if (at < cue.end_ms) active.push(cue)
    }
    return active
  }
}

export class LocalSrtError extends Error {
  readonly code: SrtErrorCode
  readonly block?: number

  constructor(code: SrtErrorCode, message: string, block?: number) {
    super(message)
    this.name = 'LocalSrtError'
    this.code = code
    this.block = block
  }
}

const timestamp = String.raw`\d{2,}:[0-5]\d:[0-5]\d[,.]\d{3}`
const coordinates = String.raw`X1:-?\d+[ \t]+X2:-?\d+[ \t]+Y1:-?\d+[ \t]+Y2:-?\d+`
const timing = new RegExp(String.raw`^(?:\d+[ \t]+)?(${timestamp})[ \t]*-->[ \t]*(${timestamp})(?:[ \t]+${coordinates})?$`)

function timeMs(value: string): number {
  const [hours, minutes, seconds, millis] = value.split(/[:.,]/).map(Number)
  return ((hours! * 60 + minutes!) * 60 + seconds!) * 1000 + millis!
}

function invalidCue(block: number): never {
  throw new LocalSrtError('SRT_INVALID_CUE',
    `Check subtitle block ${block}. Use valid start and end timestamps, subtitle text, and a blank line between blocks.`, block)
}

/** Parse decoded subtitle text. IDs identify file blocks, independent of optional counters. */
export function parseLocalSrt(text: string): LocalCue[] {
  if (text.length > maxSrtBytes || new TextEncoder().encode(text).length > maxSrtBytes) {
    throw new LocalSrtError('SRT_TOO_LARGE', 'Choose a UTF-8 SRT file up to 1 MiB.')
  }
  const normalized = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n').trim()
  if (!normalized) throw new LocalSrtError('SRT_EMPTY', 'Choose an SRT file with at least one subtitle.')
  const blocks = normalized.split(/\n(?:[ \t]*\n)+/, maxSrtCues + 1)
  if (blocks.length > maxSrtCues) {
    throw new LocalSrtError('SRT_TOO_MANY_CUES', `Choose an SRT file with at most ${maxSrtCues} subtitles.`)
  }
  return blocks.map((block, index) => {
    const id = index + 1
    const lines = block.split('\n')
    const timeLine = /^\d+$/.test(lines[0]!.trim()) ? 1 : 0
    const range = timing.exec(lines[timeLine]?.trim() ?? '')
    if (!range) invalidCue(id)
    const start = timeMs(range[1]!), end = timeMs(range[2]!)
    const payload = lines.slice(timeLine + 1)
    const text = payload.join('\n').trim()
    if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || end <= start || !text
        || payload.some(line => timing.test(line.trim()))) invalidCue(id)
    return { id, start_ms: start, end_ms: end, text }
  }).sort((left, right) => left.start_ms - right.start_ms || left.id - right.id)
}

function selectedCues(cues: readonly LocalCue[], kept: ReadonlySet<number>, durationMs: number): LocalCue[] {
  if (!Number.isSafeInteger(durationMs) || durationMs <= 0) return []
  return cues
    .filter(cue => kept.has(cue.id) && Number.isSafeInteger(cue.start_ms) && Number.isSafeInteger(cue.end_ms))
    .map(cue => ({ ...cue, start_ms: Math.max(0, cue.start_ms), end_ms: Math.min(durationMs, cue.end_ms) }))
    .filter(cue => cue.start_ms < cue.end_ms)
    .sort((left, right) => left.start_ms - right.start_ms || left.id - right.id)
}

/** Merge validated source ranges in chronological order without modifying the selected entries. */
export function mergeSortedCutRanges(selected: readonly SequencePreviewPart[]): SequencePreviewPart[] {
  const parts: SequencePreviewPart[] = []
  for (const { start_ms, end_ms } of selected) {
    const last = parts.at(-1)
    if (last && start_ms <= last.end_ms) last.end_ms = Math.max(last.end_ms, end_ms)
    else parts.push({ start_ms, end_ms })
  }
  return parts
}

/** The editor plays selected subtitle intervals as their union on the original media clock. */
export function localCutParts(cues: readonly LocalCue[], kept: ReadonlySet<number>, durationMs: number): SequencePreviewPart[] {
  return mergeSortedCutRanges(selectedCues(cues, kept, durationMs))
}

function srtTimestamp(ms: number): string {
  const millis = ms % 1000
  const seconds = (ms - millis) / 1000
  const clock = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map(unit => String(unit).padStart(2, '0')).join(':')
  return clock + ',' + String(millis).padStart(3, '0')
}

export function srtBlock(index: number, start: number, end: number, text: string): string {
  return `${index}\n${srtTimestamp(start)} --> ${srtTimestamp(end)}\n${text}\n\n`
}

/** Retain individual subtitle cues on the same gapless timeline used by playback. */
export function localCutSrt(cues: readonly LocalCue[], kept: ReadonlySet<number>, durationMs: number): string {
  const selected = selectedCues(cues, kept, durationMs)
  const spans = editSpans(mergeSortedCutRanges(selected))
  const blocks: string[] = []
  let spanIndex = 0
  for (const cue of selected) {
    if (!cue.text.trim()) continue
    // Every cue lies inside one of the merged spans. Both lists are in source order.
    while (cue.start_ms >= spans[spanIndex]!.end_ms) spanIndex++
    const span = spans[spanIndex]!
    const start = span.editStartMs + (cue.start_ms - span.start_ms)
    const end = span.editStartMs + (cue.end_ms - span.start_ms)
    blocks.push(srtBlock(blocks.length + 1, start, end, cue.text))
  }
  return blocks.join('')
}

/** Clip attached subtitles at every retained source interval and move them onto the edit clock. */
export function localSrtForParts(cues: readonly LocalCue[], parts: readonly SequencePreviewPart[]): string {
  const spans = editSpans(parts)
  if (!spans.length) return ''
  const ordered = cues.filter(cue => Number.isSafeInteger(cue.start_ms) && Number.isSafeInteger(cue.end_ms)
    && cue.start_ms < cue.end_ms && cue.text.trim())
    .sort((left, right) => left.start_ms - right.start_ms || left.id - right.id)
  const active = new Set<LocalCue>() // Insertion order preserves source order for clipped cues sharing a start.
  const blocks: string[] = []
  let nextCue = 0
  for (const span of spans) {
    for (const cue of active) if (cue.end_ms <= span.start_ms) active.delete(cue)
    while (nextCue < ordered.length && ordered[nextCue]!.start_ms < span.end_ms) {
      const cue = ordered[nextCue++]!
      if (cue.end_ms > span.start_ms) active.add(cue)
    }
    for (const cue of active) {
      const start = span.editStartMs + (Math.max(cue.start_ms, span.start_ms) - span.start_ms)
      const end = span.editStartMs + (Math.min(cue.end_ms, span.end_ms) - span.start_ms)
      blocks.push(srtBlock(blocks.length + 1, start, end, cue.text))
    }
  }
  return blocks.join('')
}
