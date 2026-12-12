import { LocalMp4Error, type RangedMp4Source } from '../src/localMp4.ts'
import blockHashes from './cs50VideoBlocks.json' with { type: 'json' }

export const cs50VideoUrl = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4'
export const cs50VideoBytes = 567_575_664
export const cs50VideoSha256 = 'd3b800666a68563c4918373671642acbf6cd213c8bf0afcba672df4bfbb0e542'
// cs50VideoBlocks.json hashes the consecutive 2 MiB blocks of that exact file.
const blockBytes = 2 * 1024 * 1024
const maxCachedBlocks = 12
const maxReadBytes = 8 * 1024 * 1024
const maxTransferBytes = 64 * 1024 * 1024
const sourceError = () => new LocalMp4Error('MP4_SOURCE_ERROR', 'Could not verify a byte range of the official CS50 video.')

async function fetchBlock(index: number, signal: AbortSignal) {
  const start = index * blockBytes
  const end = Math.min(start + blockBytes, cs50VideoBytes)
  const length = end - start
  const requestSignal = AbortSignal.any([signal, AbortSignal.timeout(30_000)])
  const response = await fetch(cs50VideoUrl, {
    headers: { Range: `bytes=${start}-${end - 1}` },
    mode: 'cors', credentials: 'omit', redirect: 'error', cache: 'no-store', signal: requestSignal,
  })
  const range = response.headers.get('Content-Range')
  if (response.status !== 206 || response.headers.get('Content-Length') !== String(length)
    || range !== null && range !== `bytes ${start}-${end - 1}/${cs50VideoBytes}` || !response.body) {
    void response.body?.cancel().catch(() => {})
    throw sourceError()
  }

  // The CDN does not expose Content-Range in every browser. Bound the stream and
  // verify the expected block's bytes before letting the MP4 decoder read them.
  const bytes = new Uint8Array(length)
  const reader = response.body.getReader()
  let offset = 0
  let finished = false
  try {
    while (true) {
      const { value, done } = await reader.read()
      requestSignal.throwIfAborted()
      if (done) { finished = true; break }
      if (value.length > length - offset) throw sourceError()
      bytes.set(value, offset)
      offset += value.length
    }
  } finally {
    if (!finished) void reader.cancel().catch(() => {})
    reader.releaseLock()
  }
  if (offset !== length) throw sourceError()
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))
  requestSignal.throwIfAborted()
  if (Array.from(digest, byte => byte.toString(16).padStart(2, '0')).join('') !== blockHashes[index]) throw sourceError()
  return bytes
}

/** One bounded, independently cancellable reader per export. */
export function createCs50RangeSource(): RangedMp4Source {
  const cache = new Map<number, Uint8Array>()
  const inFlight = new Map<number, { signal: AbortSignal; result: Promise<Uint8Array> }>()
  let requested = 0

  async function readBlock(index: number, signal: AbortSignal) {
    const cached = cache.get(index)
    if (cached) {
      cache.delete(index)
      cache.set(index, cached)
      return cached
    }
    const existing = inFlight.get(index)
    if (existing?.signal === signal) return existing.result
    requested += Math.min(blockBytes, cs50VideoBytes - index * blockBytes)
    if (requested > maxTransferBytes) throw sourceError()
    const result = fetchBlock(index, signal).then(bytes => {
      cache.set(index, bytes)
      if (cache.size > maxCachedBlocks) cache.delete(cache.keys().next().value!)
      return bytes
    }).finally(() => {
      if (inFlight.get(index)?.result === result) inFlight.delete(index)
    })
    inFlight.set(index, { signal, result })
    return result
  }

  return {
    async getSize(signal) {
      signal.throwIfAborted()
      return cs50VideoBytes
    },
    async read(start, end, signal) {
      signal.throwIfAborted()
      if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || end <= start
        || end > cs50VideoBytes || end - start > maxReadBytes) throw sourceError()
      const bytes = new Uint8Array(end - start)
      try {
        for (let offset = start; offset < end;) {
          signal.throwIfAborted()
          const index = Math.floor(offset / blockBytes)
          const block = await readBlock(index, signal)
          signal.throwIfAborted()
          const withinBlock = offset - index * blockBytes
          const length = Math.min(end - offset, block.length - withinBlock)
          bytes.set(block.subarray(withinBlock, withinBlock + length), offset - start)
          offset += length
        }
      } catch {
        signal.throwIfAborted()
        throw sourceError()
      }
      return bytes
    },
  }
}
