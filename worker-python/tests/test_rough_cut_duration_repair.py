"""Duration repair can only show complete, original and goal-visible options."""

from copy import deepcopy

import pytest
from livecut.intent import _montage_output, _rows
from livecut.rough_cut_duration_repair import (
    MAX_DURATION_REPAIR_CHARS,
    build_duration_repair_request,
    deduplicate_shared_repair_citations,
    source_trim_combinations,
)
from livecut.segmentation import SegmentationError, _json


def option(*ranges, duration):
    return {"duration_ms": duration, "ranges": [
        {"goal_id": gid, "start_utterance_id": first, "end_utterance_id": last} for gid, first, last in ranges
    ]}


@pytest.fixture
def case():
    rows = [{"utterance_id": f"u{i}", "start_ms": i * 1000, "end_ms": i * 1000 + 800,
             "text": f"第{i}句原文和必要条件。", "source_chunk_id": "audio"} for i in range(7)]
    order = {r["utterance_id"]: i for i, r in enumerate(rows)}
    goals = [{"goal_id": "a", "description": "Find the setup.", "queries": ["Keyword A"]},
             {"goal_id": "b", "description": "Find the consequence.", "queries": ["Keyword B"]}]
    constraints = {"keep_explanation_complete": True, "exclude": ["Promotional detour"], "max_duration_ms": 5000}
    original = {
        "first": option(("b", "u2", "u3"), ("a", "u0", "u2"), duration=3800),
        "second": option(("a", "u1", "u2"), ("b", "u2", "u3"), duration=2800),
    }
    visible = {"a": set(order), "b": set(order)}
    return dict(instruction="Explain the cause and result within five seconds.", goals=goals, constraints=constraints,
                timing_options=original, visible=visible, items=rows, order=order, maximum=5000)


def test_serializes_exact_original_rows_once_and_preserves_each_goal_mapping(case):
    previous = {"maximum_ms": 5000, "combined_duration_ms": 9000, "over_by_ms": 4000}
    original = deepcopy(case)
    eligible, payload = build_duration_repair_request(**case, duration_check=previous)

    assert eligible == original["timing_options"]
    assert payload == {
        "instruction": case["instruction"],
        "goals": [{"goal_id": "a", "description": "Find the setup."},
                  {"goal_id": "b", "description": "Find the consequence."}],
        "constraints": case["constraints"],
        "maximum_ms": 5000,
        "options": [
            {"combination_id": "first", "duration_ms": 3800, "ranges": [
                {"goal_id": "a", "utterance_ids": ["u0", "u1", "u2"]},
                {"goal_id": "b", "utterance_ids": ["u2", "u3"]},
            ]},
            {"combination_id": "second", "duration_ms": 2800, "ranges": [
                {"goal_id": "a", "utterance_ids": ["u1", "u2"]},
                {"goal_id": "b", "utterance_ids": ["u2", "u3"]},
            ]},
        ],
        "utterances": case["items"][:4],
        "previous_duration_check": previous,
    }
    payload["utterances"][0]["text"] = "replacement"
    assert case == original


def test_unseen_interior_for_one_goal_cannot_be_borrowed_from_another(case):
    case["visible"]["a"].remove("u1")
    assert "u1" in case["visible"]["b"]
    assert build_duration_repair_request(**case) == ({}, {})


@pytest.mark.parametrize("bad", [
    option(("a", "u0", "u2"), ("b", "u2", "u3"), duration=2900),
    option(("a", "u0", "u2"), ("b", "u2", "u3"), duration=True),
    option(("a", "u0", "u2"), ("a", "u2", "u3"), duration=3800),
    option(("a", "u0", "u2"), ("foreign", "u2", "u3"), duration=3800),
    option(("a", "u0", "u2"), ("b", "u3", "u2"), duration=3800),
    option(("a", "u0", "absent"), ("b", "u2", "u3"), duration=3800),
    option(("a", "u0", "u2"), duration=2800),
])
def test_wrong_union_or_malformed_ranges_are_rejected_whole(case, bad):
    case["timing_options"]["first"] = bad
    eligible, payload = build_duration_repair_request(**case)
    assert list(eligible) == ["second"]
    assert [row["utterance_id"] for row in payload["utterances"]] == ["u1", "u2", "u3"]


def test_union_cap_is_inclusive(case):
    case["maximum"] = 3800
    assert "first" in build_duration_repair_request(**case)[0]
    case["maximum"] = 3799
    assert "first" not in build_duration_repair_request(**case)[0]


