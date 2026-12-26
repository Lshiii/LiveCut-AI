// Extract explicit cut limits before parsing exclusions (notably “不要超过 60 秒”).
// Keep offsets into the original brief so captions, names and line breaks survive.
const amount = String.raw`(?:\d{1,8}(?:\.\d{1,3})?|[零〇一二两三四五六七八九十百半]{1,5}|one and a half|one|two|three|thirty|half a)`
const unit = String.raw`(?:分钟?(?:半钟?)?|秒钟?|minutes?(?: and a half)?|mins?|seconds?|secs?|[ms])`
const duration = new RegExp(String.raw`(?:(?<![a-z0-9零〇一二两三四五六七八九十百千万点.:/–—~+-])|(?<=\dm))(${amount})(?: {0,5}|-)(${unit})(?![a-z])`, 'giu')
const join = /^(?: *| *(?:and|又) *)$/iu
const prefix = /(?:请?(?:不要超过|不超过|不得超过|最多|至多|最长|上限为?|剪成|压缩至|控制在)|(?<![使作选应采花不])请?用|\b(?:(?:in )?at most|(?:no|not) (?:longer|more) than|up to|within|under|in)) *$/iu
const subject = /(?:请?(?:(?:成片|总长|整片|全片|输出)(?:时长)?|总?时长)[ :]{0,8}为?|\btotal (?:length|duration)|\b(?:make|keep|limit) (?:it|(?:the )?(?:whole |full )?(?:cut|edit|video|clip))(?: to)?) *$/iu
const suffix = /^ *(?:以内|之内|内|max(?:imum)?\b|or less\b)/iu
const cutOf = /^ +(?:cut|clip|recap|edit|summary)\b(?: +of\b)?/iu
const article = /\b(?:make +)?(?:a|an) +$/iu
const cutTitle = /(?:请)?(?:剪辑成|剪成|剪出|做成|剪|做) *(?:一?[条支段个] *)?$/u
const description = /^ *的(?=[^，。！？,\n]{0,18}(?:教程|视频|短片|回顾|总结|预告|介绍|讲解|演示|合集|集锦|解说|科普))/u
const localScope = /原片|源视频|视频[的中里内]|片头|片尾|开头|结尾|开场|主体|每(?:个)?(?:段|例子|片段)|第[一二三四五六七八九十0-9]{1,3}段|\b(?:each|per|opening|intro|outro|source|first|last)\b/iu
const nonEdit = /(?:从|至|到|第|前|后|各|提到|说|约|超过|小时|比原片短|跳过|删掉|排除|\b(?:from|after|before|skip|remove|exclude|says?|said|mentions?|by|not|about|around|roughly|approximately|hours?|hrs?)) *$/iu
const followsTarget = /^ *(?:$|[,.，、;；。!?！？]|讲|保留|介绍|说|概括|解释|展示|跳过|剪|回答|总结|回顾|做|区分|分成|的(?:成片|短片|粗剪)|\b(?:and|but|keep|explain|include|show|skip|summarize|cover)\b)/iu
const extraUnit = /^ *(?:[,，+&和与]|plus|or|to) *$/iu

function number(value: string): number {
  if (value === '半' || value === 'half a') return 0.5
  if (value === 'one and a half') return 1.5
  if (value === 'thirty') return 30
  if (/^[a-z]/u.test(value)) return ['one', 'two', 'three'].indexOf(value) + 1
  if (/^\d/.test(value)) return Number(value)
  const digits = value.replace(/[零〇一二两三四五六七八九]/gu, c => String('零一二三四五六七八九'.indexOf(c === '两' ? '二' : c === '〇' ? '零' : c)))
  if (/百\d$/u.test(digits)) return NaN // 一百二 is ambiguous.
  const parts = /^(?:([1-9])百0?)?(?:([1-9]?)十)?(\d)?$/u.exec(digits)
  if (!parts) return NaN
  const [, hundreds, tens, ones] = parts
  return Number(hundreds ?? 0) * 100 + (tens === undefined ? 0 : Number(tens || 1) * 10) + Number(ones ?? 0)
}

function readSpan(parts: RegExpMatchArray[], start: number, last: number) {
  const part = parts[start]!, unit = part[2]!
  const value = number(part[1]!.toLowerCase())
  if (start === last) {
    if (/^(?:分|m)$/iu.test(unit)) return NaN // Could be points, cents or metres.
    if (/^(?:秒|s)/iu.test(unit)) return value
    return value * 60 + (/半|half/iu.test(unit) ? 30 : 0)
  }
  const tail = parts[last]!
  if (last !== start + 1 || !/^(?:分|m)/iu.test(unit) || /半|half/iu.test(unit)
      || !Number.isInteger(value) || !/^(?:秒|s)/iu.test(tail[2]!)) return NaN
  const seconds = number(tail[1]!.toLowerCase())
  return seconds < 60 ? value * 60 + seconds : NaN
}

