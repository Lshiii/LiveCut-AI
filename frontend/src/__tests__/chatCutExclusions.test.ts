import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import test from 'node:test'
import { makeChatCut, readChatCut, type ChatCutRequest } from '../../preview/localChatCut.ts'

const source = ['Open.', 'Violet.', 'Close.'].map((text, i) =>
  ({ id: i + 1, start_ms: i * 2000, end_ms: i * 2000 + 2000, text }))
const brief = 'Keep the explanation.'
const select = (exclusions: readonly string[], keywords = '') =>
  makeChatCut(source, 6000, brief, 'en', 8, keywords, exclusions)
const answer = (cut: ChatCutRequest, ranges: number[][]) =>
  readChatCut(cut, JSON.stringify({ id: cut.id, ranges }))

test('without exclusions the full and keyword prompts keep their original bytes and identities', () => {
  for (const [keyword, id, digest] of [
    ['', 'e3f4e19aee2746083f364d1e', '88501f920414283617f4edd8f681f2ecd2fedeee68db3fbacecf085683fb23ca'],
    ['open', '64f59cf3145b5a73a56aded1', '9ae052c0ae1eb1453c71e43d84005f5ec78d425daed68b0451e5050e817bb151'],
  ] as const) {
    const original = makeChatCut(source, 6000, brief, 'en', 8, keyword)!
    assert.deepEqual(select([], keyword), original)
    assert.equal(original.excludedCount, 0)
    assert.equal(original.id, id)
    assert.equal(createHash('sha256').update(original.prompt).digest('hex'), digest)
  }
})

test('excluded sentences divide both full prompts and a single keyword window into separate editable ranges', () => {
  for (const keyword of ['', 'Open']) {
    const cut = select(['VIOLET', 'privateMarker'], keyword)!
    assert.equal(cut.count, 3)
    assert.equal(cut.excludedCount, 1)
    assert.deepEqual(cut.missedExclusions, ['privateMarker'])
    assert.equal(cut.includedCount, 2)
    assert.deepEqual(cut.sections, [1, 0, 2])
    assert.ok(Object.isFrozen(cut.sections))
    assert.doesNotMatch(cut.prompt, /violet|privateMarker/i)
    assert.match(cut.prompt, /one section with no missing positions/)
    assert.equal(cut.prompt.match(/--- SECTION ---/g)?.length, 2)
    assert.deepEqual([...cut.prompt.matchAll(/^(\d+) /gm)].map(m => Number(m[1])), [1, 3])
    for (const range of [[2, 2], [1, 2], [2, 3], [1, 3]]) {
      assert.deepEqual(answer(cut, [range]), { ok: false, error: 'range' })
    }
    assert.deepEqual(answer(cut, [[1, 1], [3, 3]]), {
      ok: true, durationMs: 4000, ranges: [
        { first: 1, last: 1, start_ms: 0, end_ms: 2000 },
        { first: 3, last: 3, start_ms: 4000, end_ms: 6000 },
      ],
    })
  }
})

test('exclude entire sentences and long overlapping captions before presenting the first usable position', () => {
  const cut = makeChatCut([
    { id: 7, start_ms: 15000, end_ms: 16000, text: '保留这一句。' },
    { id: 4, start_ms: 3000, end_ms: 4000, text: '这里开始' },
    { id: 5, start_ms: 4000, end_ms: 5400, text: '抽奖。' },
    { id: 3, start_ms: 0, end_ms: 15000, text: '长字幕。' },
    { id: 6, start_ms: 12000, end_ms: 13000, text: '重叠内容。' },
    { id: 8, start_ms: 16000, end_ms: 17000, text: '抽奖。' },
  ], 16000, '保留说明', 'zh-CN', 30, '', ['抽奖'])!
  assert.equal(cut.count, 5)
  assert.equal(cut.excludedCount, 4)
  assert.equal(cut.includedCount, 1)
  assert.doesNotMatch(cut.prompt, /长字幕|这里开始|抽奖|重叠内容/)
  assert.match(cut.prompt, /不能跨越省略的序号/)
  assert.match(cut.prompt, /"ranges":\[\[5,5\]\]/)
  assert.match(cut.prompt, /5 15-16 "保留这一句。"/)
  assert.deepEqual(answer(cut, [[1, 1]]), { ok: false, error: 'range' })
  assert.equal(answer(cut, [[5, 5]]).ok, true)
})

test('a word at the end of a sentence withholds the preceding unfinished caption too', () => {
  const cut = makeChatCut([
    { id: 1, start_ms: 0, end_ms: 2000, text: 'Here are the' },
    { id: 2, start_ms: 2100, end_ms: 4000, text: 'sponsors.' },
    { id: 3, start_ms: 4200, end_ms: 6000, text: 'Continue the lecture.' },
  ], 6000, brief, 'en', 30, '', ['sponsors'])!
  assert.equal(cut.excludedCount, 2)
  assert.doesNotMatch(cut.prompt, /Here are the|sponsors/i)
  assert.deepEqual(cut.sections, [0, 0, 1])
  assert.deepEqual(answer(cut, [[1, 1]]), { ok: false, error: 'range' })
})

test('disjoint keyword windows stay separate even if filtered positions are consecutive', () => {
  const cut = makeChatCut([
    { id: 1, start_ms: 0, end_ms: 2000, text: 'Open.' },
    { id: 2, start_ms: 91000, end_ms: 92000, text: 'Close.' },
  ], 92000, brief, 'en', 180, 'Open\nClose', ['Violet'])!
  assert.deepEqual(cut.sections, [1, 2])
  assert.deepEqual(answer(cut, [[1, 2]]), { ok: false, error: 'range' })
  assert.equal(answer(cut, [[1, 1], [2, 2]]).ok, true)
})

test('a hidden match cannot open a keyword window or count as a requested phrase', () => {
  const data = [
    { id: 1, start_ms: 0, end_ms: 1000, text: 'Open.' },
    { id: 2, start_ms: 90000, end_ms: 91000, text: 'Private context.' },
    { id: 3, start_ms: 95000, end_ms: 96000, text: 'Violet keynote.' },
    { id: 4, start_ms: 180000, end_ms: 185000, text: 'Close.' },
  ]
  const cut = makeChatCut(data, 200000, brief, 'en', 180, 'Open\nKeynote\nClose', ['Violet'])!
  assert.deepEqual(cut.missingKeywords, ['Keynote'])
  assert.equal(cut.excludedCount, 1)
  assert.deepEqual(cut.sections, [1, 0, 0, 2])
  assert.doesNotMatch(cut.prompt, /Private context|Violet|keynote/i)
  assert.equal(makeChatCut(data, 200000, brief, 'en', 180, 'Keynote', ['Violet']), null)
})

test('exclusion changes invalidate stale replies even with identical visible positions', () => {
  const cut = select(['Violet'])!
  for (const other of [select(['Violet', 'unknown'])!, select([])!, select(['Violet'], 'Open')!]) {
    assert.deepEqual(readChatCut(other, JSON.stringify({ id: cut.id, ranges: [[1, 1]] })), { ok: false, error: 'mismatch' })
  }
})

test('reject malformed, excessive and all-blocked exclusions instead of exposing the full transcript', () => {
  for (const invalid of [null, 'Violet', [false], [''], ['  '], ['x'.repeat(101)], ['a', 'b', 'c', 'd', 'e', 'f']]) {
    assert.equal(select(invalid as string[]), null)
  }
  assert.equal(select(['Open', 'Violet', 'Close']), null)
  assert.ok(select(['x'.repeat(100), 'a', 'b', 'c', 'd']))
})
