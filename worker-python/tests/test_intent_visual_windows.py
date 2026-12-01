"""Deterministic local candidate generation; no images, ASR or model requests are performed."""

from copy import deepcopy

import pytest
from livecut.intent_visual_windows import MAX_ADDED_WINDOWS_PER_GOAL, append_long_cue_windows

GOAL = {"goal_id": "diagram", "queries": ["cache diagram"], "description": "完整缓存流程讲解"}


def cue(identifier="long", start=0, duration=180_000, text="Look at the cache diagram."):
    return {"utterance_id": identifier, "start_ms": start, "end_ms": start + duration,
            "text": text, "source_chunk_id": "audio-original"}


def append(rows, candidates=None, *, goals=None, hits=None, **kwargs):
    goals = goals or [GOAL]
    retrieval = {goal["goal_id"]: {"utterances": rows, "candidates": hits or []} for goal in goals}
    return append_long_cue_windows(candidates or {}, goals, retrieval, **kwargs)


@pytest.mark.parametrize("duration,expected", [
    (20_000, [(0, 15_000), (5000, 20_000)]),
    (30_000, [(0, 15_000), (15_000, 30_000)]),
    (45_000, [(0, 15_000), (15_000, 30_000), (30_000, 45_000)]),
    (60_000, [(0, 15_000), (22_500, 37_500), (45_000, 60_000)]),
    (90_000, [(0, 15_000), (37_500, 52_500), (75_000, 90_000)]),
    (180_000, [(0, 15_000), (82_500, 97_500), (165_000, 180_000)]),
])
def test_first_middle_and_last_windows_preserve_the_complete_original_long_cue(duration, expected):
    original = cue(start=12_345, duration=duration)
    result = append([original])
    assert [(candidate["start_ms"] - 12_345, candidate["end_ms"] - 12_345) for candidate in result.values()] == expected
    assert len(result) <= 3
    for identifier, candidate in result.items():
        assert set(candidate) == {"candidate_id", "goal_id", "start_utterance_id", "end_utterance_id",
                                  "start_ms", "end_ms", "utterances", "verification_only"}
        assert candidate["candidate_id"] == identifier
        assert candidate["verification_only"] is True
        assert candidate["start_utterance_id"] == candidate["end_utterance_id"] == original["utterance_id"]
        assert candidate["utterances"] == [original]
        assert candidate["utterances"][0] is not original
        assert candidate["utterances"][0]["end_ms"] - candidate["utterances"][0]["start_ms"] == duration
        assert 1000 <= candidate["end_ms"] - candidate["start_ms"] <= 15_000


def test_explicit_visual_range_intersects_a_long_cue_instead_of_requiring_the_whole_cue_inside():
    original = cue(start=10_000)
    result = append([original], visual_source_window=(70_000, 100_000))
    assert [(row["start_ms"], row["end_ms"]) for row in result.values()] == [(70_000, 85_000), (85_000, 100_000)]
    assert all(row["utterances"] == [original] for row in result.values())


@pytest.mark.parametrize("window,expected", [
    ((70_000, 71_000), [(70_000, 71_000)]),
    ((70_000, 70_999), []),
    ((180_000, 200_000), []),
    ((200_000, 220_000), []),
])
def test_narrow_and_nonintersecting_source_windows_do_not_expand_or_cross_the_requested_bounds(window, expected):
    result = append([cue()], visual_source_window=window)
    assert [(row["start_ms"], row["end_ms"]) for row in result.values()] == expected


def test_only_long_cues_get_new_windows_and_a_real_shorter_limit_never_rewrites_the_cue():
    assert append([cue(duration=15_000)]) == {}
    assert len(append([cue(duration=15_001)])) == 2
    original = cue()
    result = append([original], max_window_ms=3000)
    assert [(row["start_ms"], row["end_ms"]) for row in result.values()] == [(0, 3000), (88_500, 91_500), (177_000, 180_000)]
    assert all(row["utterances"][0]["end_ms"] == 180_000 for row in result.values())
    assert append([original], max_window_ms=999) == {}
    assert append([original], max_window_ms=180_000) == append([original])


