type WebVttErrorCode = 'VTT_TOO_LARGE' | 'VTT_EMPTY' | 'VTT_TOO_MANY_CUES' | 'VTT_INVALID_CUE' | 'VTT_OVERLAP'

export class WebVttError extends Error {
  readonly code: WebVttErrorCode
  readonly block?: number

  constructor(code: WebVttErrorCode, message: string, block?: number) {
    super(message)
    this.name = 'WebVttError'
    this.code = code
    this.block = block
  }
}

const maxBytes = 1024 * 1024
const clock = String.raw`(?:[0-9]{2,4}:)?[0-5][0-9]:[0-5][0-9]\.[0-9]{3}`
const timestamp = new RegExp(`^${clock}$`)
const timing = new RegExp(`^(${clock})[ \\t]+-->[ \\t]+(${clock})(?:[ \\t]+(.+))?$`)
const entities: Readonly<Record<string, string>> = {
  amp: '&', lt: '<', gt: '>', lrm: '\u200e', rlm: '\u200f', nbsp: '\u00a0',
}

function invalid(block?: number, detail = 'Invalid WebVTT cue.'): never {
  throw new WebVttError('VTT_INVALID_CUE', detail, block)
}

function milliseconds(value: string): number {
  const units = value.split(/[:.]/).map(Number)
  const [hours, minutes, seconds, millis] = units.length === 3 ? [0, ...units] : units
  return ((hours! * 60 + minutes!) * 60 + seconds!) * 1000 + millis!
}

function srtClock(value: number): string {
  return [Math.floor(value / 3_600_000), Math.floor(value / 60_000) % 60, Math.floor(value / 1000) % 60]
    .map(unit => String(unit).padStart(2, '0')).join(':') + ',' + String(value % 1000).padStart(3, '0')
}

function checkSettings(value: string, block: number): void {
  const seen = new Set<string>()
  const percentage = /^(?:[0-9]+(?:\.[0-9]+)?)%$/
  const percent = (part: string) => percentage.test(part) && Number(part.slice(0, -1)) <= 100
  for (const setting of value.trim().split(/[ \t]+/)) {
    const colon = setting.indexOf(':')
    const key = setting.slice(0, colon), argument = setting.slice(colon + 1)
    if (colon < 1 || seen.has(key)) invalid(block, 'Invalid or duplicate WebVTT cue setting.')
    seen.add(key)
    const [position, alignment, ...extra] = argument.split(',')
    let valid = false
    if (key === 'vertical') valid = /^(?:rl|lr)$/.test(argument)
    if (key === 'align') valid = /^(?:start|center|end|left|right)$/.test(argument)
    if (key === 'region') valid = !!argument && !/[<>&]/.test(argument)
    if (key === 'size') valid = percent(argument)
    if (key === 'position') valid = percent(position!) && (!alignment || /^(?:line-left|center|line-right|auto)$/.test(alignment))
    if (key === 'line') valid = (/^(?:auto|-?[0-9]+)$/.test(position!) || percent(position!))
      && (!alignment || /^(?:start|center|end)$/.test(alignment))
    if (!valid || extra.length || argument.endsWith(',')) invalid(block, 'Unsupported WebVTT cue setting.')
  }
}

/** Strip supported presentation spans, not their words. Ruby/rt need an explicit editorial choice. */
function plainText(payload: string, start: number, end: number, block: number): string {
  let result = '', offset = 0, previousTimestamp = start
  const spans: string[] = []
  while (offset < payload.length) {
    if (payload[offset] === '<') {
      const close = payload.indexOf('>', offset + 1)
      if (close < 0) invalid(block, 'An incomplete WebVTT tag cannot be converted.')
      const tag = payload.slice(offset + 1, close)
      if (timestamp.test(tag)) {
        const current = milliseconds(tag)
        if (current < previousTimestamp || current > end) invalid(block, 'An inline timestamp leaves its cue range.')
        previousTimestamp = current
      } else if (/^\/(?:b|i|u|c|v|lang)$/.test(tag)) {
        if (spans.pop() !== tag.slice(1)) invalid(block, 'Mismatched WebVTT closing tag.')
      } else {
        const opening = /^(b|i|u|c)(?:\.[^\s.<>]+)*$/.exec(tag)
          ?? /^(v)[ \t]+\S[^<>\r\n]*$/.exec(tag)
          ?? /^(lang)[ \t]+[a-zA-Z]{1,8}(?:-[a-zA-Z0-9]{1,8})*$/.exec(tag)
        if (!opening || (/^(?:b|i|u)\./.test(tag))) {
          invalid(block, 'Unsupported WebVTT tag; ruby annotations and unknown tags require manual conversion.')
        }
        spans.push(opening[1]!)
      }
      offset = close + 1
    } else if (payload[offset] === '&') {
      const entity = /^&([^\s&<>;]+);/.exec(payload.slice(offset))
      if (entity) {
        if (!Object.hasOwn(entities, entity[1]!)) invalid(block, 'Unsupported WebVTT text entity.')
        result += entities[entity[1]!]!
        offset += entity[0].length
      } else {
        result += '&'; offset++
      }
    } else {
      result += payload[offset]; offset++
    }
  }
  // WebVTT implicitly closes open spans at the cue end. Never emit an SRT block separator.
  const text = result.replace(/\t/g, ' ').trim()
  if (!text || text.length > 2000 || text.split('\n').some(line => !line.trim() || line.includes('-->'))) {
    invalid(block, 'Cue text is empty, exceeds 2,000 characters, or would make ambiguous SRT.')
  }
  return text
}

