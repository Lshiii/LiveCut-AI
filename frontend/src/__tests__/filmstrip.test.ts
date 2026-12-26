import assert from 'node:assert/strict'
import test from 'node:test'
import { cachedFilmstripFrame, filmstripCellCount, filmstripReadOrder, filmstripTimes, fillFilmstrip, readFilmstrip, thumbnailSize } from '../filmstrip.ts'

test('retry only missing frames in a new decoder, once per visible range', async () => {
  const received: number[] = [], requested: number[][] = []
  await fillFilmstrip('/film', [100, 200, 300], new AbortController().signal, ms => received.push(ms),
    async (_url, times, _signal, publish) => {
      requested.push([...times])
      publish(times[0]!, 'image')
      throw new Error('temporarily unavailable')
    })
  assert.deepEqual(requested, [[100, 200, 300], [200, 300]])
  assert.deepEqual(received, [100, 200])
})

test('do not retry or publish stale filmstrip frames after a source change', async () => {
  const controller = new AbortController()
  let attempts = 0
  const publish = () => assert.fail('stale frame')
  await fillFilmstrip('/film', [100, 200], controller.signal, publish,
    async (_url, _times, _signal, onFrame) => {
      attempts++
      controller.abort()
      onFrame(100, 'late')
    })
  assert.equal(attempts, 1)
})

const parts = [{ start_ms: 125, end_ms: 1125 }, { start_ms: 4301, end_ms: 5301 }]

test('portrait thumbnails keep their original aspect and tile the actual track height', () => {
  const aspect = 864 / 1920
  assert.deepEqual(thumbnailSize(864, 1920), { width: 108, height: 240 })
  assert.deepEqual(thumbnailSize(1920, 1080), { width: 240, height: 135 })
  assert.deepEqual(thumbnailSize(16, 9), { width: 16, height: 9 })
  assert.equal(filmstripCellCount(1840, 90, aspect), 45)
  assert.equal(filmstripCellCount(1840, 90, 16 / 9), 12)
  assert.equal(filmstripCellCount(340, 64, aspect), 11)
  assert.equal(filmstripCellCount(3840, 48, aspect), 48)
  assert.equal(filmstripCellCount(0, 90, aspect), 0)
  assert.equal(filmstripCellCount(1200, 90, NaN), 0)
})

test('filmstrip cells sample retained media on the edit clock, including zoom across a cut', () => {
  assert.deepEqual(filmstripTimes(parts, 0, 2000, 4), [125, 500, 4500, 5000])
  assert.deepEqual(filmstripTimes(parts, 999, 1001, 2), [1000, 4301])
  assert.deepEqual(filmstripTimes([{ start_ms: 131, end_ms: 132 }], 0, 1, 3), [131, 131, 131])
})
test('a missing or invalid viewport never schedules out-of-range or unbounded image reads', () => {
  for (const [from, to, count] of [[0, 2001, 8], [-1, 2000, 4], [30, 30, 4], [0, 2000, 49], [0, 2000, 2.5]]) {
    assert.deepEqual(filmstripTimes(parts, from!, to!, count!), [])
  }
  assert.deepEqual(filmstripTimes([], 0, 2000, 6), [])
})

test('the strip paints both ends and the middle early, with one read per distinct time', () => {
  const samples = [0, 500, 1000, 1500, 2000, 2500, 3000, 3500, 4000]
  assert.deepEqual(filmstripReadOrder(samples), [0, 4000, 2000, 1000, 3000, 500, 1500, 2500, 3500])
  assert.deepEqual(filmstripReadOrder([131, 131, 131]), [131])
  assert.deepEqual(filmstripReadOrder([]), [])
})

test('the initial frame decodes without seeking and later frame misses stay isolated', async t => {
  let mediaTime = 0
  const decoder = Object.assign(new EventTarget(), {
    videoWidth: 864, videoHeight: 1920, duration: 7, readyState: 1, seeking: false, error: null,
    removeAttribute: t.mock.fn(),
    load: t.mock.fn(),
  })
  Object.defineProperties(decoder, {
    src: { set() { queueMicrotask(() => decoder.dispatchEvent(new Event('loadedmetadata'))) } },
    preload: { set(value: string) {
      if (value === 'auto') queueMicrotask(() => {
        decoder.readyState = 2
        decoder.dispatchEvent(new Event('loadeddata'))
      })
    } },
    currentTime: {
      get() { return mediaTime },
      set(time: number) {
        assert.notEqual(time, 0, 'seeking to the initial position does not decode the first frame')
        mediaTime = time
        if (time !== 2) queueMicrotask(() => decoder.dispatchEvent(new Event('seeked')))
      },
    },
  })
  const testWindow = { setTimeout: (callback: () => void) => setTimeout(callback, 5) }
  const canvas = { getContext: () => ({ drawImage() {} }), toDataURL: () => 'thumbnail-' + mediaTime }
  const testDocument = { createElement: (tag: string) => tag === 'video' ? decoder : canvas }
  Object.defineProperties(globalThis, {
    window: { value: testWindow, configurable: true },
    document: { value: testDocument, configurable: true },
  })
  t.after(() => {
    Reflect.deleteProperty(globalThis, 'window')
    Reflect.deleteProperty(globalThis, 'document')
  })

  const publish = t.mock.fn()
  await readFilmstrip('/test-filmstrip.mp4', [0, 1000, 9000, 2000, 3000], new AbortController().signal, publish)
  assert.deepEqual(publish.mock.calls.map(call => call.arguments), [
    [0, 'thumbnail-0'], [1000, 'thumbnail-1'], [3000, 'thumbnail-3'],
  ])
  assert.equal(cachedFilmstripFrame('/test-filmstrip.mp4', 2000), undefined)
  assert.equal(cachedFilmstripFrame('/other.mp4', 3000), undefined)
  assert.equal(cachedFilmstripFrame('/test-filmstrip.mp4', 3000), 'thumbnail-3')
  assert.equal(decoder.load.mock.callCount(), 1)
})
