// Optional regression check against a local copy of CS50 Web 2020 Lecture 0.
// Never downloads media, sends captions, runs a model or writes a draft.
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { readFileSync, statSync } from 'node:fs'
import { parseLocalSrt } from '../preview/localCut.ts'
import { courseExample, selectorBrief } from '../preview/courseExamples.ts'
import { captionHints } from '../preview/captionHints.ts'
import { makeChatCut, readChatCut } from '../preview/localChatCut.ts'
import { suggestQuickCut, selectQuickRanges, parseCourseBrief, readBriefDuration, matchCutTopics } from '../preview/quickCut.ts'

const file = process.argv[2]
assert.ok(file, 'Pass the path to lecture0.srt as the only argument.')
assert.equal(statSync(file).size, 219102, 'Expected the original English SRT with UTF-8 BOM.')
const bytes = readFileSync(file)
assert.equal(createHash('sha256').update(bytes).digest('hex'), '28bfbb9b65d69f4c11fb57e70c211ce6f17b50cf54d3ec472be77c6958994d32')
const cues = parseLocalSrt(bytes.toString('utf8'))
assert.equal(cues.length, 2350)
const durationMs = 7411625

// Model a viewer dropping the original video and SRT into the local editor.
// No course glossary here. A viewer explicitly chooses a caption phrase.
const local = readBriefDuration(selectorBrief['zh-CN'])
const miss = suggestQuickCut(cues, durationMs, local.text, local.seconds, 'Bootstrap')
assert.equal(selectQuickRanges(miss).length, 0)
const offered = captionHints(miss)[0]
assert.equal(offered[0], 'CSS selectors')
const retry = suggestQuickCut(cues, durationMs, offered[0], local.seconds, 'Bootstrap')
assert.deepEqual(selectQuickRanges(retry).map(r => [r.start_ms, r.end_ms]), [[4614000, 4665280]])
assert.deepEqual(retry.exclusions, miss.exclusions)
console.log('Local caption retry:', offered[0], '51280 ms')

// Paste the actual README briefs into the course entry. The glossary can
// supply only search terms, so require the evidence in the resulting cut.
for (const [lang, readme] of [['zh-CN', 'README.md'], ['en', 'README.en.md']]) {
  const line = readFileSync(new URL('../../' + readme, import.meta.url), 'utf8').split(/\r?\n/)
    .find(s => /^> \*\*(示例要求|Sample brief)\*\*/.test(s))
  assert.ok(line, 'Missing sample brief in ' + readme)
  const brief = line.replace(/^> \*\*.+?\*\*[\s·]*/, '')
  const target = readBriefDuration(brief)
  assert.equal(target.seconds, 120)
  const plan = parseCourseBrief(target.text)
  assert.ok(plan)
  assert.deepEqual(plan.unresolved, [])
  assert.deepEqual(plan.exclusions, ['Bootstrap'])
  const cut = matchCutTopics(cues, durationMs, plan, target.seconds)
  assert.ok(cut)
  const ranges = selectQuickRanges(cut)
  assert.equal(ranges.length, 2)
  assert.equal(ranges.reduce((sum, part) => sum + part.end_ms - part.start_ms, 0), 117230)
  for (const [first, last] of [[1523, 1525], [1531, 1535], [2286, 2292], [2296, 2303]]) {
    assert.ok(ranges.some(r => r.first <= first && r.last >= last))
  }
  const focused = makeChatCut(cues, durationMs, plan.brief, lang, target.seconds, '', plan.exclusions, ranges)
  assert.ok(focused && !/bootstrap/i.test(focused.prompt))
  const positions = ranges.map(r => [r.first, r.last])
  assert.ok(readChatCut(focused, JSON.stringify({ id: focused.id, ranges: positions })).ok)
  console.log(readme, '117230 ms', positions, focused.includedCount, 'prompt cues')
}

// One-based caption positions. Only the topics, excluded phrases and limit go into search.
// These developer-selected examples are known to the algorithm's authors.
const cases = [
  {
    briefZh: '用两分钟讲清嵌套列表和 Sass 继承',
    topics: ['nested lists', 'Sass inheritance'], limit: 120,
    // Nested list example and the introduction to inheritance with alert messages.
    keep: [[1496, 1498], [1500, 1501], [2259, 2261], [2266, 2269]],
    exclude: [[1, 1450], [1550, 2200], [2310, 2350]],
  },
  {
    briefZh: '用一分钟解释为什么要给图片写替代文字',
    topics: ['alternative text'], limit: 60,
    // Fallback text, the screen reader use case and the cat example.
    keep: [[363, 365], [368, 369], [371, 375]],
    exclude: [[1, 335], [400, 2350]],
  },
  {
    briefZh: '讲讲 Flex 换行和网格列宽，90 秒以内',
    briefEn: 'Explain flex wrap and grid template columns in 90 seconds.',
    topics: ['flex wrap', 'grid template columns'], limit: 90,
    // Wrapping, two fixed-width columns and the automatically sized third.
    keep: [[1786, 1790], [1846, 1854]],
    exclude: [[1, 1735], [1883, 2350]],
  },
  {
    briefZh: '讲讲标题、无序列表和超链接，成片120秒',
    topics: ['largest heading', 'unordered list', 'anchor tag'], limit: 120,
    // Heading levels, ol vs ul, the anchor and its destination.
    keep: [[238, 240], [309, 312], [430, 434]],
    exclude: [[1, 213], [336, 414], [462, 2350]],
  },
  {
    topics: ['ul li descendant selector', 'generic message extends success green'], limit: 120,
    skip: ['Bootstrap', 'orange', 'red instead'],
    keep: [[1523, 1525], [1531, 1535], [2286, 2292], [2296, 2303]],
    exclude: [[1887, 1897], [2308, 2311], [2331, 2350]],
  },
  {
    briefZh: '用一分钟讲清图片替代文字，跳过猫的例子。',
    briefEn: 'Explain alternative text in one minute. Skip the cat example.',
    topics: ['alternative text'], limit: 60, skip: ['cat'],
    keep: [[363, 365], [368, 369], [371, 373]],
    exclude: [[357, 360], [374, 375], [391, 399]],
  },
  {
    briefZh: '网格列宽，跳过 Flex，成片90秒',
    topics: ['grid template columns'], limit: 90, skip: ['Flex'],
    keep: [[1846, 1854]], exclude: [[1786, 1790]],
  },
  // Both passages mention the color staying red. In one it is a selector
  // priority issue, in the other the stylesheet needs recompiling.
  {
    briefZh: '为什么蓝色规则写在后面，Hello 仍然是红色？成片25秒',
    topics: ['Why is Hello still red when the blue rule comes last?'], limit: 25,
    keep: [[1462, 1465]], exclude: [[2133, 2154]],
  },
  {
    briefZh: '为什么 Sass 颜色改成蓝色后还是红色？成片25秒',
    topics: ['Why is the Sass color still red after changing to blue?'], limit: 25,
    keep: [[2145, 2150]], exclude: [[1441, 1465]],
  },
]

