import assert from 'node:assert/strict'
import test from 'node:test'

import { mp4ByteLimit, mp4Parts } from '../mp4Parts.ts'

const part = (position: number, ...bytes: number[]) =>
  ({ type: 'write' as const, position, data: Uint8Array.from(bytes) })

test('seekable MP4 writes can patch a header, fill a gap and cross several blocks', async () => {
  const output = mp4Parts(new AbortController().signal)
  const writer = output.stream.getWriter()
  await writer.write(part(4, 0, 0, 0))
  await writer.write(part(0, 1, 2))
  await writer.write(part(7, 8, 9))
  await writer.write(part(2, 3, 4))
  await writer.write(part(1, 2, 3, 4, 5, 6, 7, 8))
  await writer.write(part(0, 10))
  await writer.write(part(9))
  assert.throws(() => output.finish(), /not complete/)
  await writer.close()
  const blob = output.finish()
  assert.equal(blob.type, 'video/mp4')
  assert.deepEqual([...new Uint8Array(await blob.arrayBuffer())], [10, 2, 3, 4, 5, 6, 7, 8, 9])
  assert.throws(() => output.finish(), /not complete/)
})

test('out-of-order patches follow last-write-wins and copy data before the encoder reuses it', async () => {
  const output = mp4Parts(new AbortController().signal)
  const writer = output.stream.getWriter()
  let seed = 12345
  const random = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0)
  const expected = new Uint8Array(8192)
  await writer.write({ ...part(0), data: expected })
  for (let i = 0; i < 500; i++) {
    const length = 1 + random() % 1500
    const position = random() % (expected.length - length + 1)
    const data = Uint8Array.from({ length }, () => random() >>> 24)
    expected.set(data, position)
    await writer.write({ ...part(position), data })
    data.fill(0)
  }
  await writer.close()
  assert.deepEqual(new Uint8Array(await output.finish().arrayBuffer()), expected)
})

test('incomplete, invalid or oversized writes never become a file', async () => {
  for (const position of [-1, 0.5, NaN, Infinity, mp4ByteLimit, Number.MAX_SAFE_INTEGER]) {
    const output = mp4Parts(new AbortController().signal)
    const writer = output.stream.getWriter()
    await assert.rejects(writer.write(part(position, 1)), RangeError)
    assert.throws(() => output.finish(), /not complete/)
  }
  for (const gap of [0, 1, mp4ByteLimit - 1]) {
    const output = mp4Parts(new AbortController().signal)
    const writer = output.stream.getWriter()
    if (gap > 0) await writer.write(part(gap, 1))
    await writer.close()
    assert.throws(() => output.finish(), gap ? /gap/ : /not complete/)
  }
})

test('discard and cancellation stop writes and prevent late downloads even after close', async () => {
  const controller = new AbortController()
  const output = mp4Parts(controller.signal)
  const writer = output.stream.getWriter()
  await writer.write(part(0, 1))
  output.discard()
  await assert.rejects(writer.write(part(1, 2)), /discarded/)
  assert.throws(() => output.finish())
  const done = mp4Parts(controller.signal)
  const finalWriter = done.stream.getWriter()
  await finalWriter.write(part(0, 1))
  await finalWriter.close()
  controller.abort()
  assert.throws(() => done.finish(), { name: 'AbortError' })
  await assert.rejects(mp4Parts(controller.signal).stream.getWriter().write(part(0, 1)), { name: 'AbortError' })
})
