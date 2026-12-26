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
_EDIT_QUOTED = re.compile(_QUOTED.pattern + r"|「[^」]*」|『[^』]*』|《[^》]*》", re.I)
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


_CUT_PREFIX = re.compile(
    r"(?:剪成|剪为|剪出|剪辑成|剪|做成|做|生成|制作|输出|整理成|浓缩成|压缩到|压缩至|缩到|缩至|控制在|限制在|别超过)"
    r"\s*(?:一?(?:个|条|段|支|份|部)\s*)?$|"
    r"(?:成片|整片|总时长|总长|全片|整支|成片时长)\s*(?:[：:]|为|是|控制在)?\s*$|"
    r"\b(?:do not exceed|don't exceed|no longer than)\s+$|"
    r"\b(?:keep|cut|trim|limit)\s+(?:(?:it|(?:the\s+)?(?:whole\s+|full\s+)?(?:clip|cut|edit|video|recap|summary))\s+)?to\s+$|"
    r"\b(?:make|create|produce|give me|generate|cut|edit|trim)"
    r"(?:\s+(?:it|(?:the\s+)?(?:whole\s+|full\s+)?(?:clip|cut|edit|video|recap|summary)))?"
    r"(?:\s+(?:in|to|a|an))?\s+$", re.I)
_EXPLAIN_PREFIX = re.compile(r"(?<![使作选应采花不利])(?:请)?用\s*$|\bin\s+$", re.I)
_TITLE_PREFIX = re.compile(r"\b(?:a|an)\s+$", re.I)
_CUT_TITLE = re.compile(r"^\s+(?:clip|cut|recap|montage|summary|edit|video|explainer)\b", re.I)
_CUT_SCOPE = re.compile(
    r"^(\s*(?:内|以内|之内))?\s*(?:$|[,.，、;；。!?！？]|讲|说明|交代|说清|保留|介绍|概括|解释|展示|跳过|剪|回答|总结|回顾|做|区分|突出|完成|带你|演示|说完|看懂|讲解|讲清|"
    r"的?(?:成片|样片|视频|短片|粗剪|片子|入门|介绍|教程|讲解|精华|花絮|预告|总结|回顾|演示|解说|集锦|科普)|"
    r"\b(?:and|but|keep|explain|include|show|skip|summarize|cover|explaining|showing|covering)\b)", re.I)
_NON_EDIT = re.compile(
    r"(?:不|别|不要|别把|无需|不用|不用把|避免|不能|没有|禁止|不能把|不想|不用再|不用去|不必|拒绝|去掉|排除|删掉|跳过|忽略|删除|"
    r"前|后|原片|源视频|保留|提到|说|从|第|位置|每|各|倒数|"
    r"\b(?:skip|exclude|delete|remove|ignore|of|from|in|not|don't|never|without|source|original))\s*$", re.I)
_ACTION = re.compile(r"^(?:请|麻烦|帮我|给我|能否|希望|想要|我想|能不能|在|\s)*$")
_ABOUT_CUT = re.compile(r"^\s*的[^，。！？,\n]{0,18}(?:视频|剪辑|介绍|简介|讲解|短片|说课|成片|短视频|教程|精华|回顾|预告|集锦|总结|片子|演示|解说|科普|干货)")
_DIRECT = re.compile(r"^\s*(?:讲清|说清|解释|介绍|讲完|总结|讲懂|回顾|看懂|概括|展示)")


def _edit_marker(before, after):
    """A time in a brief can describe the source, a clip, or a fact being quoted.

    Require an editing verb, a clear output noun, or a time-budgeted explanation.
    Do not treat an arbitrary 'in 20 seconds' or '20 秒内' in the middle of a
    transcript search as an edit directive.
    """
    context = _CLAUSE_BREAK.split(before)[-1].strip()
    prefix = _CUT_PREFIX.search(before)
    scope = _CUT_SCOPE.match(after)
    title = _CUT_TITLE.match(after)
    if prefix and not title and re.fullmatch(r"(?:cut|trim)\s+", prefix.group(), re.I):
        return None
    if title:
        if not context:
            return len(before), title.end()
        if not prefix and _TITLE_PREFIX.fullmatch(context + " "):
            prefix = _TITLE_PREFIX.search(before)
    if not prefix and scope:
        explain = _EXPLAIN_PREFIX.search(before)
        if explain:
            left = _CLAUSE_BREAK.split(before[:explain.start()])[-1].strip()
            if (not left or _ACTION.fullmatch(left)
                    or re.search(r"\b(?:explain|recap|summarize|cover|present|show|outline|condense|teach)\b", context, re.I)
                    or re.search(r"(?:剪|做成|讲解|成片|视频|可以|要求|需要|想|只|要|尽量)$", left)):
                prefix = explain
    if prefix and (title or scope or _ABOUT_CUT.match(after)):
        first = prefix.start()
        if _NON_EDIT.search(before[max(0, first - 44):first]):
            return None
        return first, (title.end() if title else len(scope[1] or "") if scope else 0)
    if scope and (scope[1] or _DIRECT.match(after)) and _ACTION.fullmatch(context):
        return len(before), len(scope[1] or "")
    return None


