import type { LocalCue } from './localCut.ts'

// Cut boundaries are shared by topic search and the optional chat prompt.
// Overlapping captions must stay together even when they contain punctuation.
export function sentenceBounds(cues: readonly LocalCue[]) {
  const groups: { first: number; last: number; start: number; end: number; pause: number; complete: boolean }[] = []
  for (const [i, cue] of cues.entries()) {
    let group = groups.at(-1)
    const pause = group ? cue.start_ms - group.end : Infinity
    if (!group || (pause >= 0 && (pause > 800 || group.complete || cue.end_ms - group.start > 18_000))) {
      group = { first: i, last: i, start: cue.start_ms, end: cue.end_ms, pause, complete: false }
      groups.push(group)
    }
    group.last = i
    group.end = Math.max(group.end, cue.end_ms)
    group.complete = /[.?!。？！…]["'”’）)]*\s*$/u.test(cue.text)
  }
  return groups
}

// Literal tokens, without the topic matcher's stemming or fuzzy hints.
// Han characters can touch other words. Keep Latin words, identifiers and
// decimals whole so "cat" does not exclude "category" or "9" exclude "19.99".
function phraseKey(value: string) {
  const normalized = value.normalize('NFKC').toLowerCase()
    .replace(/(?<![\d.])\d{1,3}(?:,\d{3})+(?!\d)/g, n => n.replaceAll(',', ''))
    .replace(/(\d)(?=(?:ml|l|kg|g|gb|mb|tb|cny|rmb|usd)(?![a-z0-9]))/g, '$1 ')
  const parts = normalized.match(/\p{Script=Han}|(?:(?!\p{Script=Han})[\p{L}\p{N}\p{M}]|(?<=\d)\.(?=\d))+/gu)
  return parts ? ' ' + parts.join(' ') + ' ' : ''
}

export function validExclusions(values: readonly string[]) {
  return Array.isArray(values) && values.length <= 5 && Array.from(values).every(value =>
    typeof value === 'string' && value.length <= 100 && !/[\r\n]/.test(value) && /[\p{L}\p{N}]/u.test(value))
}

export function matchExclusions(
  cues: readonly LocalCue[], exclusions: readonly string[], bounds?: ReturnType<typeof sentenceBounds>,
) {
  const rules = exclusions.map(text => ({ text, key: phraseKey(text), count: 0 }))
  const blocked = new Array<boolean>(cues.length).fill(false)
  if (rules.length) {
    for (const group of bounds ?? sentenceBounds(cues)) {
      const line = phraseKey(cues.slice(group.first, group.last + 1).map(cue => cue.text).join(' '))
      let hit = false
      for (const rule of rules) {
        if (!line.includes(rule.key)) continue
        rule.count++
        hit = true
      }
      if (hit) blocked.fill(true, group.first, group.last + 1)
    }
  }
  return { blocked, rules: rules.map(({ text, count }) => ({ text, count })) }
}

// Only explicit directives at clause boundaries are treated as exclusions.
// Do not turn "why did we skip ...?" or "不要删掉..." into a negative topic.
const directive = /^(?:请?(?:跳过|排除|去掉|删掉|不要(?!\s*(?:删|去|跳|排除|漏|忘)))\s*[：:]?\s*|(?:please\s+)?(?:skip|exclude|omit|remove)(?:\s*[:：]\s*|\s+|$))/iu
const positive = /^(?:请?(?:保留|留下|只要|讲解|剪出)|(?:please\s+)?(?:keep|include|show|retain)\b)/iu
const separator = /(?<!\d),|,(?!\d{3}(?:\D|$))|[，、；;。！？!?]|\.(?=\s)/gu

export function parseCutBrief(brief: string, field = '') {
  if (typeof brief !== 'string' || brief.length > 2000 || typeof field !== 'string' || field.length > 600) return null
  const topics: string[] = []
  const phrases = field.split(/[\r\n]+/).map(line => line.trim()).filter(Boolean)
  let inline = false
  for (const line of brief.split(/[\r\n]+/)) {
    let start = 0, keep = 0, skipping = false
    // Keep ordinary lines intact, including punctuation. Only comma lists
    // after an explicit exclusion inherit its meaning, never later sentences.
    for (const sep of [...line.matchAll(separator), { index: line.length, 0: '' }]) {
      const part = line.slice(start, sep.index).trim()
      const command = directive.exec(part)
      if (command && !skipping) {
        const before = line.slice(keep, Math.max(keep, start - 1)).trim()
        if (before) topics.push(before)
        skipping = inline = true
      }
      if (skipping && !command && positive.test(part)) {
        skipping = false
        keep = start
      }
      if (skipping && part) {
        const phrase = part.slice(command?.[0].length ?? 0).trim().replace(/\.$/u, '')
        if (!phrase) return null
        phrases.push(phrase)
      }
      start = sep.index + 1
      if (skipping && !/[,，、]/u.test(sep[0])) {
        skipping = false
        keep = start
      }
    }
    const remaining = line.slice(keep).trim()
    if (remaining) topics.push(remaining)
  }
  const exclusions = [...new Set(phrases)]
  if (!topics.length || !validExclusions(exclusions)) return null
  return { topics: [...new Set(topics)], exclusions, brief: inline ? topics.join('\n') : brief }
}
