import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { hashLocalDraftSource } from './localDraftHash.ts'
import { maxLocalOtioBytes, parseLocalOtio, type LocalOtioTimeline } from './localOtio.ts'

type OtioFeedback = 'invalid' | 'tooLarge' | 'readFailed' | 'sourceMismatch' | 'durationMismatch'
  | 'hashFailed' | 'changed' | 'canceled' | 'applied'

export function useLocalOtioImport(sourceHashes: WeakMap<File, string>) {
  const staged = shallowRef<{ filename: string; timeline: LocalOtioTimeline } | null>(null)
  const reading = ref(false)
  const progress = ref<number | null>(null)
  const feedback = ref<OtioFeedback | null>(null)
  let readId = 0
  let actionOwner: AbortController | null = null

  const pending = computed(() => {
    if (!staged.value) return null
    const { filename, timeline } = staged.value
    return {
      filename, sourceName: timeline.source.filename, includeAudio: timeline.includeAudio,
      verifiesHash: timeline.source.sha256 !== null, rangeCount: timeline.parts.length,
      durationMs: timeline.parts.reduce((duration, part) => duration + part.end_ms - part.start_ms, 0),
    }
  })

  async function open(file: File) {
    if (actionOwner) return
    const id = ++readId
    reading.value = false
    feedback.value = null
    if (file.size > maxLocalOtioBytes) { feedback.value = 'tooLarge'; return }
    reading.value = true
    try {
      const bytes = await file.arrayBuffer()
      if (id !== readId) return
      try {
        const text = new TextDecoder('utf-8', { fatal: true }).decode(bytes)
        staged.value = { filename: file.name, timeline: parseLocalOtio(text) }
      } catch { feedback.value = 'invalid' }
    } catch {
      if (id === readId) feedback.value = 'readFailed'
    } finally {
      if (id === readId) reading.value = false
    }
  }

  function cancel(reason: 'changed' | 'canceled' = 'canceled') {
    if (!actionOwner) return
    const owner = actionOwner
    actionOwner = null
    owner.abort()
    progress.value = null
    feedback.value = reason
  }

  function dismiss() {
    ++readId
    reading.value = false
    cancel()
    staged.value = null
    feedback.value = null
  }

  function applied(timeline: LocalOtioTimeline, adopt: (timeline: LocalOtioTimeline) => void) {
    adopt(timeline)
    staged.value = null
    feedback.value = 'applied'
  }

  async function apply(file: File, durationMs: number, adopt: (timeline: LocalOtioTimeline) => void) {
    const selection = staged.value
    if (!selection || actionOwner || reading.value) return
    const { timeline } = selection
    const { source, parts } = timeline
    if (source.sha256 === null && file.name !== source.filename) { feedback.value = 'sourceMismatch'; return }
    if (!Number.isSafeInteger(durationMs) || parts.at(-1)!.end_ms > durationMs
      || (source.sha256 === null && Math.abs(durationMs - source.durationMs) > 1)) {
      feedback.value = 'durationMismatch'
      return
    }
    if (source.sha256 === null) { applied(timeline, adopt); return }

    const owner = new AbortController()
    actionOwner = owner
    feedback.value = null
    progress.value = 0
    try {
      const sha256 = sourceHashes.get(file) ?? await hashLocalDraftSource(file, owner.signal, bytes => {
        if (actionOwner === owner) progress.value = Math.floor(100 * bytes / file.size)
      })
      if (actionOwner !== owner) return
      sourceHashes.set(file, sha256)
      // The successful callback updates the local timeline synchronously.
      actionOwner = null
      progress.value = null
      if (sha256 === source.sha256) applied(timeline, adopt)
      else feedback.value = 'sourceMismatch'
    } catch {
      if (actionOwner === owner) feedback.value = 'hashFailed'
    } finally {
      if (actionOwner === owner) {
        actionOwner = null
        progress.value = null
      }
    }
  }

  onBeforeUnmount(dismiss)
  return { pending, reading, progress, feedback, open, apply, dismiss, cancel }
}
