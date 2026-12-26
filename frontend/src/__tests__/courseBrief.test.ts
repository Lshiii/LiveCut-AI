import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { parseCourseBrief, matchCutTopics, readBriefDuration, selectQuickRanges } from '../../preview/quickCut.ts'
import { continuousCut, quickCut, refinedCut, replayPath, replayQuery, responsiveCut, selectorBrief, speechCut } from '../../preview/courseExamples.ts'
import { replayPages } from '../../scripts/replayPages.ts'

test('the landing page gives the same actionable one-minute example in both languages', () => {
  for (const lang of ['zh-CN', 'en'] as const) {
    const file = lang === 'zh-CN' ? 'start.html' : 'start.en.html'
    const html = readFileSync(new URL('../../preview/' + file, import.meta.url), 'utf8')
    assert.ok(html.includes(selectorBrief[lang]))
    assert.ok(html.includes('./replay.html?lang=' + lang + '&amp;try=selectors'))
    assert.ok(html.indexOf('id="try-course"') < html.indexOf('id="own-video-ai"'))
    assert.ok(html.indexOf('id="own-video-ai"') < html.indexOf('id="whole-course-cut"'))
    for (const cut of [responsiveCut, speechCut]) {
      const path = replayPath(cut, lang)
      assert.ok(html.includes('href="' + path.replaceAll('&', '&amp;') + '"'))
      assert.equal(replayQuery(new URL(path, 'https://test.invalid/LiveCut-AI/').href).get('cut'), cut)
    }
    const brief = readBriefDuration(selectorBrief[lang])
    assert.equal(brief.seconds, 60)
    const plan = parseCourseBrief(brief.text)!
    assert.deepEqual(plan.topics, ['CSS selectors'])
    assert.deepEqual(plan.unresolved, [])
  }
})

test('both READMEs, the playback guide and landing pages open the same measured example', () => {
  const read = (name: string) => readFileSync(new URL('../../../' + name, import.meta.url), 'utf8')
  const guide = read('docs/first-cut.md')
  const chart = read('docs/images/readme/quick-cut.svg')
  const lengths = quickCut.split(',').map(pair => {
    const [start, end] = pair.split('-').map(Number)
    return end! - start!
  })
  assert.equal(lengths.reduce((a, b) => a + b, 0), 116990)
  assert.deepEqual(Array.from(chart.matchAll(/>(\d+\.\d+)s<\/text>/g), m => Math.round(Number(m[1]) * 1000)), lengths)
  for (const [lang, suffix] of [['zh-CN', ''], ['en', '.en']] as const) {
    const url = 'course' + suffix + '.html'
    assert.equal(replayPath(quickCut, lang), './' + url)
    assert.equal(replayQuery('https://test.invalid/LiveCut-AI/' + url).get('cut'), quickCut)
    const readme = read('README' + suffix + '.md')
    assert.ok(readme.includes('docs/images/readme/quick-cut.svg)](https://lshiii.github.io/LiveCut-AI/' + url + ')'))
    assert.ok(guide.includes(url))
    assert.ok(read('frontend/preview/start' + suffix + '.html').includes('href="./' + url + '"'))
    assert.ok(readme.includes('https://lshiii.github.io/LiveCut-AI/minute' + suffix + '.html'))
  }
})

test('both published comparisons link to the same continuous and human-edited intervals in each language', () => {
  for (const name of ['docs/first-cut.md', 'frontend/preview/README.md']) {
    const guide = readFileSync(new URL('../../../' + name, import.meta.url), 'utf8')
    for (const lang of ['zh-CN', 'en'] as const) {
      for (const cut of [continuousCut, refinedCut]) {
        const url = new URL(replayPath(cut, lang), 'https://lshiii.github.io/LiveCut-AI/')
        assert.ok(guide.includes('](' + url.href + ')'))
      }
    }
  }
})

