import { localVideoMime } from '../src/localVideo.ts'
import { WebVttError, webVttToSrt } from '../src/webVtt.ts'
import { LocalSrtError, maxSrtBytes, maxSrtCues, parseLocalSrt, type LocalCue } from './localCut.ts'

export type LocalMediaPair = { video: File; subtitle: File | null }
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
  let video: File | null = null, subtitle: File | null = null
  for (const file of files) {
    if (file.size && !video && localVideoMime(file.name)) video = file
    else if (!subtitle && subtitleExtension(file.name)) subtitle = file
    else return null
  }
  return video ? { video, subtitle } : null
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
