import type { VideoAsset } from './api.ts'
import { readUploadSubtitle } from './pairedUpload.ts'

const videoBytes = 251028
const videoHash = '1ae04ea82aed61bbc344195ba2264869ef17c0113ffaeb6d393df08235e5282e'
const subtitleBytes = 426
const subtitleHash = '7fd43e6373d04fbe8aac586cc94e111c27cd1be4b11605fbcbdc8212bfbaa0c2'
export const workbenchSampleSubtitleIdentity = Object.freeze({ sha256: subtitleHash, sizeBytes: subtitleBytes })

export function isWorkbenchSampleVideo(video: Pick<VideoAsset, 'content_hash' | 'size_bytes'> | undefined): boolean {
  return video?.content_hash === videoHash && video.size_bytes === videoBytes
}

export function workbenchSampleSubtitle(text: string): File {
  return new File([text], 'lesson.srt', { type: 'application/x-subrip' })
}

/** Load only the bundled sample on an explicit click, then use the ordinary paired uploader. */
export async function loadWorkbenchSample(videoUrl: URL, subtitleText: string, signal: AbortSignal,
  request: typeof fetch = fetch): Promise<readonly File[]> {
  signal.throwIfAborted()
  const subtitle = workbenchSampleSubtitle(subtitleText)
  if (subtitle.size !== subtitleBytes || (await readUploadSubtitle(subtitle)).sha256 !== subtitleHash) {
    throw new Error('配套样片字幕校验失败，请上传自己的视频和字幕。')
  }
  signal.throwIfAborted()
  const response = await request(videoUrl, { signal, credentials: 'omit', redirect: 'error' })
  if (!response.ok || !response.body || (response.url && response.url !== videoUrl.href)) {
    throw new Error('无法读取内置样片，请重试或上传自己的视频。')
  }
  const reader = response.body.getReader(), chunks: Uint8Array[] = []
  let size = 0, complete = false
  try {
    while (true) {
      signal.throwIfAborted()
      const next = await reader.read()
      if (next.done) { complete = true; break }
      size += next.value.byteLength
      if (size > videoBytes) throw new Error('内置样片内容不匹配，请重试或上传自己的视频。')
      chunks.push(next.value)
    }
  } finally {
    if (!complete) await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
  signal.throwIfAborted()
  const bytes = new Uint8Array(size)
  let offset = 0
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength }
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  const digest = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, '0')).join('')
  if (size !== videoBytes || digest !== videoHash) throw new Error('内置样片内容不匹配，请重试或上传自己的视频。')
  signal.throwIfAborted()
  return [new File([bytes], 'lesson.mp4', { type: 'video/mp4' }), subtitle]
}