def test_blocked_original_interior_removes_the_whole_option_without_leaking_rows(case):
    original = deepcopy(case)
    eligible, payload = build_duration_repair_request(**case, blocked_utterance_ids=frozenset({"u0"}))
    assert list(eligible) == ["second"]
    assert [row["utterance_id"] for row in payload["utterances"]] == ["u1", "u2", "u3"]
    assert case == original
    assert build_duration_repair_request(**case, blocked_utterance_ids=frozenset({"u2"})) == ({}, {})


def test_wrong_source_order_index_does_not_resolve_endpoint(case):
    case["order"]["u3"] = 4
    assert build_duration_repair_request(**case) == ({}, {})


def test_oversized_first_option_is_skipped_without_truncating_or_leaking_a_row(case):
    case["items"][0]["text"] = "字" * MAX_DURATION_REPAIR_CHARS
    eligible, payload = build_duration_repair_request(**case)
    assert list(eligible) == ["second"]
    assert payload["utterances"] == case["items"][1:4]
    assert len(_json(payload)) <= MAX_DURATION_REPAIR_CHARS


def test_whole_payload_budget_and_deduplication_allow_a_later_complete_option(case):
    case["items"][0]["text"] = "原" * 6500
    case["items"][5]["text"] = "页" * 6500
    case["timing_options"] = {
        "first": case["timing_options"]["first"],
        "too_large_when_combined": option(("a", "u5", "u5"), ("b", "u6", "u6"), duration=1600),
        "third": case["timing_options"]["second"],
    }
    eligible, payload = build_duration_repair_request(**case)
    assert list(eligible) == ["first", "third"]
    assert [row["utterance_id"] for row in payload["utterances"]] == ["u0", "u1", "u2", "u3"]
    assert payload["utterances"][0]["text"] == case["items"][0]["text"]
    assert len(_json(payload)) <= MAX_DURATION_REPAIR_CHARS


def test_whole_payload_exact_limit_and_whole_option_count(case):
    one = case["timing_options"]["first"]
    case["timing_options"] = {f"choice{i}": one for i in range(4)}
    eligible, _ = build_duration_repair_request(**case)
    assert list(eligible) == ["choice0", "choice1", "choice2"]
    case["timing_options"] = {"one": one}
    _, payload = build_duration_repair_request(**case)
    allowance = MAX_DURATION_REPAIR_CHARS - len(_json(payload))
    case["items"][0]["text"] += "字" * allowance
    _, payload = build_duration_repair_request(**case)
    assert len(_json(payload)) == MAX_DURATION_REPAIR_CHARS
    case["items"][0]["text"] += "字"
    assert build_duration_repair_request(**case) == ({}, {})


def review_row(goal, start, end, evidence):
    return {"goal_id": goal, "title": "Select evidence", "status": "FOUND", "reason": "Provides the requested fact.",
            "parts": [{"start_utterance_id": start, "end_utterance_id": end}],
            "excluded": [], "evidence_utterance_ids": evidence}


def test_trim_options_keep_goal_owned_subranges_and_count_shared_cues_once(case):
    goals = case["goals"]
    rows = [review_row("a", "u0", "u2", ["u0"]), review_row("b", "u1", "u3", ["u1"])]
    original = deepcopy(rows)
    options = source_trim_combinations(goals, rows, case["items"], case["order"], 1800, [900, 900])

    assert rows == original
    assert options[0] == option(("a", "u0", "u1"), ("b", "u1", "u1"), duration=1800)
    assert len(options) == 3
    for candidate in options:
        assert candidate["duration_ms"] <= 1800
        first, second = candidate["ranges"]
        assert first["start_utterance_id"] in {"u0", "u1", "u2"}
        assert first["end_utterance_id"] in {"u0", "u1", "u2"}
        assert second["start_utterance_id"] in {"u1", "u2", "u3"}
        assert second["end_utterance_id"] in {"u1", "u2", "u3"}
    rows[1]["status"] = "NEEDS_REVIEW"
    assert source_trim_combinations(goals, rows, case["items"], case["order"], 1800, [900, 900]) == []


