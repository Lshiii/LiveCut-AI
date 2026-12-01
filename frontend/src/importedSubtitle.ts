import { MAX_ANALYSIS_SRT_BYTES, readAnalysisSrt, type AnalysisSrt } from './srtAnalysis.ts'

type VideoSource = { id: string; content_hash: string }
export interface ImportedSubtitle {
  video_id: string
  video_sha256: string
  format: 'srt' | 'vtt'
  language: string
  sha256: string
  size_bytes: number
}

const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const sha256 = /^[a-f0-9]{64}$/
const languageLabel = /^[a-z0-9]+(?:-[a-z0-9]+)*$/
const keys = ['video_id', 'video_sha256', 'format', 'language', 'sha256', 'size_bytes'] as const

function record(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
}

function invalid(): never { throw new Error('INVALID_IMPORTED_SUBTITLE') }

export function parseImportedSubtitle(raw: unknown, video: VideoSource): ImportedSubtitle | null {
  if (!record(raw) || Object.keys(raw).length !== 1 || !Object.hasOwn(raw, 'subtitle')) invalid()
  const value = raw.subtitle
  if (value === null) return null
  if (!record(value) || Object.keys(value).length !== keys.length || !keys.every(key => Object.hasOwn(value, key))) invalid()
  const { video_id, video_sha256, format, language, sha256: hash, size_bytes } = value
  if (typeof video_id !== 'string' || video_id !== video.id || !uuid.test(video_id)
    || typeof video_sha256 !== 'string' || video_sha256 !== video.content_hash || !sha256.test(video_sha256)
    || (format !== 'srt' && format !== 'vtt') || typeof language !== 'string' || language.length < 2 || language.length > 35
    || !languageLabel.test(language) || typeof hash !== 'string' || !sha256.test(hash)
    || typeof size_bytes !== 'number' || !Number.isSafeInteger(size_bytes) || size_bytes < 1 || size_bytes > MAX_ANALYSIS_SRT_BYTES) invalid()
  return { video_id, video_sha256, format, language, sha256: hash, size_bytes }
}

export async function readImportedSubtitle(raw: unknown, expected: ImportedSubtitle): Promise<AnalysisSrt> {
  if (!record(raw) || !Object.hasOwn(raw, 'text')) invalid()
  const { text, ...details } = raw
  if (typeof text !== 'string' || text.length > expected.size_bytes || /\p{Surrogate}/u.test(text)) invalid()
  const actual = parseImportedSubtitle({ subtitle: details }, { id: expected.video_id, content_hash: expected.video_sha256 })
  if (!actual || keys.some(key => actual[key] !== expected[key])) invalid()
  const bytes = new TextEncoder().encode(text)
  if (bytes.length !== expected.size_bytes) invalid()
  const digest = await crypto.subtle.digest('SHA-256', bytes)
  const hash = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, '0')).join('')
  if (hash !== expected.sha256) invalid()
  return readAnalysisSrt(new File([bytes], `随链接导入的字幕-${expected.language}.${expected.format}`))
}
