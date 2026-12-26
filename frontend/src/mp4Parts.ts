import type { StreamTargetChunk } from 'mediabunny'

// A ten-minute 4 Mbps video plus 128 kbps audio is about 295 MiB. Bound
// unusually large outputs even when the platform encoder overshoots.
export const mp4ByteLimit = 512 * 1024 * 1024

interface Piece { start: number; end: number; bytes: Blob }

/** Seekable storage for a streamed MP4. The muxer patches the mdat size after
 *  writing samples. Splice only the touched blobs, never expand all the bytes
 *  into a single ArrayBuffer. No access to user files is needed. */
export function mp4Parts(signal: AbortSignal) {
  let pieces: Piece[] = []
  let closed = false
  let consumed = false
  const stream = new WritableStream<StreamTargetChunk>({
    write({ position: start, data }) {
      signal.throwIfAborted()
      if (consumed) throw new Error('MP4 output was discarded.')
      const end = start + data.byteLength
      if (!Number.isSafeInteger(start) || start < 0 || end > mp4ByteLimit) {
        throw new RangeError('Invalid or oversized MP4 write.')
      }
      if (!data.byteLength) return
      const next = { start, end, bytes: new Blob([data]) }
      const tail = pieces.at(-1)
      if (!tail || tail.end <= start) {
        pieces.push(next)
        return
      }

      // A correction may straddle two blocks or replace several of them.
      const first = pieces.findIndex(piece => piece.end > start)
      const left = pieces[first]!
      let after = first
      while (after < pieces.length && pieces[after]!.start < end) after++
      const right = pieces[after - 1]
      const insert: Piece[] = []
      if (left.start < start) insert.push({ start: left.start, end: start, bytes: left.bytes.slice(0, start - left.start) })
      insert.push(next)
      if (right && right.end > end) insert.push({ start: end, end: right.end, bytes: right.bytes.slice(end - right.start) })
      pieces.splice(first, after - first, ...insert)
    },
    close() { closed = true },
    abort() { pieces = [] },
  })

  return {
    stream,
    finish() {
      signal.throwIfAborted()
      if (!closed || consumed || !pieces.length) throw new Error('MP4 output is not complete.')
      let offset = 0
      for (const piece of pieces) {
        if (piece.start !== offset) throw new Error('MP4 output contains a gap.')
        offset = piece.end
      }
      const result = new Blob(pieces.map(piece => piece.bytes), { type: 'video/mp4' })
      pieces = []
      consumed = true
      return result
    },
    discard() { pieces = []; consumed = true },
  }
}
