import { maxSrtBytes, maxSrtCues, type LocalCue } from './localCut.ts'
import { appendSpeech, speechModel, speechWindows, type SpeechLanguage } from './speechTranscript.ts'

export type SpeechProgress = {
  startMs: number
  endMs: number
  language: SpeechLanguage
  completed: number
  lines: LocalCue[]
}

type BackupSource = { sha256: string; durationMs: number }
type Backup = BackupSource & {
  version: 1
  model: string
  progress: SpeechProgress
}

// Persist neither the File nor its path. Rebuild the partition on read rather
// than trusting time spans or assuming one non-empty cue per completed chunk.
export function encodeSpeechBackup(source: BackupSource, progress: SpeechProgress) {
  const record: Backup = { version: 1, model: speechModel.sha256, ...source, progress }
  const raw = JSON.stringify(record)
  decodeSpeechBackup(source, raw)
  return raw
}

export function decodeSpeechBackup(source: BackupSource, raw: string): SpeechProgress {
  if (typeof raw !== 'string' || raw.length > maxSrtBytes * 3) throw new Error('INVALID')
  const data = JSON.parse(raw) as Backup
  if (data?.version !== 1 || data.model !== speechModel.sha256 || data.sha256 !== source.sha256
    || data.durationMs !== source.durationMs || !data.progress) throw new Error('INVALID')
  const { startMs, endMs, language, completed, lines } = data.progress
  const windows = speechWindows({ startMs, endMs }, source.durationMs)
  if (!['en', 'zh', 'auto'].includes(language) || !Number.isSafeInteger(completed) || completed < 1
    || completed > windows.length || !Array.isArray(lines) || lines.length > maxSrtCues) throw new Error('INVALID')

  let position = startMs, chunk = 0
  const restored = lines.map(({ id, start_ms, end_ms, text }, i) => {
    if (id !== i + 1 || !Number.isSafeInteger(start_ms) || !Number.isSafeInteger(end_ms)
      || start_ms < position || start_ms >= end_ms || typeof text !== 'string' || /[\r\n]/.test(text)) throw new Error('INVALID')
    while (chunk < completed && start_ms >= windows[chunk]!.endMs) chunk++
    if (chunk >= completed || end_ms > windows[chunk]!.endMs) throw new Error('INVALID')
    position = end_ms
    return { id, start_ms, end_ms, text }
  })
  // Cleared lines still carry IDs. The usual SRT validation runs when the
  // user applies the corrections, just as in an uninterrupted session.
  return { startMs, endMs, language, completed, lines: appendSpeech([], restored, source.durationMs) }
}

const store = 'transcripts'
export type SpeechBackupChange = { expected: string | undefined; next: string | undefined }

// In one read-write transaction, compare the last observed value before any
// update or deletion. A stale tab can neither replace nor remove newer work.
export function accessSpeechBackup(key: string, change?: SpeechBackupChange) {
  return new Promise<string | undefined>((resolve, reject) => {
    const open = indexedDB.open('livecut-speech', 1)
    let blocked = false
    open.onblocked = () => { blocked = true; reject(new Error('BLOCKED')) }
    open.onupgradeneeded = () => open.result.createObjectStore(store)
    open.onerror = () => reject(open.error)
    open.onsuccess = () => {
      const db = open.result
      try {
        if (blocked) return
        const tx = db.transaction(store, change ? 'readwrite' : 'readonly')
        const table = tx.objectStore(store)
        const get = table.get(key)
        let conflict = false
        tx.onabort = () => reject(conflict ? new Error('CONFLICT') : tx.error)
        tx.oncomplete = () => resolve(change ? change.next : get.result)
        get.onsuccess = () => {
          if (!change) return
          if (get.result !== change.expected) {
            conflict = true
            tx.abort()
          } else if (change.next === undefined) table.delete(key)
          else table.put(change.next, key)
        }
      } catch (error) { reject(error) }
      finally { db.close() }
    }
  })
}
