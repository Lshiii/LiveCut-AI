import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { decodeLocalBrowserDraft, draftFitsDuration, encodeLocalBrowserDraft, maxLocalDraftBytes, type LocalDraftEdit, type DraftReview } from './localBrowserDraft'
import { hashLocalDraftSource } from './localDraftHash'
import { downloadBlob } from '../src/useMp4Export'

type ParsedDraft = ReturnType<typeof decodeLocalBrowserDraft>
type Action = 'save' | 'restore'
type Feedback = 'saved' | 'invalid' | 'tooLarge' | 'mismatch' | 'durationMismatch' | 'restored'
  | 'readFailed' | 'saveFailed' | 'hashFailed' | 'changed' | 'canceled'

export function useLocalBrowserDraft(sourceHashes = new WeakMap<File, string>()) {
  const staged = shallowRef<{ filename: string; parsed: ParsedDraft } | null>(null)
  const reading = ref(false)
  const feedback = ref<Feedback | null>(null)
  const progress = shallowRef<{ action: Action; percent: number } | null>(null)
  let readId = 0
  let actionOwner: AbortController | null = null

  const pending = computed(() => {
    if (!staged.value) return null
    const { filename, parsed } = staged.value
    return { filename, expectedVideo: parsed.draft.source.filename, rangeCount: parsed.draft.edit.ranges.length,
      cueCount: parsed.draft.edit.kept.length, hasSubtitles: !!parsed.draft.edit.subtitles }
  })

  async function open(file: File) {
    if (actionOwner) return
    const id = ++readId
    reading.value = false
    feedback.value = null
    if (file.size > maxLocalDraftBytes) { feedback.value = 'tooLarge'; return }
    reading.value = true
    try {
      const bytes = await file.arrayBuffer()
      if (id !== readId) return
      try {
        const parsed = decodeLocalBrowserDraft(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
        staged.value = { filename: file.name, parsed }
      } catch { feedback.value = 'invalid' }
    } catch {
      if (id === readId) feedback.value = 'readFailed'
    } finally {
      if (id === readId) reading.value = false
    }
  }

  function cancel(reason: 'changed' | 'canceled' = 'canceled') {
    const owner = actionOwner
    if (!owner) return
    actionOwner = null
    progress.value = null
    feedback.value = reason
    owner.abort()
  }

  function dismiss() {
    ++readId
    reading.value = false
    cancel()
    staged.value = null
    feedback.value = null
  }

  async function verifySource(action: Action, file: File, finish: (sha256: string) => Feedback) {
    if (actionOwner || reading.value) return
    const owner = new AbortController()
    actionOwner = owner
    feedback.value = null
    progress.value = { action, percent: 0 }
    try {
      const sha256 = sourceHashes.get(file) ?? await hashLocalDraftSource(file, owner.signal, bytes => {
        if (actionOwner !== owner) return
        const percent = Math.floor(100 * bytes / file.size)
        if (progress.value?.percent !== percent) progress.value = { action, percent }
      })
      if (actionOwner !== owner) return
      sourceHashes.set(file, sha256)
      // Release ownership before a successful restore makes synchronous edits to the draft state.
      actionOwner = null
      progress.value = null
      try { feedback.value = finish(sha256) }
      catch { feedback.value = action === 'save' ? 'saveFailed' : 'invalid' }
    } catch {
      if (actionOwner === owner) feedback.value = 'hashFailed'
    } finally {
      if (actionOwner === owner) {
        actionOwner = null
        progress.value = null
      }
    }
  }

  function save(file: File, durationMs: number, edit: LocalDraftEdit, review?: DraftReview) {
    return verifySource('save', file, sha256 => {
      const json = encodeLocalBrowserDraft({ filename: file.name, sizeBytes: file.size, durationMs, sha256 }, edit, review)
      downloadBlob(new Blob([json], { type: 'application/json;charset=utf-8' }), 'livecut-browser-draft.json')
      return 'saved'
    })
  }

  function restore(file: File, durationMs: number, apply: (parsed: ParsedDraft) => void) {
    const current = staged.value
    if (!current || actionOwner || reading.value) return
    const { parsed } = current
    if (file.size !== parsed.draft.source.sizeBytes) { feedback.value = 'mismatch'; return }
    return verifySource('restore', file, sha256 => {
      if (sha256 !== parsed.draft.source.sha256) return 'mismatch'
      if (!draftFitsDuration(parsed, durationMs)) return 'durationMismatch'
      apply(parsed)
      staged.value = null
      return 'restored'
    })
  }

  onBeforeUnmount(() => { ++readId; cancel() })

  return { pending, reading, feedback, progress, open, save, restore, dismiss, cancel }
}
