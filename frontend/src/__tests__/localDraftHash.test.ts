import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { hashLocalDraftSource } from '../../preview/localDraftHash.ts'

test('browser draft identity hashes every byte with bounded reads and no later read after cancel', async () => {
  const blockSize = 2 * 1024 * 1024
  const data = Uint8Array.from({ length: 2 * blockSize + 31 }, (_, i) => i % 251)
  const file = new Blob([data])
  const reads: number[] = []
  const sha = await hashLocalDraftSource(file, new AbortController().signal, at => reads.push(at))
  assert.deepEqual(reads, [blockSize, 2 * blockSize, data.length])
  assert.equal(sha, createHash('sha256').update(data).digest('hex'))

  data[blockSize + 11] ^= 1
  const different = new Blob([data])
  assert.equal(different.size, file.size)
  assert.notEqual(await hashLocalDraftSource(different, new AbortController().signal, () => {}), sha)

  const canceled = new AbortController()
  let bytesRead = 0
  await assert.rejects(hashLocalDraftSource(file, canceled.signal, bytes => {
    bytesRead = bytes
    canceled.abort()
  }), { name: 'AbortError' })
  assert.equal(bytesRead, blockSize)
})