def test_ranking_uses_existing_retrieval_scores_before_chronological_presentation_and_limits_to_two_cues():
    rows = [cue("earlier", text="cache diagram"), cue("dense-match", 200_000, text="different terminology"),
            cue("later", 400_000), cue("unselected", 600_000)]
    hits = [{"rank_score": score, "utterance_ids": [identifier]} for score, identifier in (
        (0.1, "earlier"), (0.9, "dense-match"), (0.8, "later"), (0.2, "unselected"))]
    result = append(rows, hits=hits)
    assert len(result) == MAX_ADDED_WINDOWS_PER_GOAL == 6
    assert [row["start_utterance_id"] for row in result.values()] == ["dense-match"] * 3 + ["later"] * 3
    times = [row["start_ms"] for row in result.values()]
    assert times == sorted(times)


def test_without_scored_hits_query_match_wins_and_nonfinite_scores_are_ignored():
    rows = [cue("noise", text="An unrelated introduction."), cue("match", 200_000), cue("match-two", 400_000)]
    hits = [{"rank_score": value, "utterance_ids": ["noise"]} for value in (float("inf"), float("nan"), True, "1")]
    result = append(rows, hits=hits)
    assert {row["start_utterance_id"] for row in result.values()} == {"match", "match-two"}
    assert append(list(reversed(rows)), hits=hits) == result


def test_existing_independent_candidates_survive_and_added_budget_is_per_goal_and_replay_is_idempotent():
    original = {f"v{index:03d}": {"candidate_id": f"v{index:03d}", "goal_id": "diagram",
        "start_utterance_id": f"old-{index}", "end_utterance_id": f"old-{index}", "start_ms": index * 1000,
        "end_ms": index * 1000 + 500, "utterances": []} for index in range(1, 19)}
    goals = [GOAL, {**GOAL, "goal_id": "other"}]
    rows = [cue("one", 100_000), cue("two", 300_000), cue("three", 500_000)]
    retrieval = {goal["goal_id"]: {"utterances": rows} for goal in goals}
    before = deepcopy((original, goals, retrieval))
    result = append_long_cue_windows(original, goals, retrieval)
    assert len(result) == 18 + 6 + 6
    assert list(result)[:18] == list(original)
    for identifier, candidate in original.items():
        assert result[identifier] is candidate
    for goal in goals:
        assert sum(row.get("verification_only") is True and row["goal_id"] == goal["goal_id"]
                   for row in result.values()) == 6
    assert (original, goals, retrieval) == before
    assert append_long_cue_windows(result, goals, retrieval) == result
    result["v019"]["utterances"][0]["text"] = "Changing the result must not mutate the verified ASR input"
    assert (original, goals, retrieval) == before


def test_existing_verification_windows_consume_the_same_hard_budget_and_existing_ids_do_not_collide():
    original = append([cue("old", 0), cue("old-two", 200_000)])
    assert append([cue("new", 400_000)], original) == original
    sparse = {"v999": {"candidate_id": "v999", "goal_id": "diagram", "start_ms": 0, "end_ms": 1000,
                       "start_utterance_id": "old", "end_utterance_id": "old", "utterances": []}}
    result = append([cue("new", 400_000)], sparse)
    assert list(result) == ["v999", "v1000", "v1001", "v1002"]


def test_same_interval_deduplicates_deterministically_even_when_retrieved_cues_overlap():
    first, second = cue("a"), cue("b")
    result = append([second, first], visual_source_window=(60_000, 70_000))
    assert len(result) == 1
    assert next(iter(result.values()))["start_utterance_id"] == "a"
    assert append([first, second], visual_source_window=(60_000, 70_000)) == result


@pytest.mark.parametrize("window", [(1, 1), (2, 1), (-1, 2000), (0, True), (0, 1.5), [0, 2000]])
def test_invalid_source_windows_are_rejected_instead_of_silently_broadening_the_scope(window):
    with pytest.raises(ValueError):
        append([cue()], visual_source_window=window)


@pytest.mark.parametrize("maximum", [0, -1, False, 1500.5, "15000"])
def test_invalid_sampling_limits_fail_without_altering_existing_candidates(maximum):
    with pytest.raises(ValueError):
        append([cue()], max_window_ms=maximum)
