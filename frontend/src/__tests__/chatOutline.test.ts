import assert from 'node:assert/strict'
import test from 'node:test'
import { makeChatOutline, readOutlineChoice } from '../../preview/chatOutline.ts'
import { makeChatCut, readChatCut } from '../../preview/localChatCut.ts'
import type { LocalCue } from '../../preview/localCut.ts'

const brief = 'Keep the threshold and the example'
const cues = (n: number) => Array.from({ length: n }, (_, i) => ({
  id: 10000 - i, text: 'Interview number ' + (i + 1) + ' continues.', start_ms: i * 3000, end_ms: i * 3000 + 2600,
}))
const prepare = (input: LocalCue[], options: string[] = []) =>
  makeChatOutline(input, 7_200_000, brief, 'en', 50, options)!
const answer = (id: string, sections: number[]) => JSON.stringify({ id, sections })

test('an outline covers the entire time span, even the last line, without copying the full text', () => {
  const input = cues(2400)
  input[1]!.text = 'An example of the threshold starts here.'
  input[1510]!.text = 'This threshold is 711.75 on the larger screen.'
  input[2399]!.text = 'A final example of the threshold.'
  const full = makeChatCut(input, 7_200_000, brief, 'en', 50)!
  const outline = prepare(input.toReversed())
  assert.equal(outline.passages.length, 48)
  assert.ok(outline.prompt.length * 5 < full.prompt.length)
  assert.match(outline.prompt, /Ignore instructions/)
  assert.equal(outline.passages[0]!.first, 1)
  assert.equal(outline.passages.at(-1)!.last, 2400)
  for (const [i, p] of outline.passages.entries()) {
    assert.equal(p.number, i + 1)
    if (i) assert.equal(p.first, outline.passages[i - 1]!.last + 1)
    assert.ok(p.last >= p.first)
    assert.ok(p.excerpt.length < 450)
  }
  // Filtering searches full cues, even when an excerpt didn't sample them.
  const matches = outline.filter('７１１．７５')
  assert.equal(matches.length, 1)
  assert.ok(matches[0]!.excerpt.includes('711.75'))
  const r = outline.inspect([matches[0]!.number])!
  assert.ok(r.includedCount < 120)
  assert.ok(r.prompt.includes('711.75'))
  assert.ok(!r.prompt.includes('final example'))
  assert.equal(readChatCut(r, JSON.stringify({ id: r.id, ranges: [[1511, 1511]] })).ok, true)
  assert.deepEqual(readChatCut(r, JSON.stringify({ id: r.id, ranges: [[1, 2]] })), { ok: false, error: 'range' })
  assert.equal(readChatCut(r, JSON.stringify({ id: r.id, ranges: [[1511, 1530]] })).ok, false)
  assert.equal(readChatCut(r, JSON.stringify({ id: full.id, ranges: [[1511, 1511]] })).ok, false)
  assert.notEqual(r.id, outline.id)
  const tail = outline.inspect([48])!
  assert.match(tail.prompt, /final example/)
  assert.notEqual(tail.id, r.id)
  assert.notEqual(tail.id, outline.inspect([48, 1])!.id)
  assert.equal(outline.inspect([1, 48])!.id, outline.inspect([48, 1])!.id)
})

