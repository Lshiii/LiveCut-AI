// Describe only the exact, published timelines. Edited URLs do not carry
// user-supplied copy, model names, or source links.
type Summary = { title: string; names: string[]; intro?: string; reasons?: string[]; review?: number[] }
type Example = { cut: string; kind: 'model' | 'quick' | 'assistant' | 'speech' | 'continuous' | 'refined' | 'local' | 'manual'; 'zh-CN': Summary; en: Summary }

export const sassBrief = 'Show how Sass inheritance works, how the shared message style is defined, and how the success message gets a green background. Skip Bootstrap. Keep the whole edit under 1 minute 30 seconds.'
export const sassDoc = 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/85-剪辑候选离线对照评测.md#sass-coverage'
export const cssCut = '4518980-4524510,4533930-4548320,4553270-4561670,4570580-4597380'
export const quickCut = '4730610-4751050,4773860-4807910,4812280-4823690,7217360-7226210,7238090-7280330'
export const quickDoc = 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/first-cut.md'
export const responsiveCut = '5309760-5315590,5328340-5366460,5375800-5388700'
export const speechCut = '5328150-5366140,5374540-5396200'
export const continuousCut = '5328150-5396200'
export const refinedCut = '5328150-5364870,5366240-5388550'
export const responsiveBrief = '用不超过 60 秒讲清网页缩窄为什么会从红色变成蓝色，保留 600 和 599 像素两个条件，再展示页面变化。'
export const assistantDoc = 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/assistant-cut.md'
export const selectorBrief = { 'zh-CN': '一分钟讲清 CSS 选择器', en: 'Explain CSS selectors in one minute' }

// Every short link has its own static preview. Unknown edits stay portable:
// the URL carries only validated time intervals, never a draft or a brief.
export const featuredCuts = [
  { slug: 'course', cut: quickCut },
  { slug: 'minute', cut: speechCut },
] as const

export function replayQuery(href: string) {
  const url = new URL(href)
  const name = url.pathname.split('/').at(-1) ?? ''
  const page = featuredCuts.find(({ slug }) => name === slug + '.html' || name === slug + '.en.html')
  const query = url.searchParams
  if (page) {
    if (!query.has('lang')) query.set('lang', name.endsWith('.en.html') ? 'en' : 'zh-CN')
    if (!query.has('cut')) query.set('cut', page.cut)
  }
  return query
}

export function replayPath(cut: string, lang: 'zh-CN' | 'en') {
  const featured = featuredCuts.find(item => item.cut === cut)
  if (featured) return './' + featured.slug + (lang === 'en' ? '.en.html' : '.html')
  const query = new URLSearchParams({ lang })
  if (cut) query.set('cut', cut)
  return './replay.html?' + query
}

