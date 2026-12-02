"""An additional, source-visible opening for a complete timing combination."""

import re
from collections.abc import Callable

from .intent_retrieval import terms

ROUGH_SENTENCE_END = re.compile(r'''[.!?。！？](?:['"”’)\]]+)?\s*$''')
_MAX_WINDOWS = 3
_MAX_GOALS = 6
_MAX_CONTEXT_CUES = 16
_MAX_CONTEXT_MS = 60_000
_MAX_SEARCH_CUES = 64


def _bounds(part, items, order):
    ids = (part.get("start_utterance_id"), part.get("end_utterance_id"))
    if any(not isinstance(uid, str) for uid in ids):
        return None
    first, last = (order.get(uid, -1) for uid in ids)
    if not 0 <= first <= last < len(items) or (items[first]["utterance_id"], items[last]["utterance_id"]) != ids:
        return None
    return first, last


def _visible_rows(first, last, items, visible, order):
    for i in range(first, last + 1):
        row = items[i]
        uid = row["utterance_id"]
        if order.get(uid) != i or visible.get(uid) != row:
            return False
    return True


def _physical_union(parts, items):
    merged = []
    for first, last in sorted(parts):
        start, end = items[first]["start_ms"], items[last]["end_ms"]
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


def _share_retained_context(parts, goal_sources, items, order):
    """Widen a goal's view within overlapping ranges already in the cut."""
    merged = []
    for first, last in sorted(parts):
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], last))
        else:
            merged.append((first, last))

    attribution = []
    for (first, last), visible in zip(parts, goal_sources, strict=True):
        low, high = next((lo, hi) for lo, hi in merged if lo <= first <= last <= hi)
        start, end = first, last
        # Stop at the first missing or changed source row. The next covered
        # component cannot lend a cue, even when its time touches this one.
        for i in range(first - 1, max(low, first - _MAX_CONTEXT_CUES) - 1, -1):
            if (end - i + 1 > _MAX_SEARCH_CUES or items[first]["start_ms"] - items[i]["start_ms"] > _MAX_CONTEXT_MS
                    or not _visible_rows(i, i, items, visible, order)):
                break
            start = i
        for i in range(last + 1, min(high, last + _MAX_CONTEXT_CUES) + 1):
            if (i - start + 1 > _MAX_SEARCH_CUES or items[i]["end_ms"] - items[last]["end_ms"] > _MAX_CONTEXT_MS
                    or not _visible_rows(i, i, items, visible, order)):
                break
            end = i
        attribution.append((start, end))
    return attribution


def _opening_for_goal(goal, evidence, visible, items, order, parts, i, maximum, union_duration):
    first, last = parts[i]
    for window in evidence["time_windows"][:_MAX_WINDOWS]:
        bounds = _bounds(window, items, order)
        if bounds is not None and bounds[0] <= first <= last <= bounds[1]:
            break
    else:
        return first, last

    lo = max(bounds[0], first - _MAX_CONTEXT_CUES - 1)
    if last - lo + 1 > _MAX_SEARCH_CUES or not _visible_rows(lo, last, items, visible, order):
        return first, last
    primary = order.get(window.get("anchor_utterance_id"), -1)
    if not bounds[0] <= primary <= bounds[1]:
        return first, last
    earlier = primary if lo <= primary < first else None
    if earlier is None:
        singletons = [_bounds(part, items, order) for part in window["suggested_ranges"]]
        earlier = min((a for a, b in (span for span in singletons if span is not None)
                       if lo <= a == b < first), default=None)
    endings = {n for n in range(lo, last + 1) if ROUGH_SENTENCE_END.search(items[n]["text"])}

    def sentence_start(cue):
        return next((n + 1 for n in range(cue - 1, lo - 1, -1) if n in endings), None)

    start = sentence_start(earlier) if earlier is not None else None
    if start is None:
        # Only trim an unfinished tail when it keeps the main anchor. This
        # trim is used only if an earlier opening elsewhere forms a new option.
        if first <= primary <= last and last not in endings:
            return first, max((n for n in endings if primary <= n < last), default=last)
        return first, last
    if earlier != primary:
        preceding = sentence_start(start - 1)
        if preceding is not None:
            start = preceding
    if not 0 < first - start <= _MAX_CONTEXT_CUES or items[first]["start_ms"] - items[start]["start_ms"] > _MAX_CONTEXT_MS:
        return first, last

    tokens = {token for query in goal["queries"] for token in terms(query)}
    covered, choices = set(), []
    for end in range(start, last + 1):
        covered.update(tokens.intersection(terms(items[end]["text"])))
        if end < earlier or end not in endings or not covered:
            continue
        combined = union_duration([*parts[:i], (start, end), *parts[i + 1:]])
        if type(combined) is int and 0 < combined <= maximum:
            choices.append((-sum(map(len, covered)), combined, end))
    return (start, min(choices)[2]) if choices else (first, last)


def opening_context_combination(
    goals: list[dict], retrieval: dict[str, dict], items: list[dict], order: dict[str, int],
    maximum: int, current: dict, *, union_duration: Callable[[list[tuple[int, int]]], int],
) -> dict | None:
    """Offer one earlier, complete-sentence opening from already visible rows.

    An earlier primary hit can introduce the material that the compact range
    missed. A supplemental singleton can also retain one preceding sentence.
    Candidates remain soft timing hints. Lexical coverage cannot prove that
    the resulting explanation satisfies the request.
    """
    if not 1 <= len(goals) <= _MAX_GOALS or type(maximum) is not int or maximum <= 0:
        return None
    gids = [goal["goal_id"] for goal in goals]
    ranges = {part["goal_id"]: part for part in current["ranges"]}
    if len(current["ranges"]) != len(gids) or len(ranges) != len(gids) or set(gids) != set(ranges):
        return None
    pools = []
    parts = []
    for gid in gids:
        evidence = retrieval[gid]
        visible = {row["utterance_id"]: row for row in evidence["utterances"]}
        bounds = _bounds(ranges[gid], items, order)
        if (bounds is None or len(visible) != len(evidence["utterances"])
                or not _visible_rows(*bounds, items, visible, order)):
            return None
        pools.append((evidence, visible))
        parts.append(bounds)

    original = parts.copy()
    earlier_opening = False
    for i, (goal, (evidence, visible)) in enumerate(zip(goals, pools, strict=True)):
        proposal = _opening_for_goal(goal, evidence, visible, items, order, parts, i, maximum, union_duration)
        earlier_opening |= proposal[0] < parts[i][0]
        parts[i] = proposal
    duration = union_duration(parts)
    retained = _physical_union(parts, items)
    if (not earlier_opening or type(duration) is not int or not 0 < duration <= maximum
            or retained == _physical_union(original, items)):
        return None
    attributed = _share_retained_context(parts, [visible for _, visible in pools], items, order)
    if attributed != parts and _physical_union(attributed, items) == retained:
        attributed_duration = union_duration(attributed)
        if type(attributed_duration) is int and attributed_duration == duration:
            parts = attributed
    return {"duration_ms": duration, "ranges": [
        {"goal_id": gid, "start_utterance_id": items[first]["utterance_id"],
         "end_utterance_id": items[last]["utterance_id"]}
        for gid, (first, last) in zip(gids, parts, strict=True)]}
