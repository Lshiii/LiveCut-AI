"""Request-bound selections still go through the ordinary rough-cut validator."""

from copy import deepcopy

import pytest
from livecut.intent import _montage_output, _rows
from livecut.rough_cut_options import expand_rough_cut_option
from livecut.segmentation import SegmentationError

OPTION_ID = "pick-e8547580"


def selected_row(goal_id, evidence):
    return {"goal_id": goal_id, "title": "Example", "status": "FOUND", "reason": "The cue explains the request.",
            "excluded": [], "evidence_utterance_ids": evidence}


@pytest.fixture
def selection():
    items = [{"utterance_id": f"u{i}", "start_ms": i * 1000, "end_ms": (i + 1) * 1000,
              "text": "Example from this source.", "source_chunk_id": "audio"} for i in range(4)]
    order = {row["utterance_id"]: i for i, row in enumerate(items)}
    goals = [{"goal_id": "a"}, {"goal_id": "b"}]
    visible = {"a": set(order), "b": {"u1", "u2", "u3"}}
    options = {OPTION_ID: {"duration_ms": 4000, "ranges": [
        {"goal_id": "a", "start_utterance_id": "u0", "end_utterance_id": "u2"},
        {"goal_id": "b", "start_utterance_id": "u2", "end_utterance_id": "u3"},
    ]}}
    raw = {"combination_id": OPTION_ID, "outputs": [selected_row("b", ["u2"]), selected_row("a", ["u2"])]}
    return raw, options, goals, visible, items, order


@pytest.mark.parametrize("choice", [{}, {"combination_id": None}])
def test_manual_outputs_and_malformed_manual_inputs_are_preserved(selection, choice):
    _, *rest = selection
    rows = [{**selected_row("a", ["u0"]), "parts": [{"start_utterance_id": "u0", "end_utterance_id": "u1"}]}]
    assert expand_rough_cut_option({**choice, "outputs": rows, "shorter_outputs": rows}, *rest) is rows
    assert expand_rough_cut_option(choice, *rest) is None


def test_selected_range_is_bound_to_each_goal_and_merges_only_in_the_existing_validator(selection):
    raw, options, goals, visible, items, _ = selection
    original = deepcopy(selection)
    expanded = expand_rough_cut_option(*selection)
    assert expanded == [
        {**raw["outputs"][0], "parts": [{"start_utterance_id": "u2", "end_utterance_id": "u3"}]},
        {**raw["outputs"][1], "parts": [{"start_utterance_id": "u0", "end_utterance_id": "u2"}]},
    ]
    assert selection == original
    checked = _rows(expanded, goals, items, timed=False, visible=visible, normalize_source_order=True)
    output = _montage_output(checked, items, "Explain both topics")
    assert output["parts"] == [{"start_utterance_id": "u0", "end_utterance_id": "u3", "start_ms": 0, "end_ms": 4000}]
    assert output["evidence_utterance_ids"] == ["u2"]
    assert output["status"] == "FOUND" and not output["enabled"]
    assert output["parts"][0]["end_ms"] == options[OPTION_ID]["duration_ms"]


@pytest.mark.parametrize("unknown", ["pick-a163fd0d", "", 1, [OPTION_ID]])
def test_unknown_stale_or_nonliteral_selection_fails(selection, unknown):
    raw, *rest = selection
    raw["combination_id"] = unknown
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(raw, *rest)
    assert failure.value.code == "ROUGH_CUT_OPTION_REFERENCE"


@pytest.mark.parametrize("extra", [{"shorter_outputs": []}, {"duration_ms": 1000}])
def test_selection_and_another_plan_shape_cannot_be_combined(selection, extra):
    raw, *rest = selection
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option({**raw, **extra}, *rest)
    assert failure.value.code == "ROUGH_CUT_OPTION_STRUCTURE"


def test_selection_cannot_include_model_parts_even_when_empty(selection):
    raw, *rest = selection
    raw["outputs"][0]["parts"] = []
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(raw, *rest)
    assert failure.value.code == "ROUGH_CUT_OPTION_STRUCTURE"