def test_trim_candidates_cannot_remove_a_repeated_search_term_spoken_in_the_initial_range(case):
    items, order = case["items"], case["order"]
    items[0]["text"] = "In Sass, define the variable with a dollar sign."
    items[1]["text"] = "Assign a color value."
    items[2]["text"] = "Use the variable in a list style."
    items[3]["text"] = "Repeat the same use for another list."
    goals = [{"goal_id": "a", "queries": ["Sass variable", "Sass declaration"]}]
    rows = [review_row("a", "u0", "u3", ["u0", "u1", "u2", "u3"])]

    options = source_trim_combinations(goals, rows, items, order, 2800, [2100])
    assert options == [option(("a", "u0", "u2"), duration=2800), option(("a", "u0", "u1"), duration=1800)]


@pytest.fixture
def shared_citations():
    # This models the received repair with an introductory cue selected by
    # goal A and two shared follow-up citations selected by goal B.
    items = [{"utterance_id": f"u{i}", "start_ms": i * 1000, "end_ms": (i + 1) * 1000,
              "text": f"Original evidence {i}.", "source_chunk_id": "audio"} for i in range(4)]
    order = {r["utterance_id"]: i for i, r in enumerate(items)}
    visible = {"a": set(order), "b": {"u1", "u2", "u3"}}
    rows = [review_row("a", "u0", "u0", ["u0", "u1", "u2"]),
            review_row("b", "u1", "u3", ["u1", "u2"])]
    return rows, visible, items, order


def test_shared_repair_citation_deduplication_preserves_the_exact_montage_union(shared_citations):
    rows, visible, items, _ = shared_citations
    original = deepcopy(rows)
    goals = [{"goal_id": "a"}, {"goal_id": "b"}]
    with pytest.raises(SegmentationError, match="EVIDENCE_REFERENCE"):
        _rows(rows, goals, items, timed=False, visible=visible, normalize_source_order=True)

    result = deduplicate_shared_repair_citations(*shared_citations)
    assert rows == original
    assert result == [{**rows[0], "evidence_utterance_ids": ["u0"]}, rows[1]]
    accepted = _rows(result, goals, items, timed=False, visible=visible, normalize_source_order=True)
    compiled = _montage_output(accepted, items, "Explain setup and consequence.")
    assert set(compiled["evidence_utterance_ids"]) == {uid for row in original for uid in row["evidence_utterance_ids"]}
    assert compiled["status"] == "FOUND"


@pytest.mark.parametrize("unsafe_evidence", [
    ["u0", "u1", "u1"],       # Malformed duplicates already fail ordinary validation.
    ["u0", "u1", ["u2"]],     # Type errors must not be hidden.
    ["u0", "u1", "u3"],       # Goal B keeps u3 but does not cite it.
    ["u0", "u1", "unknown"],  # No backing source for the extra reference.
    ["u1", "u2"],             # Goal A cannot borrow all its evidence.
])
def test_invalid_citations_are_unchanged_for_the_ordinary_validator(shared_citations, unsafe_evidence):
    rows, visible, items, _ = shared_citations
    rows[0]["evidence_utterance_ids"] = unsafe_evidence
    original = deepcopy(rows)
    assert deduplicate_shared_repair_citations(*shared_citations) is rows
    assert rows == original
    with pytest.raises(SegmentationError, match="EVIDENCE_REFERENCE"):
        _rows(rows, [{"goal_id": "a"}, {"goal_id": "b"}], items, timed=False,
              visible=visible, normalize_source_order=True)


def test_shared_citation_must_have_been_visible_to_the_goal_that_cited_it(shared_citations):
    rows, visible, *_ = shared_citations
    visible["a"].remove("u1")
    assert deduplicate_shared_repair_citations(*shared_citations) is rows


def test_same_citation_inside_both_goals_stays_a_direct_reference(shared_citations):
    rows, *_ = shared_citations
    rows[0]["parts"][0]["end_utterance_id"] = "u2"
    assert deduplicate_shared_repair_citations(*shared_citations) is rows


def test_over_cap_for_any_goal_is_not_relaxed_even_when_all_extras_were_backed():
    items = [{"utterance_id": f"u{i}"} for i in range(201)]
    order = {row["utterance_id"]: i for i, row in enumerate(items)}
    all_ids = list(order)
    rows = [review_row("a", "u0", "u0", all_ids),
            review_row("b", "u1", "u200", all_ids[1:])]
    visible = {"a": set(all_ids), "b": set(all_ids[1:])}
    assert deduplicate_shared_repair_citations(rows, visible, items, order) is rows
