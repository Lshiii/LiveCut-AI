"""Last-resort, review-only timing for a validated overlong rough cut."""

import re
from collections import Counter

from .intent_retrieval import terms
from .rough_cut_openings import ROUGH_SENTENCE_END


def compact_cited_intervals(output, items, order, maximum):
    """Keep every citation inside the original parts. Never cross a rejected gap.

    Start from cited cues only. Prefer reconnecting unfinished sentences,
    then saving joins, then finishing the remaining edges. No new words,
    timestamps or model judgements are introduced here.
    """
    cited = {order[uid] for uid in output["evidence_utterance_ids"]}
    remaining = maximum - sum(items[i]["end_ms"] - items[i]["start_ms"] for i in cited)
    if not cited or remaining < 0:
        return None

    def closed(i):
        return bool(ROUGH_SENTENCE_END.search(items[i]["text"]))

    # Each possible join is confined to one original part. The intervals
    # between adjacent citations are disjoint, so their costs are additive.
    gaps, spans = [], []
    for part in output["parts"]:
        start, end = order[part["start_utterance_id"]], order[part["end_utterance_id"]]
        ids = sorted(i for i in cited if start <= i <= end)
        if not ids:
            continue
        spans.append((start, end, ids))
        for left, right in zip(ids, ids[1:]):
            extra = items[right]["start_ms"] - items[left]["end_ms"]
            gaps.append((closed(left) and closed(right - 1), extra, left, right))
    joined = set()
    for _, extra, left, right in sorted(gaps):
        if extra <= remaining:
            joined.add(left)
            remaining -= extra

    ranges = []
    for start, end, ids in spans:
        first = ids[0]
        for i, last in enumerate(ids):
            if last in joined:
                continue
            # Try to close a sentence only if its whole missing edge fits.
            lower = start if first == ids[0] else ranges[-1][1] + 1
            upper = end if last == ids[-1] else ids[i + 1] - 1
            a, b = first, last
            while a > lower and not closed(a - 1):
                a -= 1
            while b < upper and not closed(b):
                b += 1
            left_cost = items[first]["start_ms"] - items[a]["start_ms"]
            right_cost = items[b]["end_ms"] - items[last]["end_ms"]
            if left_cost <= remaining:
                first = a
                remaining -= left_cost
            if right_cost <= remaining:
                last = b
                remaining -= right_cost
            if ranges and items[ranges[-1][1]]["end_ms"] == items[first]["start_ms"]:
                first = ranges.pop()[0]
            ranges.append((first, last))
            if i + 1 < len(ids):
                first = ids[i + 1]
    return ranges if 1 <= len(ranges) <= 12 else None


# Do not remove a sentence that could change a condition or quantity. This
# conservative guard is not semantic verification. The result needs review.
_QUALIFIER = re.compile(
    r"\d|[一二三四五六七八九十百千万][元折件次人天]|(?:只有|除非|必须|前提|如果|否则|不能|禁止|注意|不含|仅限|至少|最多)"
    r"|\b(?:only|unless|must|except|without|never|if|not|before|after|requires?)\b", re.I,
)


