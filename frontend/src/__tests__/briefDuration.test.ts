import assert from 'node:assert/strict'
import test from 'node:test'
import { readBriefDuration } from '../../preview/briefDuration.ts'
import { parseCutBrief } from '../../preview/cutExclusions.ts'

test('explicit cut durations leave the source query and exclusions intact', () => {
  for (const [input, seconds, text] of [
    ['用两分钟讲清嵌套列表和 Sass 继承，跳过 Bootstrap', 120, '讲清嵌套列表和 Sass 继承，跳过 Bootstrap'],
    ['图片的替代文字，两分钟以内', 120, '图片的替代文字'],
    ['用 1 分 30 秒，保留示例', 90, '保留示例'],
    ['剪成45秒，介绍网格', 45, '介绍网格'],
    ['剪到 15 秒以内，讲清缓存复用', 15, '讲清缓存复用'],
    ['保留 Sass，剪辑至一分半', 90, '保留 Sass'],
    ['剪成一条 90 秒的入门教程。保留例子。', 90, '入门教程。保留例子。'],
    ['剪一条 60 秒的商品介绍。', 60, '商品介绍。'],
    ['保留 HTML，成片 30 秒，跳过广告', 30, '保留 HTML，跳过广告'],
    ['成片不超过一分钟，保留折扣', 60, '保留折扣'],
    ['Sass\nCSS\n不要超过90秒', 90, 'Sass\nCSS\n'],
    ['Sass，九十秒以内，跳过 Bootstrap', 90, 'Sass，跳过 Bootstrap'],
    ['剪成一百八十秒', 180, ''],
    ['嵌套列表，成片１分３０秒。', 90, '嵌套列表。'],
    ['成片半分钟，讲清 149.9 元和 500 ml', 30, '讲清 149.9 元和 500 ml'],
    ['CSS，成片不超过一分半', 90, 'CSS'],
    ['用一分三十秒讲清 CSS', 90, '讲清 CSS'],
    ['一分钟讲清 CSS 选择器', 60, '讲清 CSS 选择器'],
    ['90 秒讲清楚 CSS', 90, '讲清楚 CSS'],
    ['用不超过 60 秒讲清 600 和 599 像素的区别', 60, '讲清 600 和 599 像素的区别'],
    ['请用最多一分钟介绍 CSS', 60, '介绍 CSS'],
    ['CSS, keep it under 1m30s', 90, 'CSS'],
    ['CSS within one and a half minutes', 90, 'CSS'],
    ['CSS under one minute thirty seconds', 90, 'CSS'],
    ['CSS within 1 minute and a half', 90, 'CSS'],
    ['Explain CS50 in 2 minutes', 120, 'Explain CS50'],
    ['在两分钟内讲清嵌套列表', 120, '讲清嵌套列表'],
    ['请在 60 秒内讲解 CSS', 60, '讲解 CSS'],
    ['CSS in 2 minutes', 120, 'CSS'],
    ['under 1 minute 30 seconds, keep Sass', 90, 'keep Sass'],
    ['Explain CSS within 1 minute and 30 seconds', 90, 'Explain CSS'],
    ['Explain CSS in at most 2 minutes', 120, 'Explain CSS'],
    ['a 60-second cut of HTML and forms', 60, 'HTML and forms'],
    ['Make a 60-second cut of HTML, skip ads', 60, 'HTML, skip ads'],
    ['Sass, keep it under 1 minute', 60, 'Sass'],
    ['keep Sass, at most 2 minutes', 120, 'keep Sass'],
    ['Sass in 60 seconds, skip Bootstrap', 60, 'Sass, skip Bootstrap'],
    ['under 1 minute, CSS, 60 seconds maximum', 60, 'CSS'],
  ] as const) assert.deepEqual(readBriefDuration(input), { seconds, text, invalid: false }, input)
  const result = readBriefDuration('保留嵌套列表，跳过 Bootstrap，不要超过90秒')
  assert.deepEqual(parseCutBrief(result.text)?.exclusions, ['Bootstrap'])
})

test('ambiguous, source-relative, quoted and per-clip durations leave the entire input untouched', () => {
  for (const text of [
    '', '  CSS  \nSass  ', '看 60 秒广告的收益', '原片两小时，保留前30秒', '保留第 1 分 30 秒附近的原话',
    '保留 500 ml 规格和 79 元报价', '剪出1分30秒到2分的部分', '前两分钟以内的内容', '原片在1分30秒以内讲到了定义',
    '他说“成片不要超过30秒”的片段', '讲解「两分钟以内」', '不要删掉开头30秒', '每段不超过30秒', '每个片段最多20秒',
    '保留商品价格，1至2分钟以内', '用 30 秒到 60 秒讲清', '每段30秒以内', '剪成一分钟左右',
    '用2m的布料', '保留‘剪成一分钟’', '保留视频中30秒内的例子', '按钮在 30 秒内失效',
    '第一分钟讲清原理', '他说「一分钟讲清 CSS」', '30秒后开始演示', '一分钟的画面',
    '1,50 seconds maximum', 'under 1.5 minutes 30 seconds', '保留总时长 90 秒的片段',
    'skip a 60-second cut of ads', 'CSS 的优先级，跳过两分钟以内的广告', '在原片1分30秒以内找讲解',
    '大约不超过90秒', '剪成1分90秒', '不超过1小时30秒', '1小时30秒以内', '30秒到60秒以内',
    'Find the example within 90 seconds of the source video.', 'The first 2 minutes', 'Keep the words "under 30 seconds".',
    'Each segment under 30 seconds', 'under 30 seconds per clip', 'take 2 30-second clips', 'under 1-2 minutes',
    'under 1 minute 90 seconds', 'under 1 minute, 30 seconds', 'under 1 minute plus 30 seconds',
    'under 90 seconds or so', 'roughly under 90 seconds', 'not under 2 minutes', 'a 60-second timer',
    '从第5秒剪到第15秒', '从5秒剪到15秒', '00:05剪到15秒', '他提到剪到15秒', '不要剪到15秒以内',
    '从5秒开始剪到15秒', '保留开头，结尾剪到15秒', '剪到15秒附近',
  ]) assert.deepEqual(readBriefDuration(text), { seconds: null, text, invalid: false }, text)
})

test('reject explicit out-of-range or conflicting limits without losing the original request', () => {
  for (const text of ['剪成0秒', '成片 181 秒', 'CSS，四分钟以内', '一分钟以内，保留价格，不要超过30秒',
    'HTML in 3 minutes 1 second', 'under 1 minute, keep it under 30 seconds', 'under 0 seconds']) {
    assert.deepEqual(readBriefDuration(text), { text, seconds: null, invalid: true }, text)
  }
})
