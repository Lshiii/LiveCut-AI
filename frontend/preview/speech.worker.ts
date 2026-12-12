import loadWhisper from '@fugood/node-whisper-wasm/wasm/whisper-node.js'
import { speechModel, type SpeechLanguage } from './speechTranscript.ts'

// Dedicated, cancellable single-thread worker. The executable comes from
// package-lock, the only file accepted as model data is the pinned checkpoint.
async function initialize(file: File) {
  if (file.size !== speechModel.bytes) throw new Error('MODEL')
  const bytes = new Uint8Array(await file.arrayBuffer())
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  const hex = Array.from(digest, value => value.toString(16).padStart(2, '0')).join('')
  if (hex !== speechModel.sha256) throw new Error('MODEL')

  // Vite inlines the runtime's relative WASM URL in the production worker.
  const runtime = await loadWhisper({ print() {}, printErr() {} })
  const path = '/speech.bin'
  runtime.FS.writeFile(path, bytes)
  const context = await runtime.__wasm_init_whisper(path, false, false, '', -1)
  runtime.FS.unlink(path)
  if (!context.ok) throw new Error('RUNTIME')
  return async (audio: Float32Array, language: SpeechLanguage) => {
    const result = await runtime.__wasm_transcribe(context.id, audio, {
      language, maxThreads: 1, temperature: 0, temperatureInc: 0, bestOf: 1, beamSize: 1,
    })
    if (!result.ok) throw new Error('INFERENCE')
    return result.segments.map(s => ({ startMs: Number(s.t0), endMs: Number(s.t1), text: s.text }))
  }
}

let transcribe: Awaited<ReturnType<typeof initialize>> | undefined
self.onmessage = async (event: MessageEvent<{ model: File } | { audio: Float32Array; language: SpeechLanguage }>) => {
  const data = event.data
  try {
    if ('model' in data) {
      transcribe = await initialize(data.model)
      self.postMessage({ ready: true })
    } else if (transcribe) {
      self.postMessage({ segments: await transcribe(data.audio, data.language) })
    }
  } catch (error) {
    self.postMessage({ error: error instanceof Error && error.message === 'MODEL' ? 'MODEL' : transcribe ? 'INFERENCE' : 'RUNTIME' })
  }
}
