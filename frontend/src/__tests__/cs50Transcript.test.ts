import assert from 'node:assert/strict'
import test from 'node:test'
import { loadCs50Transcript } from '../../preview/cs50Transcript.ts'

const officialUrl = 'https://cdn.cs50.net/web/2020/spring/lectures/0/lang/en/lecture0.srt'
const transcriptBytes = 219_102
const expectedDigest = '28bfbb9b65d69f4c11fb57e70c211ce6f17b50cf54d3ec472be77c6958994d32'
const verifiedHash = () => Uint8Array.from(Buffer.from(expectedDigest, 'hex')).buffer

// Same byte and cue counts as the official transcript, without shipping its contents.
function fixture(count = 2350) {
  const text = Array.from({ length: count }, (_, i) =>
    `${i + 1}\n00:00:01,000 --> 00:00:02,250\nCue ${i + 1}`).join('\n\n')
  return new TextEncoder().encode(text.padEnd(transcriptBytes))
}

test('explicit CS50 subtitle request omits credentials and referrer and verifies the decompressed bytes', async t => {
  const bytes = fixture()
  const timeout = t.mock.method(AbortSignal, 'timeout')
  const request = t.mock.method(globalThis, 'fetch', async (url: string, init: RequestInit) => {
    assert.equal(url, officialUrl)
    assert.equal(init.method ?? 'GET', 'GET')
    assert.equal(init.credentials, 'omit')
    assert.equal(init.referrerPolicy, 'no-referrer')
    assert.equal(init.redirect, 'error')
    assert.equal(init.cache, 'no-store')
    assert.ok(init.signal instanceof AbortSignal)
    return new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(bytes.subarray(0, 11))
        controller.enqueue(bytes.subarray(11))
        controller.close()
      },
    }), { headers: { 'Content-Encoding': 'gzip', 'Content-Length': '51200' } })
  })
  const hash = t.mock.method(crypto.subtle, 'digest', async (algorithm: AlgorithmIdentifier, source: Uint8Array) => {
    assert.equal(algorithm, 'SHA-256')
    assert.deepEqual(source, bytes)
    return verifiedHash()
  })
  const cues = await loadCs50Transcript(new AbortController().signal)
  assert.equal(request.mock.callCount(), 1)
  assert.deepEqual(timeout.mock.calls[0]?.arguments, [20_000])
  assert.equal(hash.mock.callCount(), 1)
  assert.equal(cues.length, 2350)
  assert.deepEqual(cues.at(-1), { id: 2350, start_ms: 1000, end_ms: 2250, text: 'Cue 2350' })
})

test('invalid status, missing, short and overflowing bodies fail before hashing and cancel open streams', async t => {
  let canceled = 0
  const responses = [
    new Response(new ReadableStream({ cancel() { canceled++ } }), { status: 206 }),
    new Response(null),
    new Response(new Uint8Array(transcriptBytes - 1), { headers: { 'Content-Length': String(transcriptBytes) } }),
    new Response(new ReadableStream({
      start(controller) {
        controller.enqueue(new Uint8Array(transcriptBytes))
        controller.enqueue(Uint8Array.of(1))
      },
      cancel() { canceled++ },
    })),
  ]
  let next = 0
  t.mock.method(globalThis, 'fetch', async () => responses[next++]!)
  const hash = t.mock.method(crypto.subtle, 'digest')
  for (const body of responses) {
    await assert.rejects(loadCs50Transcript(new AbortController().signal), /verify/)
    assert.ok(!body.body?.locked)
  }
  assert.equal(canceled, 2)
  assert.equal(hash.mock.callCount(), 0)
})

test('same-size, parseable replacement subtitles fail the real SHA-256 check', async t => {
  t.mock.method(globalThis, 'fetch', async () => new Response(fixture()))
  await assert.rejects(loadCs50Transcript(new AbortController().signal), /verify/)
})

test('a digest match still requires valid UTF-8 and the expected number of parsed cues', async t => {
  const invalid = fixture()
  invalid[transcriptBytes - 1] = 0xff
  const bodies = [fixture(2349), invalid]
  t.mock.method(globalThis, 'fetch', async () => new Response(bodies.shift()))
  t.mock.method(crypto.subtle, 'digest', async () => verifiedHash())
  await assert.rejects(loadCs50Transcript(new AbortController().signal), /verify/)
  await assert.rejects(loadCs50Transcript(new AbortController().signal), TypeError)
})

test('pre-canceled requests do no work and caller cancellation or timeout reaches fetch', async t => {
  const deadline = new AbortController()
  t.mock.method(AbortSignal, 'timeout', () => deadline.signal)
  const request = t.mock.method(globalThis, 'fetch', (_url: string, init: RequestInit) => {
    const signal = init.signal!
    return new Promise<Response>((_, reject) => {
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    })
  })
  await assert.rejects(loadCs50Transcript(AbortSignal.abort()), { name: 'AbortError' })
  assert.equal(request.mock.callCount(), 0)
  const caller = new AbortController()
  const pending = loadCs50Transcript(caller.signal)
  caller.abort()
  await assert.rejects(pending, { name: 'AbortError' })
  const timed = loadCs50Transcript(new AbortController().signal)
  deadline.abort(new DOMException('Expired', 'TimeoutError'))
  await assert.rejects(timed, { name: 'TimeoutError' })
})

test('an edit canceled during verification cannot publish late subtitle results', async t => {
  const caller = new AbortController()
  t.mock.method(globalThis, 'fetch', async () => new Response(fixture()))
  t.mock.method(crypto.subtle, 'digest', async () => {
    caller.abort()
    return verifiedHash()
  })
  await assert.rejects(loadCs50Transcript(caller.signal), { name: 'AbortError' })
})
