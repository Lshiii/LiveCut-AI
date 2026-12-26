import { parseCutBrief } from './cutExclusions.ts'

// Vocabulary from the public CS50 Web lecture. These are search terms, never
// cue numbers or clip boundaries. Do not apply them to a viewer's own video.
const vocabulary: [RegExp, string][] = [
  [/(?:嵌套)?列表(?:的)?(?:后代)?选择器|(?:直接)?子元素|后代选择器|(?:nested\s+)?list\s+selectors?\b/iu, 'ul li descendant selector'],
  [/(?:Sass\s*)?(?:绿色的?)?成功(?:消息|提示|信息)(?:的?绿色背景)?|(?:\bSass\s+)?success\s+messages?\b/iu, 'generic message extends success green'],
  [/嵌套列表|列表嵌套|nested\s+lists?\b/iu, 'nested lists'],
  [/(?:Sass\s*(?:的)?)?继承|Sass\s+inheritance\b/iu, 'Sass inheritance'],
  [/(?:Sass\s*(?:的)?)?变量|Sass\s+variables?\b/iu, 'Sass variables'],
  [/(?:(?:图片|图像)(?:的|写|添加|设置)?)?(?:替代|备用|替换)(?:文字|文本)|(?:图片的?)?alt\s*(?:属性|文本)|(?:image\s+)?alt(?:ernative)?\s+text\b/iu, 'alternative text'],
  [/屏幕阅读器|读屏器|screen reader\b/iu, 'screen reader'],
  [/(?:flex(?:box)?\s*|弹性(?:盒子|布局)?)的?(?:自动)?换行|flex[- ]wrap\b/iu, 'flex wrap'],
  [/(?:grid\s*|网格(?:布局)?)的?列宽|grid[- ]template[- ]columns\b/iu, 'grid template columns'],
  [/(?:HTML\s*)?(?:最大|一级)?标题(?:层级|标签)?|(?:largest )?headings?\b/iu, 'largest heading'],
  [/无序列表|unordered lists?\b/iu, 'unordered list'],
  [/有序列表|ordered lists?\b/iu, 'ordered list'],
  [/(?:超)?链接(?:标签)?|锚点标签|anchor tags?\b|hyperlinks?\b/iu, 'anchor tag'],
  [/(?:HTML\s*)?表格/iu, 'HTML table'],
  [/表单(?:的)?(?:字段|输入框)?(?:的)?(?:命名|名称|名字)/u, 'form input name value'],
  [/表单(?:输入框)?/u, 'form input'],
  [/响应式(?:布局|设计)/u, 'responsive design'],
  [/媒体查询/u, 'media query'],
  [/(?:CSS\s*)?(?:选择器|样式)(?:的)?优先级/iu, 'CSS specificity'],
  [/(?:CSS\s*(?:的\s*)?)?选择器|\bCSS\s+selectors?\b/iu, 'CSS selectors'],
  [/字体(?:系列|设置|样式)?/u, 'font family'],
  [/网格布局/u, 'CSS grid'],
  [/弹性布局/u, 'flexbox'],
]

const exclusionTerms: [RegExp, string][] = [
  [/^(?:the )?cat example$/iu, 'cat'],
  [/^(?:小猫|猫咪|猫)(?:的?(?:例子|示例|图片))?$/u, 'cat'],
  [/^(?:橘|橙)色(?:的?(?:例子|示例|背景))?$/u, 'orange'],
  [/^红色$/u, 'red'],
  [/^绿色$/u, 'green'],
  [/^蓝色$/u, 'blue'],
  [/^警告(?:提示|消息|示例)?$/u, 'warning'],
  [/^危险(?:提示|消息|示例)?$/u, 'danger'],
]

function courseExclusion(phrase: string) {
  const term = exclusionTerms.find(([pattern]) => pattern.test(phrase))
  if (term) return term[1]
  return phrase.replace(/^([a-z][\w -]*?)\s*的?(?:相关)?(?:部分|内容|例子|示例|讲解)$/iu, '$1')
}

const requestWords = /(?:请|帮我|给我|解释|说说|剪一段|剪出|保留|介绍|讲清楚?|讲讲|讲解|展示|关于|只要|总结|一下|为什么要给|为什么要|为什么|如何|怎么|使用|把|用|写|给|添加|设置|的部分|的内容|的|中|要|和|与|及|以及|然后)|\b(?:please|explain|show|include|keep|cover|the|a|an|and|of|about|how|to|use|me)\b|[\s,，。？！.?!、;；:：]/giu

// Preserve unknown clauses instead of quietly matching a familiar noun in
// "Sass and quantum physics". Untranslated Chinese is visible in the review.
function mapTopic(text: string, topics: Set<string>, unresolved: Set<string>) {
  const normalized = text.normalize('NFKC').trim()
  if (/蓝/u.test(normalized) && /红/u.test(normalized) && /仍|还|依然/u.test(normalized)
      && !/\d|[和与、]|以及|\band\b/iu.test(normalized)
      && !normalized.replace(/\b(?:Sass|CSS|Hello)\b|为什么|[?., ]|蓝色?|红色?|文字|规则|颜色|写在|放在|后面|最后|仍然?|还是?|显示|是|依然|改成|改为|后/giu, '')) {
    if (/\bSass\b/iu.test(normalized)) { topics.add('why Sass color still red after changing to blue'); return }
    if (/\bHello\b/iu.test(normalized)) { topics.add('why Hello still red blue rule last'); return }
  }
  // Do not split a free-form English question about a single concept.
  const clauses = normalized.split(/以及|[,、;和与]|\band\b/iu).map(s => s.trim()).filter(Boolean)
  if (!/\p{Script=Han}/u.test(normalized) && !clauses.some(c => vocabulary.some(([p]) => p.test(c)))) {
    topics.add(text)
    return
  }
  for (const clause of clauses) {
    const match = vocabulary.find(([pattern]) => pattern.test(clause))
    if (match && !clause.replace(match[0], ' ').replace(requestWords, '')) topics.add(match[1])
    else if (/\p{Script=Han}/u.test(clause)) {
      const remaining = clause.replace(requestWords, ' ').trim()
      if (remaining && /^[a-z][\w .+#-]*$/iu.test(remaining)) topics.add(remaining)
      else unresolved.add(clause)
    } else topics.add(clause)
  }
}

export function parseCourseBrief(input: string, excluded = '') {
  const parsed = parseCutBrief(input, excluded)
  if (!parsed) return null
  const topics = new Set<string>(), unresolved = new Set<string>()
  for (const topic of parsed.topics) mapTopic(topic, topics, unresolved)
  return {
    brief: parsed.brief, topics: [...topics], unresolved: [...unresolved],
    exclusions: [...new Set(parsed.exclusions.map(courseExclusion))],
  }
}
