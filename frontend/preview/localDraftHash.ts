import { sha256 } from '@noble/hashes/sha2.js'
import { bytesToHex } from '@noble/hashes/utils.js'

const blockSize = 2 * 1024 * 1024

/** Hash the exact local file with one bounded read at a time. */
export async function hashLocalDraftSource(file: Blob, signal: AbortSignal, onRead: (bytes: number) => void): Promise<string> {
  signal.throwIfAborted()
  const hash = sha256.create()
  for (let offset = 0; offset < file.size; offset += blockSize) {
    const end = Math.min(file.size, offset + blockSize)
    const bytes = new Uint8Array(await file.slice(offset, end).arrayBuffer())
    signal.throwIfAborted()
    if (bytes.byteLength !== end - offset) throw new Error('The source file could not be read completely.')
    hash.update(bytes)
    onRead(end)
    signal.throwIfAborted()
  }
  return bytesToHex(hash.digest())
}
