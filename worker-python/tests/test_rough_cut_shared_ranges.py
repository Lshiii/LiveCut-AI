"""Shared timing hints preserve real cue boundaries without claiming semantic coverage."""

from copy import deepcopy

import pytest
from livecut.intent import _merge_intervals
from livecut.rough_cut_shared_ranges import shared_anchor_combinations


def cue(uid, start, end, text="Synthetic source sentence."):
    return {"utterance_id": uid, "start_ms": start, "end_ms": end,
            "text": text, "source_chunk_id": "original-audio"}


def window(rows, first, last, anchor):
    return {"start_utterance_id": rows[first]["utterance_id"], "end_utterance_id": rows[last]["utterance_id"],
            "anchor_utterance_id": rows[anchor]["utterance_id"],
            "duration_ms": rows[last]["end_ms"] - rows[first]["start_ms"], "suggested_ranges": []}


def union_for(rows):
    return lambda intervals: sum(rows[last]["end_ms"] - rows[first]["start_ms"]
                                 for first, last in _merge_intervals(intervals))


def propose(goals, retrieval, rows, maximum=100_000, **kwargs):
    return shared_anchor_combinations(goals, retrieval, rows,
                                     {row["utterance_id"]: i for i, row in enumerate(rows)}, maximum,
                                     union_duration=kwargs.get("union_duration", union_for(rows)))


def recorded_timing_case():
    # Synthetic text, recorded Chinese-course cue timing. No transcript/provider response is bundled.
    times = [(24, 323883, 347411), (25, 347411, 350952), (26, 350952, 358451),
             (46, 527060, 532763), (47, 532763, 557900), (48, 557900, 563898),
             (49, 563898, 572040), (50, 572040, 589180), (51, 589180, 597890),
             (52, 597890, 606007), (53, 606007, 626863), (54, 626863, 643229), (55, 643229, 645220)]
    rows = [cue(f"recorded-{n}", start, end) for n, start, end in times]
    goals = [{"goal_id": gid, "description": "A requested explanation."} for gid in ("embedding", "reranker", "cost")]
    retrieval = {
        "embedding": {"utterances": rows[:7], "time_windows": [
            window(rows, 0, 2, 0), window(rows, 3, 3, 3), window(rows, 3, 6, 4)]},
        "reranker": {"utterances": rows[3:10], "time_windows": [window(rows, 3, 9, 4)]},
        "cost": {"utterances": rows[3:], "time_windows": [window(rows, 3, 12, 10)]},
    }
    return goals, retrieval, rows


def test_recorded_94100ms_union_shares_one_cue_and_preserves_the_long_explanation():
    goals, retrieval, rows = recorded_timing_case()
    hint, = propose(goals, retrieval, rows)
    assert hint == {"duration_ms": 94_100, "ranges": [
        {"goal_id": "embedding", "start_utterance_id": "recorded-47", "end_utterance_id": "recorded-47"},
        {"goal_id": "reranker", "start_utterance_id": "recorded-47", "end_utterance_id": "recorded-47"},
        {"goal_id": "cost", "start_utterance_id": "recorded-48", "end_utterance_id": "recorded-53"},
    ]}
    assert rows[10]["end_ms"] - rows[5]["start_ms"] == 68_963 > 100_000 // 3
    assert "recorded-53" not in {r["utterance_id"] for r in retrieval["reranker"]["utterances"]}
    assert "recorded-50" not in {r["utterance_id"] for r in retrieval["embedding"]["utterances"]}
    # Each proposed part stays in its own goal's evidence, with no union-of-visibility relaxation.
    order = {r["utterance_id"]: i for i, r in enumerate(rows)}
    for part in hint["ranges"]:
        selected = rows[order[part["start_utterance_id"]]:order[part["end_utterance_id"]] + 1]
        assert all(row in retrieval[part["goal_id"]]["utterances"] for row in selected)


def test_exact_cap_passes_but_one_millisecond_less_rejects_the_whole_pack():
    goals, retrieval, rows = recorded_timing_case()
    assert propose(goals, retrieval, rows, 94_100)[0]["duration_ms"] == 94_100
    assert propose(goals, retrieval, rows, 94_099) == []


@pytest.mark.parametrize("missing", ["recorded-47", "recorded-50", "recorded-53"])
def test_missing_bridge_interior_or_endpoint_never_creates_an_unseen_source_interval(missing):
    goals, retrieval, rows = recorded_timing_case()
    retrieval["cost"]["utterances"] = [r for r in retrieval["cost"]["utterances"] if r["utterance_id"] != missing]
    assert propose(goals, retrieval, rows) == []


