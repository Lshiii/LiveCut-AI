import { LocalMp4Error, type RangedMp4Source } from './localMp4.ts'

const rangeBytes = 4 * 1024 * 1024
const invalidSource = () => new LocalMp4Error('MP4_SOURCE_ERROR', 'The registered source could not be read as byte ranges.')

export function fineCutMedia(videoUrl: string, videoId: string, sourceHash: string): RangedMp4Source {
  const expectedPath = `/api/videos/${encodeURIComponent(videoId)}/content`
  const expectedUrl = new URL(expectedPath, window.location.origin)
  const etag = `"${sourceHash}"`
  let size = 0

  async function readResponse(signal: AbortSignal, start?: number, end?: number) {
    try {
      if (new URL(videoUrl, window.location.href).href !== expectedUrl.href || !/^[a-f0-9]{64}$/.test(sourceHash)) throw invalidSource()
      const partial = start !== undefined && end !== undefined
      const response = await fetch(expectedUrl, {
        method: partial ? 'GET' : 'HEAD',
        ...(partial ? { headers: { Range: `bytes=${start}-${end - 1}`, 'If-Range': etag } } : {}),
        cache: 'no-store', redirect: 'error', credentials: 'same-origin',
        signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
      })
      const encoding = response.headers.get('Content-Encoding')
      const length = Number(response.headers.get('Content-Length'))
      if (response.headers.get('ETag') !== etag || encoding && encoding !== 'identity'
        || !Number.isSafeInteger(length) || length < 1
        || (partial
          ? response.status !== 206 || length !== end - start || response.headers.get('Content-Range') !== `bytes ${start}-${end - 1}/${size}`
          : response.status !== 200 || response.headers.get('Accept-Ranges') !== 'bytes')) {
        await response.body?.cancel().catch(() => {})
        throw invalidSource()
      }
      if (!partial) return { size: length, bytes: null }
      const bytes = new Uint8Array(await response.arrayBuffer())
      if (bytes.length !== length) throw invalidSource()
      return { size: length, bytes }
    } catch {
      signal.throwIfAborted()
      throw invalidSource()
    }
  }

  return {
    async getSize(signal) {
      size = (await readResponse(signal)).size
      return size
    },
    async read(start, end, signal) {
      if (!Number.isSafeInteger(start) || !Number.isSafeInteger(end) || start < 0 || start >= end || end > size) throw invalidSource()
      const buffer = new Uint8Array(end - start)
      for (let offset = start; offset < end; offset += rangeBytes) {
        signal.throwIfAborted()
        const { bytes } = await readResponse(signal, offset, Math.min(end, offset + rangeBytes))
        buffer.set(bytes!, offset - start)
      }
      return buffer
    },
  }
}
