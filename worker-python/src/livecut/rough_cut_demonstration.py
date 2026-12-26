"""Time the explanation and the demonstration together, even as separate goals.

Only offer an edit across a short navigation aside. The source on both sides
must be visible and continuous. The same finder can rescue a verbatim citation
list or align two selected goals, always within the model's selections for review.
"""

import re

from .rough_cut_compaction import _meaning_sensitive, _signals
from .rough_cut_openings import ROUGH_SENTENCE_END

_DEMO = re.compile(
    r"演示|展示|实测|对比|效果|结果|看[看下]|实际|变化|操作"
    r"|\b(?:show|see|demonstrat\w*|demo|result\w*|outcome\w*|in action|compare|example\w*)\b", re.I)
_NAVIGATION_REQUEST = re.compile(
    r"打开|点击|逐步|一步一步|全过程|完整过程|操作步骤|切换|语法|路径|不要剪|不跳|不删|一步不漏"
    r"|\b(?:open\w*|click\w*|navigat\w*|switch\w*|step[ -]by[ -]step|syntax|every step|uncut|uninterrupted)\b", re.I)
_BRIDGE = re.compile(
    r"^(?:(?:接下来|现在|那么|那|好|我们|咱们|大家|再|来|先|就|[，, ]){0,8}(?:看一下|来看|看看|打开|切到|切换到)"
    r"|(?:(?:so|now|and|then|okay|well)\b[,\s]*){0,4}"
    r"(?:let['’]s (?:take a look|look|see|open|switch)|(?:I['’]ll|let me) (?:open|switch)))", re.I)
_RESULT = re.compile(
    r"^(?:[那好，, ]{0,3}(?:我们|大家|你|现在|这里|这时|这时候|可以|就|已经){0,4}"
    r"(?:看到|看见|发现|出现|显示|变成|得[到出]|结果)|"
    r"(?:(?:and|so|now|well|okay|then)\b[,\s]*){0,3}"
    r"(?:here['’]s|here (?:is|are|we)|(?:you|I|we) (?:can )?(?:see|get|have|notice)|"
    r"as you can see|notice|the result)\b)", re.I)
_OUTCOME = re.compile(
    r"变成|变为|结果|已经|出现|得到|最终|成功|完成|失败|生效|发生|显示"
    r"|\b(?:turns?|becomes?|changed?|result\w*|appears?|finally|eventually|worked|succeeded|failed)\b", re.I)
_RULE = re.compile(
    r"^(?:如果|当|只要|假如|第一|在|对于|这里|我们|要是|首先|条件)"
    r"|^(?:I|we|you|if|when|for|the|suppose|let|given|first|to)\b", re.I)
_TRANSITION = re.compile(r"\b(?:let['’]s (?:take a look|see) at )?what happens when\b", re.I)
_SENSITIVE = re.compile(
    r"[?？]|不|别|未|免|除|仅|需|才能|取决于|才[会可]|限制|注意|否则|但|先.{0,10}再|会员|领券|满减|新客"
    r"|\b(?:but|however|no|none|not|nothing|nobody|except|otherwise|despite|avoid|may|warning|require\w*|"
    r"members?|coupon\w*|eligible|exclusive|restricted|premium)\b|n['’]t\b", re.I)
_GENERAL = re.compile(r"\b(?:certain|different|one way|for example|imagine)\b|例如|比如|假设|某个|不同", re.I)
_PRECONDITION = re.compile(
    r"\b(?:unless|before|after|except|never|only|must|without|otherwise|until|cannot|minimum|maximum|"
    r"at least|at most|first|second|third|always|provided|whenever|as long as)\b|"
    r"只有|除非|必须|如果不|当且仅当|首先|其次|禁止|至少|最多|后才|以前|之前|[一二三四五六七八九十百千万]+[元个件天次人折分秒]", re.I)
_HARD_ANCHOR = re.compile(r"\b(?:if|when)\b|如果|当|只要", re.I)
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _aside(text):
    text = " ".join(text.split())
    if not _BRIDGE.search(text):
        return False
    # A presenter's "let's see what happens when ..." often precedes the
    # window switch. All other conditions, numbers and questions still veto it.
    spoken = _TRANSITION.sub("", text, count=1)
    return not _meaning_sensitive(spoken) and not _SENSITIVE.search(spoken)


def _start(items, first, earliest):
    if first == earliest or ROUGH_SENTENCE_END.search(items[first - 1]["text"]):
        return True
    return items[first - 1]["text"].rstrip().endswith((",", "，", ":", "：")) and _RULE.search(items[first]["text"].strip())


def _duration(items, left, right):
    return items[right]["end_ms"] - items[left]["start_ms"]


def _eligible(brief):
    return _DEMO.search(brief) and not _NAVIGATION_REQUEST.search(brief)