/** Convert a bounded WebVTT subset to plain SRT, preserving cue order and exact milliseconds.
 * The caller hashes these returned bytes before a new submission; existing SRT receipts stay unchanged.
 */
export function webVttToSrt(text: string, options: { maxCues: number; nonOverlapping?: boolean }): string {
  if (!Number.isSafeInteger(options.maxCues) || options.maxCues < 1) invalid(undefined, 'Invalid subtitle cue limit.')
  if (text.length > maxBytes || new TextEncoder().encode(text).length > maxBytes) {
    throw new WebVttError('VTT_TOO_LARGE', 'Choose a UTF-8 WebVTT file up to 1 MiB.')
  }
  const normalized = text.replace(/^\uFEFF/, '').replace(/\r\n?/g, '\n')
  for (const character of normalized) {
    const code = character.codePointAt(0)!
    if ((code < 32 && code !== 9 && code !== 10) || (code >= 127 && code <= 159)
      || code === 0xfeff || (code >= 0xd800 && code <= 0xdfff)) invalid(undefined, 'Unsupported character in WebVTT.')
  }
  if (!normalized.trim()) throw new WebVttError('VTT_EMPTY', 'The WebVTT file has no subtitle cues.')
  const lines = normalized.split('\n'), header = lines[0]!
  if (!/^WEBVTT(?:[ \t].*)?$/.test(header) || header.includes('-->')) invalid(undefined, 'A WEBVTT header is required.')
  let index = 1, previousEnd = 0
  // Standalone captions from some exporters include these labels. Do not accept a time remapping header.
  while (index < lines.length && lines[index]!.trim()) {
    if (!/^(?:Kind:[ \t]+(?:captions|subtitles)|Language:[ \t]+[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)[ \t]*$/.test(lines[index]!)) {
      invalid(undefined, 'Unsupported WebVTT header metadata or missing blank separator.')
    }
    index++
  }
  const blocks: string[] = []
  while (index < lines.length) {
    if (!lines[index]!.trim()) { index++; continue }
    const first = index
    while (index < lines.length && lines[index]!.trim()) index++
    const section = lines.slice(first, index), initial = section[0]!
    if (/^NOTE(?:[ \t]|$)/.test(initial) || initial === 'STYLE' || initial === 'REGION') {
      if (section.some(line => line.includes('-->'))) invalid(blocks.length + 1, 'Separate metadata from WebVTT cues with a blank line.')
      continue
    }
    const block = blocks.length + 1
    if (block > options.maxCues) throw new WebVttError('VTT_TOO_MANY_CUES', 'The WebVTT file has too many cues.', block)
    let timeIndex = 0, range = timing.exec(initial)
    if (!range && !initial.includes('-->') && section.length > 1) {
      timeIndex = 1; range = timing.exec(section[1]!)
    }
    if (!range) invalid(block, 'Invalid WebVTT cue timestamps or missing blank separator.')
    const start = milliseconds(range[1]!), end = milliseconds(range[2]!)
    if (end <= start) invalid(block, 'The WebVTT cue end must follow its start.')
    if (options.nonOverlapping && start < previousEnd) {
      throw new WebVttError('VTT_OVERLAP', 'WebVTT cues must be ordered and must not overlap.', block)
    }
    if (range[3]) checkSettings(range[3], block)
    const content = plainText(section.slice(timeIndex + 1).join('\n'), start, end, block)
    blocks.push(`${block}\n${srtClock(start)} --> ${srtClock(end)}\n${content}\n\n`)
    previousEnd = end
  }
  if (!blocks.length) throw new WebVttError('VTT_EMPTY', 'The WebVTT file has no subtitle cues.')
  const result = blocks.join('')
  if (new TextEncoder().encode(result).length > maxBytes) {
    throw new WebVttError('VTT_TOO_LARGE', 'Converted SRT exceeds 1 MiB.')
  }
  return result
}
