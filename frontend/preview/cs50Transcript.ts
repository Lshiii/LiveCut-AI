import { parseLocalSrt, type LocalCue } from './localCut.ts'

const transcriptUrl = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt'
const transcriptBytes = 219_102
const transcriptSha256 = '28bfbb9b65d69f4c11fb57e70c211ce6f17b50cf54d3ec472be77c6958994d32'
const sourceError = () => new Error('Could not verify the official CS50 subtitles.')

/** Only fetch on an explicit request. Keep the transcript in memory for this edit. */
export async function loadCs50Transcript(signal: AbortSignal): Promise<readonly LocalCue[]> {
  signal.throwIfAborted()
  const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(20_000)])
  const response = await fetch(transcriptUrl, {
    mode: 'cors', credentials: 'omit', referrerPolicy: 'no-referrer', redirect: 'error',
    cache: 'no-store', signal: requestSignal,
  })
  if (response.status !== 200 || !response.body) {
    void response.body?.cancel().catch(() => {})
    throw sourceError()
  }

  // Content-Length can describe the compressed transfer. Bound the decoded bytes instead.
  const bytes = new Uint8Array(transcriptBytes)
  const reader = response.body.getReader()
  let offset = 0
  let finished = false
  try {
    requestSignal.throwIfAborted()
    while (true) {
      const { value, done } = await reader.read()
      requestSignal.throwIfAborted()
      if (done) { finished = true; break }
      if (value.length > bytes.length - offset) throw sourceError()
      bytes.set(value, offset)
      offset += value.length
    }
  } finally {
    if (!finished) void reader.cancel().catch(() => {})
    reader.releaseLock()
  }
  if (offset !== bytes.length) throw sourceError()
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  requestSignal.throwIfAborted()
  const hash = Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('')
  if (hash !== transcriptSha256) throw sourceError()
  const cues = parseLocalSrt(new TextDecoder('utf-8', { fatal: true }).decode(bytes))
  if (cues.length !== 2350) throw sourceError()
  return cues
}
