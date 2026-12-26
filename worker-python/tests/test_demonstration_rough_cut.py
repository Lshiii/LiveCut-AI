"""A timed example must include the observed result, not just the setup."""

import json
from copy import deepcopy

import pytest
from livecut.clip_rough_cut_protocol import rough_cut_options
from livecut.intent import ROUGH_CUT_POLICY
from livecut.rough_cut_demonstration import demonstration_option, demonstration_recovery
from livecut.rough_cut_options import expand_rough_cut_option
from livecut.segmentation import SegmentationError
from test_intent import output, run
from test_rough_cut_coverage import cues, spans

LINES = [
    "Let's begin with a quick example.",
    "The tool supports many layouts.",
    "If the cache is under 8 items,",
    "it uses the small layout.",
    "If the cache has 8 or more items,",
    "it uses the large layout.",
    "So now let's take a look at what\nhappens when I open it.",
    "I'll open the inspector.",
    "And here's the cache.",
    "We have 8 items.",
    "The large layout appears.",
    "The small layout is gone.",
]
GOAL = {"goal_id": "cache", "description": "Cache layout", "queries": ["cache", "layout"]}
DEMAND = {"goals": [GOAL], "constraints": {"keep_explanation_complete": True, "exclude": []}}
BRIEF = "Show the cache layout rule and result in under 8 seconds."


def example(lines=LINES):
    items = cues(*lines)
    order = {row["utterance_id"]: i for i, row in enumerate(items)}
    row = output("cache", [("u1", "u12")], list(order))
    retrieval = {"cache": {"utterances": items, "time_windows": [{
        "start_utterance_id": "u1", "end_utterance_id": "u12", "anchor_utterance_id": "u5"
    }]}}
    return items, order, row, retrieval


def option_and_recovery(brief=BRIEF, lines=LINES, limit=8000, protected=(), goal=GOAL):
    items, order, row, retrieval = example(lines)
    original = deepcopy((row, items))
    candidate = demonstration_option(brief, [goal], retrieval, items, order, limit, set())
    rescued = demonstration_recovery(brief, [row], [goal], items, order, limit, protected)
    assert (row, items) == original
    return candidate, rescued


def test_recovery_only_for_verbatim_overrun_with_result_and_all_conditions():
    option, result = option_and_recovery()
    assert option["duration_ms"] == 8000 and len(option["ranges"]) == 2
    assert result == [(2, 5), (8, 11)]
    assert not option_and_recovery(limit=7999)[1]
    assert not option_and_recovery(protected={"u7"})[1]
    assert not option_and_recovery(goal={**GOAL, "queries": ["inspector", "cache"]})[1]
    items, order, row, retrieval = example()
    row["evidence_utterance_ids"].remove("u2")
    assert not demonstration_recovery(BRIEF, [row], [GOAL], items, order, 8000, set())
    assert not demonstration_option(BRIEF, [GOAL], retrieval, items, order, 8000, {"u8"})
    retrieval["cache"]["utterances"] = items[1:]
    assert not demonstration_option(BRIEF, [GOAL], retrieval, items, order, 8000, set())


@pytest.mark.parametrize("aside", [
    "I'll open it only if a flag is true.", "I'll open it after using the coupon.",
    "I'll open the source, but the new window cannot be closed.",
    "I'll open it without updating the record.", "I'll open it at 55%.",
    "Does the setting matter?", "I'll open it unless the key is missing.",
])
def test_the_aside_cannot_discard_a_condition_or_question(aside):
    modified = [*LINES]
    modified[7] = aside
    _, recovery = option_and_recovery(lines=modified)
    assert not recovery


@pytest.mark.parametrize("brief", [
    "Summarize the cache.", "Show how to open the inspector.",
    "Show each step by step.", "保留操作步骤，展示效果。", "完整演示打开面板的过程。",
])
def test_no_automatic_navigation_edit_when_the_brief_needs_it(brief):
    assert option_and_recovery(brief=brief) == (None, None)


def test_pair_is_source_checked_and_exactly_repeated_ranges_are_allowed():
    items, order, row, _ = example()
    candidate, _ = option_and_recovery()
    raw = {"combination_id": "offered", "outputs": [row]}
    del row["parts"]
    row["evidence_utterance_ids"] = ["u5", "u10"]
    args = (raw, {"offered": candidate}, [GOAL], {"cache": set(order)}, items, order)
    with pytest.raises(SegmentationError):
        expand_rough_cut_option(*args)
    parts = expand_rough_cut_option(*args, allow_pair=True)[0]["parts"]
    assert len(parts) == 2
    row["parts"] = parts
    assert expand_rough_cut_option(*args, allow_exact_echo=True, allow_pair=True)[0]["parts"] == parts
    row["parts"] = parts[:1]
    with pytest.raises(SegmentationError):
        expand_rough_cut_option(*args, allow_exact_echo=True, allow_pair=True)
    del row["parts"]
    row["evidence_utterance_ids"] = ["u5", "u6"]
    with pytest.raises(SegmentationError):
        expand_rough_cut_option(*args, allow_pair=True)
    row["evidence_utterance_ids"] = ["u5", "u10"]
    args[3]["cache"].remove("u9")
    with pytest.raises(SegmentationError):
        expand_rough_cut_option(*args, allow_pair=True)
    args[3]["cache"].add("u9")
    candidate["ranges"].reverse()
    with pytest.raises(SegmentationError):
        expand_rough_cut_option(*args, allow_pair=True)