def test_indexed_plan_only_normalizes_identical_repeated_ids_by_goal(selection):
    raw, *rest = selection
    expected = expand_rough_cut_option(*selection)
    raw["outputs"][0]["parts"] = deepcopy(expected[0]["parts"])
    original = deepcopy(raw)
    assert expand_rough_cut_option(raw, *rest, allow_exact_echo=True) == expected
    assert raw == original
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(raw, *rest)
    assert failure.value.code == "ROUGH_CUT_OPTION_STRUCTURE"


@pytest.mark.parametrize("echo", [
    [], None, "u2", [{"start_utterance_id": "u0", "end_utterance_id": "u2"}],
    [{"start_utterance_id": "u2", "end_utterance_id": "u3", "start_ms": 2000}],
    [{"start_utterance_id": "u2", "end_utterance_id": "u3"}] * 2,
])
def test_indexed_plan_rejects_conflicting_or_noncanonical_echoes(selection, echo):
    raw, *rest = selection
    raw["outputs"][0]["parts"] = echo
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(raw, *rest, allow_exact_echo=True)
    assert failure.value.code == "ROUGH_CUT_OPTION_STRUCTURE"


@pytest.mark.parametrize("outputs", [
    [selected_row("a", ["u2"])],
    [selected_row("a", ["u2"]), selected_row("a", ["u2"])],
    [selected_row("a", ["u2"]), selected_row("foreign", ["u2"])],
    [selected_row("a", ["u2"]), {**selected_row("b", ["u2"]), "status": "NEEDS_REVIEW"}],
])
def test_selection_requires_exactly_one_affirmation_for_each_goal(selection, outputs):
    raw, *rest = selection
    raw["outputs"] = outputs
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(raw, *rest)
    assert failure.value.code == "ROUGH_CUT_OPTION_GOALS"


def test_an_interior_cue_visible_only_to_the_other_goal_is_rejected(selection):
    _, _, _, visible, *_ = selection
    visible["a"].remove("u1")
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(*selection)
    assert failure.value.code == "ROUGH_CUT_OPTION_SOURCE"


@pytest.mark.parametrize("update", [
    {"start_utterance_id": "lost"}, {"start_utterance_id": "u3"}, {"goal_id": "b"}, {"end_utterance_id": []},
])
def test_invalid_or_duplicate_range_from_the_offered_table_does_not_expand(selection, update):
    _, options, *_ = selection
    options[OPTION_ID]["ranges"][0].update(update)
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(*selection)
    assert failure.value.code == "ROUGH_CUT_OPTION_SOURCE"


def test_incomplete_range_from_the_offered_table_does_not_expand(selection):
    _, options, *_ = selection
    options[OPTION_ID]["ranges"].pop()
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(*selection)
    assert failure.value.code == "ROUGH_CUT_OPTION_SOURCE"


def test_stale_position_index_cannot_reference_another_source_cue(selection):
    *_, order = selection
    order["u0"] = 1
    with pytest.raises(SegmentationError) as failure:
        expand_rough_cut_option(*selection)
    assert failure.value.code == "ROUGH_CUT_OPTION_SOURCE"


@pytest.mark.parametrize("changes,rule", [
    ({"evidence_utterance_ids": []}, "STATUS_EVIDENCE"),
    ({"evidence_utterance_ids": ["u1"]}, "EVIDENCE_REFERENCE"),
    ({"excluded": [{"utterance_id": "u2", "reason": "Exclude this example."}]}, "EXCLUDED_REFERENCE"),
])
def test_original_citations_and_exclusions_still_require_ordinary_validation(selection, changes, rule):
    raw, _, goals, visible, items, _ = selection
    raw["outputs"][0].update(changes)
    expanded = expand_rough_cut_option(*selection)
    with pytest.raises(SegmentationError, match=rule):
        _rows(expanded, goals, items, timed=False, visible=visible, normalize_source_order=True)