def _edits(items, lo, hi, maximum, anchor=None):
    """Bound the work even on a transcript with very short or unpunctuated cues."""
    for gap in range(lo + 2, hi - 1):
        if not _BRIDGE.search(" ".join(items[gap]["text"].split())):
            continue
        if not items[gap - 1]["text"].rstrip().endswith((".", "。", "!", "！", ",", "，")):
            continue
        for resume in range(gap + 1, min(gap + 6, hi)):
            if _duration(items, gap, resume - 1) > 12_000:
                break
            if not _RESULT.search(" ".join(items[resume]["text"].split())):
                continue
            if not ROUGH_SENTENCE_END.search(items[resume - 1]["text"]):
                break
            if not _aside(" ".join(it["text"].strip() for it in items[gap:resume])):
                break
            if anchor is None:
                yield gap, resume
                break
            if gap <= anchor < resume:
                break
            for first in range(max(lo, gap - 24), gap - 1):
                left = _duration(items, first, gap - 1)
                if not 2000 <= left < maximum or first > anchor or not _start(items, first, lo):
                    continue
                for last in range(resume + 1, min(hi + 1, resume + 18)):
                    right = _duration(items, resume, last)
                    if left + right > maximum:
                        break
                    if last >= anchor and right >= 2000 and ROUGH_SENTENCE_END.search(items[last]["text"]):
                        yield first, gap, resume, last, left + right
            break


def _query(goal, instruction):
    return _signals(" ".join([instruction, goal["description"], *goal["queries"]]))


def _related(goals):
    if len(goals) == 1:
        return True
    if len(goals) != 2 or not _DEMO.search(goals[1]["description"]):
        return False
    # Both goals should refer to the same example, not unrelated requested topics.
    left, right = goals
    shared = _signals(left["description"]) & _signals(right["description"])
    sections = set(left.get("section_ids", [])) & set(right.get("section_ids", []))
    return len(shared) >= 2 and (bool(sections) or len(shared) >= 4)


def demonstration_option(instruction, goals, retrieval, items, order, maximum, blocked):
    """Offer a measured split only in a top hit window, using visible source IDs."""
    if not _eligible(instruction) or not _related(goals):
        return None
    goal = goals[0]
    gid = goal["goal_id"]
    evidence = retrieval[gid]
    visible = {u["utterance_id"] for entry in retrieval.values() for u in entry["utterances"]} - set(blocked)
    query = set().union(*(_query(g, instruction) for g in goals))
    best = None
    for window in evidence["time_windows"][:3]:
        anchor = order[window["anchor_utterance_id"]]
        lo = max(order[window["start_utterance_id"]], anchor - 24)
        hi = min(order[window["end_utterance_id"]], anchor + 30)
        if any(items[i]["utterance_id"] not in visible for i in range(lo, hi + 1)):
            continue
        hits = {i: query & _signals(items[i]["text"]) for i in range(lo, hi + 1)}
        for first, gap, resume, last, duration in _edits(items, lo, hi, maximum, anchor):
            left = set().union(*(hits[i] for i in range(first, gap)))
            right = set().union(*(hits[i] for i in range(resume, last + 1)))
            if not left or not right:
                continue
            if _lost_navigation_terms(query, items, gap, resume, left | right):
                continue
            # Reward breadth, then context. A duration cap is not a target to fill.
            result = any(_OUTCOME.search(items[i]["text"]) for i in range(resume + 1, last + 1))
            score = (len(left | right), len(left), result, duration, -first)
            if best is None or score > best[0]:
                best = (score, first, gap, resume, last, duration)
    if best is None:
        return None
    _, first, gap, resume, last, duration = best
    return {"duration_ms": duration, "ranges": [
        {"goal_id": owner, "start_utterance_id": items[a]["utterance_id"], "end_utterance_id": items[b]["utterance_id"]}
        for owner, a, b in ((gid, first, gap - 1), (goals[-1]["goal_id"], resume, last))
    ]}


def _lost_navigation_terms(query, items, gap, resume, kept):
    # Match _aside even when ASR splits “what happens when” across cues.
    # A planner may use "when" in a query about a rule. It is not evidence
    # for that rule in a spoken transition already checked for conditions.
    transition = " ".join(" ".join(u["text"] for u in items[gap:resume]).split())
    return (query & _signals(_TRANSITION.sub("", transition, count=1))) - kept


