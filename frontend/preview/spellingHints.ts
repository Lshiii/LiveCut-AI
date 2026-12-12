import type { LocalCue } from './localCut.ts'

const english = /^[a-zA-Z]{5,32}$/
// A Han character can touch an English word in bilingual captions. Other
// letters, combining marks, digits and connectors belong to the same token.
const tokens = /(?:(?!\p{Script=Han})[\p{L}\p{M}\p{N}\p{Pc}])+/gu

// At the first difference, skip the extra letter, substitution or adjacent
// transposition. The remaining suffix must agree exactly. No distance matrix.
function oneEdit(a: string, b: string): boolean {
  if (a.length > b.length) return oneEdit(b, a)
  if (b.length - a.length > 1 || a === b) return false
  let i = 0
  while (i < a.length && a[i] === b[i]) i++
  if (a.length < b.length) return a.slice(i) === b.slice(i + 1)
  if (a[i] === b[i + 1] && a[i + 1] === b[i]) i++
  return a.slice(i + 1) === b.slice(i + 1)
}

// Hints are for listening and confirmation only. Count each literal spelling
// separately so the review and the subsequent case-sensitive edit agree.
export function spellingHints(cues: readonly LocalCue[], term: string): { word: string; count: number }[] {
  const target = term.trim()
  if (!english.test(target)) return []
  const lower = target.toLowerCase()
  const counts = new Map<string, number>()
  for (const { text } of cues) {
    for (const [word] of text.matchAll(tokens)) {
      if (Math.abs(word.length - lower.length) > 1 || !english.test(word)) continue
      const count = counts.get(word)
      if (count || oneEdit(lower, word.toLowerCase())) counts.set(word, (count ?? 0) + 1)
    }
  }
  // Keep source order for ties without sorting all casing variants.
  const best: { word: string; count: number }[] = []
  for (const [word, count] of counts) {
    if (best.length === 3 && count <= best[2]!.count) continue
    let position = 0
    while (position < best.length && best[position]!.count >= count) position++
    best.splice(position, 0, { word, count })
    if (best.length > 3) best.pop()
  }
  return best
}

// UTF-16 start indices in the untouched string, ready to pass to slice().
export function spellingOffsets(text: string, word: string): number[] {
  if (!english.test(word)) return []
  const starts: number[] = []
  for (const hit of text.matchAll(tokens)) if (hit[0] === word) starts.push(hit.index)
  return starts
}