def rough_cut_max_duration_v2(instruction: str) -> int | None:
    """Legacy grammar for previously frozen rough-cut plans."""
    return _read_limit(instruction, editing=False)


def rough_cut_edit_limit(instruction: str) -> int | None:
    """Explicit limits plus ordinary editing phrases for the current planner."""
    return _read_limit(instruction, editing=True)


_SHORTEN = re.compile(r"剪(?:辑)?[到至]\s*$")
_SOURCE_RANGE = re.compile(r"(?:从|自|位置|时间点|第|原片|源视频|秒钟?|分钟?|小时|[0-9:：])\s*$")


def assistant_edit_limit(instruction: str) -> int | None:
    """Unversioned, local edits. Keep frozen provider plans on their original grammar."""
    return _read_limit(instruction, editing=True, shorten=True)


def _read_limit(instruction: str, *, editing: bool, shorten: bool = False) -> int | None:
    """Return the tightest supported explicit cap in integer ms, at most 30 min.

    Only complete marked duration runs are considered. Quotes, source locations,
    ranges, relative reductions and approximate targets are not edit caps.
    """
    if not isinstance(instruction, str) or not 1 <= len(instruction) <= 2000:
        return None
    text = unicodedata.normalize("NFKC", instruction)
    quotes = [match.span() for match in (_EDIT_QUOTED if editing else _QUOTED).finditer(text)]
    if editing:
        # Hyphenated English output titles, with no change to offsets or ranges.
        text = re.sub(r"(?<=[a-z0-9])-(?=(?:minute|second|sec|min)s?\b)", " ", text, flags=re.I)
        # Keep 'a' in the title, outside the number in 'a two-minute recap'.
        # Preserve string lengths so quote positions stay valid.
        text = re.sub(rf"\b(?:a|an)(?=\s+(?:{_NUMBER_WORDS})\b(?:[ -]+(?:{_NUMBER_WORDS})\b)?\s+(?:minutes?|seconds?)\b)",
                      lambda m: " " * len(m[0]), text, flags=re.I)
    caps, runs = [], list(_RUN.finditer(text))
    for index, run in enumerate(runs):
        before, after = text[:run.start()], text[run.end():]
        prefix, suffix = _PREFIX.search(before), _SUFFIX.match(after)
        marker = _SHORTEN.search(before) if shorten else None
        if marker is not None:
            prior = _CLAUSE_BREAK.split(before[:marker.start()])[-1].strip()
            scope = _CUT_SCOPE.match(after)
            if (not scope or _NON_EDIT.search(prior) or _SOURCE_RANGE.search(prior)
                    or re.search(r"从.{0,20}(?:秒|分|时|[0-9])", prior)
                    or re.fullmatch(rf"{_AMOUNT}\s*(?:m|分)", run.group(), re.I)):
                continue
            first, last = marker.start(), run.end() + len(scope[1] or "")
        elif prefix is None and suffix is None:
            mark = _edit_marker(before, after) if editing else None
            if mark is None or re.fullmatch(rf"{_AMOUNT}\s*(?:m|分)", run.group(), re.I):
                continue
            first, tail = mark
            last = run.end() + tail
        else:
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
        if editing and (re.search(r"(?:跳过|删除|删掉|排除|去掉|忽略|不要选|过滤|\b(?:skip|exclude|remove|delete))\s*$", context, re.I)
                        or re.match(r"^\s*(?:的(?:原文|原话|素材|内容|例子|部分|广告|片段)|出现|左右|附近|发生)", text[last:])):
            continue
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
