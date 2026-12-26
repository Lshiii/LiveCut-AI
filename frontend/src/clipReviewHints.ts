/** A listening prompt only. The user may specifically want an introduction. */
const greeting = /^(?:(?:嗯|呃|好|那么)[，, ]*)?(?:很荣幸.{0,22}(?:分享|介绍|交流)|(?:各位|大家|同学们|朋友们)(?:大家)?好[！!，, 。]|欢迎(?:各位|大家|来到|收看)|(?:hi|hello|welcome)(?: there)?[ ,!]+(?:everyone|everybody|all|back|to)\b)/iu

export function possibleRepeatIntro(text: string, durationMs: number, index: number) {
  return index > 0 && durationMs > 0 && durationMs <= 15_000 && greeting.test(text.trim())
}

type Span = { start_ms: number; end_ms: number }
type Line = Span & { text: string }

/** Source captions are ordered by start time. Overlapping speakers can end out of order. */
export function rangeOpenings(cues: readonly Line[], ranges: readonly Span[]) {
  let end = 0
  const ends = cues.map(cue => (end = Math.max(end, cue.end_ms)))
  return ranges.map((range, index) => {
    let lo = 0, hi = cues.length
    while (lo < hi) {
      const mid = Math.floor((lo + hi) / 2)
      if (ends[mid]! <= range.start_ms) lo = mid + 1
      else hi = mid
    }
    const cue = cues[lo]
    if (!cue || cue.start_ms >= range.end_ms) return null
    const text = cue.text.replace(/\s+/gu, ' ').trim()
    const whole = cue.start_ms >= range.start_ms && cue.end_ms <= range.end_ms
    const single = (cues[lo + 1]?.start_ms ?? Infinity) >= range.end_ms
    return { text, intro: whole && single && possibleRepeatIntro(text, range.end_ms - range.start_ms, index) }
  })
}
