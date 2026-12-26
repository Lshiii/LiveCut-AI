// Maintainer-only artwork. Run with Node 24 and Playwright Chromium available.
// These are 1200 x 630 screenshots of a static layout, not a dependency of the player.
import { createRequire } from 'node:module'
import { fileURLToPath } from 'node:url'
import { featuredCuts } from '../preview/courseExamples.ts'

const { chromium } = createRequire(import.meta.url)('playwright')
const browser = await chromium.launch(process.env.CHROMIUM_PATH ? { executablePath: process.env.CHROMIUM_PATH } : {})
const page = await browser.newPage({ viewport: { width: 1200, height: 630 } })
const css = `
* { box-sizing: border-box }
body { margin: 0; padding: 50px 68px; color: #f2f6f1; background: #101d19; font: 600 30px "Segoe UI", "Microsoft YaHei", sans-serif; }
header, footer, .track, .time { display: flex; align-items: center; }
header { justify-content: space-between; }
header b { display: inline-flex; align-items: center; gap: 15px; font-weight: 650; }
header b::before { content: 'L'; display: grid; place-items: center; width: 48px; height: 48px; border-radius: 12px; background: #a6edcc; color: #103c2b; }
header span, .time { font-family: Consolas, "Liberation Mono", monospace }
header span { color: #a9c4b9; font-size: 24px; font-weight: 500; letter-spacing: 2px }
h1 { margin: 54px 0 24px; font-size: 70px; letter-spacing: -2px; line-height: 1.2; white-space: nowrap }
.time { font-size: 96px; line-height: 1.1; font-weight: 700; letter-spacing: -4px; gap: 38px }
.time span { font-size: 68px; color: #75998c; }
strong { color: #a6edcc; }
.track { gap: 7px; margin: 55px 0 23px; height: 64px; position: relative }
.track::before { content:''; position: absolute; height: 10px; inset: -15px 0 auto; background: repeating-linear-gradient(90deg,#58766a 0 2px,transparent 2px 28px); }
.track div { height: 100%; border-radius: 8px; background: #94e0be; color: #13382a; padding: 14px 13px; font: bold 26px Consolas, monospace; }
.track div.next { background: #ffbc86; color: #583021; }
footer { justify-content: space-between; color: #a6edcc; font-size: 30px; }
footer span:last-child { color: #ffbc86; }
.minute .track div { background: #ff9d89; }
.minute .track div.next { background: #a6cff8; color: #112b47; }
.minute strong, .minute footer span:last-child { color: #a6cff8 }
.minute footer { color: #ff9d89 }
`
async function card(file, kind, title, time, lengths, split, left, right) {
  const track = lengths.map((len, i) =>
    '<div class="' + (i >= split ? 'next' : '') + '" style="width:' + (100 * len / lengths.reduce((a,b) => a+b)) + '%">' + (kind ? '0' + (i + 1) : '') + '</div>').join('')
  await page.setContent('<!doctype html><style>' + css + '</style><body class="' + kind + '">' +
    '<header><b>LiveCut AI</b><span>CS50 WEB &nbsp; / &nbsp; WEEK 0</span></header>' +
    '<h1>' + title + '</h1><div class="time">2:03:31<span>→</span><strong>' + time + '</strong></div>' +
    '<div class="track">' + track + '</div><footer><span>' + left + '</span><span>' + right + '</span></footer>')
  await page.evaluate(() => document.fonts.ready)
  if (await page.evaluate(() => ['.time','h1','footer'].some(tag => {
    const el = document.querySelector(tag)
    return el.scrollWidth > el.clientWidth || el.getBoundingClientRect().bottom > 603
  }))) throw Error('Check typography in ' + file)
  await page.screenshot({ path: fileURLToPath(new URL('../preview/public/' + file + '.png', import.meta.url)) })
}
try {
  for (const { slug, cut } of featuredCuts) {
    const lengths = cut.split(',').map(range => {
      const [start, end] = range.split('-').map(Number)
      return end - start
    })
    const total = lengths.reduce((a,b) => a+b)
    const time = Math.floor(total / 60000) + ':' + ((total % 60000) / 1000).toFixed(3).padStart(6, '0')
    if (slug === 'course') {
      await card(slug, slug, '一句话，把两小时课程剪成两分钟', time, lengths, 3, '01–03　CSS 选择器', '04–05　Sass 继承')
      await card(slug + '.en', slug, 'Two hours in under two minutes', time, lengths, 3, '01–03　CSS selectors', '04–05　Sass inheritance')
    } else {
      await card(slug, slug, '剪出规则，也剪出演示', time, lengths, 1, '01　600 与 599 像素', '02　窗口变窄，网页变蓝')
      await card(slug + '.en', slug, 'Keep the rule and the demo', time, lengths, 1, '01　600 vs. 599 pixels', '02　Watch the page turn blue')
    }
  }
  await card('replay-share', '', 'Edit the CS50 lecture', 'Your cut', [4, 2, 5, 3], 2, 'Play · Trim · Share', 'MP4 · SRT · OTIO')
} finally { await browser.close() }
