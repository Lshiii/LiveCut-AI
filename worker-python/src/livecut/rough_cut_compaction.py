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
