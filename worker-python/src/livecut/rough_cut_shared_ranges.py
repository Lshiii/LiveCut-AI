"""Bounded timing hints across retrieved windows, never semantic verdicts or selected cuts."""

from collections.abc import Callable
from itertools import product

_MAX_GOALS = 6
_MAX_WINDOWS = 3
_MAX_ANCHORS = 2
_MAX_CUES = 12
_MAX_HINTS = 3


def shared_anchor_combinations(
    goals: list[dict], retrieval: dict[str, dict], items: list[dict], order: dict[str, int], maximum: int,
    *, union_duration: Callable[[list[tuple[int, int]]], int],
) -> list[dict]:
    """Suggest exact shared cues plus nearby explanations ending at existing retrieval anchors.

    ``items`` and ``order`` are the caller's normalized, single-source transcript. Windows must
    refer to complete original rows actually visible for their own goal. The caller supplies
    its existing integer interval-union calculation; soft per-goal shares are not hard limits.
    At least two goals share a bridge, leaving at most four other goals and 2 * 3**4 packs.
    A returned range only proves source visibility and timing, not relevance or completeness.
    """
    if (type(maximum) is not int or maximum <= 0 or not 1 <= len(goals) <= _MAX_GOALS
            or len(order) != len(items)
            or any(order.get(row["utterance_id"]) != i for i, row in enumerate(items))):
        return []
    gids = [goal.get("goal_id") for goal in goals]
    if any(not isinstance(gid, str) for gid in gids) or len(set(gids)) != len(gids):
        return []
    visible, windows, anchors = {}, {}, {}
    for gid in gids:
        evidence = retrieval.get(gid, {})
        if (not isinstance(evidence, dict) or not isinstance(evidence.get("utterances"), list)
                or not isinstance(evidence.get("time_windows"), list)):
            return []
        seen = set()
        for row in evidence["utterances"]:
            if not isinstance(row, dict):
                return []
            uid = row.get("utterance_id")
            if (not isinstance(uid, str) or uid not in order or uid in seen
                    or row != items[order[uid]]):
                return []
            seen.add(uid)
        visible[gid], windows[gid] = seen, []
        for rank, window in enumerate(evidence["time_windows"][:_MAX_WINDOWS]):
            if not isinstance(window, dict):
                continue
            ids = [window.get(field) for field in
                   ("start_utterance_id", "end_utterance_id", "anchor_utterance_id")]
            if any(not isinstance(uid, str) or uid not in seen for uid in ids):
                continue
            first, last, anchor = map(order.__getitem__, ids)
            if (not first <= anchor <= last
                    or any(row["utterance_id"] not in seen for row in items[first:last + 1])
                    or type(window.get("duration_ms")) is not int
                    or window.get("duration_ms") != items[last]["end_ms"] - items[first]["start_ms"]):
                continue
            windows[gid].append((rank, first, last, anchor))
            anchors.setdefault(anchor, {}).setdefault(gid, rank)

    bridges = [(anchor, owners) for anchor, owners in anchors.items() if len(owners) >= 2]
    bridges.sort(key=lambda pair: (-len(pair[1]), sum(pair[1].values()), pair[0]))
    hints, emitted = [], set()
    for anchor, owners in bridges[:_MAX_ANCHORS]:
        pools = []
        for gid in gids:
            choices = []
            if gid in owners:
                choices = [(anchor, anchor)]
            else:
                for _, first, last, endpoint in windows[gid]:
                    if first <= anchor <= last and endpoint != anchor:
                        bounds = ((anchor + 1, endpoint) if endpoint > anchor else (endpoint, anchor - 1))
                        if bounds not in choices:
                            choices.append(bounds)
            choices = [(first, last) for first, last in choices
                       if last - first + 1 <= _MAX_CUES
                       and 0 < items[last]["end_ms"] - items[first]["start_ms"] <= maximum
                       and all(row["utterance_id"] in visible[gid] for row in items[first:last + 1])]
            if not choices:
                break
            pools.append(choices[:_MAX_WINDOWS])
        if len(pools) != len(gids):
            continue
        for choices in product(*pools):
            if choices in emitted:
                continue
            duration = union_duration(list(choices))
            if type(duration) is not int or not 0 < duration <= maximum:
                continue
            emitted.add(choices)
            hints.append({"duration_ms": duration, "ranges": [
                {"goal_id": gid, "start_utterance_id": items[first]["utterance_id"],
                 "end_utterance_id": items[last]["utterance_id"]}
                for gid, (first, last) in zip(gids, choices, strict=True)]})
            if len(hints) == _MAX_HINTS:
                return hints
    return hints
