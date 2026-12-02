import assert from 'node:assert/strict'
import test from 'node:test'
import { BrowserDraftStore, type DraftKind, type DraftStorage } from '../browserDrafts.ts'
import { latestWaitingRoughCutBrief, waitingRoughCutSource, waitingRoughCutText } from '../waitingRoughCutBrief.ts'

const jobId = '11111111-1111-4111-8111-111111111111'
const otherJobId = '22222222-2222-4222-8222-222222222222'
const videoId = '33333333-3333-4333-8333-333333333333'
const writer = '44444444-4444-4444-8444-444444444444'
const otherWriter = '55555555-5555-4555-8555-555555555555'
const videoHash = 'a'.repeat(64)
const source = { jobId, videoId, generation: 1, videoHash }
const video = () => ({ id: videoId, content_hash: videoHash })
const job = () => ({ id: jobId, video_id: videoId, generation: 1, status: 'RUNNING', config: { analysis_mode: 'topics' } })
const record = (instruction = '保留完整前提和结论，不超过1分30秒。') => ({ version: 1, ...source, instruction })

class MemoryStorage implements DraftStorage {
  readonly values = new Map<string, string>()
  get length() { return this.values.size }
  key(index: number) { return [...this.values.keys()][index] ?? null }
  getItem(key: string) { return this.values.get(key) ?? null }
  setItem(key: string, value: string) { this.values.set(key, value) }
  removeItem(key: string) { this.values.delete(key) }
}

function fixture() {
  const storage = new MemoryStorage()
  let sequence = 0, time = 100
  const store = new BrowserDraftStore(() => storage, () => ++time,
    () => `66666666-6666-4666-8666-${String(++sequence).padStart(12, '0')}`)
  const save = (data: unknown, kind: DraftKind = 'rough-cut-brief', documentId = jobId, writerId = writer) => {
    const result = store.save(kind, documentId, writerId, data)
    assert.equal(result.error, ''); assert.ok(result.entry)
    return result.entry
  }
  return { store, storage, save }
}

test('a waiting brief binds the exact topic-analysis identity independently of its current status', () => {
  for (const status of ['QUEUED', 'RUNNING', 'REVIEW_READY', 'FAILED', 'CANCELLED']) {
    const current = { ...job(), status }
    assert.deepEqual(waitingRoughCutSource(current, video()), source, status)
    assert.deepEqual(current, { ...job(), status }, 'Deriving the owner does not change the analysis')
  }
})

test('missing or malformed job, video, generation and analysis mode never create a draft owner', () => {
  for (const absent of [null, undefined]) {
    assert.equal(waitingRoughCutSource(absent, video()), null)
    assert.equal(waitingRoughCutSource(job(), absent), null)
  }
  const invalidJobs = [
    { ...job(), id: 'not-a-uuid' }, { ...job(), id: [jobId] }, { ...job(), video_id: otherJobId },
    { ...job(), config: undefined }, { ...job(), config: { analysis_mode: 'products' } },
    ...[0, -1, 1.5, '1', Number.NaN, Number.POSITIVE_INFINITY, Number.MAX_SAFE_INTEGER + 1]
      .map(generation => ({ ...job(), generation })),
  ]
  for (const invalid of invalidJobs) assert.equal(waitingRoughCutSource(invalid as never, video()), null)
  for (const invalid of [{ ...video(), id: 'invalid' }, { ...video(), content_hash: 'A'.repeat(64) },
    { ...video(), content_hash: 'a'.repeat(63) }, { ...video(), content_hash: null }, { ...video(), content_hash: [videoHash] }]) {
    assert.equal(waitingRoughCutSource(job(), invalid as never), null)
  }
})

