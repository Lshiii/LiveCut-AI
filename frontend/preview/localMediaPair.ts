import { localVideoMime } from '../src/localVideo.ts'
import { WebVttError, webVttToSrt } from '../src/webVtt.ts'
import { decodeLocalBrowserDraft, draftFitsDuration, maxLocalDraftBytes } from './localBrowserDraft.ts'
import { LocalSrtError, maxSrtBytes, maxSrtCues, parseLocalSrt, type LocalCue } from './localCut.ts'
import { hashLocalDraftSource } from './localDraftHash.ts'

export type LocalMediaPair = { video: File; subtitle: File | null; draft?: File }
export type BrowserEdit = ReturnType<typeof decodeLocalBrowserDraft>
export type LocalSubtitles = { filename: string; text: string; cues: readonly LocalCue[] }
export type LocalSubtitleIssue = { code: LocalSrtError['code'] | 'SRT_WRONG_TYPE' | 'SRT_READ_ERROR'; block?: number }

const vttIssueCodes = {
  VTT_TOO_LARGE: 'SRT_TOO_LARGE', VTT_EMPTY: 'SRT_EMPTY', VTT_TOO_MANY_CUES: 'SRT_TOO_MANY_CUES',
  VTT_INVALID_CUE: 'SRT_INVALID_CUE', VTT_OVERLAP: 'SRT_INVALID_CUE',
} as const satisfies Record<WebVttError['code'], LocalSrtError['code']>

function subtitleExtension(filename: string) {
  return /\.(srt|vtt)$/i.exec(filename)?.[1]?.toLowerCase()
}

export function selectLocalMediaPair(files: readonly File[]): LocalMediaPair | null {
  let video: File | null = null, subtitle: File | null = null, draft: File | null = null
  for (const file of files) {
    if (file.size && !video && localVideoMime(file.name)) video = file
    else if (!subtitle && !draft && subtitleExtension(file.name)) subtitle = file
    else if (!subtitle && !draft && /\.json$/i.test(file.name) && file.size && file.size <= maxLocalDraftBytes) draft = file
    else return null
  }
  if (!video) return null
  return draft ? { video, subtitle: null, draft } : { video, subtitle }
}

/** Verify before replacing any open media. A matching filename alone is never sufficient. */
export async function readPairedDraft(video: File, file: File, duration: number, signal: AbortSignal,
  onProgress: (percent: number) => void): Promise<BrowserEdit | 'draftInvalid' | 'draftMismatch'> {
  signal.throwIfAborted()
  if (!file.size || file.size > maxLocalDraftBytes) return 'draftInvalid'
  let parsed: BrowserEdit
  try {
    parsed = decodeLocalBrowserDraft(new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer()))
  } catch { return 'draftInvalid' }
  signal.throwIfAborted()
  if (parsed.draft.source.sizeBytes !== video.size || !draftFitsDuration(parsed, duration)) return 'draftMismatch'
  const hash = await hashLocalDraftSource(video, signal, bytes => onProgress(Math.floor(bytes * 100 / video.size)))
  signal.throwIfAborted()
  return hash === parsed.draft.source.sha256 ? parsed : 'draftMismatch'
}

export async function readLocalSubtitles(file: File): Promise<{ value: LocalSubtitles } | { issue: LocalSubtitleIssue }> {
  const extension = subtitleExtension(file.name)
  if (!extension) return { issue: { code: 'SRT_WRONG_TYPE' } }
  if (file.size > maxSrtBytes) return { issue: { code: 'SRT_TOO_LARGE' } }
  try {
    const decoded = new TextDecoder('utf-8', { fatal: true }).decode(await file.arrayBuffer())
    const text = extension === 'vtt' ? webVttToSrt(decoded, { maxCues: maxSrtCues }) : decoded
    const filename = extension === 'vtt' ? file.name.replace(/\.vtt$/i, '.srt') : file.name
    return { value: { filename, text, cues: parseLocalSrt(text) } }
  } catch (error) {
    if (error instanceof LocalSrtError) return { issue: error }
    if (error instanceof WebVttError) return { issue: { code: vttIssueCodes[error.code], block: error.block } }
    return { issue: { code: 'SRT_READ_ERROR' } }
  }
}
