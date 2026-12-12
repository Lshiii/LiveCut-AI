import assert from 'node:assert/strict'
import test from 'node:test'
import { matchExclusions, parseCutBrief } from '../../preview/cutExclusions.ts'
import { adjustQuickRange, selectQuickRanges, suggestQuickCut } from '../../preview/quickCut.ts'
import { localSrtForParts } from '../../preview/localCut.ts'

const cues = (...lines: string[]) => lines.map((text, i) =>
  ({ id: i + 1, start_ms: i * 3000, end_ms: i * 3000 + 3000, text }))

test('separate explicit skip clauses from topics without changing ordinary questions', () => {
  const plain = 'Why did we skip the example?  \r\n不要删掉前提。'
  assert.equal(parseCutBrief(plain)!.brief, plain)
  assert.deepEqual(parseCutBrief(plain)!.exclusions, [])
  assert.deepEqual(parseCutBrief('鱼排怎么做\n玉米油怎么用，跳过154.9、右下角、虾', '虾'), {
    topics: ['鱼排怎么做', '玉米油怎么用'], brief: '鱼排怎么做\n玉米油怎么用', exclusions: ['虾', '154.9', '右下角'],
  })
  assert.deepEqual(parseCutBrief('Skip sponsor, keep results. Exclude checkout, orange, red instead.'), {
    topics: ['keep results'], brief: 'keep results', exclusions: ['sponsor', 'checkout', 'orange', 'red instead'],
  })
  assert.deepEqual(parseCutBrief('Explain CSS, SKIP: sponsor\nOmit fees', 'red instead')!.exclusions,
    ['red instead', 'sponsor', 'fees'])
  assert.deepEqual(parseCutBrief('跳过1,154.9，保留做法。不要抽奖')!.exclusions, ['1,154.9', '抽奖'])
})

test('empty, invalid or excessive exclusions never fall back to a positive topic', () => {
  for (const text of ['skip giveaway', '素描，跳过', 'CSS, skip !!!', 'Keep CSS\nskip A,B,C,D,E,F']) {
    assert.equal(suggestQuickCut(cues('CSS.'), 3000, text, 20), null)
  }
  for (const field of ['x'.repeat(101), 'a\nb\nc\nd\ne\nf', '...', 'X\n--']) {
    assert.equal(suggestQuickCut(cues('CSS.'), 3000, 'CSS', 20, field), null)
  }
  assert.equal(parseCutBrief('1\n2\n3\n4\n5\nskip ads')!.topics.length, 5)
})

test('filters preserve word and numeric boundaries, width, case and phrases across nearby cues', () => {
  const source = cues('Category.', 'Ｃａｔ.', 'A red,', 'instead of blue.', '抽', '奖开始。', '１９.９９元。', '9元。',
    'CS50.', '1,154.9.', '154.9.', '500mL.', '1500mL.')
  const result = matchExclusions(source, ['cat', 'red instead', '抽奖', '9', '500'])
  assert.deepEqual(result.blocked, [false, true, true, true, true, true, false, true, false, false, false, true, false])
  assert.deepEqual(result.rules.map(r => r.count), [1, 1, 1, 1, 1])
  assert.deepEqual(matchExclusions(source, ['154.9']).blocked.map((b, i) => b ? i : -1).filter(i => i >= 0), [10])
  assert.deepEqual(matchExclusions(cues('word.', 'boundary.'), ['word boundary']).blocked, [false, false])
})

test('skip clauses consume no time share and neither merged selections nor trims can cross a hidden sentence', () => {
  const source = cues('Blue:', 'pencils.', 'Sponsor.', 'Red:', 'markers.')
  const withRule = suggestQuickCut(source, 15000, 'pencils\nmarkers\nSkip sponsor', 12)!
  const ranges = selectQuickRanges(withRule)
  assert.deepEqual(withRule, suggestQuickCut(source, 15000, 'pencils\nmarkers', 12, 'sponsor'))
  assert.equal(withRule.excludedCount, 1)
  assert.deepEqual(ranges.map(r => [r.first, r.last]), [[1, 2], [4, 5]])
  assert.doesNotMatch(localSrtForParts(source, ranges), /sponsor/i)
  const spare = suggestQuickCut(source, 15000, 'pencils\nmarkers', 30, 'sponsor')!
  assert.equal(adjustQuickRange(spare, selectQuickRanges(spare), 0, 'addAfter'), null)
  assert.equal(adjustQuickRange(spare, selectQuickRanges(spare), 1, 'addBefore'), null)
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 15000, 'pencils markers', 30, 'sponsor')!), [])
})

test('suppress conflicting and overlapping hits in every alternative, including the final clipped cue', () => {
  const source = cues('Canvas.', 'Canvas sale.', 'Canvas.', 'Canvas sale.', 'Canvas.')
  source[1]!.end_ms = 7500
  const cut = suggestQuickCut(source, 14000, 'canvas', 50, 'sale\nnot in the source')!
  assert.equal(cut.excludedCount, 3)
  assert.deepEqual(cut.exclusions.map(r => r.count), [2, 0])
  assert.deepEqual(cut.topics[0]!.choices.map(c => c.first).sort(), [1, 5])
  for (const i of [0, 1]) assert.doesNotMatch(localSrtForParts(source, selectQuickRanges(cut, [i])), /sale/)
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 14000, 'canvas, skip canvas', 20)!), [])
})

test('a short Chinese question can match its subject while exact product labels stay indivisible', () => {
  const source = cues('鱼排清蒸。', '玉米。', '米油。', '玉米油用来炒菜。', '促销价154.9元。')
  const cut = suggestQuickCut(source, 15000, '鱼排怎么做\n玉米油怎么用\n跳过154.9', 10)!
  assert.deepEqual(cut.topics.map(t => t.choices[0]!.evidence.id), [1, 4])
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source.slice(0, 3), 9000, '玉米油', 10)!), [])
})

test('nearby context cannot count as selected evidence or bypass a numeric or duration constraint', () => {
  const source = cues('Camera.', 'Batteries.', 'Because of the cold.', 'Batteries are 39 yuan.')
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 12000, 'why camera batteries', 3)!), [])
  assert.deepEqual(selectQuickRanges(suggestQuickCut(source, 12000, 'why camera 39', 12)!), [])
})
