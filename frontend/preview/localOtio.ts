import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { localVideoMime } from '../src/localVideo.ts'
import { maxLocalCutRanges } from './localCut.ts'

export const maxLocalOtioBytes = 16 * 1024 * 1024
export interface LocalOtioTimeline {
  source: { filename: string; durationMs: number; sha256: string | null }
  parts: readonly SequencePreviewPart[]
  includeAudio: boolean
}

type Node = Record<string, unknown>
const invalid = () => new TypeError('Choose a LiveCut single-source hard-cut OTIO timeline with millisecond timecodes.')
function object(value: unknown): Node {
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw invalid()
  return value as Node
}
function array(value: unknown): unknown[] {
  if (!Array.isArray(value)) throw invalid()
  return value
}
function schema(value: unknown, kind: string, fields: readonly string[]): Node {
  const node = object(value)
  if (node.OTIO_SCHEMA !== kind || Object.keys(node).length !== fields.length + 1
    || !fields.every(field => Object.hasOwn(node, field))) throw invalid()
  return node
}
function integer(value: unknown): value is number {
  return typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
}
function time(value: unknown): number {
  const node = schema(value, 'RationalTime.1', ['value', 'rate'])
  if (node.rate !== 1000 || !integer(node.value)) throw invalid()
  return node.value
}
function range(value: unknown): SequencePreviewPart {
  const node = schema(value, 'TimeRange.1', ['start_time', 'duration'])
  const start_ms = time(node.start_time), duration = time(node.duration)
  if (!duration || !Number.isSafeInteger(start_ms + duration)) throw invalid()
  return { start_ms, end_ms: start_ms + duration }
}
function livecut(node: Node): Node {
  const metadata = object(node.metadata)
  return Object.hasOwn(metadata, 'livecut') ? object(metadata.livecut) : {}
}
function sourceHash(proof: Node): string | null {
  if (!Object.hasOwn(proof, 'source_sha256')) return null
  if (typeof proof.source_sha256 !== 'string' || !/^[a-f0-9]{64}$/i.test(proof.source_sha256)) throw invalid()
  return proof.source_sha256.toLowerCase()
}
function reference(value: unknown): LocalOtioTimeline['source'] {
  const node = schema(value, 'ExternalReference.1', [
    'name', 'target_url', 'available_range', 'available_image_bounds', 'metadata',
  ])
  if (typeof node.name !== 'string' || node.name.length > 4096 || node.name.lastIndexOf('.') < 1
    || !localVideoMime(node.name) || /[:/\\\p{Cc}\p{Surrogate}]/u.test(node.name)
    || typeof node.target_url !== 'string' || !node.target_url.startsWith('./')
    || /[/\\?#\p{Cc}]/u.test(node.target_url.slice(2)) || node.available_image_bounds !== null) throw invalid()
  let filename: string
  try { filename = decodeURIComponent(node.target_url.slice(2)) } catch { throw invalid() }
  if (filename !== node.name) throw invalid()
  const available = range(node.available_range)
  if (available.start_ms !== 0) throw invalid()
  return { filename, durationMs: available.end_ms, sha256: sourceHash(livecut(node)) }
}

const itemFields = ['name', 'enabled', 'source_range', 'metadata', 'markers', 'effects'] as const
function item(value: unknown, kind: string, fields: readonly string[], trimmed: boolean): Node {
  const node = schema(value, kind, [...itemFields, ...fields])
  if (node.enabled !== true || array(node.effects).length || (!trimmed && node.source_range !== null)) throw invalid()
  object(node.metadata)
  array(node.markers) // Visual annotations are deliberately not turned into editable or approved evidence.
  return node
}
function track(value: unknown, kind: 'Video' | 'Audio'): unknown[] {
  const node = item(value, 'Track.1', ['kind', 'children'], false)
  if (node.kind !== kind || node.name !== (kind === 'Video' ? 'V1' : 'A1')) throw invalid()
  const clips = array(node.children)
  if (!clips.length || clips.length > maxLocalCutRanges) throw invalid()
  return clips
}

/** Bound ignored metadata before JSON.parse, without interpreting or executing its contents. */
function boundedJson(text: string): unknown {
  if (typeof text !== 'string' || text.length > maxLocalOtioBytes
    || new TextEncoder().encode(text).byteLength > maxLocalOtioBytes) throw new RangeError('OTIO files are limited to 16 MiB.')
  let quoted = false, escaped = false, depth = 0, containers = 0
  for (const char of text) {
    if (quoted) {
      if (escaped) escaped = false
      else if (char === '\\') escaped = true
      else if (char === '"') quoted = false
    } else if (char === '"') quoted = true
    else if (char === '{' || char === '[') {
      if (++depth > 64 || ++containers > 100_000) throw new RangeError('OTIO structure exceeds the local import limit.')
    } else if (char === '}' || char === ']') depth--
  }
  try { return JSON.parse(text.replace(/^\uFEFF/, '')) } catch { throw invalid() }
}

/** Read source-ordered V1 and optional synchronized A1 cuts. Never fetch or relink a media URL. */
export function parseLocalOtio(text: string): LocalOtioTimeline {
  const timeline = schema(boundedJson(text), 'Timeline.1', ['name', 'metadata', 'global_start_time', 'tracks'])
  if (time(timeline.global_start_time) !== 0) throw invalid()
  const proof = livecut(timeline), rootHash = sourceHash(proof)
  const stack = item(timeline.tracks, 'Stack.1', ['children'], false)
  if (stack.name !== 'tracks') throw invalid()
  const tracks = array(stack.children)
  if (tracks.length !== 1 && tracks.length !== 2) throw invalid()
  const video = track(tracks[0], 'Video'), audio = tracks.length === 2 ? track(tracks[1], 'Audio') : null
  if (audio && audio.length !== video.length) throw invalid()
  let source: LocalOtioTimeline['source'] | undefined
  const parts: SequencePreviewPart[] = []
  let elapsed = 0
  for (const [index, value] of video.entries()) {
    const clip = item(value, 'Clip.1', ['media_reference'], true), part = range(clip.source_range)
    if (part.start_ms < (parts.at(-1)?.end_ms ?? 0)) throw invalid()
    for (const value of audio ? [clip, audio[index]] : [clip]) {
      const current = value === clip ? clip : item(value, 'Clip.1', ['media_reference'], true)
      const currentPart = range(current.source_range), media = reference(current.media_reference)
      if (currentPart.start_ms !== part.start_ms || currentPart.end_ms !== part.end_ms
        || part.end_ms > media.durationMs || source && (source.filename !== media.filename
          || source.durationMs !== media.durationMs || source.sha256 !== media.sha256)) throw invalid()
      source ??= media
    }
    elapsed += part.end_ms - part.start_ms
    if (!Number.isSafeInteger(elapsed)) throw invalid()
    parts.push(part)
  }
  if (!source || rootHash && source.sha256 && rootHash !== source.sha256
    || Object.hasOwn(proof, 'source_filename') && proof.source_filename !== source.filename) throw invalid()
  return { source: { ...source, sha256: rootHash ?? source.sha256 }, parts, includeAudio: audio !== null }
}