def trim_blanket_citations(rows, goals, items, order, maximum, protected):
    """When every cue is cited, try trimming complete edge sentences.

    Only re-evaluate blanket citations inside a single owner's validated
    selection. Keep each original part, distinct anchors, conditions and
    the last occurrence of every matched query term. Never fill a gap.
    """
    if any(row["status"] != "FOUND" for row in rows):
        return None
    # The validator limits citations to 200. Refuse overlapping owners and
    # sparse citation sets: neither permits reassigning a cue to another goal.
    seen, ranges, words, counts = set(), [], {}, {}
    duration = 0
    for goal, row in zip(goals, rows, strict=True):
        gid = row["goal_id"]
        query = {t for q in (goal["description"], *goal["queries"]) for t in terms(q) if len(t) >= 2}
        counts[gid] = Counter()
        ids = set(row["evidence_utterance_ids"])
        for part in row["parts"]:
            first, last = order[part["start_utterance_id"]], order[part["end_utterance_id"]]
            if last - first + 1 > len(ids):
                return None
            for i in range(first, last + 1):
                if i in seen or items[i]["utterance_id"] not in ids:
                    return None
                seen.add(i)
                words[i] = query.intersection(terms(items[i]["text"]))
                counts[gid].update(words[i])
            if (ranges and ranges[-1][2] == gid and ranges[-1][1] == first - 1
                    and items[first - 1]["end_ms"] == items[first]["start_ms"]):
                ranges[-1] = (ranges[-1][0], last, gid)
            else:
                ranges.append((first, last, gid))
            duration += items[last]["end_ms"] - items[first]["start_ms"]
    if not seen or len(seen) > 200:
        return None
    while duration > maximum:
        candidates = []
        for pos, (start, end, gid) in enumerate(ranges):
            boundaries = [i for i in range(start, end) if ROUGH_SENTENCE_END.search(items[i]["text"])]
            if not boundaries or not ROUGH_SENTENCE_END.search(items[end]["text"]):
                continue
            for leading in (False, True):
                cut = boundaries[0] if leading else boundaries[-1]
                a, b = (start, cut) if leading else (cut + 1, end)
                if any(items[i]["utterance_id"] in protected for i in range(a, b + 1)):
                    continue
                if _QUALIFIER.search(" ".join(items[i]["text"] for i in range(a, b + 1))):
                    continue
                removed = Counter(t for i in range(a, b + 1) for t in words[i])
                if any(counts[gid][t] <= n for t, n in removed.items()):
                    continue
                left, right = (cut + 1, end) if leading else (start, cut)
                saved = (items[left]["start_ms"] - items[start]["start_ms"]
                         + items[end]["end_ms"] - items[right]["end_ms"])
                # Preserve introductions and question/answer pairs where possible.
                priority = (leading, len(removed), abs(duration - maximum - saved), pos)
                candidates.append((priority, saved, pos, left, right, removed))
        if not candidates:
            return None
        _, saved, pos, left, right, removed = min(candidates, key=lambda entry: entry[0])
        gid = ranges[pos][2]
        counts[gid].subtract(removed)
        ranges[pos] = (left, right, gid)
        duration -= saved
    return sorted((a, b) for a, b, _ in ranges)


_LIMITING = re.compile(
    r"(?:低于|高于|才可|才会|不得|不支持|前提|没有|不是|不可|不要|不适用|条件|上限|下限|以内|以上|之后|之前|"
    r"[零〇两一二三四五六七八九十百千万亿]+(?:元|折|个|件|次|人|天|分|秒|万|亿)|"
    r"\b(?:no|none|only|except|without|until|cannot|never|minimum|maximum|not|unless|if|when|otherwise|"
    r"one|two|three|four|five|six|seven|eight|nine|ten|hundred|thousand|million|"
    r"before|after|must|requires?|at least|at most|provided|don't|doesn't|can't|won't)\b)", re.I)
_CONNECTOR = re.compile(r"^(?:by|of|to|which|that|whose|because|when|unless|until)\b|^(?:而且|也就是|才能|否则)", re.I)


def _signals(line):
    # Use both the word and its subject/verb inflection for the same transcript.
    return {t[:-1] if t.isascii() and len(t) > 5 and t.endswith("s") and not t.endswith("ss") else t
            for t in terms(line) if len(t) >= 2 and t not in {"and", "or", "of", "to", "an", "the", "in", "for", "its"}}


def _sentences(items, a, b):
    start = a
    for i in range(a, b + 1):
        if ROUGH_SENTENCE_END.search(items[i]["text"]):
            yield start, i
            start = i + 1


def _meaning_sensitive(text):
    return _QUALIFIER.search(text) or _LIMITING.search(text) or text.endswith(("?", "？"))


def _keep_qualifiers(rows, items, order, protected):
    """Protect the whole condition, not just its cue containing 'only' or a number."""
    fixed = set(protected)
    for row in rows:
        for p in row["parts"]:
            a, b = order[p["start_utterance_id"]], order[p["end_utterance_id"]]
            after_question = False
            start = a
            for i in range(a, b + 1):
                if i == b or ROUGH_SENTENCE_END.search(items[i]["text"]):
                    text = " ".join(items[j]["text"].strip() for j in range(start, i + 1))
                    if after_question or _meaning_sensitive(text):
                        fixed.update(items[j]["utterance_id"] for j in range(start, i + 1))
                    after_question = text.endswith(("?", "？"))
                    start = i + 1
    return fixed


def editorial_intervals(primary, rows, goals, items, order, maximum, protected):
    """Preserve all citations first. Never sacrifice an uncited condition for duration."""
    if sum(order[p["end_utterance_id"]] - order[p["start_utterance_id"]] + 1
           for row in rows for p in row["parts"]) > 240:
        return None
    fixed = _keep_qualifiers(rows, items, order, protected)
    bounds = {items[i]["utterance_id"] for p in primary["parts"]
              for i in range(order[p["start_utterance_id"]], order[p["end_utterance_id"]] + 1)}
    required = set(primary["evidence_utterance_ids"]) | fixed
    if not required <= bounds:
        return None
    spans = compact_cited_intervals({**primary, "evidence_utterance_ids": list(required)}, items, order, maximum)
    return spans or trim_dense_citations(rows, goals, items, order, maximum, fixed)


