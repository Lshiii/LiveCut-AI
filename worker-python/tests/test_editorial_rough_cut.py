"""Duration and coverage are checked on the exact clips, including replay."""
from copy import deepcopy

import pytest
from livecut.clip_rough_cut_protocol import rough_cut_options
from livecut.intent import ROUGH_CUT_POLICY, _goals, _InvalidOutput
from livecut.rough_cut_compaction import editorial_intervals
from test_intent import output, raw, run
from test_rough_cut_coverage import cues, spans


def goals_with(ids):
    return raw({"goals": [{"goal_id": "demo", "description": "Example", "section_ids": ids,
                           "queries": ["alpha", "beta", "gamma", "delta"]}],
                "constraints": {"keep_explanation_complete": True, "exclude": []}})


def hints(ids):
    return _goals(goals_with(ids), overview_ids=frozenset("abcd"), normalize_hints=True,
                  normalize_query_list=True)["goals"][0]


def test_bound_only_valid_navigation_hints_and_leave_an_unchanged_replay_contract():
    ids = ["b", "a", "a", "d", "c"]
    goal = hints(ids)
    assert goal["section_ids"] == ["b", "a", "d"]
    assert goal["queries"] == ["alpha", "beta", "gamma"]
    with pytest.raises(_InvalidOutput, match="ROUGH_CUT_SECTION_IDS"):
        _goals(goals_with(ids), overview_ids=frozenset("abcd"), normalize_query_list=True)


@pytest.mark.parametrize("extra", [["foreign"], [None], [[]], [{}], ["a"] * 4])
def test_invalid_extra_id_still_requires_correction(extra):
    with pytest.raises(_InvalidOutput, match="ROUGH_CUT_SECTION_IDS"):
        hints(["a", "b", "c", *extra])


def test_overrun_preserves_both_topics_only_as_a_reviewable_draft(tmp_path):
    items = cues("Select the topic.", "It is for members only.", "Use the example.",
                 "Choose a font.", "Check the figures.", "Thanks.", "Ad break.",
                 "Record audio.", "Use a microphone.", "Speak clearly.", "Review the audio.", "Bye.",
                 *(["Other."] * 18))
    goals = {"goals": [{"goal_id": "setup", "description": "Topic", "queries": ["topic"]},
                       {"goal_id": "record", "description": "Audio", "queries": ["audio"]}],
             "constraints": {"keep_explanation_complete": True, "exclude": []}}
    reply = {"outputs": [
        output("setup", [("u1", "u6")], ["u1", "u3", "u4", "u5", "u6"],
               excluded=[{"utterance_id": "u7", "reason": "ad"}]),
        output("record", [("u8", "u12")], ["u8", "u9", "u10", "u11", "u12"])]}
    plan, calls = run(tmp_path, [goals, reply], again=True, utterances=items, duration_ms=30000,
                      instruction="剪成一条 9 秒的教程，展示 topic 和 audio。",
                      output_policy=ROUGH_CUT_POLICY, max_calls=2, **rough_cut_options(39))
    assert len(calls) == 2 and plan["provenance"]["prompt_version"] == "rough-cut-clips-v7"
    assert plan["constraints"]["max_duration_ms"] == 9000
    row, = plan["outputs"]
    assert not row["enabled"] and row["status"] == "NEEDS_REVIEW"
    assert spans(row) == [(0, 5000), (7000, 11000)]
    assert row["excluded"] == reply["outputs"][0]["excluded"]
    assert row["evidence_utterance_ids"] == ["u1", "u3", "u4", "u5", "u8", "u9", "u10", "u11"]
    assert "去掉 2 条" in row["reason"]


def reduce_selection(lines, limit, citations, protected=()):
    items = cues(*lines)
    order = {u["utterance_id"]: i for i, u in enumerate(items)}
    row = output("demo", [("u1", f"u{len(lines)}")], citations)
    goal = {"goal_id": "demo", "description": "Setup", "queries": ["setup"]}
    original = deepcopy(row)
    result = editorial_intervals(row, [row], [goal], items, order, limit, protected)
    assert row == original
    return result


@pytest.mark.parametrize("detail", [
    "You cannot start.", "Only for members.", "不能同时使用。", "优惠上限两百元。", "选 3 个。",
    "You need three tools.", "新客才可以领取。", "Before opening the valve.", "If it is open.",
])
def test_uncited_conditions_are_not_treated_as_optional_padding(detail):
    assert reduce_selection(["Setup.", detail, "Result."], 2000, ["u1", "u3"]) is None


def test_guard_applies_to_whole_sentence_and_answer():
    assert reduce_selection(["Setup.", "If the light", "is green.", "Start."], 3000, ["u1", "u4"]) is None
    assert reduce_selection(["Setup.", "Where?", "Inside.", "Done."], 3000, ["u1", "u4"]) is None
    assert reduce_selection(["Setup.", "Next.", "Done."], 2000, ["u1", "u3"]) == [(0, 0), (2, 2)]


def test_never_drop_a_sparse_citation_or_repair_anchor_or_last_mention():
    lines = ["Setup.", "Only here.", "Two items.", "After payment.", "Thanks."]
    ids = ["u1", "u2", "u3", "u4", "u5"]
    assert reduce_selection(lines, 4000, ids) == [(0, 3)]
    assert reduce_selection(lines, 4000, ids, {"u5"}) is None
    assert reduce_selection(lines, 4000, ["u1", "u3", "u5"]) is None
    assert reduce_selection(lines, 3000, ids) is None
    assert reduce_selection(lines, 4000, ids, {"foreign"}) is None
    assert reduce_selection(lines, 4000, ids, {"u1", "u5"}) is None


def test_enforce_30_percent_and_preserve_selection_bounds():
    lines = ["Setup.", "Extra.", "Extra.", "Extra.", "Extra."]
    ids = ["u1", "u2", "u3", "u4", "u5"]
    assert reduce_selection(lines, 3000, ids) is None
    assert reduce_selection(lines, 4000, ids) == [(0, 3)]
