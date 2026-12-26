import { MAX_DRAFT_DOWNLOAD_BYTES } from '../src/browserDrafts.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { maxLocalCutRanges, maxSrtCues, parseLocalSrt, type LocalCue } from './localCut.ts'
import { localVideoMime } from '../src/localVideo.ts'
import { manualCutRange } from './manualCut.ts'

export interface LocalDraftEdit {
  mode: 'manual' | 'subtitles'
  ranges: readonly SequencePreviewPart[]
  kept: readonly number[]
  subtitles: { filename: string; text: string } | null
  includeAudio: boolean
  showSubtitles: boolean
  sourceMs: number
}

export interface DraftReview {
  status: 'FOUND' | 'NEEDS_REVIEW'
  reason: string
  brief: string
}

export interface LocalBrowserDraft {
  kind: 'livecut-local-cut'
  version: 1 | 2
  source: { filename: string; sizeBytes: number; sha256: string; durationMs: number }
  edit: LocalDraftEdit
  review?: DraftReview
}

interface ParsedLocalBrowserDraft { draft: LocalBrowserDraft; cues: readonly LocalCue[] }

export const maxLocalDraftBytes = MAX_DRAFT_DOWNLOAD_BYTES
export const maxLocalDraftRanges = maxLocalCutRanges

function exact(value: unknown, keys: readonly string[]): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value, key))
}

function integer(value: unknown, minimum: number): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= minimum
}

function filename(value: unknown, extension: 'video' | '.srt'): value is string {
  return typeof value === 'string' && (extension === 'video' ? localVideoMime(value) !== null : value.toLowerCase().endsWith(extension))
    && !/[/\\\p{Cc}\p{Surrogate}]/u.test(value)
}

function invalidDraft(): never { throw new TypeError('Invalid local browser draft.') }

function checkDraftSize(text: string) {
  if (text.length > maxLocalDraftBytes || new TextEncoder().encode(text).byteLength > maxLocalDraftBytes) {
    throw new RangeError('The local browser draft exceeds 16 MiB.')
  }
}

function parseDraft(value: unknown): ParsedLocalBrowserDraft {
  const base = ['kind', 'version', 'source', 'edit']
  if (!(exact(value, base) && value.version === 1 || exact(value, [...base, 'review']) && value.version === 2)
    || value.kind !== 'livecut-local-cut') invalidDraft()
  let review: DraftReview | undefined
  if (value.version === 2) {
    const info = value.review
    if (!exact(info, ['status', 'brief', 'reason']) || (info.status !== 'FOUND' && info.status !== 'NEEDS_REVIEW')
      || typeof info.brief !== 'string' || typeof info.reason !== 'string'
      || info.brief.length > 4000 || info.reason.length > 2000 || !info.brief.trim() || !info.reason.trim()
      || [...info.brief].length > 2000 || [...info.reason].length > 1000
      || /[\p{Surrogate}\u0000]/u.test(info.brief + info.reason)) invalidDraft()
    review = { status: info.status, brief: info.brief, reason: info.reason }
  }
  const { source, edit } = value
  if (!exact(source, ['filename', 'sizeBytes', 'sha256', 'durationMs']) || !filename(source.filename, 'video')
    || !integer(source.sizeBytes, 1) || !integer(source.durationMs, 1)
    || typeof source.sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(source.sha256)) invalidDraft()
  const duration = source.durationMs
  if (!exact(edit, ['mode', 'ranges', 'kept', 'subtitles', 'includeAudio', 'showSubtitles', 'sourceMs'])
    || (edit.mode !== 'manual' && edit.mode !== 'subtitles') || !Array.isArray(edit.ranges)
    || edit.ranges.length > maxLocalDraftRanges || !Array.isArray(edit.kept) || edit.kept.length > maxSrtCues
    || typeof edit.includeAudio !== 'boolean' || typeof edit.showSubtitles !== 'boolean'
    || !integer(edit.sourceMs, 0) || edit.sourceMs > duration) invalidDraft()

  const ranges: SequencePreviewPart[] = []
  for (const range of edit.ranges as unknown[]) {
    if (!exact(range, ['start_ms', 'end_ms']) || !integer(range.start_ms, 0) || !integer(range.end_ms, 1)) invalidDraft()
    const { part } = manualCutRange(range.start_ms, range.end_ms, duration)
    if (!part) invalidDraft()
    ranges.push(part)
  }

  let subtitles: LocalDraftEdit['subtitles'] = null
  let cues: readonly LocalCue[] = []
  if (edit.subtitles !== null) {
    const attachment = edit.subtitles
    if (!exact(attachment, ['filename', 'text']) || !filename(attachment.filename, '.srt')
      || typeof attachment.text !== 'string' || /\p{Surrogate}/u.test(attachment.text)) invalidDraft()
    cues = parseLocalSrt(attachment.text)
    subtitles = { filename: attachment.filename, text: attachment.text }
  }
  const eligible = new Set(cues.filter(cue => cue.start_ms < duration).map(cue => cue.id))
  const kept = new Set<number>()
  for (const id of edit.kept as unknown[]) {
    if (!integer(id, 1) || !eligible.has(id) || kept.has(id)) invalidDraft()
    kept.add(id)
  }

  return {
    draft: {
      kind: 'livecut-local-cut', version: value.version, ...(review && { review }),
      source: { filename: source.filename, sizeBytes: source.sizeBytes, sha256: source.sha256, durationMs: duration },
      edit: {
        mode: edit.mode, ranges, kept: [...kept].sort((left, right) => left - right), subtitles,
        includeAudio: edit.includeAudio, showSubtitles: edit.showSubtitles, sourceMs: edit.sourceMs,
      },
    },
    cues,
  }
}

/** Serialize the edit and source identity only. The original media stays with the user. */
export function encodeLocalBrowserDraft(source: LocalBrowserDraft['source'], edit: LocalDraftEdit, review?: DraftReview): string {
  if (edit.ranges.length > maxLocalDraftRanges) invalidDraft()
  const ranges = edit.ranges.map(({ start_ms, end_ms }) => ({ start_ms, end_ms }))
  const { draft } = parseDraft({ kind: 'livecut-local-cut', version: review ? 2 : 1,
    source, edit: { ...edit, ranges }, ...(review && { review }) })
  const text = JSON.stringify(draft) + '\n'
  checkDraftSize(text)
  return text
}

export function decodeLocalBrowserDraft(text: string): ParsedLocalBrowserDraft {
  checkDraftSize(text)
  return parseDraft(JSON.parse(text) as unknown)
}

/** Revalidate both editable selections against the verified source's local media clock. */
export function draftFitsDuration(parsed: ParsedLocalBrowserDraft, durationMs: number): boolean {
  if (!integer(durationMs, 1)) return false
  const { ranges, kept } = parsed.draft.edit
  if (ranges.some(({ start_ms, end_ms }) => !manualCutRange(start_ms, end_ms, durationMs).part)) return false
  const eligible = new Set(parsed.cues.filter(cue => cue.start_ms < durationMs).map(cue => cue.id))
  return kept.every(id => eligible.has(id))
}
