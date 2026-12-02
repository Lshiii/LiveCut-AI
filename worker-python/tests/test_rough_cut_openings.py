"""Opening suggestions stay within each goal's frozen original evidence."""

from copy import deepcopy

import pytest
from livecut.intent import _rough_cut_union_duration
from livecut.rough_cut_openings import opening_context_combination


def rows(texts, *, step=1000):
    return [{"utterance_id": f"u{i}", "start_ms": i * step, "end_ms": (i + 1) * step,
             "text": text, "source_chunk_id": "source"} for i, text in enumerate(texts)]


def span(first, last):
    return {"start_utterance_id": f"u{first}", "end_utterance_id": f"u{last}"}


def window(first, last, anchor, *, earlier=None):
    return {**span(first, last), "anchor_utterance_id": f"u{anchor}",
            "suggested_ranges": [] if earlier is None else [span(earlier, earlier)]}


def option(*bounds):
    return {"ranges": [{"goal_id": goal, **span(first, last)} for goal, first, last in bounds]}


def propose(items, retrieval, current, *, maximum=30_000, union_duration=None):
    goals = [{"goal_id": gid, "queries": ["early original rule result"]} for gid in retrieval]
    position = {r["utterance_id"]: i for i, r in enumerate(items)}
    callback = union_duration or (lambda parts: _rough_cut_union_duration(items, parts))
    return opening_context_combination(goals, retrieval, items, position, maximum, current, union_duration=callback)


@pytest.fixture
def evidence():
    items = rows(["Previous topic concludes.", "The early explanation of the",
                  "original rule.", "Here is a result.", "Repeated result.", "A new topic."])
    retrieval = {"a": {"utterances": items, "time_windows": [window(0, 5, 2)]}}
    return items, retrieval, option(("a", 3, 4))


def test_primary_opening_retains_full_sentence_and_shortest_best_endpoint(evidence):
    original = deepcopy(evidence)
    assert propose(*evidence) == {"duration_ms": 3000, "ranges": [{"goal_id": "a", **span(1, 3)}]}
    assert evidence == original


def test_earlier_singleton_can_include_one_complete_preceding_sentence(evidence):
    items, retrieval, current = evidence
    retrieval["a"]["time_windows"] = [window(0, 5, 4, earlier=3)]
    current = option(("a", 4, 4))
    assert propose(items, retrieval, current) == {"duration_ms": 3000, "ranges": [{"goal_id": "a", **span(1, 3)}]}


def test_a_subtitle_missing_preceding_sentence_boundary_keeps_original_choice(evidence):
    items, retrieval, current = evidence
    retrieval["a"] = {"utterances": items[1:], "time_windows": [window(1, 5, 2)]}
    assert propose(items, retrieval, current) is None


def test_unpunctuated_input_does_not_change_other_choices(evidence):
    items, _, _ = evidence
    for row in items:
        row["text"] = row["text"].rstrip(".")
    assert propose(*evidence) is None


def test_changed_source_text_or_goal_visibility_cannot_supply_an_opening(evidence):
    items, retrieval, current = evidence
    changed = deepcopy(items)
    changed[1]["text"] = "Different source under the same cue ID."
    retrieval["a"]["utterances"] = changed
    assert propose(items, retrieval, current) is None
    retrieval["a"]["utterances"] = [items[0], *items[2:]]
    retrieval["b"] = {"utterances": items, "time_windows": [window(0, 5, 4)]}
    assert propose(items, retrieval, option(("a", 3, 4), ("b", 4, 4))) is None


def test_same_physical_union_does_not_consume_another_option(evidence):
    items, retrieval, _ = evidence
    retrieval["b"] = {"utterances": items, "time_windows": [window(0, 5, 4)]}
    assert propose(items, retrieval, option(("a", 3, 4), ("b", 1, 4))) is None


@pytest.mark.parametrize("maximum,expected", [(3000, (1, 3)), (2000, (1, 2)), (1999, None)])
def test_duration_includes_exact_union_of_all_final_source_times(evidence, maximum, expected):
    found = propose(*evidence, maximum=maximum)
    if expected is None:
        assert found is None
    else:
        assert found["ranges"] == [{"goal_id": "a", **span(*expected)}]
        assert found["duration_ms"] == maximum