@pytest.mark.parametrize("field,value", [("text", "Another source with the same cue ID."),
                                        ("start_ms", 532764), ("end_ms", 557901),
                                        ("source_chunk_id", "different-audio")])
def test_same_id_with_changed_source_content_or_timing_is_not_shared_evidence(field, value):
    goals, retrieval, rows = recorded_timing_case()
    retrieval = deepcopy(retrieval)
    row = next(r for r in retrieval["embedding"]["utterances"] if r["utterance_id"] == "recorded-47")
    row[field] = value
    assert propose(goals, retrieval, rows) == []


def test_duplicate_visible_rows_or_goal_ids_are_ambiguous_and_fail_closed():
    goals, retrieval, rows = recorded_timing_case()
    repeated = deepcopy(retrieval)
    repeated["cost"]["utterances"].append(deepcopy(repeated["cost"]["utterances"][0]))
    assert propose(goals, repeated, rows) == []
    assert propose([goals[0], goals[0], goals[2]], retrieval, rows) == []
    assert propose(goals, {k: v for k, v in retrieval.items() if k != "cost"}, rows) == []


@pytest.mark.parametrize("change", [
    {"anchor_utterance_id": "not-a-source-id"}, {"start_utterance_id": "recorded-53"},
    {"duration_ms": 1}, {"duration_ms": 118160.0}, {"duration_ms": True},
])
def test_invalid_or_inexact_source_window_is_not_used_to_bridge(change):
    goals, retrieval, rows = recorded_timing_case()
    retrieval["cost"]["time_windows"][0].update(change)
    assert propose(goals, retrieval, rows) == []


def test_only_the_first_three_windows_are_considered_without_an_early_window_only_bias():
    goals, retrieval, rows = recorded_timing_case()
    assert propose(goals, retrieval, rows)  # Shared anchor is in embedding's third window.
    retrieval["embedding"]["time_windows"].insert(2, window(rows, 1, 1, 1))
    assert propose(goals, retrieval, rows) == []  # It moved to the fourth window.


def test_repeated_windows_from_one_goal_do_not_count_as_two_shared_owners():
    rows = [cue("intro", 0, 1000), cue("detail", 1000, 2000)]
    goals = [{"goal_id": "a"}, {"goal_id": "b"}]
    retrieval = {
        "a": {"utterances": rows, "time_windows": [window(rows, 0, 1, 0)] * 3},
        "b": {"utterances": rows, "time_windows": [window(rows, 0, 1, 1)]},
    }
    assert propose(goals, retrieval, rows) == []


@pytest.mark.parametrize("length,expected", [(12, True), (13, False)])
def test_bridge_range_has_a_hard_twelve_original_cue_limit(length, expected):
    rows = [cue(f"u{i}", i * 1000, (i + 1) * 1000) for i in range(length + 1)]
    goals = [{"goal_id": gid} for gid in ("a", "b", "c")]
    retrieval = {g["goal_id"]: {"utterances": rows, "time_windows": [
        window(rows, 0, length, 0 if g["goal_id"] != "c" else length)]} for g in goals}
    assert bool(propose(goals, retrieval, rows)) is expected


def test_a_bridge_can_connect_to_a_prior_anchor_but_not_jump_to_a_disjoint_window():
    rows = [cue(f"u{i}", i * 1000, (i + 1) * 1000) for i in range(4)]
    goals = [{"goal_id": gid} for gid in ("a", "b", "c")]
    retrieval = {g["goal_id"]: {"utterances": rows, "time_windows": [
        window(rows, 0, 3, 3 if g["goal_id"] != "c" else 0)]} for g in goals}
    hint, = propose(goals, retrieval, rows)
    assert hint["ranges"][-1] == {"goal_id": "c", "start_utterance_id": "u0", "end_utterance_id": "u2"}
    retrieval["c"]["time_windows"] = [window(rows, 0, 2, 0)]
    assert propose(goals, retrieval, rows) == []


def test_one_window_per_goal_is_required_and_no_soft_share_can_omit_a_goal():
    goals, retrieval, rows = recorded_timing_case()
    retrieval["cost"]["time_windows"] = []
    assert propose(goals, retrieval, rows) == []


