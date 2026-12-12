"""Source-level guarantees for new rough cuts. No live provider or video required."""

import copy
import json

import httpx
import pytest
from livecut.clip_rough_cut_protocol import rough_cut_options
from livecut.intent import (
    ROUGH_CUT_POLICY,
    VISUAL_ROUGH_CUT_POLICY,
    build_clip_plan,
    validate_clip_plan,
)
from livecut.intent_visual_windows import append_focus_candidates, append_screen_candidates
from livecut.rough_cut_coverage import literal_exclusions, repair_citations
from livecut.segmentation import SegmentationError
from test_intent import arguments, output, raw, run
from test_rough_cut import demand, params, phase_payload, proposal
from test_rough_cut_screen_candidates import index_for, screen_row


def cues(*lines):
    return [{"utterance_id": f"u{i+1}", "start_ms": i * 1000, "end_ms": (i+1) * 1000,
             "text": text, "source_chunk_id": "test"} for i, text in enumerate(lines)]


SOURCE = cues("Sass defines the shared message style.", "Now a quick detour",
              "about Bootstrap.", "The success message inherits the style and turns green.")
GOAL = {"goals": [{"goal_id": "demo", "description": "Sass inheritance", "queries": ["Sass", "message"]}],
        "constraints": {"keep_explanation_complete": True, "exclude": []}}


def options(instruction, *, version=34):
    args = dict(utterances=SOURCE, duration_ms=4000, instruction=instruction)
    if version == 35:
        return dict(**args, output_policy=VISUAL_ROUGH_CUT_POLICY, visual_duration_phrases=True,
                    visual_guidance_version=7, max_calls=3,
                    visual_comparison_tool=lambda *a: pytest.fail("Unexpected visual call"))
    return dict(**args, output_policy=ROUGH_CUT_POLICY, max_calls=2, **rough_cut_options(version))


def selection(*evidence, shorter=None):
    choice = {"outputs": [output("demo", [("u1", "u4")], list(evidence))]}
    if shorter:
        choice["shorter_outputs"] = [output("demo", [("u1", shorter)], ["u1"])]
    return choice


def spans(row):
    return [(p["start_ms"], p["end_ms"]) for p in row["parts"]]


@pytest.mark.parametrize("version", [34, 35])
@pytest.mark.parametrize("limit", ["", " 整片不超过1分30秒。"])
def test_literal_negative_is_checked_even_when_model_ignores_it(tmp_path, version, limit):
    cfg = options("剪出 Sass 继承，不要 Bootstrap。" + limit, version=version)
    replies = [GOAL, selection("u1", "u4")]
    original = copy.deepcopy(replies)
    plan, calls = run(tmp_path, replies, again=True, **cfg)
    assert len(calls) == 2 and replies == original
    row, = plan["outputs"]
    assert row["status"] == "FOUND" and spans(row) == [(0, 1000), (3000, 4000)]
    assert row["evidence_utterance_ids"] == ["u1", "u4"]
    assert [entry["utterance_id"] for entry in row["excluded"]] == ["u2", "u3"]
    assert plan["constraints"].get("max_duration_ms") == (90_000 if limit else None)
    if version == 35:
        candidates = phase_payload(calls[1])["visual_candidates"]
        assert {c["start_utterance_id"] for c in candidates} == {"u1", "u4"}
        for candidate in candidates:
            assert candidate["end_ms"] <= 1000 or candidate["start_ms"] >= 3000
            if "parent_candidate_id" in candidate:
                assert candidate["parent_candidate_id"] in {c["candidate_id"] for c in candidates}
    validate_clip_plan(plan, SOURCE)
    row["parts"] = [{**row["parts"][0], "end_utterance_id": "u4", "end_ms": 4000}]
    row["excluded"] = []
    with pytest.raises(SegmentationError, match="ROUGH_CUT_EXCLUSION_CONFLICT"):
        validate_clip_plan(plan, SOURCE)
    validate_clip_plan(plan, SOURCE, allow_enabled=True)


@pytest.mark.parametrize(("version", "seconds", "evidence", "end", "found"), [
    (30, 4, ["u1", "u4"], 1000, True),  # Historical minimum-duration tie break.
    (34, 4, ["u1", "u4"], 4000, True),
    (34, 4, ["u1"], 4000, True),
    (34, 1, ["u1", "u4"], 1000, False),
    (34, 2, ["u1", "u2"], 2000, True),  # u2 is played even though not cited again.
    (35, 1, ["u1", "u4"], 1000, False),
])
def test_shorter_variant_must_actually_play_primary_citations(tmp_path, version, seconds, evidence, end, found):
    cfg = options(f"讲清楚 Sass 继承，整片不超过{seconds}秒。", version=version)
    reply = selection(*evidence, shorter="u2" if seconds == 2 else "u1")
    plan, calls = run(tmp_path, [GOAL, reply], again=True, **cfg)
    row, = plan["outputs"]
    assert len(calls) == 2 and spans(row) == [(0, end)]
    assert row["status"] == ("FOUND" if found else "NEEDS_REVIEW")
    if not found:
        assert "短版未保留" in row["reason"] and not row["enabled"]
    validate_clip_plan(plan, SOURCE)


