"""Expand a model-selected identifier using only this request's timing options."""

from .segmentation import SegmentationError


def expand_rough_cut_option(
    raw: dict, options: dict[str, dict], goals: list[dict], visible: dict[str, set[str]],
    items: list[dict], order: dict[str, int], *, allow_exact_echo: bool = False, allow_pair: bool = False,
) -> object:
    """Return untimed output rows for the ordinary clip plan validator.

    The manual route preserves its original input, including errors for the
    caller to validate. In the selection route only the source ranges come from
    the offered option. Evidence, exclusions and statuses remain model output.
    The indexed planner may repeat the exact offered IDs. A second proposed
    edit, additional fields or a different boundary must never be discarded.
    """
    option_id = raw.get("combination_id")
    if option_id is None:
        return raw.get("outputs")
    if not isinstance(option_id, str) or option_id not in options:
        raise SegmentationError("ROUGH_CUT_OPTION_REFERENCE", "The selected combination was not offered")

    rows = raw.get("outputs")
    if (set(raw) != {"combination_id", "outputs"} or not isinstance(rows, list)
            or any(not isinstance(row, dict) or ("parts" in row and not allow_exact_echo) for row in rows)):
        raise SegmentationError("ROUGH_CUT_OPTION_STRUCTURE", "A combination selection must supply rows without parts")

    goal_ids = {goal["goal_id"] for goal in goals}
    row_goals = [row.get("goal_id") for row in rows]
    if (len(rows) != len(goal_ids) or any(not isinstance(gid, str) for gid in row_goals)
            or set(row_goals) != goal_ids or any(row.get("status") != "FOUND" for row in rows)):
        raise SegmentationError("ROUGH_CUT_OPTION_GOALS", "Every goal must affirm the chosen combination exactly once")

    option = options[option_id]
    ranges = option.get("ranges") if isinstance(option, dict) else None
    paired = allow_pair and len(goal_ids) == 1 and isinstance(ranges, list) and len(ranges) == 2
    if not isinstance(ranges, list) or (not paired and len(ranges) != len(goal_ids)):
        raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "The combination must offer one range for each goal")
    parts = {}
    for choice in ranges:
        if not isinstance(choice, dict):
            raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "The combination must offer an identified source range")
        gid, start, end = (choice.get(key) for key in ("goal_id", "start_utterance_id", "end_utterance_id"))
        if (any(not isinstance(value, str) for value in (gid, start, end))
                or gid not in goal_ids or (not paired and gid in parts)):
            raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "The combination must offer one range for each goal")
        first, last = order.get(start, -1), order.get(end, -1)
        goal_visible = visible.get(gid, set())
        if (not 0 <= first <= last < len(items)
                or items[first]["utterance_id"] != start or items[last]["utterance_id"] != end
                or any(items[i]["utterance_id"] not in goal_visible for i in range(first, last + 1))):
            raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "A combination range is outside its goal's visible source")
        if gid in parts and first <= order[parts[gid][-1]["end_utterance_id"]] + 1:
            raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "A paired range must follow a source gap")
        parts.setdefault(gid, []).append({"start_utterance_id": start, "end_utterance_id": end})

    for row in rows:
        if "parts" in row and row["parts"] != parts[row["goal_id"]]:
            raise SegmentationError("ROUGH_CUT_OPTION_STRUCTURE", "Repeated parts conflict with the selected combination")
        if paired:
            refs = row.get("evidence_utterance_ids")
            if not isinstance(refs, list) or not 2 <= len(refs) <= 200:
                raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "Both parts need direct evidence")
            indices = [order[uid] for uid in refs if isinstance(uid, str) and uid in order]
            for part in parts[row["goal_id"]]:
                if not any(order[part["start_utterance_id"]] <= i <= order[part["end_utterance_id"]] for i in indices):
                    raise SegmentationError("ROUGH_CUT_OPTION_SOURCE", "Both parts need direct evidence")
    return [{**row, "parts": parts[row["goal_id"]]} for row in rows]
