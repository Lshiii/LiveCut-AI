import type { IntentOutput, IntentUtterance } from './intentClips.ts'
import type { SequencePreviewPart } from './sequencePreview.ts'
import { possibleRepeatIntro } from './clipReviewHints.ts'

const ending = /[。！？.!?…]["'”’」）)\]]*$/u
const continuation = /^(?:第[二三四五六七八九十2-9][点种步个项条]|所以说|因此|也就是说|再比如|其次|换句话说|但(?:是|其实)|(?:and|but|so|therefore|instead|however|secondly|thirdly|which|because)\b)/iu

export interface RoughCutEntry {
  index: number
  firstLine: string
  edge: 'start' | 'end'
  offset: number
  warning: string
  intro: boolean
  excludedBefore: boolean
  listen: SequencePreviewPart | null
}

/** Review hints for edits, never a replacement for playback or evidence validation. */
export function reviewEntries(output: IntentOutput, cues: readonly IntentUtterance[]): RoughCutEntry[] {
  const order = new Map(cues.map((u, i) => [u.utterance_id, i]))
  const excluded = new Set(output.excluded.map(e => e.utterance_id))
  const entries: RoughCutEntry[] = []
  let offset = 0, previous = -1
  for (const [index, part] of output.parts.entries()) {
    const a = order.get(part.start_utterance_id), b = order.get(part.end_utterance_id)
    if (a == null || b == null || a > b || previous >= a) return []
    const first = cues[a]!, last = cues[b]!, before = cues[a - 1]
    if (part.start_ms !== first.start_ms || part.end_ms !== last.end_ms || first.start_ms < 0 || last.end_ms <= first.start_ms) return []
    const firstLine = first.text.replace(/\s+/gu, ' ').trim(), lastLine = last.text.replace(/\s+/gu, ' ').trim()
    const gap = !!before && previous < a - 1 && first.start_ms - before.end_ms <= 5000 && before.end_ms <= first.start_ms
    const dangling = gap && !ending.test(before.text.trim()) && /[,，、：:]$|[a-z]$/u.test(before.text.trim())
    const midSentence = !!cues[b + 1] && cues[b + 1]!.start_ms - last.end_ms < 1200
      && /[,，、：:]$|[a-z]$/u.test(lastLine) && !ending.test(lastLine) && output.parts[index + 1]?.start_utterance_id !== cues[b + 1]!.utterance_id
    const edge = midSentence && !dangling && !(gap && continuation.test(firstLine)) ? 'end' : 'start'
    const intro = a === b && possibleRepeatIntro(firstLine, part.end_ms - part.start_ms, index)
    const warning = intro ? '这段像开场介绍，听听是否重复' : dangling ? '开头可能接在半句话中间'
      : gap && continuation.test(firstLine) ? '开头可能依赖前文' : midSentence ? '结尾可能还没说完' : ''
    const listen = gap && edge === 'start' ? {
      start_ms: Math.max(before.start_ms, before.end_ms - 6000),
      end_ms: Math.min(first.end_ms, first.start_ms + 3500),
    } : null
    entries.push({ index, offset, firstLine, edge, warning, intro, listen,
      excludedBefore: !!listen && !!before && excluded.has(before.utterance_id) })
    previous = b
    offset += part.end_ms - part.start_ms
  }
  return entries
}

export function canCueFirstFrame(player: Pick<HTMLVideoElement, 'paused' | 'currentTime' | 'readyState' | 'seeking' | 'error'>) {
  return player.readyState >= 1 && !player.error && player.paused && !player.seeking && player.currentTime === 0
}