def test_full_planner_recovers_with_two_calls_without_approving_the_new_cut(tmp_path):
    items, _, row, _ = example()
    plan, calls = run(tmp_path, [DEMAND, {"outputs": [row]}], again=True, utterances=items,
                      duration_ms=12000, instruction=BRIEF, output_policy=ROUGH_CUT_POLICY,
                      max_calls=2, **rough_cut_options(40))
    assert len(calls) == 2 and plan["provenance"]["prompt_version"] == "rough-cut-clips-v8"
    visible = json.loads((tmp_path / "retrieval-trace.json").read_bytes())["goals"]["cache"]
    assert visible["utterances"] == items and not visible["context_truncated"]
    picked, = plan["outputs"]
    assert not picked["enabled"] and picked["status"] == "NEEDS_REVIEW"
    assert spans(picked) == [(2000, 6000), (8000, 12000)]
    assert picked["evidence_utterance_ids"] == ["u3", "u4", "u5", "u6", "u9", "u10", "u11", "u12"]
    assert "讲解和演示" in picked["reason"]


def paired_goals():
    descriptions = ["Explain both cache layout rules", "Show the cache layout result"]
    return [dict(GOAL, description=text, section_ids=["part1"], goal_id=gid)
            for gid, text in zip(("why", "demo"), descriptions, strict=True)]


def two_goals(intro="If the cache layout is different, we adapt it.", changed=None, protect=(), join=9):
    lines = [intro, "We can style the cache in one way.",
             "If the cache layout is under 8 items,",
             "it uses a small layout.",
             "If the cache layout has 9 items,",
             "it uses a large layout.", *LINES[6:10], "The large layout appears,", "and the small layout is gone."]
    if changed:
        lines[1] = changed
    items, order, _, retrieval = example(lines)
    goals = paired_goals()
    brief = "Explain the cache layout with 8 and 9 items, then show the result in 8 seconds."
    # One hit contains both passages. The demonstration search missed the second.
    sources = {"why": retrieval["cache"], "demo": {"utterances": items[:2], "time_windows": []}}
    candidate = demonstration_option(brief, goals, sources, items, order, 8000, set())
    assert candidate and [r["goal_id"] for r in candidate["ranges"]] == ["why", "demo"]
    rows = [output("why", [("u1", "u6")], ["u1", "u2", "u3", "u4", "u5", "u6"]),
            output("demo", [(f"u{join}", "u12")], ["u10", "u12"])]
    return demonstration_recovery(brief, rows, goals, items, order, 8000, protect, candidate)


def test_goals_can_share_visible_text_but_must_retain_both_choices_and_the_original_demo():
    assert two_goals() == [(2, 5), (8, 11)]
    assert two_goals(protect={"u2"}) is None
    assert two_goals(join=10) is None


def test_when_in_query_is_not_a_lost_threshold_in_a_checked_transition():
    goal = {**GOAL, "queries": ["show when cache layout changes"]}
    option, spans = option_and_recovery(goal=goal)
    assert option["duration_ms"] == 8000
    assert spans == [(2, 5), (8, 11)]
    assert option_and_recovery(goal={**GOAL, "queries": ["when cache inspector opens"]}) == (None, None)
    unsafe = [*LINES[:6], "Now let's see what happens when I open it if paid.", *LINES[7:]]
    candidate, recovery = option_and_recovery(goal=goal, lines=unsafe)
    # Removing a later inspector-only cue is fine. The condition must survive.
    assert candidate["ranges"][0]["end_utterance_id"] == "u7"
    assert recovery is None


@pytest.mark.parametrize("detail", [
    "If the cache layout is paid, it changes.",
    "If the cache layout is different for members, we adapt it.",
    "If the cache layout is different, only click after login.",
    "If the cache layout is different, provide two keys.",
    "If the cache layout is different, set 5 permissions.",
    "If the cache layout is different, don't replace it.",
    "如果是会员，使用不同规则。", "新客需领券后才生效。", "先登录再使用。", "满减另计。", "内部用户除外。",
])
def test_two_goals_never_shorten_an_introduction_with_additional_conditions(detail):
    assert two_goals(intro=detail) is None


def test_chinese_result_can_be_separated_without_skipping_a_discount_condition():
    lines = [
        "来介绍一下缓存。", "先说一下背景。",
        "如果缓存少于八个项目，", "就采用小布局。", "如果缓存有九个项目，", "就采用大布局。",
        "现在我们打开检查工具。", "来看看效果。", "大家可以看到缓存。", "缓存有九个项目。",
        "大布局出现了。", "小布局消失了，这就是效果。",
    ]
    goal = {"goal_id": "cache", "description": "缓存布局", "queries": ["缓存", "布局"]}
    brief = "解释缓存布局的规则并展示效果，成片八秒内。"
    assert option_and_recovery(brief, lines=lines, goal=goal)[1] == [(2, 5), (8, 11)]
    lines[7] = "首次使用需要先领取优惠券。"
    assert not option_and_recovery(brief, lines=lines, goal=goal)[1]


def test_short_transcript_shortcut_never_expands_long_sources(tmp_path):
    items, _, _, _ = example()
    single = output("cache", [("u9", "u9")], ["u9"])
    run(tmp_path, [DEMAND, {"outputs": [single]}], utterances=items, duration_ms=360000,
        instruction="Show the cache layout result in under 40 seconds.",
        output_policy=ROUGH_CUT_POLICY, max_calls=2, **rough_cut_options(40))
    visible = json.loads((tmp_path / "retrieval-trace.json").read_bytes())["goals"]["cache"]
    assert len(visible["utterances"]) < len(items)
