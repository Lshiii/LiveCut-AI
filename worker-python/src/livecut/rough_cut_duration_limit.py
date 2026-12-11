"""Read explicit edit-duration limits without accepting pieces of a compound.

This deliberately small grammar is not a general natural-language time parser.
Unsupported or ambiguous expressions stay unconstrained for human review.
"""

import re
import unicodedata
from decimal import Decimal, InvalidOperation

_MAXIMUM = 1_800_000
_CN_DIGITS = {character: value for value, character in enumerate("零一二三四五六七八九")}
_CN_DIGITS.update({"〇": 0, "两": 2})
_ONES = dict(zip("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
                 "sixteen seventeen eighteen nineteen".split(), range(20), strict=True))
_TENS = dict(zip("twenty thirty forty fifty sixty seventy eighty ninety".split(), range(20, 100, 10), strict=True))
_NUMBER_WORDS = "|".join((*_ONES, *_TENS, "hundred", "thousand", "million", "point", "half", "and", "a", "an"))
_ARABIC = r"[+-]?[0-9]{1,12}(?:[.,/-][0-9]{1,12}){0,3}"
_CHINESE = r"[零〇一二两三四五六七八九十百千万亿点半]{1,12}"
_ENGLISH = rf"(?:{_NUMBER_WORDS})(?:[ -]+(?:{_NUMBER_WORDS})){{0,5}}"
_AMOUNT = rf"(?:{_ARABIC}|{_CHINESE}|{_ENGLISH})"
_MINUTE = r"分钟|分|minutes?|mins?|m"
_SECOND = r"秒钟|秒|seconds?|secs?|s"
_MILLISECOND = r"毫秒|milliseconds?|msecs?|ms"
# Consume unsupported hours too so a trailing seconds component cannot become a cap.
_UNIT = rf"(?:{_MILLISECOND}|{_MINUTE}|{_SECOND}|小时|hours?|hrs?|h)(?![a-z])"
_ATOM = rf"{_AMOUNT}\s*{_UNIT}(?:半(?:钟)?|\s+and\s+a\s+half)?"
_JOIN = r"\s*(?:and\b|plus\b|又|和|与|[,，+&])?\s*"
_RUN = re.compile(rf"(?<![a-z0-9.零〇一二两三四五六七八九十百千万亿点])"
                  rf"{_ATOM}(?:{_JOIN}{_ATOM}){{0,3}}", re.I)
_PART = re.compile(rf"(?P<amount>{_AMOUNT})\s*(?P<unit>{_UNIT})"
                   r"(?P<half>半(?:钟)?|\s+and\s+a\s+half)?", re.I)
_PREFIX = re.compile(r"(?:不超过|不要超过|不得超过|最多|至多|最长|上限(?:为|是)?|"
                     r"\b(?:at most|no (?:more|longer) than|not (?:more|longer) than|up to|under|within|maximum(?: of)?|less than)\b|<=|≤)\s*$", re.I)
_SUFFIX = re.compile(r"^\s*(?:以内|之内|以下|或更短|max(?:imum)?\b|or less\b)", re.I)
_QUOTED = re.compile(r'“[^”]*”|‘[^’]*’|"[^"\n]*"|(?<![a-z0-9])\x27[^\x27\n]*\x27(?![a-z0-9])', re.I)
_APPROXIMATE = r"约|大约|大概|左右|大致|差不多|大致上|about|around|roughly|approximately|approx\.?|or so\b"
_BEFORE = re.compile(rf"(?:从|到|至|第|前|后|原片|源视频|视频位置|时间点|比[^，。;；\n]{{0,16}}(?:短|长|少|多)|"
                     rf"说|提到|(?:{_APPROXIMATE})|\b(?:from|to|at|after|before|first|last|by|"
                     r"says?|said|mentions?|mentioned|shorter than|longer than|no|not))\s*$", re.I)
_AFTER = re.compile(rf"^\s*(?:{_APPROXIMATE}|[~～:：/–—-]|到|至|之前|之后|以前|以后|"
                    r"更短|更长|少|多|\b(?:shorter|longer|earlier|later)\b)", re.I)
_CLAUSE_BREAK = re.compile(r"[,，。;；!?！？\n]|\b(?:and|but|while)\b|但|而且", re.I)
_GLOBAL_SCOPE = re.compile(r"成片|整片|全片|整条|整支|总时长|总长|整体时长|"
                           r"\b(?:whole|full)\s+(?:video|cut|edit|montage)|\btotal(?:\s+(?:length|duration))?\b", re.I)
_LOCAL_SCOPE = re.compile(r"每(?:个)?(?:段|部分|小节|知识点|例子|目标|片段|场景)|各(?:段|例子|目标|片段)|"
                          r"各\s*$|"
                          r"开场|开头|片头|结尾|片尾|主体|第[一二三四五六七八九十0-9]+(?:段|部分|节)|"
                          r"\b(?:each|every|individual|per)\s+(?:segment|section|part|scene|example|goal|clip)|"
                          r"\b(?:opening|intro|introduction|outro|ending|conclusion)|"
                          r"\b(?:first|second|third|last)\s+(?:segment|section|part|scene)", re.I)
_LOCAL_AFTER = re.compile(r"^\s*(?:per\s+(?:segment|section|part|scene|example|goal|clip)|"
                          r"for\s+(?:the\s+)?(?:opening|intro|outro|ending)|每段|每个(?:片段|例子))\b", re.I)
