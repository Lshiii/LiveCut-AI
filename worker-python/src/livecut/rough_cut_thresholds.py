"""Check source text for requested numeric thresholds before trusting a cut.

This is a lexical completeness check, not a fact checker. A number in the
demonstration alone is not evidence of its inclusive lower or upper bound.
"""

import re
import unicodedata

_NUMBER = re.compile(r"(?<![.\d])\d+(?:\.\d+)?(?!\d)")
_CLOCK = re.compile(r"^\s*(?:秒|毫秒|分钟|小时|(?:h|ms|s|m|sec(?:ond)?s?|min(?:ute)?s?|hours?)\b|:)", re.I)
_WANTS_RULE = re.compile(
    r"条件|阈值|门槛|下限|上限|以上|以下|至少|最多|不低于|不高于|起步|满减|规则|边界|临界值"
    r"|\b(?:conditions?|thresholds?|boundar\w*|breakpoints?|rules?|limits?|min(?:imum)?|max(?:imum)?|"
    r"at least|at most)\b", re.I)
_INCLUSIVE = {
    "lower": (
        re.compile(r"(?:≥|>=|至少|不少于|不低于|最低|最小|满|"
                   r"\b(?:min(?:imum)?|at least|no less than|greater than or equal to)\b)"
                   r"[^0-9.!?。！？;；]{0,43}$", re.I),
        re.compile(r"^\s*(?:[一-鿿a-z%]{0,10}\s*)?(?:以上|及以上|起(?:算|步|售)?|or (?:more|higher|greater|above)\b)", re.I),
    ),
    "upper": (
        re.compile(r"(?:≤|<=|至多|不超过|不高于|最多|最高|最大|"
                   r"\b(?:max(?:imum)?|at most|no more than|less than or equal to)\b)"
                   r"[^0-9.!?。！？;；]{0,43}$", re.I),
        re.compile(r"^\s*(?:[一-鿿a-z%]{0,10}\s*)?(?:以下|及以下|以内|or (?:less|lower|fewer|below)\b)", re.I),
    ),
}


def _normalize(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def _numbers(brief):
    brief = _normalize(brief)
    if not _WANTS_RULE.search(brief):
        return set()
    return {m[0] for m in _NUMBER.finditer(brief) if not _CLOCK.match(brief[m.end():])}


def _signals(numbers, parts, items, order):
    found = set()
    for part in parts:
        a = order[part["start_utterance_id"]]
        b = order[part["end_utterance_id"]]
        text = _normalize(" ".join(u["text"] for u in items[a:b + 1]))
        for number in _NUMBER.finditer(text):
            if number[0] not in numbers:
                continue
            found.add((number[0], "number"))
            before, after = text[max(0, number.start() - 68):number.start()], text[number.end():number.end() + 32]
            for bound, (prefix, suffix) in _INCLUSIVE.items():
                if prefix.search(before) or suffix.match(after):
                    found.add((number[0], bound))
    return found


def _uncovered(pair, parts, order):
    spans = [(order[p["start_utterance_id"]], order[p["end_utterance_id"]]) for p in parts]
    for label, p in zip(("讲解", "演示"), pair["ranges"], strict=True):
        start, end = order[p["start_utterance_id"]], order[p["end_utterance_id"]]
        if not any(lo <= end and hi >= start for lo, hi in spans):
            yield label


def paired_choices(instruction, pair, alternatives, items, order):
    """Don't serve the same explanation twice as the rule and its demonstration."""
    numbers = _numbers(instruction)
    complete = [pair]
    required = _signals(numbers, pair["ranges"][:1], items, order) if numbers else set()
    for choice in alternatives:
        if choice["ranges"] == pair["ranges"] or any(_uncovered(pair, choice["ranges"], order)):
            continue
        if required and not required.issubset(_signals(numbers, choice["ranges"][:1], items, order)):
            continue
        complete.append(choice)
        if len(complete) == 3:
            break
    return complete


def review_thresholds(output, instruction, pair, items, order):
    """Never widen chosen bounds or attribute new citations to the planner."""
    if not pair or output["status"] != "FOUND":
        return output
    numbers = _numbers(instruction)
    expected = _signals(numbers, pair["ranges"][:1], items, order)
    missing = expected - _signals(numbers, output["parts"], items, order)
    unseen = list(_uncovered(pair, output["parts"], order))
    if not missing and not unseen:
        return output
    labels = {"number": "", "lower": " 下限", "upper": " 上限"}
    missing_text = "、".join(value[:24] + labels[bound] for value, bound in sorted(missing)[:6])
    reason = (f"原片另有更明确的数值条件。当前片段未核实 {missing_text}，请回听上下文确认是否包含临界值。"
              if missing else "")
    if unseen:
        reason += f"所选片段未覆盖字幕中找到的{'和'.join(unseen)}位置，请回看画面核对。"
    return {**output, "status": "NEEDS_REVIEW", "enabled": False, "reason": reason}
