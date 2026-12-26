import { computed, onBeforeUnmount, ref, shallowRef } from 'vue'
import { hashLocalDraftSource } from './localDraftHash.ts'
import { accessSpeechBackup, decodeSpeechBackup, encodeSpeechBackup, type SpeechProgress } from './speechBackup.ts'

export function useSpeechBackup(file: File, durationMs: number, snapshot: () => SpeechProgress,
  access = accessSpeechBackup) {
  type State = 'off' | 'checking' | 'found' | 'invalid' | 'ready' | 'saving' | 'saved' | 'removing' | 'removed'
    | 'failed' | 'conflict' | 'limit'
  const state = ref<State>('off')
  const percent = ref(0)
  const saved = shallowRef<SpeechProgress>()
  const enabled = computed(() => ['ready', 'saving', 'saved', 'limit'].includes(state.value))
  const checking = computed(() => state.value === 'checking' || state.value === 'removing')
  let source: { sha256: string; durationMs: number } | undefined
  let previous: string | undefined
  let owner: AbortController | undefined
  let pending = false
  let retryWrite = false

  function fail(error: unknown) {
    state.value = error instanceof Error && error.message === 'CONFLICT' ? 'conflict' : 'failed'
  }

  function cancel() {
    owner?.abort()
    owner = undefined
    if (state.value === 'checking') state.value = 'off'
  }
  onBeforeUnmount(cancel)
  function disconnect() {
    if (state.value === 'saving' || state.value === 'removing') return
    cancel()
    retryWrite = false
    saved.value = undefined
    state.value = 'off'
  }

  async function check() {
    if (checking.value || state.value === 'saving') return
    const task = new AbortController()
    owner = task
    state.value = 'checking'
    percent.value = 0
    try {
      const sha256 = source?.sha256 ?? await hashLocalDraftSource(file, task.signal, bytes => {
        if (owner === task) percent.value = Math.floor(bytes * 100 / file.size)
      })
      if (owner !== task) return
      source = { sha256, durationMs }
      const raw = await access(sha256)
      if (owner !== task) return
      const canRetry = retryWrite && previous !== undefined && previous === raw
      retryWrite = false
      previous = raw
      saved.value = undefined
      if (raw !== undefined && !canRetry) {
        try {
          saved.value = decodeSpeechBackup(source, raw)
          state.value = 'found'
        } catch { state.value = 'invalid' }
      } else {
        state.value = 'ready'
        void save()
      }
    } catch (error) { if (owner === task) fail(error) }
    finally { if (owner === task) owner = undefined }
  }

  function restore() {
    if (state.value !== 'found' || !saved.value) return
    const progress = saved.value
    saved.value = undefined
    state.value = 'saved'
    return progress
  }

  // Start a write synchronously on every commit or correction. If a write is
  // in flight, keep only the latest snapshot and serialize it after commit.
  async function save() {
    if (!enabled.value || !source) return
    if (state.value === 'saving') { pending = true; return }
    do {
      pending = false
      const progress = snapshot()
      if (!progress.completed) return
      let next: string
      try { next = encodeSpeechBackup(source, progress) }
      catch { state.value = 'limit'; return }
      if (previous === next) { state.value = 'saved'; continue }
      state.value = 'saving'
      try {
        await access(source.sha256, { expected: previous, next })
        previous = next
        state.value = 'saved'
      } catch (error) { fail(error); retryWrite = !(error instanceof Error && error.message === 'CONFLICT'); return }
    } while (pending)
  }

  async function remove() {
    if (!source || checking.value || state.value === 'saving') return
    state.value = 'removing'
    try {
      if (previous !== undefined) await access(source.sha256, { expected: previous, next: undefined })
      saved.value = undefined
      previous = undefined
      state.value = 'removed'
    } catch (error) { fail(error) }
  }

  return { state, saved, checking, enabled, percent, check, restore, remove, save, cancel, disconnect }
}
