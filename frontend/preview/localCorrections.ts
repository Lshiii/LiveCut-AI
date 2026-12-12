import { LocalSrtError, maxSrtBytes, parseLocalSrt, srtBlock, type LocalCue } from './localCut.ts'
import type { LocalSubtitles } from './localMediaPair.ts'
import { spellingOffsets } from './spellingHints.ts'

export type ProofHint = { from: string; to: string; wholeWord?: boolean } | { numbers: string }
export type TextChange = { cue: LocalCue; after: string; count: number }
export type ProofRow = { cue: LocalCue; change?: TextChange }
export function difference(change: TextChange) {
  const before = change.cue.text, after = change.after
  let start = 0, end = 0
  const limit = Math.min(before.length, after.length)
  while (start < limit && before[start] === after[start]) start++
  while (end < limit - start && before.at(-1 - end) === after.at(-1 - end)) end++
  if (start && /[\uD800-\uDBFF]/.test(before[start - 1]!)) start--
  if (end && /[\uDC00-\uDFFF]/.test(before[before.length - end]!)) end--
  return {
    start: before.slice(0, start), end: before.slice(before.length - end),
    old: before.slice(start, before.length - end), revised: after.slice(start, after.length - end),
  }
}
export const hasDigits = (text: string) => /[0-9０-９]/.test(text)
const bytes = new TextEncoder()
function charge(remaining: number, text: string) {
  if (text.length > remaining) throw new Error('size')
  const left = remaining - bytes.encode(text).length
  if (left < 0) throw new Error('size')
  return left
}

// Exact, case-sensitive and literal. Limit growth before expanding a repeated
// single character in a large cue. Replacement never interprets $1 or $&.
export function previewText(cues: readonly LocalCue[], from: string, to: string, wholeWord = false): TextChange[] {
  if (!from.trim() || from === to) return []
  const changes: TextChange[] = []
  let remaining = maxSrtBytes
  for (const cue of cues) {
    const offsets = wholeWord ? spellingOffsets(cue.text, from) : null
    let count = offsets?.length ?? 0
    if (!offsets) {
      for (let at = cue.text.indexOf(from); at >= 0; at = cue.text.indexOf(from, at + from.length)) count++
    }
    if (!count) continue
    if (cue.text.length + count * (to.length - from.length) > remaining) throw new Error('size')
    const allowed = offsets && new Set(offsets)
    const after = cue.text.replaceAll(from, (word, index) => !allowed || allowed.has(index) ? to : word).trim()
    if (after === cue.text) continue
    remaining = charge(remaining, after)
    changes.push({ cue, after, count })
  }
  return changes
}

// The parser assigns IDs in file order before sorting by time. Serialize in
// that same order so overlapping or unsorted imports keep their selected IDs.
export function correctSource(source: LocalSubtitles, changes: readonly TextChange[]): LocalSubtitles {
  const edits = new Map(changes.map(change => [change.cue.id, change]))
  if (!edits.size || edits.size !== changes.length) throw new Error('stale')
  const expected = source.cues.map(cue => {
    const edit = edits.get(cue.id)
    if (!edit) return cue
    if (edit.cue !== cue) throw new Error('stale')
    edits.delete(cue.id)
    const text = edit.after.replace(/\r\n?/g, '\n').trim()
    if (!text || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\p{Cs}]/u.test(text)) throw new Error('invalid')
    return { ...cue, text }
  })
  if (edits.size) throw new Error('stale')
  let budget = maxSrtBytes
  const text = [...expected].sort((a, b) => a.id - b.id).map(cue => {
    const block = srtBlock(cue.id, cue.start_ms, cue.end_ms, cue.text)
    budget = charge(budget, block)
    return block
  }).join('')
  const cues = parseLocalSrt(text)
  if (cues.length !== expected.length || cues.some((cue, index) => {
    const original = expected[index]!
    return cue.id !== original.id || cue.start_ms !== original.start_ms || cue.end_ms !== original.end_ms
      || cue.text !== original.text
  })) throw new Error('invalid')
  return { filename: source.filename, text, cues }
}

export function proofError(error: unknown) {
  if (error instanceof LocalSrtError && error.code === 'SRT_TOO_LARGE'
    || error instanceof Error && error.message === 'size') return 'size'
  return 'invalid'
}

// Rank, never replace, a near number for the operator to hear. The decimal
// separator is significant. Only a single differing or missing character is
// tolerated, and the fallback retains every other digit-containing line.
function oneEdit(a: string, b: string): boolean {
  if (a.length > b.length) return oneEdit(b, a)
  if (a.length < 2 || b.length - a.length > 1) return false
  let i = 0
  while (i < a.length && a[i] === b[i]) i++
  return a.slice(i + Number(a.length === b.length)) === b.slice(i + 1)
}

export function numberLines(cues: readonly LocalCue[], hint: string): LocalCue[] {
  const target = hint.normalize('NFKC').match(/\d+(?:\.\d+)?/)?.[0]
  const exact: LocalCue[] = [], near: LocalCue[] = [], rest: LocalCue[] = []
  for (const cue of cues) {
    if (!hasDigits(cue.text)) continue
    let rank = rest
    if (target && target.length <= 24) {
      for (const [value] of cue.text.normalize('NFKC').matchAll(/\d+(?:\.\d+)?/g)) {
        if (value === target) { rank = exact; break }
        if (oneEdit(value, target)) rank = near
      }
    }
    rank.push(cue)
  }
  return [...exact, ...near, ...rest]
}
