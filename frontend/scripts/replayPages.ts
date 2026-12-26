import { featuredCuts, replayPath } from '../preview/courseExamples.ts'

type Locale = 'zh-CN' | 'en'
type Slug = (typeof featuredCuts)[number]['slug']

const base = 'https://lshiii.github.io/LiveCut-AI/'
const pages = {
  course: {
    'zh-CN': {
      title: '把两小时的 CS50 剪成两分钟',
      description: '两次文本模型请求选出 5 段。听 CSS 选择器和 Sass 继承，核对接点，试着改成自己的版本。无需密钥。',
      alt: 'CS50 Web 课程从 2:03:31 剪到 1:56.990，时间线含 3 段 CSS 和 2 段 Sass。',
    },
    en: {
      title: 'Two hours of CS50 in under two minutes',
      description: 'Two model calls, five clips on CSS selectors and Sass inheritance. Listen across the joins, trim the cut and export your version without an API key.',
      alt: 'CS50 Web, 2:03:31 to 1:56.990. Three CSS clips and two Sass clips.',
    },
  },
  minute: {
    'zh-CN': {
      title: '只给原片和一句要求，能剪出讲解和演示吗？',
      description: '听 600 和 599 像素两个条件，看第 49 秒的颜色变化。原课在本机转写，选段复用了两次模型回复。网页回放使用 CS50 字幕。',
      alt: 'CS50 Web 课程从 2:03:31 剪到 0:59.650，先讲规则再演示页面从红色变为蓝色。',
    },
    en: {
      title: 'Can one brief keep the rule and the demo?',
      description: 'Watch the page turn blue at 0:49. This cut used local transcription and two saved model replies. The replay uses the official CS50 captions.',
      alt: 'CS50 Web, 2:03:31 to 0:59.650. The lecturer explains the rule, then the page turns blue.',
    },
  },
} satisfies Record<Slug, Record<Locale, { title: string; description: string; alt: string }>>

// Generate the static HTML for link previews from the actual built player.
// Keep the same security policy, assets and no request for media on load.
export function replayPages(html: string) {
  const tags = (value: string) => value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('"', '&quot;')
  return featuredCuts.flatMap(({ slug, cut }) => (['zh-CN', 'en'] as const).map(lang => {
    const page = pages[slug][lang]
    const fileName = replayPath(cut, lang).slice(2)
    const url = base + fileName
    const title = tags(page.title + ' · LiveCut AI')
    const desc = tags(page.description)
    const image = base + fileName.replace('.html', '.png')
    const alternate = (locale: Locale) => base + replayPath(cut, locale).slice(2)
    const zh = lang === 'zh-CN'
    const source = html.replace('<html lang="en">', '<html lang="' + lang + '">')
      .replace(/<title>.*?<\/title>/, '<title>' + title + '</title>')
      .replace(/<link rel="canonical" [^>]*>/, [
        '<link rel="canonical" href="' + url + '" />',
        '<link rel="alternate" hreflang="en" href="' + alternate('en') + '" />',
        '<link rel="alternate" hreflang="zh-CN" href="' + alternate('zh-CN') + '" />',
        '<meta property="og:locale" content="' + (zh ? 'zh_CN' : 'en_US') + '" />',
      ].join('\n    '))
      .replace(/(<meta (?:name|property)="(?:og:|twitter:)?(title|description|url|image|image:alt)" content=")[^"]*"/g,
        (_, lead: string, key: 'title' | 'description' | 'url' | 'image' | 'image:alt') =>
          lead + { title, url, description: desc, image, 'image:alt': tags(page.alt) }[key] + '"')
      .replace(/<noscript>[\s\S]*?<\/noscript>/, '<noscript><main><h1>' + title + '</h1><p>' + desc + '</p><p>' +
        (zh ? '请启用 JavaScript 播放样片。' : 'Enable JavaScript to play this edit.') +
        '</p><a href="./' + (zh ? 'start.html' : 'start.en.html') + '">LiveCut AI</a></main></noscript>')
    return { fileName, source }
  }))
}