_SOURCE_BEFORE = re.compile(r"(?:(?:原片|源视频|片源)(?:的|中|里|内|在|前|头|开始){0,3}|"
                            r"(?:从|在|到|只找|定位到|截取)(?:原片|源视频|视频|素材)(?:的|中|里|内|在|前|头|开始){0,3}|"
                            r"视频(?:的|中|里|内|位置|前|头|开始){1,3})\s*$")
_SOURCE_AFTER = re.compile(r"^\s*(?:(?:of|from)\s+(?:the\s+)?(?:source(?:\s+video)?|original(?:\s+video)?|"
                           r"start|beginning)\b|(?:after|before)\s+(?:the\s+)?(?:intro|opening|start|beginning)\b)", re.I)


def _number(value: str) -> Decimal | None:
    value = value.casefold().strip()
    if re.fullmatch(r"[0-9]{1,3}(?:,[0-9]{3}){1,2}(?:\.[0-9]{1,3})?", value):
        value = value.replace(",", "")
    if re.fullmatch(r"[0-9]{1,7}(?:\.[0-9]{1,3})?", value):
        try:
            return Decimal(value)
        except InvalidOperation:
            return None
    if value in _CN_DIGITS:
        return Decimal(_CN_DIGITS[value])
    if value == "半":
        return Decimal("0.5")
    if "十" in value:
        tens, _, ones = value.partition("十")
        if tens in ("", *_CN_DIGITS) and ones in ("", *_CN_DIGITS) and tens not in ("零", "〇"):
            return Decimal(_CN_DIGITS.get(tens, 1) * 10 + _CN_DIGITS.get(ones, 0))
    if value in ("half", "half a", "a half"):
        return Decimal("0.5")
    half = value.endswith(" and a half")
    if half:
        value = value.removesuffix(" and a half")
    words = value.replace("-", " ").split()
    if len(words) == 1 and words[0] in _ONES | _TENS:
        result = (_ONES | _TENS)[words[0]]
    elif len(words) == 2 and words[0] in _TENS and words[1] in _ONES and 1 <= _ONES[words[1]] <= 9:
        result = _TENS[words[0]] + _ONES[words[1]]
    else:
        return None
    return Decimal(result) + (Decimal("0.5") if half else 0)


def _duration(expression: str) -> int | None:
    parts = list(_PART.finditer(expression))
    if not 1 <= len(parts) <= 2:
        return None
    cursor, values = 0, []
    for part in parts:
        if not re.fullmatch(r"\s*(?:and|又)?\s*", expression[cursor:part.start()], re.I):
            return None
        cursor = part.end()
        number = _number(part["amount"])
        unit = part["unit"].casefold()
        if number is None:
            return None
        if re.fullmatch(_MINUTE, unit):
            factor = 60_000
        elif re.fullmatch(_SECOND, unit):
            factor = 1000
        elif re.fullmatch(_MILLISECOND, unit):
            factor = 1
        else:
            return None
        if part["half"]:
            if factor != 60_000 or number != int(number):
                return None
            number += Decimal("0.5")
        values.append((number, factor))
    if expression[cursor:].strip():
        return None
    if len(values) == 2:
        minutes, seconds = values
        if (minutes[1] != 60_000 or seconds[1] != 1000 or minutes[0] != int(minutes[0])
                or not 0 <= seconds[0] < 60):
            return None
    duration = sum(number * factor for number, factor in values)
    return int(duration) if 1 <= duration <= _MAXIMUM and duration == int(duration) else None


def rough_cut_max_duration_v2(instruction: str) -> int | None:
    """Return the tightest supported explicit cap in integer ms, at most 30 min.

    Only complete marked duration runs are considered. Quotes, source locations,
    ranges, relative reductions and approximate targets are not edit caps.
    """
    if not isinstance(instruction, str) or not 1 <= len(instruction) <= 2000:
        return None
    text = unicodedata.normalize("NFKC", instruction)
    quotes = [match.span() for match in _QUOTED.finditer(text)]
    caps, runs = [], list(_RUN.finditer(text))
    for index, run in enumerate(runs):
        before, after = text[:run.start()], text[run.end():]
        prefix, suffix = _PREFIX.search(before), _SUFFIX.match(after)
        if prefix is None and suffix is None:
            continue
        first = prefix.start() if prefix is not None else run.start()
        last = run.end() + (suffix.end() if suffix is not None else 0)
        # A run is deliberately capped at four atoms. Any adjacent continuation
        # makes the whole expression unsupported, including its final suffix.
        if (index and re.fullmatch(_JOIN, text[runs[index - 1].end():run.start()], re.I)
                or index + 1 < len(runs) and re.fullmatch(_JOIN, text[run.end():runs[index + 1].start()], re.I)):
            continue
        clause_start = max((match.end() for match in _CLAUSE_BREAK.finditer(text, 0, first)), default=0)
        context = text[max(clause_start, first - 160):first]
        local = list(_LOCAL_SCOPE.finditer(context))
        whole = list(_GLOBAL_SCOPE.finditer(context))
        if ((local and (not whole or local[-1].start() > whole[-1].start()))
                or _LOCAL_AFTER.match(text[last:])):
            continue
        if (any(first < end and start < last for start, end in quotes)
                or _BEFORE.search(text[max(0, first - 40):first])
                or _AFTER.match(text[last:])
                or _SOURCE_BEFORE.search(text[max(0, first - 48):first])
                or _SOURCE_AFTER.match(text[last:])
                or re.search(r"(?:[0-9:：/–—~～-]|[0-9],)\s*$", text[max(0, first - 8):first])):
            continue
        duration = _duration(run.group())
        if duration is not None:
            caps.append(duration)
    return min(caps, default=None)
