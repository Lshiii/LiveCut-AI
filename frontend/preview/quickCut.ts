import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import { prepareCutSource } from './localChatCut.ts'
import { matchExclusions, parseCutBrief, sentenceBounds, validExclusions } from './cutExclusions.ts'
import type { LocalCue } from './localCut.ts'

export { parseCutBrief } from './cutExclusions.ts'
export { readBriefDuration } from './briefDuration.ts'
export { parseCourseBrief } from './courseBrief.ts'

export interface QuickClip extends SequencePreviewPart {
  first: number
  last: number
  evidence: LocalCue
  terms: string[]
}
export interface QuickTopic {
  text: string
  choices: QuickClip[]
  related: string[]
  tooShort: boolean
}
export interface QuickCut {
  topics: QuickTopic[]
  cues: readonly LocalCue[]
  boundaries: readonly Pick<Sentence, 'first' | 'last' | 'start' | 'end' | 'blocked'>[]
  budgetMs: number
  exclusions: { text: string; count: number }[]
  excludedCount: number
}
export interface QuickRange extends SequencePreviewPart {
  first: number
  last: number
  topics: { index: number; clip: QuickClip }[]
}

const ignored = new Set(('a an the this that those these and or of from into by in to is be being was when i you we they about '
  + 'for it with me give has have as if can will how what why where then their its there use your our should do does did '
  + 'one make cut minute second answer explain explanation show keep want skip please clip video include '
  + 'first original repeat narration setup result reverse last come before after '
  + '为什么 怎么 这个 什么 如何 以及 讲解 关于 一个 一下 讲清 清楚 保留 片段 剪辑 视频 原因 介绍 讲讲').split(' '))

const numeric = (term: string) => /\d/.test(term)
const units = new Map([['l', '升'], ['ml', '毫升'], ['g', '克'], ['kg', '千克'], ['公斤', '千克'],
  ['块', '元'], ['块钱', '元'], ['cny', '元'], ['rmb', '元'], ['usd', '美元']])
const words = /\p{Script=Han}+|(\d+(?:\.\d+)*)\s*(毫升|升|千克|公斤|克|斤|美元|元|块钱?|折|瓶|件|桶|箱|袋|盒|%|(?:ml|l|kg|g|gb|mb|tb|cny|rmb|usd)(?![a-z0-9]))|(?:(?!\p{Script=Han})[\p{L}\p{N}]|(?<=\d)\.(?=\d))+/gu