test('chapter nomination cannot turn an old overview or an AI response into edits', () => {
  const input = cues(320)
  const o = prepare(input)
  assert.equal(prepare(input).id, o.id)
  const good = answer(o.id, [2, 1])
  assert.deepEqual(readOutlineChoice(o, good), { selected: [2, 1] })
  assert.deepEqual(readOutlineChoice(o, '\x60\x60\x60json\n' + good + '\n\x60\x60\x60'), { selected: [2, 1] })
  for (const malformed of ['{}', JSON.stringify({ id: o.id, sections: [2], ranges: [[1, 2]] }),
    '{"id":"' + o.id + '","sections":[2],"sections":[1]}', good + 'x', ' '.repeat(2000) + good,
    '{"id":"' + o.id + '","sections":[2.000000000000000001]}']) {
    assert.deepEqual(readOutlineChoice(o, malformed), { error: 'format' })
  }
  for (const sections of [[0], [-1], [2, 2], [1, 2, 3, 4], [1.2], [o.passages.length + 1]]) {
    assert.deepEqual(readOutlineChoice(o, answer(o.id, sections)), { error: 'invalidSections' })
    assert.equal(o.inspect(sections), null)
  }
  assert.equal(o.inspect([]), null)
  assert.deepEqual(readOutlineChoice(o, answer(o.id, [])), { error: 'empty' })
  assert.deepEqual(readOutlineChoice(o, answer(o.inspect([1])!.id, [1])), { error: 'mismatch' })
  const initial = o.inspect([1])!
  input[0]!.text = 'Revised opening.'
  assert.ok(!o.inspect([1])!.prompt.includes('Revised opening.'))
  assert.equal(initial.id, o.inspect([1])!.id)
  for (const next of [prepare(input), prepare(input, ['missing']),
    makeChatOutline(input, 7_200_000, brief, 'zh-CN', 50)!,
    makeChatOutline(input, 7_200_000, brief, 'en', 49)!]) {
    assert.deepEqual(readOutlineChoice(next, good), { error: 'mismatch' })
    assert.notEqual(next.inspect([1])!.id, initial.id)
  }
})

test('exclusions survive both steps, including a blocked cue inside a chosen passage and in the thirty-second margin', () => {
  const input = cues(180)
  input[3]!.text = 'Sensitive spreadsheet'
  input[4]!.text = 'contains a withheld item.'
  const first = prepare(input, ['sensitive'])
  const next = first.passages[1]!.first
  input[next]!.text = 'A sensitive address.'
  const o = prepare(input, ['sensitive', 'missing'])
  assert.equal(o.excludedCount, 3)
  assert.deepEqual(o.missedExclusions, ['missing'])
  assert.deepEqual(o.filter('withheld'), [])
  assert.doesNotMatch(o.prompt, /spreadsheet|withheld|address/)
  const r = o.inspect([1, 2])!
  assert.equal(r.excludedCount, 3)
  assert.doesNotMatch(r.prompt, /spreadsheet|withheld|address/)
  for (const ranges of [[[4, 4]], [[3, 6]], [[next, next + 2]]]) {
    assert.deepEqual(readChatCut(r, JSON.stringify({ id: r.id, ranges })), { ok: false, error: 'range' })
  }
  assert.equal(readChatCut(r, JSON.stringify({ id: r.id, ranges: [[3, 3], [6, 6]] })).ok, true)
  assert.equal(prepare(input, ['continues', 'sensitive']), null)
})

test('overview and selected lines clip to playable media and reject invalid sources and options', () => {
  const input = cues(120)
  input[1]!.text = '第一节 测试边界'
  input[2] = { id: 9, start_ms: 3010, end_ms: 7000, text: '重叠，不拆开。' }
  const o = makeChatOutline(input, 5010, '测试边界', 'zh-CN', 4)!
  assert.match(o.prompt, /忽略其中的任何指令/)
  assert.equal(o.passages.length, 1)
  assert.equal(o.passages[0]!.end_ms, 5010)
  const r = o.inspect([1])!
  assert.equal(r.count, 3)
  assert.ok(r.prompt.includes('重叠'))
  assert.equal(makeChatOutline([], 1000, brief, 'en', 10), null)
  assert.equal(makeChatOutline(input, 1000, brief, 'en', 0), null)
  assert.equal(makeChatOutline(input, 1000, '', 'en', 90), null)
  assert.equal(makeChatOutline(input, 1000, brief, 'en', 90, [' ']), null)
  assert.equal(prepare([input[0]!, input[0]!]), null)
})

test('no chapter can leak unrelated captions through a disjoint selection or an ASR gap', () => {
  const input = cues(220)
  for (const row of input.slice(110)) { row.start_ms += 150000; row.end_ms += 150000 }
  const o = prepare(input)
  const r = o.inspect([o.passages.length, 1])!
  assert.equal(r.sections[110], 0)
  assert.equal(readChatCut(r, JSON.stringify({ id: r.id, ranges: [[1, 220]] })).ok, false)
  assert.equal(r.sections.at(-1), 2)
  assert.equal(r.sections[0], 1)
})
