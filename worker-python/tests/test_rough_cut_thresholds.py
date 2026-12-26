"""Review threshold omissions even if an edit claims all facts are present."""

from copy import deepcopy

import pytest
from livecut.rough_cut_thresholds import _numbers, _signals, paired_choices, review_thresholds
from test_rough_cut_coverage import cues


def spans(*ranges):
    return [{"goal_id": "rule", "start_utterance_id": f"u{a}", "end_utterance_id": f"u{b}"} for a, b in ranges]


def example():
    items = cues("A recap.", "If the minimum width", "is 700 pixels, use the broad style.",
                 "At a max width of 699 pixels use the narrow style.",
                 "Let's see the result.", "Here the page is above 700.", "Now it is below 700.")
    order = {row["utterance_id"]: i for i, row in enumerate(items)}
    return items, order


def test_reject_an_option_that_only_mentions_the_number_in_a_later_demo():
    items, order = example()
    brief = "保留 700 和 699 两个条件，展示页面变化，不超过 55 秒。"
    pair = {"ranges": spans((2, 4), (6, 7))}
    isolated = {"ranges": spans((1, 1))}
    missed = {"ranges": spans((4, 5), (6, 7))}
    whole = {"ranges": spans((1, 7))}
    assert paired_choices(brief, pair, [isolated, missed, whole], items, order) == [pair, whole]
    accepted = {"status": "FOUND", "parts": pair["ranges"]}
    assert review_thresholds(accepted, brief, pair, items, order) is accepted
    selection = {"status": "FOUND", "parts": missed["ranges"], "reason": "All thresholds included."}
    prev = deepcopy(selection)
    result = review_thresholds(selection, brief, pair, items, order)
    assert result["status"] == "NEEDS_REVIEW" and not result["enabled"]
    assert "700 下限" in result["reason"] and result["parts"] == selection["parts"]
    assert selection == prev
    assert review_thresholds(result, brief, pair, items, order) is result


@pytest.mark.parametrize("spoken,expected", [
    ("至少 19 元才包邮。", "lower"), ("最多19次", "upper"), ("19 元以上", "lower"),
    ("19 items or fewer.", "upper"), ("At most 19 users.", "upper"),
    ("A minimum of 19.", "lower"), ("With 19 or more.", "lower"),
    ("Use x <= 19.", "upper"), ("Costs 19.95", None), ("No 119.", None),
])
def test_matching_does_not_confuse_substrings_or_direction(spoken, expected):
    found = _signals({"19"}, spans((1, 1)), cues(spoken), {"u1": 0})
    assert found == ({("19", "number"), ("19", expected)} if expected else set())


def test_duplicate_explanations_are_not_an_example_of_the_effect():
    items, order = example()
    brief = "Explain the rule and show the result in 45 seconds."
    pair = {"ranges": spans((2, 4), (6, 7))}
    repeated = {"ranges": spans((1, 5), (1, 5))}
    whole = {"ranges": spans((2, 7))}
    assert paired_choices(brief, pair, [repeated, whole], items, order) == [pair, whole]
    output = {"status": "FOUND", "parts": spans((2, 5)), "enabled": False}
    reviewed = review_thresholds(output, brief, pair, items, order)
    assert reviewed["status"] == "NEEDS_REVIEW" and "演示" in reviewed["reason"]
    assert reviewed["parts"] == output["parts"]
    assert "讲解" in review_thresholds({**output, "parts": spans((6, 7))}, brief, pair, items, order)["reason"]


def test_skip_clock_and_duration_tokens():
    assert _numbers("Explain both conditions, 3 and 4, in under 35 seconds") == {"3", "4"}
    assert _numbers("剪辑条件，保留５０毫秒、６０秒和 99 元") == {"99"}
    assert _numbers("See the 25 slides") == set()
