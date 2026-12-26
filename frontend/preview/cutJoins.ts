import { editSpans } from '../src/editTimeline.ts'
import type { SequencePreviewPart } from '../src/sequencePreview.ts'
import type { LocalCue } from './localCut.ts'
import type { ManualCutEntry } from './manualCut.ts'
import { readBriefDuration } from './briefDuration.ts'

const continuation = /^(?:但是|但|然而|不过|可是|所以|因此|反过来|反之|换句话说|而且|于是|这就是|那么|but\b|however\b|therefore\b|instead\b|because\b|which\b|so\b|and yet\b)/iu
const ending = /[。？！!?….]["'”’）)\]]*\s*$/u
const maxContextMs = 30_000
const sideMs = 3000

type Lead = { start: number; text: string; added: number; merges: boolean }
export type JoinReview = {
  index: number; at: number; kind: 'turn' | 'inside' | 'plain'
  before: SequencePreviewPart; after: SequencePreviewPart
  opening: string; lead: Lead | null
}

function previousSentence(cues: readonly LocalCue[], next: number, from: number, to: number): Lead | null {
  // Add whole adjacent cues only, including gaps. Refuse to label a fragment
  // as context when recovery would cross another selection, a long pause,
  // overlapping speech or an arbitrary time/size cap.
  let start = to
  let first = next
  while (first > 0) {
    const prior = cues[first - 1]!
    if (prior.end_ms > start) return null
    if (prior.end_ms <= from || start - prior.end_ms > 1200) break
    if (first !== next && ending.test(prior.text)) break
    if (first <= next - 16 || prior.start_ms < from || to - prior.start_ms > maxContextMs) return null
    first--
    start = prior.start_ms
  }
  if (first === next) return null
  const text = cues.slice(first, next).map(c => c.text).join(' ').replace(/\s+/gu, ' ').trim()
  return text && text.length <= 1400 ? { start, added: to - start, text, merges: start === from } : null
}

// The edit clock is derived from the union, not the list of manual entries.
// Cues are source-ordered. Overlapping captions disable the affected proposal.
export function reviewJoins(cues: readonly LocalCue[], parts: readonly SequencePreviewPart[]): JoinReview[] {
  const spans = editSpans(parts)
  const rows: JoinReview[] = []
  let i = 0, latestEnd = 0, overlapEnd = 0
  for (let index = 1; index < spans.length; index++) {
    const left = spans[index - 1]!, right = spans[index]!
    const from = left.end_ms, to = right.start_ms
    if (from >= to) continue
    while (i < cues.length && cues[i]!.start_ms < to) {
      const cue = cues[i++]!
      if (cue.start_ms < latestEnd) overlapEnd = Math.max(overlapEnd, latestEnd, cue.end_ms)
      latestEnd = Math.max(latestEnd, cue.end_ms)
    }
    const inside = latestEnd > to
    const cue = cues[i]
    const opening = cue && cue.start_ms < Math.min(to + 1500, right.end_ms)
      ? cue.text.replace(/\s+/gu, ' ').trim().slice(0, 280) : ''
    const lead = inside ? null : previousSentence(cues, i, from, to)
    rows.push({
      index, at: right.editStartMs, opening: inside ? '' : opening,
      kind: inside ? 'inside' : continuation.test(opening) ? 'turn' : 'plain',
      before: { start_ms: Math.max(left.start_ms, from - sideMs), end_ms: from },
      after: { start_ms: to, end_ms: Math.min(right.end_ms, to + sideMs) },
      lead: lead && overlapEnd <= lead.start ? lead : null,
    })
  }
  return rows
}

export function joinAudition(row: JoinReview, withLead: boolean): SequencePreviewPart[] {
  if (!withLead) return [row.before, row.after]
  if (!row.lead) return []
  const start = row.lead.start
  if (row.lead.merges) return [{ start_ms: row.before.start_ms, end_ms: row.after.end_ms }]
  return [row.before, { ...row.after, start_ms: start }]
}

export function restoreLead(row: JoinReview, entries: readonly ManualCutEntry[]) {
  if (!row.lead) return null
  const start_ms = row.lead.start
  const target = entries.find(entry => entry.start_ms === row.after.start_ms)
  if (!target || start_ms < row.before.end_ms || start_ms >= target.start_ms) return null
  return entries.map(entry => entry === target ? { ...entry, start_ms } : entry)
}

export function cutLimitMs(brief?: string) {
  const limit = brief && readBriefDuration(brief)
  return limit && !limit.invalid && limit.seconds ? limit.seconds * 1000 : null
}
