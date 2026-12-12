import { OutputFormat, polyphonic, segment } from 'pinyin-pro'
import type { LocalCue } from './localCut.ts'

type Suggestion = { word: string; count: number }
type Match = Suggestion & { end: number }
const options = { toneType: 'none', type: 'array' } as const
const maxLength = 12
const maxSpellings = 1024
const batchSize = 1024

// Use the dictionary reading for known phrases (重庆, 银行). Otherwise keep
// alternate readings, including surnames and traditional characters.
function readings(term: string) {
  return segment(term, { toneType: 'none', format: OutputFormat.AllArray }).flatMap(group =>
    group.length > 1 ? group.map(({ result }) => [result]) : polyphonic(group[0]!.origin, options))
}

function topic(term: string) {
  if (!/^\p{Script=Han}{2,12}$/u.test(term)) return
  const sounds = readings(term)
  const masks = new Map<string, number>()
  sounds.forEach((syllables, i) => {
    for (const sound of syllables) {
      if (/\p{Script=Han}/u.test(sound)) continue // unknown to the dictionary
      masks.set(sound, (masks.get(sound) ?? 0) | (1 << i))
    }
  })
  return {
    term, masks, length: sounds.length, last: 1 << (sounds.length - 1), matched: 0,
    counts: [] as Match[], buckets: new Map<number, Match[]>(),
  }
}

// Fingerprint before slicing. For repetitive captions this avoids creating a
// substring on every hit. Verify the literal text even if two hashes collide.
function count(query: NonNullable<ReturnType<typeof topic>>, text: string, start: number, end: number, offset: number) {
  let key = 0
  for (let at = start; at < end; at++) key = (Math.imul(key, 31) + text.charCodeAt(at)) | 0
  const bucket = query.buckets.get(key)
  if (bucket) {
    for (const hit of bucket) {
      if (hit.word.length !== end - start || !text.startsWith(hit.word, start)) continue
      // Count non-overlapping occurrences, as in literal replaceAll.
      if (offset + start >= hit.end) {
        hit.count++
        hit.end = offset + end
      }
      return
    }
  }
  // Bound memory even for artificial strings of distinct homophones.
  if (query.counts.length >= maxSpellings || text.startsWith(query.term, start)) return
  const hit = { word: text.slice(start, end), count: 1, end: offset + end }
  query.counts.push(hit)
  if (bucket) bucket.push(hit)
  else query.buckets.set(key, [hit])
}

// Both entry points share this scanner. Checkpoints fall inside the cue loop
// so even a single very long subtitle can be interrupted.
function* scan(cues: readonly LocalCue[], terms: readonly string[]): Generator<void, Suggestion[][]> {
  const queries = terms.map(term => topic(term.trim()))
  const active = queries.filter(query => query !== undefined)
  if (!active.length) return queries.map(() => [])

  // One lookup per distinct Han character across all cues and topics. Store
  // only matching positions, not romanized copies of entire transcripts.
  const cache = new Map<number, number[]>()
  const none = active.map(() => 0)
  function positions(code: number) {
    if (code < 0x3007) return none // before 〇
    const cached = cache.get(code)
    if (cached) return cached
    const char = String.fromCodePoint(code)
    if (!/\p{Script=Han}/u.test(char)) return none
    const sounds = polyphonic(char, options)[0]!
    const masks = active.map(({ masks }) => sounds.reduce((bits, sound) => bits | (masks.get(sound) ?? 0), 0))
    const result = masks.some(Boolean) ? masks : none
    cache.set(code, result)
    return result
  }

  const starts = new Array<number>(maxLength)
  let offset = 0, remaining = batchSize
  for (const { text } of cues) {
    for (const query of active) query.matched = 0
    let index = 0, end = 0
    while (end < text.length) {
      if (remaining === 0) {
        yield
        remaining = batchSize
      }
      remaining--
      const code = text.codePointAt(end)!
      starts[index++ % maxLength] = end
      end += code > 0xffff ? 2 : 1
      const masks = positions(code)
      for (let i = 0; i < active.length; i++) {
        const query = active[i]!
        // Shift-And: bit k represents a matching prefix of k + 1 whole
        // syllables. A separator resets all prefixes. Keep overlapping starts.
        query.matched = ((query.matched << 1) | 1) & masks[i]!
        if (!(query.matched & query.last)) continue
        const start = starts[(index - query.length) % maxLength]!
        count(query, text, start, end, offset)
      }
    }
    offset += text.length
  }
  return queries.map(query => query ? query.counts
    .sort((a, b) => b.count - a.count).slice(0, 3)
    .map(({ word, count }) => ({ word, count })) : [])
}

/** Literal spellings for manual review only. No changes to captions or cut evidence. */
export function soundAlikeTopics(cues: readonly LocalCue[], terms: readonly string[]): Suggestion[][] {
  const scanner = scan(cues, terms)
  let result = scanner.next()
  while (!result.done) result = scanner.next()
  return result.value
}

/** Yield to UI events between short batches. Discard stale results on cancellation. */
export async function soundAlikeTopicsAsync(
  cues: readonly LocalCue[], terms: readonly string[], active: () => boolean = () => true,
): Promise<Suggestion[][]> {
  const scanner = scan(cues, terms)
  let deadline = performance.now() + 8
  while (active()) {
    const result = scanner.next()
    if (result.done) return result.value
    if (performance.now() >= deadline) {
      await new Promise<void>(resolve => setTimeout(resolve, 0))
      deadline = performance.now() + 8
    }
  }
  return terms.map(() => [])
}

export function soundAlikes(cues: readonly LocalCue[], term: string): Suggestion[] {
  return soundAlikeTopics(cues, [term])[0]!
}
