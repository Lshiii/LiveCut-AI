import type { SequencePreviewPart } from '../src/sequencePreview.ts'

export type LocalCue = { id: number; start_ms: number; end_ms: number; text: string }
type SrtErrorCode = 'SRT_TOO_LARGE' | 'SRT_EMPTY' | 'SRT_TOO_MANY_CUES' | 'SRT_INVALID_CUE'

export const maxSrtBytes = 1024 * 1024
export const maxSrtCues = 3000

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

/** The editor plays selected subtitle intervals as their union on the original media clock. */
export function localCutParts(cues: readonly LocalCue[], kept: ReadonlySet<number>, durationMs: number): SequencePreviewPart[] {
  if (!Number.isSafeInteger(durationMs) || durationMs <= 0) return []

  const selected = cues
    .filter(cue => kept.has(cue.id) && Number.isSafeInteger(cue.start_ms) && Number.isSafeInteger(cue.end_ms))
    .map(cue => ({ start_ms: Math.max(0, cue.start_ms), end_ms: Math.min(durationMs, cue.end_ms) }))
    .filter(part => part.start_ms < part.end_ms)
    .sort((left, right) => left.start_ms - right.start_ms)

  const parts: SequencePreviewPart[] = []
  for (const part of selected) {
    const last = parts.at(-1)
    if (last && part.start_ms <= last.end_ms) last.end_ms = Math.max(last.end_ms, part.end_ms)
    else parts.push(part)
  }
  return parts
}