def test_two_hour_source_shorten_shipping_without_dropping_price_conditions(tmp_path):
    cfg = params(max_calls=2, instruction="讲清玉米油价格和仓库发货，不超过40秒。", **rough_cut_options(34))
    reply = proposal()
    reply["shorter_outputs"] = [output("price", [("u685", "u685")], ["u685"]),
                                output("shipping", [("u360", "u360")], ["u360"])]
    plan, calls = run(tmp_path, [demand(), reply], again=True, **cfg)
    row, = plan["outputs"]
    assert len(calls) == 2 and row["status"] == "FOUND"
    assert spans(row) == [(3600000, 3610000), (6840000, 6870000)]
    assert row["evidence_utterance_ids"] == ["u360", "u684", "u685", "u686"]


@pytest.mark.parametrize("version", [34, 35])
@pytest.mark.parametrize("extra", [[], ["u4"]])
def test_excluded_evidence_is_flagged_and_never_reinstated(tmp_path, version, extra):
    cfg = options("Sass inheritance. Skip Bootstrap. Under 4 seconds.", version=version)
    plan, _ = run(tmp_path, [GOAL, selection("u1", "u3", *extra, shorter="u1")], **cfg)
    row, = plan["outputs"]
    assert spans(row) == [(0, 1000), (3000, 4000)]
    assert row["status"] == "NEEDS_REVIEW" and not row["enabled"]
    assert row["evidence_utterance_ids"] == ["u1", *extra]


def test_legacy_checkpoint_does_not_reinterpret_exclusions(tmp_path):
    text = "Sass inheritance. Skip Bootstrap."
    legacy, _ = run(tmp_path, [GOAL, selection("u1", "u4")], again=True, **options(text, version=30))
    assert spans(legacy["outputs"][0]) == [(0, 4000)]
    with pytest.raises(SegmentationError, match="different inputs"):
        run(tmp_path, [], **options(text))


@pytest.mark.parametrize(("brief", "blocked"), [
    ("讲清 “不要 Bootstrap” 是什么意思。", set()),
    ("为什么要跳过 Bootstrap？", set()),
    ("Skip Bootstrap?", set()),
    ("Include 'skip Bootstrap, remove Sass'.", set()),
    ("请跳过 Ｂｏｏｔｓｔｒａｐ，保留 Sass。", {"u2", "u3"}),
    ("Skip Bootstrap, Sass. Keep success.", {"u1", "u2", "u3"}),
    ("Skip detour about Bootstrap.", {"u2", "u3"}),
    ("Skip the Bootstrap section.", {"u2", "u3"}),
    ("跳过 Bootstrap 的部分。", {"u2", "u3"}),
    ("去掉 Bootstrap 和广告。", {"u2", "u3"}),
    ('Skip "Bootstrap" and "Sass".', {"u1", "u2", "u3"}),
    ('Skip "Bootstrap and Sass".', set()),
    ("Skip JavaScript, and Sass.", {"u1"}),
    ("Omit boot. Remove mess.", set()),
    ("不要删掉 Sass，不要超过四秒。", set()),
])
def test_literal_clause_and_word_boundaries(brief, blocked):
    assert literal_exclusions(brief, SOURCE) == blocked


def test_prices_and_unqualified_engagement_words():
    rows = cues("活动到手价 1154.90 元。", "原价 154.90 元。", "请关注缓存更新。", "现价 1154 元。")
    assert literal_exclusions("跳过 1,154.90，不要关注。", rows) == {"u1"}
    assert literal_exclusions("不要「关注」。", rows) == {"u3"}
    assert literal_exclusions("跳过 1154。", rows) == {"u4"}


def test_programming_terms_do_not_collide_with_similar_names():
    rows = cues("C++.", "C#.", "C.", "HTML media.", "@media.", "500mL.", "1500mL.")
    assert literal_exclusions('Keep C# and C. Skip "C++".', rows) == {"u1"}
    assert literal_exclusions("保留 media，跳过 @media。", rows) == {"u5"}
    assert literal_exclusions("跳过 500。", rows) == {"u6"}