def trim_dense_citations(rows, goals, items, order, maximum, protected):
    """Last review-only option when a nearly verbatim citation list is over budget.

    Confine every edit to model-selected bounds. Protect sparse anchors, explicit
    constraints, distinct query terms and repair evidence. A row with 20+ quoted
    lines shouldn't crowd a second requested subject out of the draft.
    """
    if not rows or any(row["status"] != "FOUND" or not row["parts"] for row in rows):
        return None
    spans, seen, fixed, words, counters = [], set(), set(protected), {}, {}
    total = 0
    for row, goal in zip(rows, goals, strict=True):
        gid = row["goal_id"]
        query = _signals(" ".join([goal["description"], *goal["queries"]]))
        citations = set(row["evidence_utterance_ids"])
        bounds = [(order[p["start_utterance_id"]], order[p["end_utterance_id"]]) for p in row["parts"]]
        size = sum(b - a + 1 for a, b in bounds)
        if size > 240 or len(seen) + size > 240 or not citations:
            return None
        dense = size >= 5 and 5 * len(citations) >= 4 * size
        if not dense:
            fixed.update(citations)
        counters[gid] = Counter()
        for a, b in bounds:
            if spans and spans[-1][2] == gid and a == spans[-1][1] + 1 and items[a]["start_ms"] == items[a - 1]["end_ms"]:
                a0, _, _ = spans.pop()
                spans.append((a0, b, gid))
            else:
                spans.append((a, b, gid))
            total += items[b]["end_ms"] - items[a]["start_ms"]
            for i in range(a, b + 1):
                if i in seen:
                    return None
                seen.add(i)
                words[i] = query & _signals(items[i]["text"])
                counters[gid].update(words[i])

    # Prefer cutting a detached, incomplete recap, then a repeated tail. Only
    # remove an interior aside as a whole and if it leaves two complete edges.
    original = total
    while total > maximum:
        candidates = []
        for pos, (start, end, gid) in enumerate(spans):
            for a, b in _sentences(items, start, end):
                leading, trailing = a == start, b == end
                text = " ".join(items[i]["text"].strip() for i in range(a, b + 1))
                detached = leading and trailing and a > 0 and not ROUGH_SENTENCE_END.search(items[a - 1]["text"])
                if leading and trailing and not (detached and _CONNECTOR.search(text)):
                    continue
                if _meaning_sensitive(text):
                    continue
                if any(items[i]["utterance_id"] in fixed for i in range(a, b + 1)):
                    continue
                if not trailing and _CONNECTOR.search(items[b + 1]["text"].strip()):
                    continue
                if not leading and items[a - 1]["text"].strip().endswith(("?", "？")):
                    continue
                removed = Counter(t for i in range(a, b + 1) for t in words[i])
                if any(counters[gid][t] <= n for t, n in removed.items()):
                    continue
                left = [(start, a - 1, gid)] if not leading else []
                right = [(b + 1, end, gid)] if not trailing else []
                kept = spans[:pos] + left + right + spans[pos + 1:]
                if len(kept) > 12 or not any(g == gid for _, _, g in kept):
                    continue
                if any(items[y]["end_ms"] - items[x]["start_ms"] < 1600 for x, y, _ in left + right):
                    continue
                if not leading and not trailing and (removed or len(kept) > len(rows) * 2 + 1):
                    continue
                delta = (items[end]["end_ms"] - items[start]["start_ms"]
                         - sum(items[y]["end_ms"] - items[x]["start_ms"] for x, y, _ in left + right))
                if delta <= 0 or original - total + delta > original * 0.30:
                    continue
                rank = (not detached, not trailing, leading, len(removed), abs(total - maximum - delta), -a)
                candidates.append((rank, delta, kept, gid, removed))
        if not candidates:
            return None
        _, delta, spans, gid, removed = min(candidates, key=lambda item: item[0])
        counters[gid].subtract(removed)
        total -= delta
    for row in rows:
        if not any(g == row["goal_id"] and a <= order[uid] <= b
                   for a, b, g in spans for uid in row["evidence_utterance_ids"]):
            return None
    return sorted((a, b) for a, b, _ in spans)
