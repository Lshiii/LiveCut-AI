import { speechCues, speechModel, type SpeechLanguage, type SpeechSegment, type SpeechSpan } from './speechTranscript.ts'
import type { LocalCue } from './localCut.ts'

type SpeechRequest = { model: File } | { language: SpeechLanguage; audio: Float32Array }
type SpeechReply = { ready?: true; segments?: SpeechSegment[]; error?: string }

function request(worker: Worker, data: SpeechRequest, signal: AbortSignal): Promise<SpeechReply> {
  signal.throwIfAborted()
  return new Promise((resolve, reject) => {
    const cancel = () => finish(signal.reason)
    const timeout = setTimeout(() => finish(new Error('TIMEOUT')), 5 * 60_000)
    function finish(error?: unknown, reply?: SpeechReply) {
      clearTimeout(timeout)
      signal.removeEventListener('abort', cancel)
      worker.onmessage = worker.onerror = worker.onmessageerror = null
      if (error || !reply) reject(error || new Error('RUNTIME'))
      else resolve(reply)
    }
    signal.addEventListener('abort', cancel, { once: true })
    worker.onerror = worker.onmessageerror = () => finish(new Error('RUNTIME'))
    worker.onmessage = (event: MessageEvent<SpeechReply>) => {
      const reply = event.data
      if (reply?.error) finish(new Error(reply.error))
      else finish(undefined, reply)
    }
    try {
      worker.postMessage(data, 'audio' in data ? [data.audio.buffer] : [])
    } catch (error) { finish(error) }
  })
}

export async function runSpeech(
  file: File, model: File, language: SpeechLanguage, pending: readonly SpeechSpan[],
  offset: number, signal: AbortSignal, progress: (stage: 'decode' | 'load' | 'listen') => void,
  commit: (cues: LocalCue[]) => void,
) {
  if (model.size !== speechModel.bytes) throw new Error('MODEL')
  const { readSpeechAudio } = await import('./localSpeechAudio')
  let worker: Worker | undefined
  try {
    for (const span of pending) {
      signal.throwIfAborted()
      progress('decode')
      const audio = await readSpeechAudio(file, span.startMs, span.endMs, signal)
      signal.throwIfAborted()
      if (!worker) {
        progress('load')
        worker = new Worker(new URL('./speech.worker.ts', import.meta.url), { type: 'module' })
        const result = await request(worker, { model }, signal)
        if (!result.ready) throw new Error('RUNTIME')
      }
      signal.throwIfAborted()
      let lines: LocalCue[] = []
      // Avoid fabricating text on digital silence or missing track intervals.
      if (audio.some(value => Math.abs(value) > 0.0001)) {
        progress('listen')
        const result = await request(worker, { language, audio }, signal)
        signal.throwIfAborted()
        if (!result.segments) throw new Error('INFERENCE')
        lines = speechCues(span, result.segments, offset)
      }
      commit(lines)
      offset += lines.length
    }
  } finally {
    worker?.terminate()
  }
}