for (const [index, { topics, limit, keep, exclude, skip = [], briefZh, briefEn }] of cases.entries()) {
  const brief = topics.join('\n')
  const cut = suggestQuickCut(cues, durationMs, brief, limit, skip.join('\n'))
  assert.ok(cut)
  assert.ok(cut.topics.every(t => t.choices.length))
  const ranges = selectQuickRanges(cut)
  for (const request of [briefZh, briefEn].filter(Boolean)) {
    const target = readBriefDuration(request)
    assert.equal(target.seconds, limit, request)
    const plan = parseCourseBrief(target.text)
    assert.ok(plan)
    assert.deepEqual(plan.unresolved, [], request)
    assert.deepEqual(plan.exclusions, skip, request)
    const translated = matchCutTopics(cues, durationMs, plan, target.seconds)
    assert.ok(translated)
    const positions = parts => parts.map(r => [r.first, r.last])
    assert.deepEqual(positions(selectQuickRanges(translated)), positions(ranges), request)
  }
  // The first five cases are published presets with clip descriptions in both languages.
  if (index < 5) {
    const key = ranges.map(r => r.start_ms + '-' + r.end_ms).join(',')
    const example = courseExample(key)
    assert.equal(example?.kind, 'local', 'Missing replay summary for ' + key)
    for (const language of ['en', 'zh-CN']) assert.equal(example[language].names.length, ranges.length)
  }
  const totalMs = ranges.reduce((sum, part) => sum + part.end_ms - part.start_ms, 0)
  const focused = makeChatCut(cues, durationMs, brief, 'en', limit, '', skip, ranges)
  assert.ok(focused && focused.includedCount < cues.length)
  const positions = ranges.map(r => [r.first, r.last])
  assert.ok(readChatCut(focused, JSON.stringify({ id: focused.id, ranges: positions })).ok)
  for (const [first, last] of positions) assert.ok(focused.sections.slice(first - 1, last).every(Boolean))
  for (const group of cut.boundaries.filter(g => g.blocked)) {
    assert.ok(focused.sections.slice(group.first, group.last + 1).every(section => section === 0))
  }
  console.log(topics.join(' + '), skip.length ? 'skip ' + skip.join(', ') : '', totalMs + ' ms', ranges.map(r => [r.first, r.last]))
  if (skip.length) {
    const inline = suggestQuickCut(cues, durationMs, brief + '\nSkip ' + skip.join(', '), limit)
    assert.deepEqual(inline?.topics, cut.topics)
    assert.ok(cut.exclusions.every(rule => rule.count > 0))
    const prompt = makeChatCut(cues, durationMs, brief, 'en', limit, '', skip)
    assert.ok(prompt)
    const reply = ranges => readChatCut(prompt, JSON.stringify({ id: prompt.id, ranges }))
    assert.ok(reply(ranges.map(r => [r.first, r.last])).ok)
    assert.equal(prompt.excludedCount, cut.excludedCount)
    for (const topic of cut.topics) {
      for (const { first, last } of topic.choices) {
        const text = cues.slice(first - 1, last).map(c => c.text).join(' ')
        for (const phrase of skip) assert.doesNotMatch(text, new RegExp('\\b' + phrase.replaceAll(' ', '\\W+') + '\\b', 'i'))
      }
    }
    for (const group of cut.boundaries.filter(g => g.blocked)) {
      assert.equal(reply([[group.first + 1, group.last + 1]]).ok, false)
    }
  }
  assert.ok(totalMs > 0 && totalMs <= limit * 1000)
  assert.ok(ranges.every((r, i) => r.start_ms >= (ranges[i - 1]?.end_ms ?? 0)
    && r.end_ms > r.start_ms && r.end_ms <= durationMs))
  function checkCoverage([first, last], required) {
    const start = cues[first - 1].start_ms
    const end = Math.max(...cues.slice(first - 1, last).map(c => c.end_ms))
    const overlap = ranges.reduce((sum, part) =>
      sum + Math.max(0, Math.min(end, part.end_ms) - Math.max(start, part.start_ms)), 0)
    assert.equal(overlap, required ? end - start : 0, 'Unexpected coverage of cues ' + first + '–' + last)
  }
  for (const pair of keep) checkCoverage(pair, true)
  for (const pair of exclude) checkCoverage(pair, false)
}