function removeTarget(text: string, from: number, to: number) {
  const left = text.slice(0, from).trimEnd()
  const right = text.slice(to).trimStart()
  if (!left) return right.replace(/^[，,;；。.]\s*/u, '')
  if (!right || /^[，,;；。.]/u.test(right)) return left.replace(/[，,;；]$/u, '') + right
  return left + ' ' + right
}

export function readBriefDuration(input: string): { text: string; seconds: number | null; invalid: boolean } {
  const original = { text: input, seconds: null, invalid: false }
  if (!input || input.length > 2000) return original
  const caps = new Set<number>()
  const text = input.replace(/[^\r\n]+/g, line => {
    const scan = line.replace(/[　\t]/gu, ' ').replace(/[！-～]/gu, c => String.fromCharCode(c.charCodeAt(0) - 0xfee0))
      .replace(/["“‘「『][^"”’」』]*["”’」』]|(?<![a-z])'[^']*'(?![a-z])/giu, s => '#'.repeat(s.length))
    const parts = [...scan.matchAll(duration)]
    let output = line
    for (let i = parts.length - 1; i >= 0; i--) {
      const last = parts[i]!
      const end = last.index + last[0].length
      // Treat a compound as one expression. Never accept just its minute or second.
      const lastIndex = i
      while (i && join.test(scan.slice(parts[i - 1]!.index + parts[i - 1]![0].length, parts[i]!.index))) i--
      const first = parts[i]!
      const previous = parts[i - 1], next = parts[lastIndex + 1]
      if (previous && extraUnit.test(scan.slice(previous.index + previous[0].length, first.index))
          || next && extraUnit.test(scan.slice(end, next.index))) continue
      const left = scan.slice(0, first.index)
      const right = scan.slice(end)
      const title = article.exec(left) && cutOf.exec(right)
      const zhTitle = cutTitle.exec(left) && description.exec(right)
      const shorten = /剪(?:辑)?[到至] *$/u.exec(left)?.[0]
      const mark = shorten ?? (title ? article : zhTitle ? cutTitle : prefix).exec(left)?.[0] ?? ''
      const scope = subject.exec(left.slice(0, left.length - mark.length))?.[0] ?? ''
      const tail = title?.[0] ?? zhTitle?.[0] ?? suffix.exec(right)?.[0] ?? ''
      // A leading "一分钟讲清…" is an editing goal. Leave bare timestamps,
      // durations in quotes and phrases such as "第一分钟讲清…" alone.
      const headline = !left.trim() && /^ *讲清/u.test(right)
      if (!mark && !scope && !tail && !headline) continue
      let from = first.index - mark.length - scope.length
      const context = scan.slice(0, from).split(/[,，;；。!?！？]/).at(-1)!
      if (nonEdit.test(context) || localScope.test(context)) continue
      if (/^ *请?用 *$/u.test(context) && /^(?:不(?:要)?超过|不得超过|最多|至多|最长)/u.test(mark)) from -= context.length
      if (shorten && (/(?:不要|不|别|无需|不用|自|位置|时间点|秒钟?|分钟?|[0-9:：]) *$/u.test(context)
          || /从.{0,20}(?:秒|分|时|[0-9])/u.test(context))) continue
      if (zhTitle && /(?:不要|不|别|不用|无需|他|她|说要|提到要) *$/u.test(context)) continue
      if (!scope && !mark && (/[0-9:/–—~+-] *$/u.test(context) || /\d,$/u.test(left))) continue
      if (/在 *$/u.test(context)) {
        if (!/^ *请?在 *$/u.test(context) || !tail) continue
        from -= context.length
      }
      if (!title && !zhTitle && !followsTarget.test(right.slice(tail.length))) continue
      const limit = readSpan(parts, i, lastIndex)
      if (!Number.isFinite(limit)) continue
      caps.add(limit)
      output = removeTarget(output, from, end + tail.length)
    }
    return output
  })
  const [limit] = caps
  if (!caps.size) return original
  if (caps.size !== 1 || limit === undefined || !Number.isInteger(limit) || limit < 1 || limit > 180) {
    return { ...original, invalid: true }
  }
  return { text, seconds: limit, invalid: false }
}