// Preserve decimal points between digits and keep identifiers like CS50 intact.
// A caption with a unit also satisfies a bare-number search, never the reverse.
function* tokens(text: string, query = false) {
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

const shortLabel = (text: string) => /^\p{Script=Han}{2,5}$/u.test(text) && !/怎么|如何|保留|讲解|介绍|为什么/u.test(text)

function queryTerms(text: string) {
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

type Sentence = ReturnType<typeof sentenceBounds>[number] & {
  blocked: boolean
  terms: Set<string>
}

// A near spelling is only a suggestion. Never select it as evidence for a missing term.
function relatedWords(text: string, cues: readonly LocalCue[]) {
  const chars = Array.from(text.normalize('NFKC'))
  if (chars.length < 2 || chars.length > 5 || !/^\p{Script=Han}+$/u.test(text)) return []
  const counts = new Map<string, number>()
  for (const cue of cues) {
    for (const token of tokens(cue.text)) {
      if (token !== text && (token.startsWith(chars[0]!) || token.endsWith(chars.at(-1)!))
        && !ignored.has(token) && !/[的是在有啊我你就了那很这]/.test(token)) {
        counts.set(token, (counts.get(token) ?? 0) + 1)
      }
    }
  }
  return [...counts.keys()].sort((a, b) => counts.get(b)! - counts.get(a)!).slice(0, 2)
}

interface Candidate {
  start: number
  end: number
  anchor: number
  score: number
}

function findChoices(text: string, terms: string[], groups: Sentence[], cues: readonly LocalCue[], limit: number): QuickTopic {
  const topic: QuickTopic = { text, choices: [], related: [], tooShort: false }
  const weights = new Map<string, number>()
  for (const key of terms) {
    const frequency = groups.reduce((n, group) => n + Number(group.terms.has(key)), 0)
    if (frequency) weights.set(key, 1 + Math.log((groups.length + 1) / (frequency + 1)))
  }
  // Short topic labels need a close match. Longer briefs often include instructions
  // absent from the recording. Rank those by the distinct terms actually present.
  const label = shortLabel(text)
  const minimum = label ? terms.length : terms.length === 1 ? 1 : Math.max(2, Math.min(3, Math.ceil(weights.size * 0.5)))
  if (weights.size < minimum) {
    topic.related = relatedWords(text, groups.filter(g => !g.blocked).flatMap(g => cues.slice(g.first, g.last + 1)))
    return topic
  }
  const total = [...weights.values()].reduce((sum, value) => sum + value, 0)
  const candidates: Candidate[] = []
  const preferred = Math.min(limit, 27_000 + Math.min(7, weights.size - 1) * 20_000)
  const numbers = terms.filter(numeric)
  const hits = groups.map(group => {
    const keys = [...group.terms].filter(key => weights.has(key))
    // Price, size and product must occur together in one sentence. Never
    // assemble an apparent match out of different products across the cut.
    if (numbers.length && keys.length !== terms.length) return []
    return keys
  })
  if (numbers.length && !hits.some(keys => keys.length)) return topic
  const importance = hits.map(keys => keys.reduce((sum, key) => sum + weights.get(key)!, 0))
  // Compile the small query vocabulary once. The same sentence may occur in
  // 96 candidate windows, so avoid repeatedly hashing strings in the scan.
  const vocabulary = [...weights.keys()]
  const values = [...weights.values()]
  const indices = hits.map(keys => keys.map(key => vocabulary.indexOf(key)))
  const recent = new Float64Array(values.length)
  const phrase = terms.length > 1 && terms.length <= 5 ? terms.join(' ') : ''
  const exact = groups.map((g, i) => phrase && hits[i]!.length >= terms.length
    && (' ' + [...tokens(cues.slice(g.first, g.last + 1).map(c => c.text).join(' '))].join(' ') + ' ').includes(' ' + phrase + ' '))
  const han = [...new Set(Array.from(terms.join('')).filter(char => /\p{Script=Han}/u.test(char)))]
  const asksWhy = /为什么|原因|\bwhy\b/iu.test(text)
  const finalSection = /最后|片尾|结尾|\bat the end\b/iu.test(text)
  const opening = /开头|片头|开场|\bat the beginning\b/iu.test(text)
  const details = groups.map((g, i) => {
    const line = cues.slice(g.first, g.last + 1).map(c => c.text).join(' ')
    const explanation = asksWhy && /因为|所以|导致|原因|because|therefore/iu.test(line)
    // A shared character can help rank adjacent context, never prove a match.
    const shared = !importance[i] && han.length ? han.filter(char => line.includes(char)).length / han.length : 0
    const digression = /^(不好意思|对不起|抱歉|谢谢大家|sorry\b)|右下角.{0,6}拍/iu.test(line)
      || (!importance[i] && !shared && /[?？]$/u.test(line))
    const repetition = han.length && importance[i] ? [...line].filter(char => han.includes(char)).length / han.length : 0
    const action = asksWhy && importance[i] && /需要|应该|必须|解决|要先|\b(?:need to|have to|must|should)\b/iu.test(line)
    return { explanation, action, shared, digression, repetition, continues: /^(因为|所以|因此|because\b|therefore\b)/iu.test(line) }
  })
  for (let start = 0; start < groups.length; start++) {
    const left = groups[start]!
    if (left.blocked) continue
    // A short "why" answer may refer back to a name in the setup. Only use
    // nearby terms as a ranking hint, never to meet the evidence threshold.
    const setup = new Set<number>()
    if (asksWhy && !numbers.length) {
      for (let i = start - 1; i >= 0 && i >= start - 10; i--) {
        const before = groups[i]!
        if (before.blocked || groups[i + 1]!.pause > 1500 || left.start - before.end > 22_000) break
        for (const key of indices[i]!) setup.add(key)
      }
    }
    recent.fill(0)
    let seen = 0
    let coverage = 0, density = 0, anchor = start, bestHit = 0, firstHit = -1, lastHit = -1
    let cohesion = 0, compact = 0, pauses = 0, exactHits = 0, extra = 0, explanations = 0, digressions = 0
    let multiTermHits = 0, lastExplanation = -1, explainedAction = -1
    let best: Candidate | undefined
    // Bound the work even on millisecond-spaced cues. Never bridge long dead air.
    for (let end = start; end < Math.min(start + 96, groups.length); end++) {
      const right = groups[end]!
      const duration = right.end - left.start
      if (right.blocked || duration > limit || (end > start && right.pause > 5000)) break
      if (end > start) pauses += Math.max(0, right.pause - 800)
      if (exact[end]) exactHits++
      const detail = details[end]!
      extra += detail.shared + Math.min(1, detail.repetition * 0.45)
      if (detail.explanation) { explanations++; lastExplanation = end }
      if (detail.action && lastExplanation >= 0 && lastExplanation < end &&
        right.start - groups[lastExplanation]!.end <= 10_000) explainedAction = lastExplanation
      if (detail.digression) digressions++
      if (importance[end]!) {
        if (firstHit === -1) firstHit = end
        lastHit = end
        if (hits[end]!.length > 1) multiTermHits++
        let proximity = total
        if (indices[end]!.length === values.length) {
          seen = values.length
          coverage = total
          recent.fill(right.end)
        } else {
          for (const key of indices[end]!) {
            if (!recent[key]) { coverage += values[key]!; seen++ }
            recent[key] = right.end
          }
          proximity = 0
          for (let k = 0; k < values.length; k++) {
            const time = recent[k]!
            if (time) proximity += values[k]! / (1 + (right.end - time) / 25_000)
          }
        }
        cohesion = Math.max(cohesion, proximity)
        compact += proximity > total * 0.45 ? importance[end]! : 0
        density += importance[end]!
        const strength = importance[end]! + (exact[end] ? total : 0)
        if (strength > bestHit) { anchor = end; bestHit = strength }
      }
      if (seen < minimum || (label && terms.length > 1 && !exactHits)) continue
      const lead = groups[firstHit]!.start - left.start
      const tail = right.end - groups[lastHit]!.end
      const after = groups[end + 1]?.blocked ? Infinity : groups[end + 1]?.pause ?? Infinity
      // Prefer a coherent explanation over a single mention. A gap is a good
      // break point, and the answer often follows the strongest matching line.
      const context = Math.min(lead / 6500, 1) + Math.min(tail / 16000, 1)
      const excess = Math.max(0, lead - 10_000) + Math.max(0, tail - 21_000)
      const breaks = Number(start > 0 && left.pause > 1200) + Number(after > 1200 && end + 1 < groups.length)
      // Leave room for the example following a key phrase. Repeated generic
      // words in an earlier section should not crowd out the answer.
      const focus = groups[anchor]!
      const follow = Math.min(1, (right.end - focus.end) / Math.min(18000, preferred / 2))
      const intro = exactHits ? Math.max(0, focus.start - left.start - preferred / 3) : 0
      const detached = Number(left.pause < 800 && details[start]!.continues) + Number(after < 800 && details[end + 1]!.continues)
      const position = focus.start / groups.at(-1)!.end
      const location = (finalSection ? position : 0) + (opening ? 1 - position : 0)
      // For "why" requests, a reason after the main statement is more useful
      // than a preceding explanation of something else.
      // For an explanation followed by a concrete fix, prefer keeping both.
      const reason = (lastExplanation >= anchor ? 1.25 : 0) + (explainedAction >= anchor ? 4 : 0)
      let setupWeight = 0
      for (const key of setup) if (!recent[key]) setupWeight += values[key]!
      // Repetition of one word should not beat a compact answer that
      // includes every requested term, e.g. a definition AND its example.
      const complete = !asksWhy && terms.length >= 3 && terms.length <= 6 && seen === terms.length
      const score = 5 * coverage / total + 5 * cohesion / total + bestHit / total
        + (complete ? 3 : 0) + 3 * setupWeight / total
        + Math.log1p((compact + density) / total) * 4 + Math.min(extra, 3)
        + Math.min(4, multiTermHits) * 0.6 + location * 5
        + Math.min(3, explanations) * 1.8 - digressions * 3 + (asksWhy ? reason : follow * 1.5) - intro / 6000 - detached * 2
        + context * 0.5 + breaks * 0.9 + (right.complete ? 0.6 : 0) + Math.log1p(exactHits) * 2
        + Math.min(1, duration / preferred) - excess / 6500 - Math.max(0, duration - preferred) / 10000 - pauses / 750
      if (!best || score > best.score) best = { start, end, score, anchor }
    }
    if (best) candidates.push(best)
  }
  if (!candidates.length) {
    topic.tooShort = true
    return topic
  }

  const leading = candidates.sort((a, b) => b.score - a.score)[0]!
  for (const candidate of candidates) {
    const left = groups[candidate.start]!, right = groups[candidate.end]!
    if (candidate.score < leading.score - Math.abs(leading.score) * 0.32 || topic.choices.length === 3) break
    if (topic.choices.some(range => left.start < range.end_ms && right.end > range.start_ms)) continue
    const group = groups[candidate.anchor]!
    let evidence = cues[group.first]!, best = -1
    for (let i = group.first; i <= group.last; i++) {
      const present = new Set(tokens(cues[i]!.text))
      // Keep the first requested value visible in the quoted source line.
      if (numbers.length && !present.has(numbers[0]!)) continue
      const strength = [...present].reduce((sum, key) => sum + (weights.get(key) ?? 0), 0)
      if (strength > best) { best = strength; evidence = cues[i]! }
    }
    const found = new Set(hits.slice(candidate.start, candidate.end + 1).flat())
    topic.choices.push({
      start_ms: left.start, end_ms: right.end, first: left.first + 1, last: right.last + 1,
      evidence, terms: terms.filter(key => found.has(key)),
    })
  }
  return topic
}

export function suggestQuickCut(cues: readonly LocalCue[], durationMs: number, brief: string, maxSeconds: number, exclusions = ''): QuickCut | null {
  const parsed = parseCutBrief(brief, exclusions)
  return parsed && matchCutTopics(cues, durationMs, parsed, maxSeconds)
}

// Topic expansion may already have consumed explicit skip clauses. A second
// parse could turn translated search terms into additional instructions.
export function matchCutTopics(cues: readonly LocalCue[], durationMs: number,
  parsed: NonNullable<ReturnType<typeof parseCutBrief>>, maxSeconds: number): QuickCut | null {
  if (!Number.isInteger(maxSeconds) || maxSeconds < 1 || maxSeconds > 180
    || !parsed.topics.length || parsed.topics.length > 5 || !validExclusions(parsed.exclusions)) return null
  const playable = prepareCutSource(cues, durationMs)?.playable
  if (!playable) return null
  const lines = parsed.topics
  const terms = lines.map(queryTerms)
  const wanted = new Set(terms.flat())
  const bounds = sentenceBounds(playable)
  const { blocked, rules } = matchExclusions(playable, parsed.exclusions, bounds)
  const groups = bounds.map(group => {
    const found = new Set<string>()
    if (!blocked[group.first]) {
      for (let i = group.first; i <= group.last; i++) {
        for (const token of tokens(playable[i]!.text)) if (wanted.has(token)) found.add(token)
      }
    }
    return { ...group, blocked: blocked[group.first]!, terms: found }
  })
  const limit = Math.floor(maxSeconds * 1000 / lines.length)
  return {
    cues: playable, budgetMs: maxSeconds * 1000,
    exclusions: rules, excludedCount: blocked.filter(Boolean).length,
    boundaries: groups.map(({ first, last, start, end, blocked }) => ({ first, last, start, end, blocked })),
    topics: lines.map((text, i) => findChoices(text, terms[i]!, groups, playable, limit)),
  }
}

// Distinct topics can refer to the same passage. Render its union only once.
export function selectQuickRanges(cut: Pick<QuickCut, 'topics' | 'cues'>, selected: readonly number[] = []): QuickRange[] {
  const clips = cut.topics.flatMap((topic, index) => {
    const clip = topic.choices[selected[index] ?? 0]
    return clip ? [{ index, clip }] : []
  }).sort((a, b) => a.clip.start_ms - b.clip.start_ms)
  const ranges: QuickRange[] = []
  for (const item of clips) {
    const { clip } = item
    const previous = ranges.at(-1)
    if (previous && previous.end_ms >= clip.start_ms) {
      previous.end_ms = Math.max(previous.end_ms, clip.end_ms)
      previous.last = Math.max(previous.last, clip.last)
      previous.topics.push(item)
    } else {
      ranges.push({ start_ms: clip.start_ms, end_ms: clip.end_ms, first: clip.first, last: clip.last, topics: [item] })
    }
  }
  return ranges
}

export const edgeActions = ['addBefore', 'trimFirst', 'trimLast', 'addAfter'] as const
export type EdgeAction = typeof edgeActions[number]

// Step across complete groups, including overlapping cues. Keep every displayed
// source quote inside the result, even when several topics share a passage.
export function adjustQuickRange(cut: QuickCut, ranges: readonly QuickRange[], index: number, action: EdgeAction) {
  const range = ranges[index]
  if (!range || !edgeActions.includes(action)) return null
  const first = cut.boundaries.findIndex(g => g.first === range.first - 1)
  const last = cut.boundaries.findIndex(g => g.last === range.last - 1)
  if (first < 0 || last < first) return null
  const left = cut.boundaries[first + Number(action === 'trimFirst') - Number(action === 'addBefore')]
  const right = cut.boundaries[last + Number(action === 'addAfter') - Number(action === 'trimLast')]
  if (!left || !right || left.first > right.last || left.blocked || right.blocked) return null
  if (left.start < (ranges[index - 1]?.end_ms ?? 0) || right.end > (ranges[index + 1]?.start_ms ?? Infinity)) return null
  if (range.topics.some(({ clip }) => clip.evidence.start_ms < left.start || clip.evidence.end_ms > right.end)) return null
  const next = ranges.slice()
  next[index] = { ...range, first: left.first + 1, last: right.last + 1, start_ms: left.start, end_ms: right.end }
  return next.reduce((sum, r) => sum + (r.end_ms - r.start_ms), 0) <= cut.budgetMs ? next : null
}