test('an exact record preserves typed whitespace and newlines while accepting an explicit empty tombstone', () => {
  const instruction = '  先保留前提。\n\n再保留结论。\r\nKeep the original order. 😀  '
  assert.equal(waitingRoughCutText(record(instruction), source), instruction)
  assert.equal(waitingRoughCutText(record(''), source), '')
  assert.equal(waitingRoughCutText(record('x'.repeat(2000)), source), 'x'.repeat(2000))
  assert.equal(waitingRoughCutText(record('😀'.repeat(1000)), source), '😀'.repeat(1000))
})

test('malformed, overlong and merely whitespace records cannot be mistaken for clear or restored text', () => {
  for (const raw of [undefined, null, [], 'brief', {},
    { ...record(), version: 2 }, { ...record(), extra: 'must not be reinterpreted' },
    { ...record(), instruction: null }, { ...record(), instruction: 90 },
    record(' '), record('\n\r\n\t'), record('x'.repeat(2001)), record('😀'.repeat(1001))]) {
    assert.equal(waitingRoughCutText(raw, source), null)
  }
  for (const missing of Object.keys(record())) {
    const raw: Record<string, unknown> = record()
    delete raw[missing]
    assert.equal(waitingRoughCutText(raw, source), null, missing)
  }
})

test('same video in another job, another generation, another video or different source bytes cannot reuse the text', () => {
  for (const changed of [{ jobId: otherJobId }, { videoId: otherJobId }, { generation: 2 },
    { generation: '1' }, { videoHash: 'b'.repeat(64) }]) {
    assert.equal(waitingRoughCutText({ ...record(), ...changed }, source), null)
    assert.equal(waitingRoughCutText({ ...record(''), ...changed }, source), null, 'A foreign clear cannot hide this draft')
  }
})

test('latest lookup chooses the newest valid exact-source record and leaves all entries unchanged', () => {
  const { store, storage, save } = fixture()
  save(record('Earlier own text'))
  save(record('Latest matching text'), 'rough-cut-brief', jobId, otherWriter)
  save({ ...record('Wrong source'), videoHash: 'b'.repeat(64) })
  save({ ...record('Wrong generation'), generation: 2 })
  save({ ...record('Wrong job despite its namespace'), jobId: otherJobId })
  save(record('  '))
  const before = [...storage.values.entries()]
  assert.equal(latestWaitingRoughCutBrief(store, source), 'Latest matching text')
  assert.deepEqual([...storage.values.entries()], before)
  assert.equal(latestWaitingRoughCutBrief(store, { ...source, videoHash: 'c'.repeat(64) }), '')
  assert.equal(latestWaitingRoughCutBrief(store, { ...source, generation: 3 }), '')
})

test('a latest valid empty tombstone hides older saved drafts instead of resurrecting their text', () => {
  const { store, storage, save } = fixture()
  save(record('Earlier text that the user explicitly cleared'))
  save(record(''), 'rough-cut-brief', jobId, otherWriter)
  save({ ...record(''), videoHash: 'b'.repeat(64) })
  const before = [...storage.values.entries()]
  assert.equal(latestWaitingRoughCutBrief(store, source), '')
  assert.equal(store.list('rough-cut-brief', jobId).entries.length, 3)
  assert.deepEqual([...storage.values.entries()], before)
})

test('legacy intent backups and a different analysis namespace are never adopted or removed', () => {
  const { store, storage, save } = fixture()
  save(record('A prior editor backup with similar fields'), 'intent')
  save({ ...record('Same video under a new analysis'), jobId: otherJobId, generation: 2 }, 'rough-cut-brief', otherJobId)
  const before = [...storage.values.entries()]
  assert.equal(latestWaitingRoughCutBrief(store, source), '')
  assert.deepEqual([...storage.values.entries()], before)
  save(record('Current waiting analysis'))
  assert.equal(latestWaitingRoughCutBrief(store, source), 'Current waiting analysis')
  assert.equal(store.list('intent', jobId).entries.length, 1)
})

test('unavailable local storage returns no restored brief without leaking a storage failure', () => {
  const store = new BrowserDraftStore(() => { throw new Error('private storage detail') })
  assert.equal(latestWaitingRoughCutBrief(store, source), '')
})
