import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test, { type TestContext } from 'node:test'
import { defineComponent, h } from 'vue'
import { localOtio } from '../../preview/demoOtio.ts'
import { useLocalOtioImport } from '../../preview/useLocalOtioImport.ts'
import { hostNode, hostRenderer } from './support/vueHost.ts'

const parts = [{ start_ms: 1000, end_ms: 3000 }, { start_ms: 9000, end_ms: 12_000 }]
const durationMs = 15_000
const filename = 'lecture.mp4'

function fixture(t: TestContext) {
  const cache = new WeakMap<File, string>()
  let importer!: ReturnType<typeof useLocalOtioImport>
  const component = defineComponent({ setup() {
    importer = useLocalOtioImport(cache)
    return () => h('p')
  } })
  const root = hostNode('root')
  hostRenderer.render(h(component), root)
  t.after(() => hostRenderer.render(null, root))
  return { importer, cache }
}

function otioFile(hash?: string, name = 'cuts.otio') {
  const timeline = JSON.parse(localOtio(parts, 'Lecture', { filename, durationMs, includeAudio: true }))
  if (hash) {
    timeline.metadata.livecut = { source_filename: filename, source_sha256: hash }
    for (const track of timeline.tracks.children) {
      for (const clip of track.children) clip.media_reference.metadata.livecut = { source_sha256: hash }
    }
  }
  return new File([JSON.stringify(timeline)], name)
}

test('staging lets the user check an unbound OTIO before applying it to a matching local file', async t => {
  const { importer } = fixture(t)
  await importer.open(otioFile())
  assert.deepEqual(importer.pending.value, {
    filename: 'cuts.otio', sourceName: filename, includeAudio: true, verifiesHash: false, rangeCount: 2,
    durationMs: 5000,
  })
  const accepted = []
  await importer.apply(new File(['source'], 'other.mp4'), durationMs, value => accepted.push(value))
  assert.equal(importer.feedback.value, 'sourceMismatch')
  await importer.apply(new File(['source'], filename), 14_000, value => accepted.push(value))
  assert.equal(importer.feedback.value, 'durationMismatch')
  assert.equal(accepted.length, 0)
  assert.ok(importer.pending.value)
  await importer.apply(new File(['source'], filename), durationMs, value => accepted.push(value))
  assert.deepEqual(accepted.map(timeline => timeline.parts), [parts])
  assert.equal(importer.feedback.value, 'applied')
  assert.equal(importer.pending.value, null)
})

test('source SHA rejects different bytes with the right name, and accepts the renamed original', async t => {
  const { importer, cache } = fixture(t)
  const hash = createHash('sha256').update('source').digest('hex')
  await importer.open(otioFile(hash))
  assert.equal(importer.pending.value?.verifiesHash, true)
  const accepted = []
  await importer.apply(new File(['wrong!'], filename), durationMs, value => accepted.push(value))
  assert.equal(importer.feedback.value, 'sourceMismatch')
  assert.equal(accepted.length, 0)
  const renamed = new File(['source'], 'renamed.mp4')
  await importer.apply(renamed, durationMs + 12, value => accepted.push(value))
  assert.deepEqual(accepted.map(timeline => timeline.parts), [parts])
  assert.equal(cache.get(renamed), hash)
  assert.equal(importer.progress.value, null)
})

test('a staged timeline cannot apply source ranges beyond the actual browser duration', async t => {
  const { importer } = fixture(t)
  await importer.open(otioFile(createHash('sha256').update('source').digest('hex')))
  await importer.apply(new File(['source'], filename), parts[1]!.end_ms - 1, () => assert.fail('Cut overruns source'))
  assert.equal(importer.feedback.value, 'durationMismatch')
  assert.equal(importer.progress.value, null)
})

test('a superseded timeline read cannot replace a newer preview', async t => {
  const { importer } = fixture(t)
  const delayed = otioFile(undefined, 'first.otio')
  const bytes = await delayed.arrayBuffer()
  let finish!: (result: ArrayBuffer) => void
  delayed.arrayBuffer = () => new Promise(resolve => { finish = resolve })
  const oldRead = importer.open(delayed)
  await importer.open(otioFile(undefined, 'second.otio'))
  finish(bytes)
  await oldRead
  assert.equal(importer.pending.value?.filename, 'second.otio')
  assert.equal(importer.reading.value, false)
})

test('canceling a hash read prevents a late adoption and leaves the timeline available', async t => {
  const { importer, cache } = fixture(t)
  const file = new File(['source'], filename)
  const bytes = await file.arrayBuffer()
  let finish!: (result: ArrayBuffer) => void
  file.slice = () => ({ arrayBuffer: () => new Promise(resolve => { finish = resolve }) }) as Blob
  await importer.open(otioFile(createHash('sha256').update('source').digest('hex')))
  const applying = importer.apply(file, durationMs, () => assert.fail('Canceled source was adopted'))
  assert.equal(importer.progress.value, 0)
  importer.cancel('changed')
  finish(bytes)
  await applying
  assert.equal(importer.feedback.value, 'changed')
  assert.equal(importer.progress.value, null)
  assert.equal(cache.has(file), false)
  assert.ok(importer.pending.value)
})