const examples: Example[] = [
  {
    cut: continuousCut, kind: 'continuous',
    'zh-CN': {
      title: '保留打开文件的完整操作',
      intro: '从 600 和 599 像素的规则到打开文件、缩窄窗口，连续播放原声。结尾重复演示了一次颜色变化。',
      names: ['讲解、打开 responsive.html、演示变色'],
    },
    en: {
      title: 'Keep the step where the file opens',
      intro: 'Watch the 600 and 599 px rules, opening the file and resizing the window in one take. The color change repeats at the end.',
      names: ['Explain the rules, open responsive.html and resize the window'],
    },
  },
  {
    cut: refinedCut, kind: 'refined',
    'zh-CN': {
      title: '一分钟内保留打开文件的操作',
      intro: '这版手动去掉了插入语和结尾重复的演示。老师说完蓝色规则，接着打开文件，第一次变蓝后收尾。',
      names: ['讲清 600 和 599 像素两个条件', '打开 responsive.html，拉窄窗口'],
      reasons: ['去掉了 “for example” 和一段停顿。', '保留第一次变蓝后的完整一句。'],
      review: [1],
    },
    en: {
      title: 'Keep the file-opening step in under a minute',
      intro: 'A manual edit removes a short aside and the repeated demo. The instructor opens the file after explaining the blue rule and finishes with the first color change.',
      names: ['The 600 and 599 px rules', 'Open responsive.html and narrow the window'],
      reasons: ['Cuts “for example” and a pause.', 'Ends after the first change to blue, at a sentence break.'],
      review: [1],
    },
  },
  {
    cut: speechCut, kind: 'speech',
    'zh-CN': {
      title: '用一分钟讲清网页为什么由红变蓝',
      intro: '输入只有原片和要求。本机转写后，按两次文本模型的回复重新计算剪点。听完两个条件，看第 49 秒的颜色变化。回放字幕来自 CS50 官网。',
      names: ['600 像素和 599 像素的分界', '拉窄窗口，看背景变蓝'],
      reasons: ['听听恰好 600 像素时是哪种颜色。开头省略了部分语法介绍。', '中间跳过了打开文件的 8.4 秒。回听接点，判断是否需要补上这一步。'],
      review: [1],
    },
    en: {
      title: 'Why does the page turn blue?',
      intro: 'The only inputs were the lecture and the brief. LiveCut transcribed locally and recomputed the cut from two saved model replies. Watch for blue at 0:49. Replay captions come from CS50.',
      names: ['The 600 and 599 pixel thresholds', 'Resize the window to see the change'],
      reasons: ['Which color applies at exactly 600 pixels? The cut skips some opening syntax.', 'The edit skips 8.4 seconds of opening the file. Listen across the join to decide if that step belongs.'],
      review: [1],
    },
  },
  {
    cut: responsiveCut, kind: 'assistant',
    'zh-CN': {
      title: '把窗口拉窄，网页为什么变蓝？',
      intro: 'Codex 从 2,350 条字幕里选了 3 段，用两帧核对演示。听完两个条件，再看最后 13 秒的窗口变化。',
      names: ['用屏幕宽度决定颜色', '600 像素及以上为红色，599 及以下为蓝色', '拖窄窗口，从红色变成蓝色'],
      reasons: ['先交代演示目标。', '跳过语法铺垫，保留两个宽度条件。', '核对原片第 1709 句和第 1712 句对应的画面。'],
      review: [1, 2],
    },
    en: {
      title: 'Why does the page turn blue?',
      intro: 'Codex chose three clips from 2,350 captions and checked two frames. Listen for both breakpoints, then watch the window shrink in the last 13 seconds.',
      names: ['Color depends on screen width', 'Red at 600 px or wider, blue at 599 px or narrower', 'The page turns blue as the window shrinks'],
      reasons: ['Set up the example.', 'Skip the syntax walkthrough and retain both rules.', 'Compare the frames for cues 1709 and 1712.'],
      review: [1, 2],
    },
  },
  {
    cut: quickCut, kind: 'quick',
    'zh-CN': {
      title: '把两小时的 CS50 剪成两分钟',
      intro: '两次模型调用选出 5 段，程序按原句缩短到 1 分 57 秒。第 2、5 段以转折开头，建议听一听衔接。',
      names: ['嵌套列表长什么样', 'ul > li 只选直接子项', 'ul li 会选所有后代', '用 % 定义公共样式', '成功提示为什么是绿色'],
      reasons: ['有序列表里嵌了一层无序列表。', '从 “But I could instead…” 开始。', '去掉大于号，比较两种写法。', 'Sass 占位符让多种提示复用样式。', '从 “But each…” 跳到成功提示的例子。'],
      review: [1, 4],
    },
    en: {
      title: 'Two hours of CS50 in under two minutes',
      intro: 'Two model calls chose five clips. LiveCut trimmed the draft to 1m 57s along caption boundaries. Clips 2 and 5 start with “But”. Listen to those joins before exporting.',
      names: ['The nested list', 'ul > li selects direct children', 'ul li selects descendants', 'Define a shared style with %', 'Why the success message is green'],
      reasons: ['An unordered list inside an ordered list.', 'Listen for “But I could instead…”.', 'Compare the result without the > sign.', 'A Sass placeholder for shared styles.', '“But each…” introduces the differences.'],
      review: [1, 4],
    },
  },
  {
    cut: '7205610-7233950,7245950-7271730', kind: 'model',
    'zh-CN': {
      title: 'Sass 继承如何让成功提示变绿？',
      intro: 'DeepSeek Flash 从两小时的 CS50 课程里选出两段。看成功提示如何继承公共样式，再单独设置背景色。',
      names: ['定义公共样式', '继承样式并设置绿色背景'],
      reasons: ['用百分号定义消息共用的字体和边框。', '成功提示通过 @extend 复用这些属性，再单独指定背景色。'],
    },
    en: {
      title: 'Why is the Sass success message green?',
      intro: 'DeepSeek Flash picked two clips totaling 54.120 seconds from a two-hour CS50 lecture. See the shared style first, then the background color.',
      names: ['Define the shared style', 'Inherit the style and add a green background'],
      reasons: ['A % placeholder defines the shared font and border.', 'The success message uses @extend to inherit those properties and sets its own background color.'],
    },
  },
  {
    cut: '4807910-4823690,7245950-7271730', kind: 'manual',
    'zh-CN': { title: '列表选择器和 Sass 继承', names: ['列表中哪些元素会被选中', '成功提示的背景色'] },
    en: { title: 'List selectors and Sass inheritance', names: ['Which list items match?', 'The success message background'] },
  },
  {
    cut: '4694370-4743530,7129740-7176480', kind: 'local',
    'zh-CN': { title: '嵌套列表和 Sass 继承入门', names: ['嵌套列表', 'Sass 继承'] },
    en: { title: 'Nested lists and Sass inheritance', names: ['Nested lists', 'Sass inheritance'] },
  },
  {
    cut: '4773860-4831890,7212530-7271730', kind: 'local',
    'zh-CN': { title: '列表选择器与绿色成功提示', names: ['直接子元素和后代的区别', '继承公共样式并设置背景色'] },
    en: { title: 'List selectors and the green success message', names: ['Direct children vs. descendants', 'Inherit styles and set a background'] },
  },
  {
    cut: '1113040-1158470', kind: 'local',
    'zh-CN': { title: '为什么要给图片写替代文字？', names: ['图片无法显示时的替代文字'] },
    en: { title: 'Why add alt text to images?', names: ['When an image cannot load'] },
  },
  {
    cut: '5594780-5635440,5775060-5817880', kind: 'local',
    'zh-CN': { title: 'Flex 换行与网格列宽', names: ['用 flex-wrap 换行', '给网格设置列宽'] },
    en: { title: 'Flex wrapping and grid columns', names: ['Wrapping with flex-wrap', 'Setting grid column widths'] },
  },
  {
    cut: '728970-763260,946000-985250,1317930-1352650', kind: 'local',
    'zh-CN': { title: 'HTML 入门，标题、列表与链接', names: ['标题层级', '有序列表与无序列表', '用 a 标签创建链接'] },
    en: { title: 'HTML headings, lists and links', names: ['Heading levels', 'Ordered and unordered lists', 'Creating a link with the anchor tag'] },
  },
]

export function courseExample(cut: string) {
  return examples.find(example => example.cut === cut)
}