def _concrete_restatement(before, retained, brief):
    """An abstract comparison can yield to its two explicit numerical cases.

    E.g. "if the size is different..." followed by both concrete thresholds.
    Reject any other quantity, exception, restriction or question in the lead.
    """
    if _SENSITIVE.search(before) or _PRECONDITION.search(before) or _NUMBER.search(before):
        return False
    if re.search(r"\b(?:one(?! way)|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|million)\b",
                 before, re.I):
        return False
    if not _meaning_sensitive(before):
        return True
    numbers = set(_NUMBER.findall(retained)) & set(_NUMBER.findall(brief))
    if len(numbers) < 2 or not _GENERAL.search(before):
        return False
    conditions = _HARD_ANCHOR.split(before)
    if not 2 <= len(conditions) <= 3 or len(_HARD_ANCHOR.findall(retained)) < len(conditions) - 1:
        return False
    words = _signals(retained)
    for phrase in conditions[1:]:
        subject = re.split(r"[,，。.!?]", phrase, maxsplit=1)[0]
        content = {s for s in _signals(subject) if not s.isascii() or len(s) > 3}
        if (len(content & words) < 2
                or content - words - {"certain", "different", "this", "that", "there", "some", "other"}):
            return False
    return True


def _two_goals(instruction, rows, goals, items, order, maximum, protected, offered):
    if not offered or any(row["status"] != "FOUND" or len(row["parts"]) != 1 for row in rows):
        return None
    if [p["goal_id"] for p in offered["ranges"]] != [g["goal_id"] for g in goals]:
        return None
    # Use the exact pre-timed option already visible to the model. Only the
    # explanation may have a lead removed. Keep the entire demonstrated result.
    spans = [(order[p["start_utterance_id"]], order[p["end_utterance_id"]]) for p in offered["ranges"]]
    (first, last), (resume, end) = spans
    a, b = (row["parts"][0] for row in rows)
    start = order[a["start_utterance_id"]]
    if (not start < first <= last < resume <= end or last != order[a["end_utterance_id"]]
            or resume != order[b["start_utterance_id"]] or end != order[b["end_utterance_id"]]
            or end - start > 48 or first - start > 12 or last - first < 2):
        return None
    total = _duration(items, start, last) + _duration(items, resume, end)
    used = _duration(items, first, last) + _duration(items, resume, end)
    if used != offered["duration_ms"] or not 0 < used <= maximum < total or 5 * used < 3 * total:
        return None
    ids = {items[i]["utterance_id"] for lo, hi in spans for i in range(lo, hi + 1)}
    quotes = set(rows[0]["evidence_utterance_ids"])
    if (not set(protected) <= ids or len(quotes) * 4 < (last - start + 1) * 3
            or any(not set(row["evidence_utterance_ids"]) & ids for row in rows)):
        return None
    before = " ".join(u["text"].strip() for u in items[start:first])
    retained = " ".join(u["text"].strip() for u in items[first:last + 1])
    if (_query(goals[0], instruction) & _signals(before)) - _signals(retained):
        return None
    return spans if _concrete_restatement(before, retained, instruction) else None


def demonstration_recovery(instruction, rows, goals, items, order, maximum, protected, offered=None):
    """Never trim the actual result or sacrifice a sparse anchor."""
    if len(rows) != len(goals) or not _eligible(instruction) or not _related(goals):
        return None
    if len(rows) == 2:
        return _two_goals(instruction, rows, goals, items, order, maximum, protected, offered)
    row = rows[0]
    if row["status"] != "FOUND" or len(row["parts"]) != 1:
        return None
    part = row["parts"][0]
    lo, hi = order[part["start_utterance_id"]], order[part["end_utterance_id"]]
    if not 8 <= hi - lo + 1 <= 48:
        return None
    ids = {items[i]["utterance_id"] for i in range(lo, hi + 1)}
    if set(row["evidence_utterance_ids"]) != ids or not set(protected) <= ids:
        return None
    total = _duration(items, lo, hi)
    if total * 2 > 3 * maximum or not ROUGH_SENTENCE_END.search(items[hi]["text"]):
        return None
    query = _query(goals[0], instruction)
    matched = {i: query & _signals(items[i]["text"]) for i in range(lo, hi + 1)}
    candidates = []
    for gap, resume in _edits(items, lo, hi, maximum):
        right = _duration(items, resume, hi)
        if right < 2000 or not any(matched[i] for i in range(resume, hi + 1)):
            continue
        for first in range(lo, min(lo + 9, gap - 1)):
            left = _duration(items, first, gap - 1)
            if left < 2000 or not 2 * total <= 3 * (left + right) <= 3 * maximum:
                continue
            if not _start(items, first, lo) or not any(matched[i] for i in range(first, gap)):
                continue
            if any(items[i]["utterance_id"] in protected for i in (*range(lo, first), *range(gap, resume))):
                continue
            preamble = " ".join(items[i]["text"].strip() for i in range(lo, first))
            if _meaning_sensitive(preamble) or _SENSITIVE.search(preamble):
                continue
            kept = set().union(*(matched[i] for i in [*range(first, gap), *range(resume, hi + 1)]))
            if any(matched[i] - kept for i in range(lo, first)) or _lost_navigation_terms(query, items, gap, resume, kept):
                continue
            candidates.append((left + right, [(first, gap - 1), (resume, hi)]))
    return max(candidates)[1] if candidates else None
