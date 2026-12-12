import assert from 'node:assert/strict'
import test, { type TestContext } from 'node:test'
import { createCs50RangeSource, cs50VideoBytes, cs50VideoUrl } from '../../preview/cs50RangeSource.ts'

const officialUrl = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lecture0-360p.mp4'
const sourceBytes = 567_575_664
const blockBytes = 2 * 1024 * 1024
const tailBytes = sourceBytes % blockBytes
const tailStart = sourceBytes - tailBytes
const digestByMarker = new Map([
  [13, '09143cfe6af120d99f6b850141c17428c548276b9448fffcb68387bee0096a69'],
  [37, 'ac5654101cacdfad4d65423f0500cab89d3aaeb7f1509902d3285e0902eac530'],
  [89, '97f7ee78e96c197461aa20d6ba087df42ed3afcc006d6a171c13000bae6bc3d5'],
])
type Range = { start: number; end: number; signal: AbortSignal }

function fixtureResponse(bytes: Uint8Array<ArrayBuffer>, { start, end }: Range, exposeContentRange = false) {
  return new Response(bytes, { status: 206, headers: {
    'Content-Length': String(bytes.byteLength),
    ...(exposeContentRange && { 'Content-Range': `bytes ${start}-${end - 1}/${sourceBytes}` }),
  } })
}

function mockSource(t: TestContext, respond: (range: Range) => Response | Promise<Response>) {
  const request = t.mock.method(globalThis, 'fetch', async (input: string | URL, init: RequestInit) => {
    assert.equal(String(input), officialUrl)
    assert.equal(init.method ?? 'GET', 'GET')
    assert.equal(init.credentials, 'omit')
    assert.equal(init.redirect, 'error')
    assert.ok(init.signal instanceof AbortSignal)
    const range = new Headers(init.headers).get('Range') ?? ''
    const match = /^bytes=(\d+)-(\d+)$/.exec(range)
    assert.ok(match, `Expected a bounded range, received ${range}`)
    return respond({ start: Number(match[1]), end: Number(match[2]) + 1, signal: init.signal })
  })
  const hash = t.mock.method(crypto.subtle, 'digest', async (algorithm: AlgorithmIdentifier, source: Uint8Array) => {
    assert.equal(algorithm, 'SHA-256')
    const hex = digestByMarker.get(source[0]!) ?? '00'.repeat(32)
    return Uint8Array.from(Buffer.from(hex, 'hex')).buffer
  })
  return { reader: createCs50RangeSource(), request, hash }
}

test('fixed CS50 ranges stitch half-open slices, verify each block and handle the shorter tail', async t => {
  assert.equal(cs50VideoUrl, officialUrl)
  assert.equal(cs50VideoBytes, sourceBytes)
  const ranges: [number, number][] = []
  const { reader, request, hash } = mockSource(t, range => {
    ranges.push([range.start, range.end])
    const marker = range.start === 0 ? 13 : range.start === blockBytes ? 37 : 89
    return fixtureResponse(new Uint8Array(range.end - range.start).fill(marker), range, range.start !== 0)
  })
  const signal = new AbortController().signal
  assert.equal(await reader.getSize(signal), sourceBytes)
  assert.equal(request.mock.callCount(), 0)
  assert.deepEqual(await reader.read(blockBytes - 2, blockBytes + 3, signal), Uint8Array.of(13, 13, 37, 37, 37))
  assert.deepEqual(await reader.read(sourceBytes - 3, sourceBytes, signal), Uint8Array.of(89, 89, 89))
  assert.deepEqual(await reader.read(0, 2, signal), Uint8Array.of(13, 13))
  assert.deepEqual(ranges, [[0, blockBytes], [blockBytes, 2 * blockBytes], [tailStart, sourceBytes]])
  assert.deepEqual(hash.mock.calls.map(call => call.arguments[1]?.byteLength), [blockBytes, blockBytes, tailBytes])
})

test('full-body and invalid range replies are canceled before their bytes are trusted', async t => {
  const cases = [
    { status: 200, length: String(sourceBytes) },
    { status: 206, length: null },
    { status: 206, length: String(blockBytes + 1) },
    { status: 206, length: String(blockBytes), contentRange: `bytes 1-${blockBytes}/${sourceBytes}` },
  ]
  let index = 0, canceled = 0
  const { reader, hash } = mockSource(t, () => {
    const candidate = cases[index++]!
    const headers = new Headers()
    if (candidate.length !== null) headers.set('Content-Length', candidate.length)
    if (candidate.contentRange) headers.set('Content-Range', candidate.contentRange)
    return new Response(new ReadableStream({ cancel() { canceled++ } }), { status: candidate.status, headers })
  })
  for (const _case of cases) await assert.rejects(reader.read(0, 1, new AbortController().signal))
  assert.equal(index, cases.length)
  assert.equal(canceled, cases.length)
  assert.equal(hash.mock.callCount(), 0)
})

test('a short, oversized or hash-mismatched body never poisons verified block cache', async t => {
  let attempts = 0, canceled = false
  const { reader, hash } = mockSource(t, range => {
    attempts++
    const headers = { 'Content-Length': String(blockBytes) }
    if (attempts === 1) return new Response(Uint8Array.of(13), { status: 206, headers })
    if (attempts === 2) return new Response(new ReadableStream({
      start(controller) { controller.enqueue(new Uint8Array(blockBytes + 1).fill(13)) },
      cancel() { canceled = true },
    }), { status: 206, headers })
    if (attempts === 3) return fixtureResponse(new Uint8Array(blockBytes).fill(99), range)
    return fixtureResponse(new Uint8Array(blockBytes).fill(13), range)
  })
  const signal = new AbortController().signal
  await assert.rejects(reader.read(0, 1, signal))
  await assert.rejects(reader.read(0, 1, signal))
  assert.equal(canceled, true)
  assert.equal(hash.mock.callCount(), 0)
  await assert.rejects(reader.read(0, 1, signal))
  assert.equal(hash.mock.callCount(), 1)
  const returned = await reader.read(0, 1, signal)
  returned[0] = 99
  assert.deepEqual(await reader.read(0, 1, signal), Uint8Array.of(13))
  assert.equal(attempts, 4)
  assert.equal(hash.mock.callCount(), 2)
})

test('bad byte positions and cancellation do not leak new network reads', async t => {
  let startFetch!: () => void
  const started = new Promise<void>(resolve => { startFetch = resolve })
  let fetchedSignal!: AbortSignal
  const { reader, request } = mockSource(t, ({ signal }) => {
    fetchedSignal = signal
    startFetch()
    return new Promise<Response>((_resolve, reject) => signal.addEventListener('abort', () => reject(signal.reason), { once: true }))
  })
  const active = new AbortController(), canceled = new AbortController()
  canceled.abort()
  await assert.rejects(reader.getSize(canceled.signal), { name: 'AbortError' })
  await assert.rejects(reader.read(0, 1, canceled.signal), { name: 'AbortError' })
  for (const [start, end] of [[-1, 1], [0, sourceBytes + 1], [0.5, 1], [0, Infinity], [2, 1]]) {
    await assert.rejects(reader.read(start!, end!, active.signal))
  }
  assert.equal(request.mock.callCount(), 0)
  const result = reader.read(0, 1, active.signal)
  await started
  active.abort()
  await assert.rejects(result, { name: 'AbortError' })
  assert.equal(fetchedSignal.aborted, true)
  assert.equal(request.mock.callCount(), 1)
})
