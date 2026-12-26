export const ignored = new Set(('a an the this that those these and or of from into by in to is be being was when i you we they about '
  + 'for it with me give has have as if can will how what why where then their its there use your our should do does did '
  + 'one make cut minute second answer explain explanation show keep want skip please clip video include '
  + 'first original repeat narration setup result reverse last come before after '
  + '为什么 怎么 这个 什么 如何 以及 讲解 关于 一个 一下 讲清 清楚 保留 片段 剪辑 视频 原因 介绍 讲讲').split(' '))

export const numeric = (term: string) => /\d/.test(term)
const units = new Map([['l', '升'], ['ml', '毫升'], ['g', '克'], ['kg', '千克'], ['公斤', '千克'],
  ['块', '元'], ['块钱', '元'], ['cny', '元'], ['rmb', '元'], ['usd', '美元']])
const words = /\p{Script=Han}+|(\d+(?:\.\d+)*)\s*(毫升|升|千克|公斤|克|斤|美元|元|块钱?|折|瓶|件|桶|箱|袋|盒|%|(?:ml|l|kg|g|gb|mb|tb|cny|rmb|usd)(?![a-z0-9]))|(?:(?!\p{Script=Han})[\p{L}\p{N}]|(?<=\d)\.(?=\d))+/gu

// Preserve decimal points between digits and keep identifiers like CS50 intact.
// A caption with a unit also satisfies a bare-number search, never the reverse.
export function* tokens(text: string, query = false) {
  const normalized = text.normalize('NFKC').toLowerCase()
    .replace(/(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)/g, n => n.replaceAll(',', ''))
    .replace(/([¥$])\s*(\d+(?:\.\d+)?)/g, (_, symbol, n) => ' ' + n + (symbol === '¥' ? '元' : '美元'))
  for (const [word, amount, unit] of normalized.matchAll(words)) {
    if (amount && unit) {
      yield amount + (units.get(unit) ?? unit)
      if (!query) yield amount
    } else if (/^\p{Script=Han}/u.test(word)) {
      const chars = Array.from(word)
      for (let i = 1; i < chars.length; i++) yield chars[i - 1]! + chars[i]!
    } else {
      yield word.length >= 5 && !numeric(word) ? word.replace(/(?:ing|ed|(?<!s)s)$/u, '') : word
    }
  }
}

export const shortLabel = (text: string) => /^\p{Script=Han}{2,5}$/u.test(text) && !/怎么|如何|保留|讲解|介绍|为什么/u.test(text)

export function queryTerms(text: string) {
  text = text.normalize('NFKC')
  if (shortLabel(text) || /^[a-zA-Z0-9]+$/u.test(text)) {
    return [...new Set(tokens(text, true))]
  }
  // Remove common editing instructions before forming bigrams, otherwise
  // "怎么剪" or "多少钱" can outrank the subject of the request.
  const subject = text
    // Remove durations first so "2 30-second clips" also loses the clip count.
    .replace(/(?<![a-z\d.¥$])\d+(?:\.\d+)?(?:\s*(?:[-–—~至到]|to)\s*\d+)?\s*(?:-\s*)?(?:秒钟?|分钟|(?:s|secs?|seconds?|mins?|minutes?)\b)/giu, ' ')
    .replace(/(?<![a-z\d.¥$])\d+(?:\s*(?:[-–—~至到]|or|to)\s*\d+)?\s*(?:段|(?:个\s*)?(?:片段|镜头|视频|主题)|(?:short )?(?:clips?|cuts?|segments?)\b)/giu, ' ')
    .replace(/请帮我|帮我|讲清楚|讲讲|剪辑|剪到一起|剪出|剪成|讲解|介绍|直播|保留|的部分|关于|具体|回答|开头|最后|为什么|什么|一套|几个|怎么样|怎么|如何|多少钱|多少|一起|直接|只要|有哪些|有没有|会不会|然后|配合|[的和与是把有]/gu, ' ')
  const terms = [...new Set(tokens(subject, true))].filter(word => !ignored.has(word) && !/^[a-z]$/.test(word))
  // A long brief may omit optional prose, but never silently drop a price.
  return terms.slice(48).some(numeric) ? [] : terms.slice(0, 48)
}