@pytest.mark.parametrize("pos", [500, 1500, 2500, 3500])
def test_screen_and_focus_windows_never_cross_skipped_cues(pos):
    rows = cues("Sass.", "Sponsored.", "Message.", "Result.")
    opts = {"blocked": {"u2"}}
    goal = [{"goal_id": "demo", "queries": ["Sass"], "screen_queries": ["FOO"]}]
    index = index_for(screen_row(1, pos, pos // 100, "FOO"))
    screen = append_screen_candidates({}, goal, rows, index, None, 4000, None, **opts)
    if pos == 1500:
        assert not screen
    else:
        hit, = screen.values()
        assert hit["start_ms"] <= pos < hit["end_ms"]
        assert hit["end_ms"] <= 1000 or hit["start_ms"] >= 2000
    focus = append_focus_candidates({}, goal, rows, (0, 2000), 4000, None, **opts)
    assert focus["v001"]["utterances"] == rows[:1]


def test_only_a_source_subset_review_may_reconsider_blanket_citations():
    order = {f"u{i}": i for i in range(1, 5)}
    rows = selection("u1", "u2", "u3", "u4")["outputs"]
    assert repair_citations(rows, order, set(), source_trim=True) == {}
    for blocked, source_trim in (({"u2"}, True), (set(), False)):
        assert repair_citations(rows, order, blocked, source_trim=source_trim) == {"demo": list(order)}
    rows[0]["evidence_utterance_ids"] = ["u1", "u4"]
    assert repair_citations(rows, order, set(), source_trim=True) == {"demo": ["u1", "u4"]}


def test_phrase_split_at_artificial_group_boundary_but_not_after_pause():
    rows = cues("Other", "success", "message.")
    rows[0]["end_ms"] = 17000
    for row in rows[1:]:
        row["start_ms"] += 16000
        row["end_ms"] += 16000
    assert literal_exclusions("Skip success message.", rows) == {"u2", "u3"}
    rows[-1]["start_ms"] += 900
    assert not literal_exclusions("Skip success message.", rows)


@pytest.mark.parametrize("version", [34, 35])
def test_shorter_choice_can_rescue_too_many_splits_without_losing_evidence(tmp_path, version):
    cfg = options("Keep Sass. Skip sponsored. Keep under 60 seconds.", version=version)
    cfg.update(utterances=cues(*("Sass sponsored." if i % 2 else "Sass message." for i in range(25))),
               duration_ms=25000)
    reply = {"outputs": [output("demo", [("u1", "u25")], ["u1", "u3"])],
             "shorter_outputs": [output("demo", [("u1", "u3")], ["u1", "u3"])]}
    plan, calls = run(tmp_path, [GOAL, reply], again=True, **cfg)
    row, = plan["outputs"]
    assert len(calls) == 2 and row["status"] == "FOUND"
    assert spans(row) == [(0, 1000), (2000, 3000)] and len(row["excluded"]) == 12


@pytest.mark.parametrize("version", [34, 35])
def test_duration_repair_cannot_silently_drop_an_original_reference(tmp_path, version):
    cfg = options("Explain Sass inheritance. Keep under 2 seconds.", version=version)
    cfg["max_calls"] += 1
    calls = []

    def handler(request):
        payload = phase_payload(json.loads(request.content))
        calls.append(payload)
        if len(calls) < 3:
            reply = GOAL if len(calls) == 1 else selection("u1", "u4")
        else:
            assert len(calls) == 3
            if version == 34:
                option = payload["options"][0]
                uid = option["ranges"][0]["utterance_ids"][0]
                choice = output("demo", [], [uid])
                del choice["parts"]
                reply = {"combination_id": option["combination_id"], "outputs": [choice]}
            else:
                reply = {"outputs": [output("demo", [("u1", "u1")], ["u1"])]}
        return httpx.Response(200, json=raw(reply))

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        args = arguments(tmp_path, client=client, **cfg)
        plan = build_clip_plan(**args)
        assert build_clip_plan(**args) == plan
    row, = plan["outputs"]
    assert len(calls) == 3 and row["status"] == "NEEDS_REVIEW"
    assert "限时修订" in row["reason"] and not row["enabled"]
    validate_clip_plan(plan, SOURCE)


def test_direct_local_endpoints_use_the_same_subtraction(tmp_path, monkeypatch):
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "local-openai")
    local, = selection("u1", "u4")["outputs"]
    del local["excluded"], local["evidence_utterance_ids"]
    replies = [GOAL, {"outputs": [local]}]

    def handler(request):
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": json.dumps(replies.pop(0))}}]})

    with httpx.Client(transport=httpx.MockTransport(handler), trust_env=False) as client:
        plan = build_clip_plan(**arguments(tmp_path, client=client, base_url="http://127.0.0.1:18727/v1", api_key=None,
                                           local_prompt_profile="direct-local-v3", **options("Sass. Skip Bootstrap.")))
    assert not replies
    assert spans(plan["outputs"][0]) == [(0, 1000), (3000, 4000)]