def test_incomplete_tails_trim_only_as_part_of_a_real_opening_alternative(evidence):
    items, retrieval, _ = evidence
    extended = rows([row["text"] for row in items] + ["Original result.", "An incomplete trailing thought"])
    retrieval = {"a": {"utterances": extended[:6], "time_windows": [window(0, 5, 2)]},
                 "b": {"utterances": extended[5:], "time_windows": [window(5, 7, 6)]}}
    first = option(("a", 3, 4), ("b", 6, 7))
    assert propose(extended, retrieval, first)["ranges"] == [
        {"goal_id": "a", **span(1, 3)}, {"goal_id": "b", **span(6, 6)},
    ]
    # No earlier opening for either goal, so the original option stays.
    first["ranges"][0].update(span(1, 4))
    assert propose(extended, retrieval, first) is None


@pytest.mark.parametrize("last,valid", [(63, True), (64, False)])
def test_candidate_sentence_scan_has_a_sixty_four_cue_bound(last, valid):
    items = rows(["Early original rule."] * 65)
    retrieval = {"a": {"utterances": items, "time_windows": [window(0, 64, 1)]}}
    assert bool(propose(items, retrieval, option(("a", 17, last)))) is valid


@pytest.mark.parametrize("first,step,valid", [(17, 1000, True), (18, 1000, False), (17, 4000, False)])
def test_context_extension_has_both_cue_and_time_caps(first, step, valid):
    items = rows(["Early original rule."] * 20, step=step)
    retrieval = {"a": {"utterances": items, "time_windows": [window(0, 19, 1)]}}
    assert bool(propose(items, retrieval, option(("a", first, first)))) is valid


def test_other_window_cannot_supply_context_to_the_selected_section(evidence):
    items, retrieval, current = evidence
    retrieval["a"]["time_windows"] = [window(0, 2, 2), window(3, 5, 4)]
    assert propose(items, retrieval, current) is None


def test_overlapping_goals_see_their_own_retained_context_without_changing_the_cut(evidence):
    items, retrieval, _ = evidence
    retrieval["b"] = {"utterances": items[2:], "time_windows": [window(2, 5, 4)]}
    current = option(("a", 3, 4), ("b", 3, 5))
    original = deepcopy((items, retrieval, current))
    assert propose(items, retrieval, current) == {"duration_ms": 5000, "ranges": [
        {"goal_id": "a", **span(1, 5)}, {"goal_id": "b", **span(2, 5)},
    ]}
    assert (items, retrieval, current) == original


def test_attribution_stops_at_a_changed_row_without_skipping_it(evidence):
    items, retrieval, _ = evidence
    changed = deepcopy(items)
    changed[2]["text"] = "Original ID but a different sentence."
    retrieval["b"] = {"utterances": changed, "time_windows": [window(0, 5, 4)]}
    current = option(("a", 3, 4), ("b", 3, 5))
    assert propose(items, retrieval, current) == {"duration_ms": 5000, "ranges": [
        {"goal_id": "a", **span(1, 5)}, {"goal_id": "b", **span(3, 5)},
    ]}


def test_adjacent_or_disjoint_components_do_not_share_attribution(evidence):
    items, retrieval, _ = evidence
    retrieval["b"] = {"utterances": items, "time_windows": [window(0, 5, 5)]}
    for start in (4, 5):
        current = option(("a", 3, 4), ("b", start, 5))
        assert propose(items, retrieval, current)["ranges"] == [
            {"goal_id": "a", **span(1, 3)}, {"goal_id": "b", **span(start, 5)},
        ]


def test_expanded_attribution_is_rejected_if_exact_duration_is_not_unchanged(evidence):
    items, retrieval, _ = evidence
    retrieval["b"] = {"utterances": items[2:], "time_windows": [window(2, 5, 4)]}
    current = option(("a", 3, 4), ("b", 3, 5))

    def check(parts):
        actual = _rough_cut_union_duration(items, parts)
        return actual + 1 if parts == [(1, 5), (2, 5)] else actual

    assert propose(items, retrieval, current, union_duration=check) == {"duration_ms": 5000, "ranges": [
        {"goal_id": "a", **span(1, 3)}, {"goal_id": "b", **span(3, 5)},
    ]}


def test_attribution_has_a_sixteen_cue_bound_per_side():
    items = rows(["Early rule."] * 50)
    items[18]["text"] = "Original result."
    retrieval = {"a": {"utterances": items, "time_windows": [window(0, 49, 1)]},
                 "b": {"utterances": items, "time_windows": [window(0, 49, 49)]}}
    current = option(("a", 17, 18), ("b", 18, 49))
    assert propose(items, retrieval, current, maximum=50_000) == {"duration_ms": 49000, "ranges": [
        {"goal_id": "a", **span(1, 34)}, {"goal_id": "b", **span(2, 49)},
    ]}
