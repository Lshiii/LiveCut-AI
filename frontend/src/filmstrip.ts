import { editSpans } from './editTimeline.ts'
import type { SequencePreviewPart } from './sequencePreview.ts'

const maxCells = 48

/** Lay portraits closer together and keep the number of video seeks bounded on wide screens. */
export function filmstripCellCount(width: number, height: number, sourceAspect: number) {
  if (![width, height, sourceAspect].every(value => Number.isFinite(value) && value > 0)) return 0
  const cellWidth = Math.max(32, height * sourceAspect)
  return Math.min(maxCells, Math.max(1, Math.round(width / cellWidth)))
}

export function thumbnailSize(sourceWidth: number, sourceHeight: number) {
  const scale = Math.min(1, 240 / Math.max(sourceWidth, sourceHeight))
  return { width: Math.max(1, Math.round(sourceWidth * scale)), height: Math.max(1, Math.round(sourceHeight * scale)) }
}

/** Sample the visible edit in equal time cells. A thumbnail always comes from retained footage. */
export function filmstripTimes(parts: readonly SequencePreviewPart[], from: number, to: number, count: number) {
  const spans = editSpans(parts)
  if (!Number.isSafeInteger(count) || count < 1 || count > maxCells || !Number.isSafeInteger(from)
      || !Number.isSafeInteger(to) || from < 0 || to <= from || to > (spans.at(-1)?.editEndMs ?? 0)) return []
  return Array.from({ length: count }, (_, i) => {
    const at = from + Math.floor((to - from) * (i + .5) / count)
    const span = spans.find(part => at < part.editEndMs)!
    const source = span.start_ms + (at - span.editStartMs)
    // Reuse a nearby frame while a handle moves, clamped inside the selected part.
    return Math.max(span.start_ms, Math.min(span.end_ms - 1, Math.floor(source / 500) * 500))
  })
}

/** Fill both ends first, then bisect the gaps so slow loading is spread across the timeline. */
export function filmstripReadOrder(times: readonly number[]) {
  if (times.length < 2) return [...times]
  const last = times.length - 1
  const samples = new Set([times[0]!, times[last]!])
  const gaps: [number, number][] = [[0, last]]
  for (const [left, right] of gaps) {
    if (right - left < 2) continue
    const middle = Math.floor((left + right) / 2)
    samples.add(times[middle]!)
    gaps.push([left, middle], [middle, right])
  }
  return [...samples]
}

const frames = new Map<string, string>()
export function cachedFilmstripFrame(url: string, ms: number) {
  return frames.get(url + '|' + ms)
}

function keep(key: string, image: string) {
  if (frames.size >= 96) frames.delete(frames.keys().next().value!)
  frames.set(key, image)
}

/** Reopen a failed decoder once. Never repeat cells already displayed or
 * continue loading the old source after a zoom or navigation change. */
export async function fillFilmstrip(url: string, times: readonly number[], signal: AbortSignal,
  publish: (ms: number, image: string) => void, read = readFilmstrip) {
  const remaining = new Set(times)
  for (let attempt = 0; attempt < 2 && remaining.size && !signal.aborted; attempt++) {
    try {
      await read(url, [...remaining], signal, (ms, image) => {
        if (!signal.aborted && remaining.delete(ms)) publish(ms, image)
      })
    } catch (error) {
      // Retrying a cross-origin canvas or unsupported codec cannot help.
      if (error instanceof DOMException && ['SecurityError', 'NotSupportedError'].includes(error.name)) return
    }
  }
}

/** A single muted decoder per visible strip, sequential seeks, no playback or server-side jobs. */
export async function readFilmstrip(url: string, times: readonly number[], signal: AbortSignal,
  publish: (ms: number, image: string) => void) {
  let media: HTMLVideoElement | undefined
  const canvas = document.createElement('canvas')
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  function waitFor(video: HTMLVideoElement, event: string, action: () => void, ready = () => true) {
    return new Promise<void>((resolve, reject) => {
      function done() { if (ready()) { cleanup(); resolve() } }
      function fail() { cleanup(); reject(new Error('Frame unavailable')) }
      function cleanup() {
        clearTimeout(timer); video.removeEventListener(event, done); video.removeEventListener('error', fail)
        signal.removeEventListener('abort', fail)
      }
      const timer = window.setTimeout(fail, 5000)
      video.addEventListener(event, done); video.addEventListener('error', fail, { once: true })
      signal.addEventListener('abort', fail, { once: true })
      if (signal.aborted) { fail(); return }
      try { action() } catch { fail() }
    })
  }
  try {
    let consecutiveMisses = 0
    for (const ms of times) {
      if (signal.aborted) return
      const cached = cachedFilmstripFrame(url, ms)
      if (cached) { publish(ms, cached); continue }
      if (!media) {
        media = document.createElement('video'); media.muted = true; media.playsInline = true; media.preload = 'metadata'
        await waitFor(media, 'loadedmetadata', () => { media!.src = url })
        if (!media.videoWidth || !media.videoHeight) return
        const size = thumbnailSize(media.videoWidth, media.videoHeight)
        canvas.width = size.width
        canvas.height = size.height
      }
      const seconds = ms / 1000
      if (!Number.isFinite(media.duration) || seconds >= media.duration) continue
      const decoder = media
      const frameReady = () => !decoder.seeking && decoder.readyState >= 2
      if (decoder.currentTime !== seconds || !frameReady()) {
        try {
          if (decoder.currentTime === seconds && !decoder.seeking) {
            // At the initial position no seek is needed. Ask for the frame and wait for media data.
            await waitFor(decoder, 'loadeddata', () => { decoder.preload = 'auto' }, frameReady)
          } else {
            await waitFor(decoder, 'seeked', () => { decoder.currentTime = seconds }, frameReady)
          }
        } catch {
          // One unavailable frame should not leave the rest blank. Stop on a stuck decoder.
          if (signal.aborted || decoder.error || ++consecutiveMisses >= 2) return
          continue
        }
      }
      consecutiveMisses = 0
      if (signal.aborted || !media.videoWidth || !media.videoHeight) return
      // Cache the full frame at its native aspect. Each timeline fits it to its own cell.
      ctx.drawImage(media, 0, 0, canvas.width, canvas.height)
      const image = canvas.toDataURL('image/jpeg', .68)
      keep(url + '|' + ms, image); publish(ms, image)
    }
  } finally {
    if (media) { media.removeAttribute('src'); media.load() }
  }
}