test('static cards and language variants agree with the actual intervals, not the default replay', () => {
  const template = readFileSync(new URL('../../preview/replay.html', import.meta.url), 'utf8')
  const pages = replayPages(template)
  assert.equal(new Set(pages.map(p => p.fileName)).size, 4)
  for (const { fileName, source } of pages) {
    const url = 'https://lshiii.github.io/LiveCut-AI/' + fileName
    const params = replayQuery(url)
    const cut = params.get('cut')!
    const lang = params.get('lang')!
    assert.ok(cut === quickCut || cut === speechCut)
    const total = cut.split(',').reduce((sum, range) => {
      const [start, end] = range.split('-').map(Number)
      return sum + (end! - start!)
    }, 0)
    const duration = Math.floor(total / 60000) + ':' + ((total % 60000) / 1000).toFixed(3).padStart(6, '0')
    assert.ok(source.includes('<html lang="' + lang + '">'))
    assert.ok(source.includes('property="og:url" content="' + url + '"'))
    assert.ok(source.includes('property="og:image" content="' + url.replace('.html', '.png') + '"'))
    assert.ok(source.match(/property="og:image:alt" content="([^"]*)"/)?.[1]?.includes(duration))
    assert.ok(!source.includes('replay-share.png'))
    assert.equal(source.match(/http-equiv="Content-Security-Policy".*/)?.[0],
      template.match(/http-equiv="Content-Security-Policy".*/)?.[0])
  }
})

test('both README requests split into two search topics without importing a timeline', () => {
  for (const name of ['README.md', 'README.en.md']) {
    const line = readFileSync(new URL('../../../' + name, import.meta.url), 'utf8').split(/\r?\n/)
      .find(s => /^> \*\*(示例要求|Sample brief)\*\*/.test(s))
    assert.ok(line)
    const brief = readBriefDuration(line.replace(/^> \*\*.+?\*\*[\s·]*/, ''))
    assert.equal(brief.seconds, 120)
    const plan = parseCourseBrief(brief.text)!
    assert.deepEqual(plan.topics, ['ul li descendant selector', 'generic message extends success green'])
    assert.deepEqual(plan.exclusions, ['Bootstrap'])
    assert.deepEqual(plan.unresolved, [])
    const cues = ['Bootstrap example.', 'Generic message extends success with green.',
      'Ul li descendant selector.', 'An unrelated chapter.'].map((text, index) => ({
      id: index + 10, start_ms: index * 14000, end_ms: index * 14000 + 4000, text,
    }))
    const cut = matchCutTopics(cues, 60000, plan, 120)!
    assert.deepEqual(selectQuickRanges(cut).map(c => [c.start_ms, c.end_ms]), [[14000, 18000], [28000, 32000]])
    assert.deepEqual(cut.exclusions, [{ text: 'Bootstrap', count: 1 }])
    assert.deepEqual(selectQuickRanges(matchCutTopics(cues.slice(3), 60000, plan, 120)!), [])
  }
})

test('the lecture glossary distinguishes similar contexts and shows otherwise unsupported topics', () => {
  for (const [text, topics] of [
    ['用一分钟解释为什么要给图片写替代文字', ['alternative text']],
    ['讲讲标题、无序列表和超链接', ['largest heading', 'unordered list', 'anchor tag']],
    ['请保留媒体查询和 Sass 变量', ['media query', 'Sass variables']],
    ['请解释 CSS 选择器优先级', ['CSS specificity']],
    ['讲清列表选择器', ['ul li descendant selector']],
    ['解释 CSS 选择器和量子计算', ['CSS selectors']],
    ['Flex 换行与网格列宽', ['flex wrap', 'grid template columns']],
    ['嵌套列表和 Sass 继承', ['nested lists', 'Sass inheritance']],
    ['为什么蓝色规则写在后面，Hello 仍然是红色？', ['why Hello still red blue rule last']],
    ['为什么 Sass 颜色改成蓝色后还是红色？', ['why Sass color still red after changing to blue']],
    ['为什么 Hello 仍然是红色和量子计算', []],
    ['Fluid layouts and adaptive breakpoints', ['Fluid layouts and adaptive breakpoints']],
    ['Explain the list selectors and Sass inheritance', ['ul li descendant selector', 'Sass inheritance']],
  ] as const) assert.deepEqual(parseCourseBrief(readBriefDuration(text).text)?.topics, topics, text)
  const plan = parseCourseBrief('保留图片替代文字和量子计算，跳过猫的例子、橙色、Bootstrap 的讲解')!
  assert.deepEqual(plan.topics, ['alternative text'])
  assert.deepEqual(plan.unresolved, ['量子计算'])
  assert.deepEqual(plan.exclusions, ['cat', 'orange', 'Bootstrap'])
  assert.deepEqual(parseCourseBrief('Explain alternative text. Skip the cat example.')!.exclusions, ['cat'])
  assert.equal(parseCourseBrief('skip Sass'), null)
  assert.deepEqual(parseCourseBrief('嵌套列表 149.9 元')!.unresolved, ['嵌套列表 149.9 元'])
  assert.deepEqual(parseCourseBrief('Sass 变量，跳过 149.9 元')!.exclusions, ['149.9 元'])
})
