import { strToU8, zipSync } from 'fflate'
import type { SequencePreviewPart } from '../src/sequencePreview'
import { demoMediaFilename, demoVideo } from './demoFixture'
import { demoOtio } from './demoOtio'

declare const __DEMO_LESSON_SIZE__: number
declare const __DEMO_LESSON_SHA256__: string

export async function loadVerifiedDemoVideo(signal: AbortSignal): Promise<ArrayBuffer> {
  signal.throwIfAborted()
  const request = new AbortController()
  const cancel = () => request.abort()
  signal.addEventListener('abort', cancel, { once: true })
  const timer = window.setTimeout(cancel, 15_000)
  try {
    const response = await fetch(demoVideo, {
      cache: 'no-cache', mode: 'same-origin', redirect: 'error', signal: request.signal,
    })
    if (!response.ok) throw new Error('The sample video is unavailable.')
    const source = await response.arrayBuffer()
    if (source.byteLength !== __DEMO_LESSON_SIZE__) throw new Error('The sample video is incomplete.')
    const digest = await crypto.subtle.digest('SHA-256', source)
    const hash = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('')
    if (hash !== __DEMO_LESSON_SHA256__) throw new Error('The sample video does not match the demo.')
    request.signal.throwIfAborted()
    return source
  } finally {
    window.clearTimeout(timer)
    signal.removeEventListener('abort', cancel)
  }
}

export async function prepareDemoHandoff(
  parts: readonly SequencePreviewPart[], title: string, signal: AbortSignal,
): Promise<Blob> {
  const timeline = demoOtio(parts, title)
  const source = await loadVerifiedDemoVideo(signal)
  signal.throwIfAborted()
  const archive = zipSync({
    'livecut-demo.otio': strToU8(timeline),
    [demoMediaFilename]: new Uint8Array(source),
  }, { level: 0 })
  return new Blob([archive], { type: 'application/zip' })
}
