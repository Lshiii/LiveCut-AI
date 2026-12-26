import assert from 'node:assert/strict'
import test from 'node:test'
import { captionHints, localTopics, suggestQuickCut } from '../../preview/quickCut.ts'

const captions = (rows: string[]) => rows.map((text, i) => ({
  id: i + 1, start_ms: i * 5000, end_ms: i * 5000 + 2000, text,
}))
const text = ['CSS selectors.', 'CSS selectors again.', 'CSS styles.', 'CSS styles.',
  'These styles.', 'Other styles.', 'CSS sponsor.', 'CSS sponsor.']

test('local matching separates compact lists without splitting an amount, comparison or quote', () => {
  assert.deepEqual(localTopics(['把玉米油和鱼柳剪到一起', '玉米油']), ['玉米油', '鱼柳'])
  assert.deepEqual(localTopics(['鱼柳、玉米油以及海参']), ['鱼柳', '玉米油', '海参'])
  assert.deepEqual(localTopics(['embedding 和 reranker']), ['embedding', 'reranker'])
  assert.deepEqual(localTopics(['Keep HTML, CSS selectors, and Sass inheritance.']), ['HTML', 'CSS selectors', 'Sass inheritance'])
  for (const line of ['500ml 茶和牛奶', '千克与克', 'Bootstrap 和 Qwen3', '玉米油和鱼柳的区别', '为什么要分开读和写',
    '“鱼排和鱼柳”', '《战争与和平》', '你参与过吗', '参加与否', '中华人民共和国', '对比红色与蓝色', '茶和牛奶',
    'tea and five dollars', 'Between reading and writing', 'Compare CSS and HTML', 'one and two', 'Sass, CSS']) {
    assert.deepEqual(localTopics([line]), [line], line)
  }
})

test('repeated caption phrases are playable excerpts without crossing an exclusion or a line break', () => {
  const cut = suggestQuickCut(captions([...text, 'CSS secret.', 'CSS secret.']), 40000,
    '讲清 CSS 选择器', 20, 'sponsor')!
  assert.equal(cut.topics[0]!.choices.length, 0)
  const before = structuredClone(cut)
  const [hints] = captionHints(cut)
  assert.equal(hints![0], 'CSS selectors')
  assert.ok(hints!.every(term => text.filter(line => line.includes(term)).length >= 2))
  assert.doesNotMatch(hints!.join(' '), /secret|sponsor/)
  assert.deepEqual(cut, before)
  const split = suggestQuickCut(captions(['CSS', 'selectors.', 'CSS.', 'selectors.']), 30000, 'CSS 选择器', 20)!
  assert.ok(!captionHints(split)[0]?.includes('CSS selectors'))
})

test('irrelevant words, repeated text in one cue and unplayable cues never offer a topic', () => {
  const once = suggestQuickCut(captions(['CSS CSS CSS.', 'HTML lecture.', 'HTML lecture.']), 15000, 'CSS 选择器', 20)!
  assert.deepEqual(captionHints(once)[0], [])
  assert.deepEqual(captionHints(suggestQuickCut(captions(text), 50000, 'CSS selectors', 60)!), [])
  assert.deepEqual(captionHints(suggestQuickCut(captions(text), 50000, 'CSS selectors', 1)!), [])
})

test('never offer a relaxed price, product ID, number or unit', () => {
  const cues = captions(['Tea bags.', 'Tea bags.', '茶叶半斤。', '茶叶半斤。'])
  for (const topic of ['Tea 500ml', 'Tea １９.９元', 'Tea Qwen3', 'Tea $12', 'Tea five liters', '茶叶三斤', '茶叶九折']) {
    const cut = suggestQuickCut(cues, 20000, topic, 20)!
    assert.deepEqual(captionHints(cut), [], topic)
    assert.deepEqual(cut.topics[0]!.related, [], topic)
  }
})

test('only a missed topic can be retried and only with terms from its own matches', () => {
  const cues = captions(['Fresh cache.', 'Fresh cache.', 'Old contract.', 'Old contract.'])
  const cut = suggestQuickCut(cues, 20000, 'cache 复用\ncontract\nCSS 选择器', 20)!
  const found = captionHints(cut)
  assert.ok(found[0]!.includes('Fresh cache'))
  assert.ok(found[0]!.every(label => /cache/i.test(label)))
  assert.deepEqual(found.slice(1), [[], []])
})
