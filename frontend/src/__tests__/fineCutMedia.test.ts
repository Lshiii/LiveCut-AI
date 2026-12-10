import assert from 'node:assert/strict'
import test from 'node:test'
import { fineCutMedia } from '../fineCutMedia.ts'

test('fine-cut media reads bounded, verified ranges and refuses a full-video response', async t => {
  const origin = 'https://workbench.example'
  const url = '/api/videos/asset/content'
  const hash = 'a'.repeat(64)
  const tag = `"${hash}"`
  const chunkSize = 4 * 1024 * 1024
  const size = chunkSize + 16
  const controller = new AbortController()
  const oldWindow = Object.getOwnPropertyDescriptor(globalThis, 'window')
  Object.defineProperty(globalThis, 'window', { configurable: true, value: { location: { origin, href: origin + '/' } } })
  t.after(() => oldWindow ? Object.defineProperty(globalThis, 'window', oldWindow) : Reflect.deleteProperty(globalThis, 'window'))

  const ranges: string[] = []
  let fullResponse = false
  let fullBodyCanceled = false
  let missingTag = false
  const request = t.mock.method(globalThis, 'fetch', async (input: URL, init: RequestInit) => {
    assert.equal(input.href, origin + url)
    assert.equal(init.redirect, 'error')
    if (init.method === 'HEAD') return new Response(null, { headers: {
      'Accept-Ranges': 'bytes', 'Content-Length': String(size), ETag: missingTag ? '"unrelated"' : tag,
    } })

    const headers = new Headers(init.headers)
    assert.equal(headers.get('If-Range'), tag)
    const range = headers.get('Range')!
    ranges.push(range)
    if (fullResponse) return new Response(new ReadableStream({ cancel() { fullBodyCanceled = true } }), {
      headers: { 'Content-Length': String(size), ETag: tag },
    })
    const [, first, last] = /^bytes=(\d+)-(\d+)$/.exec(range)!
    const length = Number(last) - Number(first) + 1
    const data = new Uint8Array(length).fill(first === '0' ? 17 : 34)
    return new Response(data, { status: 206, headers: {
      'Content-Range': `bytes ${first}-${last}/${size}`, 'Content-Length': String(length), ETag: tag,
    } })
  })

  const media = fineCutMedia(url, 'asset', hash)
  const signal = controller.signal
  assert.equal(await media.getSize(signal), size)
  const bytes = await media.read(0, size, signal)
  assert.deepEqual(ranges, [`bytes=0-${chunkSize - 1}`, `bytes=${chunkSize}-${size - 1}`])
  assert.equal(bytes.length, size)
  assert.equal(bytes[chunkSize - 1], 17)
  assert.equal(bytes[chunkSize], 34)

  fullResponse = true
  await assert.rejects(media.read(0, 10, signal), { code: 'MP4_SOURCE_ERROR' })
  assert.equal(fullBodyCanceled, true)
  missingTag = true
  await assert.rejects(fineCutMedia(url, 'asset', hash).getSize(signal), { code: 'MP4_SOURCE_ERROR' })

  const before = request.mock.callCount()
  await assert.rejects(fineCutMedia('https://other.example' + url, 'asset', hash).getSize(signal), { code: 'MP4_SOURCE_ERROR' })
  controller.abort()
  await assert.rejects(media.read(0, 10, signal), { name: 'AbortError' })
  assert.equal(request.mock.callCount(), before)
})
