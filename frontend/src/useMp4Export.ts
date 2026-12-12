import { onBeforeUnmount, ref, shallowRef } from 'vue'
import { editSpans } from './editTimeline'
import type { SequencePreviewPart } from './sequencePreview'
import { LocalMp4Error, localMp4Available, maxLocalMp4Ms, prepareLocalMp4, renderLocalMp4, type RangedMp4Source } from './localMp4'

const errorKeys = {
  MP4_UNSUPPORTED_VIDEO: 'mp4VideoError',
  MP4_UNSUPPORTED_AUDIO: 'mp4AudioError',
  MP4_INVALID_CUT: 'mp4CutError',
  MP4_SOURCE_ERROR: 'mp4SourceError',
} as const

type CancelKey = 'mp4Canceled' | 'mp4DraftChanged'
export type Mp4Feedback = {
  key: typeof errorKeys[keyof typeof errorKeys] | CancelKey | 'mp4Downloaded' | 'mp4Failed' | 'mp4SourceError'
  error?: true
}

type SourceLoader = (signal: AbortSignal) => Promise<Blob | RangedMp4Source>
interface Mp4ExportRequest {
  source: Blob | RangedMp4Source | SourceLoader
  parts: readonly SequencePreviewPart[]
  includeAudio: boolean
  filename: string
  metadata?: Parameters<typeof renderLocalMp4>[2]['metadata']
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  try { link.click() } finally { link.remove() }
}

async function loadSource(loader: SourceLoader, signal: AbortSignal): Promise<Blob | RangedMp4Source> {
  signal.throwIfAborted()
  let abort: (() => void) | undefined
  const interrupted = new Promise<never>((_, reject) => {
    abort = () => reject(signal.reason)
    signal.addEventListener('abort', abort, { once: true })
  })
  try {
    return await Promise.race([interrupted, Promise.resolve().then(() => {
      signal.throwIfAborted()
      return loader(signal)
    })])
  } finally {
    if (abort) signal.removeEventListener('abort', abort)
  }
}

export function useMp4Export() {
  const supported = localMp4Available()
  const progress = ref<number | null>(null)
  const loadingSource = ref(false)
  const stopping = ref(false)
  const feedback = shallowRef<Mp4Feedback | null>(null)
  let active: AbortController | null = null
  let disposed = false

  function cancel(key: CancelKey = 'mp4Canceled') {
    if (!active) { feedback.value = null; return }
    if (active.signal.aborted) return
    stopping.value = true
    feedback.value = { key }
    active.abort()
  }

  async function start({ source, parts, includeAudio, filename, metadata }: Mp4ExportRequest): Promise<void> {
    if (!supported || active || disposed) return
    const spans = editSpans(parts)
    const last = spans.at(-1)
    if (!last || last.editEndMs > maxLocalMp4Ms) {
      feedback.value = { key: 'mp4CutError', error: true }
      return
    }
    const selection = spans.map(({ start_ms, end_ms }) => ({ start_ms, end_ms }))
    const job = new AbortController()
    const signal = job.signal
    active = job
    const current = () => active === job && !signal.aborted
    feedback.value = null
    progress.value = 0
    try {
      let file: Blob | RangedMp4Source
      if (typeof source === 'function') {
        loadingSource.value = true
        void prepareLocalMp4().catch(() => {})
        file = await loadSource(source, signal)
        if (!current()) return
        loadingSource.value = false
      } else {
        file = source
      }
      const blob = await renderLocalMp4(file, selection, {
        includeAudio,
        metadata,
        signal,
        onProgress(percent) {
          if (current() && Number.isFinite(percent)) {
            progress.value = Math.max(progress.value ?? 0, Math.min(100, Math.floor(percent)))
          }
        },
      })
      if (!current()) return
      downloadBlob(blob, filename)
      feedback.value = { key: 'mp4Downloaded' }
    } catch (error) {
      if (!current()) return
      const key = loadingSource.value ? 'mp4SourceError'
        : error instanceof LocalMp4Error ? errorKeys[error.code] : 'mp4Failed'
      feedback.value = { key, error: true }
    } finally {
      if (active === job) {
        active = null
        progress.value = null
        loadingSource.value = false
        stopping.value = false
      }
    }
  }

  onBeforeUnmount(() => {
    disposed = true
    const job = active
    active = null
    job?.abort()
  })

  return { supported, progress, loadingSource, stopping, feedback, start, cancel }
}
