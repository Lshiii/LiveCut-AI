// Describe only the exact, published timelines. Edited URLs do not carry
// user-supplied copy, model names, or source links.
type Summary = { title: string; names: string[]; intro?: string; reasons?: string[] }
type Example = { cut: string; kind: 'model' | 'local' | 'manual'; 'zh-CN': Summary; en: Summary }

export const sassBrief = 'Show how Sass inheritance works, how the shared message style is defined, and how the success message gets a green background. Skip Bootstrap. Keep the whole edit under 1 minute 30 seconds.'
export const sassDoc = 'https://github.com/Lshiii/LiveCut-AI/blob/main/docs/85-剪辑候选离线对照评测.md#sass-coverage'
export const cssCut = '4518980-4524510,4533930-4548320,4553270-4561670,4570580-4597380'

const examples: Example[] = [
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
