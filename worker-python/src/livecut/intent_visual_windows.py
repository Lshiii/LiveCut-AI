"""Bounded inspection windows inside retrieved long cues; these are never ASR cut boundaries."""

import json
import math
import re
from bisect import bisect_left, bisect_right
from copy import deepcopy
from operator import itemgetter

from .intent_retrieval import terms

MAX_ADDED_WINDOWS_PER_GOAL = 6
_MAX_CUES_PER_GOAL = 2
_MAX_WINDOWS_PER_CUE = 3
_MAX_WINDOW_MS = 15_000
_MIN_WINDOW_MS = 1000
MAX_FOCUS_RANGE_MS = 120_000
_MAX_FOCUS_CANDIDATES = 3


def append_focus_candidates(candidates, goals, items, source_window, duration_ms, maximum):
    """Offer short, disjoint original-cue ranges when retrieval couldn't locate the user focus."""
    if source_window is None:
        return candidates
    start, end = source_window
    width = min(_MAX_WINDOW_MS, maximum if maximum is not None else _MAX_WINDOW_MS)
    if not 0 <= start < end <= duration_ms or end - start > MAX_FOCUS_RANGE_MS or width < _MIN_WINDOW_MS:
        return candidates
    located = {candidate["goal_id"] for candidate in candidates.values() if not candidate.get("verification_only")}
    missing = [goal["goal_id"] for goal in goals if goal["goal_id"] not in located]
    if not missing:
        return candidates

    start_ms, end_ms = itemgetter("start_ms"), itemgetter("end_ms")
    first = bisect_left(items, start, key=start_ms)
    stop = bisect_right(items, end, lo=first, key=end_ms)
    windows = []
    for index in range(first, stop):
        cue_start = items[index]["start_ms"]
        last = bisect_right(items, cue_start + width, lo=index, hi=min(stop, index + 16), key=end_ms)
        if last == index or items[last - 1]["end_ms"] - cue_start < _MIN_WINDOW_MS:
            continue
        rows = items[index:last]
        if len(json.dumps(rows, ensure_ascii=False, allow_nan=False)) <= 8000:
            windows.append((cue_start, rows[-1]["end_ms"], rows))

    # Propose positions spread across the supplied range. No frame scan or extra model request is needed.
    picked = []
    count = min(_MAX_FOCUS_CANDIDATES, (end - start + width - 1) // width)
    for index in range(count):
        center = start + (2 * index + 1) * (end - start) // (2 * count)

        def proximity(window):
            left, right, _ = window
            return max(0, left - center, center - right), left - right, abs(left + right - 2 * center), left

        eligible = [window for window in windows if all(window[1] <= left or right <= window[0]
                                                       for left, right, _ in picked)]
        if eligible:
            picked.append(min(eligible, key=proximity))

    result = dict(candidates)
    for gid in missing:
        for left, right, rows in sorted(picked, key=lambda window: window[0]):
            identifier = f"v{len(result) + 1:03d}"
            result[identifier] = {"candidate_id": identifier, "goal_id": gid,
                "start_ms": left, "end_ms": right, "start_utterance_id": rows[0]["utterance_id"],
                "end_utterance_id": rows[-1]["utterance_id"], "utterances": rows, "from_user_time_range": True}
    return result


def _windows(start, end, width):
    span = end - start
    width = min(width, span)
    count = min(_MAX_WINDOWS_PER_CUE, (span + width - 1) // width)
    starts = [start] if count == 1 else [start + index * (span - width) // (count - 1) for index in range(count)]
    return [(stamp, stamp + width) for stamp in dict.fromkeys(starts)]


def _ranked_cues(goal, evidence, source_window):
    scores = {}
    for hit in evidence.get("candidates", []):
        score = hit.get("rank_score")
        if type(score) not in (int, float) or not math.isfinite(score):
            continue
        for identifier in hit.get("utterance_ids", []):
            scores[identifier] = max(score, scores.get(identifier, 0))
    query = {token for phrase in goal["queries"] for token in terms(phrase)}
    candidates = {}
    for cue in evidence["utterances"]:
        start, end = cue["start_ms"], cue["end_ms"]
        if end - start <= _MAX_WINDOW_MS:
            continue
        if source_window is not None:
            start, end = max(start, source_window[0]), min(end, source_window[1])
        if end - start < _MIN_WINDOW_MS or len(json.dumps([cue], ensure_ascii=False, allow_nan=False)) > 8000:
            continue
        identifier = cue["utterance_id"]
        strength = sum(map(len, query.intersection(terms(cue["text"]))))
        candidates[identifier] = ((-scores.get(identifier, 0), -strength, start, end, identifier), cue, start, end)
    return sorted(candidates.values(), key=lambda entry: entry[0])[:_MAX_CUES_PER_GOAL]


def append_long_cue_windows(candidates: dict[str, dict], goals: list[dict], retrieval: dict[str, dict], *,
                            visual_source_window: tuple[int, int] | None = None,
                            max_window_ms: int = _MAX_WINDOW_MS) -> dict[str, dict]:
    """Append at most six VERIFY-only windows per goal, preserving all existing candidates and original cues.

    Only two best retrieved long cues are touched. Their first/middle/last windows offer chronological
    sampling, not exhaustive viewing. A supplied shorter limit affects inspection only, never the cuts.
    """
    if type(max_window_ms) is not int or max_window_ms <= 0:
        raise ValueError("Inspection windows require a positive integer millisecond limit")
    if visual_source_window is not None and (
            not isinstance(visual_source_window, tuple) or len(visual_source_window) != 2
            or any(type(stamp) is not int or stamp < 0 for stamp in visual_source_window)
            or visual_source_window[0] >= visual_source_window[1]):
        raise ValueError("Inspection source range must be ordered nonnegative integer milliseconds")
    width = min(_MAX_WINDOW_MS, max_window_ms)
    result = dict(candidates)
    if width < _MIN_WINDOW_MS:
        return result
    serial = max((int(match[1]) for identifier in result if (match := re.fullmatch(r"v([0-9]+)", identifier))), default=0) + 1
    for goal in goals:
        gid = goal["goal_id"]
        existing = [candidate for candidate in result.values() if candidate["goal_id"] == gid]
        remaining = MAX_ADDED_WINDOWS_PER_GOAL - sum(candidate.get("verification_only") is True for candidate in existing)
        if remaining <= 0:
            continue
        known = {(candidate["start_ms"], candidate["end_ms"]) for candidate in existing}
        selected = _ranked_cues(goal, retrieval[gid], visual_source_window)
        # Ranking chooses the cue identities; present the actual inspection windows in source order.
        additions = sorted(((start, end, cue) for _, cue, first, last in selected
                            for start, end in _windows(first, last, width)),
                           key=lambda entry: (entry[0], entry[1], entry[2]["utterance_id"]))
        for start, end, cue in additions:
            if (start, end) in known:
                continue
            if remaining <= 0:
                break
            identifier = f"v{serial:03d}"
            result[identifier] = {"candidate_id": identifier, "goal_id": gid,
                "start_utterance_id": cue["utterance_id"], "end_utterance_id": cue["utterance_id"],
                "start_ms": start, "end_ms": end, "utterances": [deepcopy(cue)], "verification_only": True}
            serial += 1
            remaining -= 1
            known.add((start, end))
    return result