def test_at_most_two_shared_anchors_and_162_packs_are_checked_with_six_goals():
    rows = [cue(f"u{i}", i * 1000, (i + 1) * 1000) for i in range(15)]
    goals = [{"goal_id": f"g{i}"} for i in range(6)]
    retrieval = {}
    for i, goal in enumerate(goals):
        anchors = (0, 13, 14) if i < 2 else range(1 + (i - 2) * 3, 4 + (i - 2) * 3)
        retrieval[goal["goal_id"]] = {"utterances": rows, "time_windows": [
            window(rows, 0, 14, anchor) for anchor in anchors]}
    observed = []

    def over_cap(intervals):
        observed.append(intervals)
        return 100_001  # Refuse all packs so the enumeration reaches its maximum.

    assert propose(goals, retrieval, rows, union_duration=over_cap) == []
    assert len(observed) == 162
    assert {pack[0] for pack in observed} == {(0, 0), (13, 13)}
    hints = propose(goals, retrieval, rows)
    assert len(hints) == 3 and all(hint["duration_ms"] <= 100_000 for hint in hints)


def test_repeated_windows_do_not_duplicate_packs_and_results_are_independent_of_inputs():
    goals, retrieval, rows = recorded_timing_case()
    retrieval["cost"]["time_windows"] *= 3
    original = deepcopy((goals, retrieval, rows))
    result = propose(goals, retrieval, rows)
    assert len(result) == 1 and (goals, retrieval, rows) == original
    assert propose(goals, retrieval, rows) == result
    result[0]["ranges"][0]["start_utterance_id"] = "changed-result"
    assert (goals, retrieval, rows) == original


def test_time_gaps_inside_a_retained_range_are_counted_but_unretained_gaps_are_not():
    goals, retrieval, rows = recorded_timing_case()
    # Introduce an actual source gap inside the cost range; all dependent row/window values follow it.
    for row in rows[7:]:
        row["start_ms"] += 5000
        row["end_ms"] += 5000
    for evidence in retrieval.values():
        for value in evidence["time_windows"]:
            by_id = {r["utterance_id"]: r for r in rows}
            value["duration_ms"] = (by_id[value["end_utterance_id"]]["end_ms"]
                                    - by_id[value["start_utterance_id"]]["start_ms"])
    assert propose(goals, retrieval, rows)[0]["duration_ms"] == 99_100


def test_adjacent_cue_indices_do_not_fill_an_unretained_source_time_gap():
    rows = [cue("first", 0, 1000), cue("second", 1000, 2000), cue("shared", 10_000, 11_000)]
    goals = [{"goal_id": gid} for gid in ("a", "b", "c")]
    retrieval = {g["goal_id"]: {"utterances": rows, "time_windows": [
        window(rows, 0, 2, 2 if g["goal_id"] != "c" else 0)]} for g in goals}
    hint, = propose(goals, retrieval, rows)
    assert hint["duration_ms"] == 3000  # The 8-second source gap is outside both proposed parts.


@pytest.mark.parametrize("value", [True, 94_100.0, 0, -1, 100_001])
def test_union_callback_must_provide_a_positive_integer_within_the_cap(value):
    goals, retrieval, rows = recorded_timing_case()
    assert propose(goals, retrieval, rows, union_duration=lambda intervals: value) == []


def test_shared_mention_is_only_a_timing_hint_and_never_synthetic_semantic_evidence():
    rows = [cue("intro", 0, 3000, "Next we introduce A and B."),
            cue("more", 3000, 4000, "This is only an introduction."),
            cue("speed", 4000, 6000, "Next we discuss speed.")]
    goals = [{"goal_id": gid, "description": "Explain actual input, output and the reason."} for gid in ("a", "b", "c")]
    retrieval = {g["goal_id"]: {"utterances": rows, "time_windows": [
        window(rows, 0, 2, 0 if g["goal_id"] != "c" else 2)]} for g in goals}
    hint, = propose(goals, retrieval, rows, 8000)
    assert hint["duration_ms"] == 6000
    assert set(hint) == {"duration_ms", "ranges"}
    assert all(set(part) == {"goal_id", "start_utterance_id", "end_utterance_id"} for part in hint["ranges"])
    goals[0]["description"] = "A completely different semantic requirement."
    assert propose(goals, retrieval, rows, 8000) == [hint]


def test_invalid_normalized_order_and_out_of_bound_goal_or_duration_inputs_have_no_hints():
    goals, retrieval, rows = recorded_timing_case()
    bad_order = {r["utterance_id"]: i for i, r in enumerate(reversed(rows))}
    assert shared_anchor_combinations(goals, retrieval, rows, bad_order, 100_000, union_duration=union_for(rows)) == []
    assert propose([], retrieval, rows) == []
    assert propose([{"goal_id": f"goal-{i}"} for i in range(7)], retrieval, rows) == []
    assert propose(goals, retrieval, rows, True) == []
