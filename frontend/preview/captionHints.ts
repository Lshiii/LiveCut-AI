import { ignored, numeric, queryTerms, tokens } from './cutTerms.ts'
import type { QuickCut } from './quickCut.ts'

// Recover from a missed topic without translating it or searching excluded
// sentences. Suggestions are literal excerpts. Only a user's click can change
// the search terms, and that still does not apply a clip.
const filler = new Set(('well also all right going go would could got get again more now any so while '
  + 'here really just see said like because another much think actually something look little different '
  + 'very some example other might let need things whatever able doing way instead called such '
  + 'thing new tell know only out say take same than but been are were which particular gives '
  + '就是 就是说 我们 他们 你们 咱们 不是 进行 可能 可以 然后 还有 因为 所以 其实 对吧 比如 '
  + '现在 这种 时候 一些 大家 一样 这边 特别 非常 来说 的话 自己 所有 已经 今天 通过 那个 '
  + '一定 这样 比较 需要 本身 这里 没有 也是 朋友 老师 知道 或者 但是 如果 不能 应该 里头 都是 '
  + '到底 还是 很多 里面 那么 主要 相对 看到 基本 包括 比如说 问题 把它 这次').split(' '))

const han = /\p{Script=Han}/u
const chinese = typeof Intl.Segmenter === 'function' ? new Intl.Segmenter('zh', { granularity: 'word' }) : null
function* words(line: string) {
  if (han.test(line) && chinese) {
    for (const part of chinese.segment(line)) if (part.isWordLike) yield { word: part.segment, index: part.index }
    return
  }
  for (const match of line.matchAll(/[\p{L}\p{N}]+/gu)) yield { word: match[0], index: match.index }
}

// A broad suggestion like "tea" must never replace "500ml tea". Leave
// numbers, identifiers, quantities and prices to literal search and review.
export function hasQuantity(text: string) {
  const normalized = text.normalize('NFKC')
  return /[\p{N}零〇一二三四五六七八九十百两半￥¥$€%元折斤升克桶件瓶袋箱]|千(?!问)/u.test(normalized)
    || /\b(?:one|two|three|four|five|six|seven|eight|nine|ten|half|hundred|thousand|dollars?|euros?|liters?|kilograms?)\b/iu.test(normalized)
}

function anchors(text: string) {
  const terms = queryTerms(text)
  if (terms.some(numeric) || hasQuantity(text)) return []
  return terms
}

type Phrase = { label: string; count: number; last: number; tail: number }

function repeatedPhrases(cut: QuickCut) {
  const counts = new Map<string, Phrase>()
  function add(label: string, index: number, tail = 0) {
    const key = label.toLowerCase()
    const item = counts.get(key)
    if (!item) {
      if (counts.size < 24_000) counts.set(key, { label, count: 1, last: index, tail })
    } else if (item.last !== index) {
      item.last = index
      item.count++
    }
  }
  for (const { first, last, blocked } of cut.boundaries) {
    if (blocked) continue
    for (let i = first; i <= last; i++) {
      const line = cut.cues[i]!.text
      if (line.length > 4000) continue
      let prev = -1, end = 0
      for (const { word, index } of words(line)) {
        const key = word.toLowerCase()
        if (!/^(?:\p{Script=Han}{2,6}|[A-Z]{2}|[a-zA-Z]{3,22})$/u.test(word)
          || ignored.has(key) || filler.has(key) || hasQuantity(word)) {
          prev = -1
          continue
        }
        add(word, i)
        if (prev >= 0 && /^[ \t]{0,3}$/.test(line.slice(end, index))) {
          add(line.slice(prev, index + word.length), i, word.length)
        }
        prev = index
        end = index + word.length
      }
    }
  }
  const phrases = []
  for (const [key, { label, count, tail }] of counts) {
    if (count < 2) continue
    // A pair is more useful when its rarer word occurs mostly in the pair.
    let weight = 1
    if (tail) {
      const a = counts.get(key.slice(0, -tail).trimEnd())?.count ?? count
      const b = counts.get(key.slice(-tail))?.count ?? count
      weight = 1.55 + Math.min(1, count / Math.min(a, b))
    }
    const terms = [...new Set(tokens(label, true))]
    phrases.push({ label, terms, score: weight * Math.log1p(count) })
  }
  return phrases
}

export function captionHints(cut: QuickCut) {
  const queries = cut.topics.map(t => t.choices.length || t.tooShort ? [] : anchors(t.text))
  if (!queries.some(q => q.length)) return []
  const phrases = repeatedPhrases(cut)
  return queries.map((query, i) => {
    if (!query.length) return []
    const choices = []
    for (const { label, terms, score } of phrases) {
      const same = terms.filter(key => query.includes(key)).length
      if (same && label.toLowerCase() !== cut.topics[i]!.text.toLowerCase()) {
        choices.push({ label, key: terms.join(' '), score: score * (1 + same) })
      }
    }
    const seen = new Set<string>()
    const result = []
    for (const { key, label } of choices.sort((a, b) => b.score - a.score)) {
      if (seen.has(key)) continue
      result.push(label)
      seen.add(key)
      if (result.length === 4) break
    }
    return result
  })
}
