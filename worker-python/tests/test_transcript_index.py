"""Protocol 38 builds local navigation. Protocol 37 edits from the full source."""

import copy
import hashlib
import json
import threading

import httpx
import pytest
from livecut.clip_rough_cut_protocol import rough_cut_options
from livecut.contracts import ContractValidationError
from livecut.intent import ROUGH_CUT_POLICY, _rough_cut_topics, build_clip_plan
from livecut.rough_cut_compaction import compact_cited_intervals, trim_blanket_citations
from livecut.topic_contracts import validate_topic_result
from livecut.transcript_index import STRATEGY, build_transcript_index, index_segments
from livecut.worker import AnalysisStageExecutor, Lease, LeaseGuard, StageContext, WorkerError
from test_intent import arguments, output, raw, run
from test_rough_cut import phase_payload
from test_rough_cut_coverage import cues, spans
from test_worker import claim

CONFIG = {"analysis_mode": "topics", "max_text_calls": 0, "asr_model": "test",
          "visual_provider": "none", "topic_strategy": STRATEGY}


def index(items):
    return build_transcript_index(items, items[-1]["end_ms"], job_id="job-1", video_id="video-1",
                                  generation=1, asr_model_id="test")


def test_index_covers_every_cue_once_without_inventing_a_chapter_or_call():
    lines = ["First thought.\nSecond sentence", "中文讲解", "😃", " " + "长" * 1300, "Pricing", "Repeated"]
    timeline = cues(*(lines * 404))
    for i, row in enumerate(timeline):
        offset = i * 2425 + (960_000 if i >= 1020 else 0)
        row["start_ms"] += offset
        row["end_ms"] += offset
    before = copy.deepcopy(timeline)
    result = index(timeline)
    assert result == index(timeline) and before == timeline
    assert result["data_kind"] == "transcript_index" and not result["frames"]
    assert set(result["provenance"]) == {"asr_model_id", "config_hash"}
    sections = result["segments"]
    assert 1 < len(sections) <= 48
    assert [uid for s in sections for uid in s["audio_evidence_utterance_ids"]] == [u["utterance_id"] for u in timeline]
    assert sections[0]["start_ms"] == 0 and sections[-1]["end_ms"] == timeline[-1]["end_ms"]
    hints = [{k: v for k, v in s.items() if k not in {"keywords", "audio_evidence_utterance_ids"}} for s in sections]
    assert _rough_cut_topics(hints, timeline) == hints
    assert index_segments([]) == []


@pytest.mark.parametrize("bad", [{"data_kind": "model_result"}, {"pipeline_version": "topics-text-v1"},
                                 {"provenance": {"asr_model_id": "test", "text_model_id": "made-up",
                                                 "prompt_version": "v1", "config_hash": "a" * 64}}])
def test_index_cannot_masquerade_as_model_chapters(bad):
    result = index(cues("a"))
    with pytest.raises(ContractValidationError):
        validate_topic_result({**result, **bad})


@pytest.mark.parametrize("stage,protocol,change", [
    ("SEGMENT", 1, {}), ("TIMELINE", 34, {}), ("ASR", 38, {}), ("SEGMENT", 38, {"visual_provider": "ocr"}),
    ("SEGMENT", 38, {"max_text_calls": 1}), ("TIMELINE", 38, {"max_text_calls": False}),
    ("SEGMENT", 38, {"topic_strategy": None}), ("SEGMENT", 38, {"analysis_mode": "commerce"}),
    ("SEGMENT", 38, {"topic_strategy": "other"}), ("SEGMENT", 38, {"agent_turn": {}}),
])
def test_reject_foreign_leases(stage, protocol, change):
    opts = {"required_worker_protocol": protocol} if protocol != 1 else {}
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type=stage, config={**CONFIG, **change}, **opts))


def test_index_stage_needs_no_text_transport_and_timeline_is_exact(tmp_path, monkeypatch):
    source = tmp_path / "videos/video.mp4"
    source.parent.mkdir()
    source.write_bytes(b"source")
    files = {"MEDIA": tmp_path / "media.json", "ASR": tmp_path / "transcript.json"}
    files["ASR"].write_text(json.dumps(cues("Start.", "Finish.")), encoding="utf-8")
    files["MEDIA"].write_text('{"duration_ms":2000}', encoding="utf-8")
    for stage in ("SEGMENT", "TIMELINE"):
        lease = Lease.parse(claim(stage_type=stage, config=CONFIG, required_worker_protocol=38,
                                 source_hash=hashlib.sha256(source.read_bytes()).hexdigest()))
        path = tmp_path / stage
        path.mkdir()
        ctx = StageContext(lease, tmp_path, path, LeaseGuard(lease, threading.Event()))
        monkeypatch.setattr(ctx, "predecessor", lambda key, kind: files[key])
        manifest = AnalysisStageExecutor()(ctx)
        files[stage] = path / "analysis-result.json"
        assert [a["kind"] for a in manifest["artifacts"]] == ["analysis_result"]
        assert json.loads(files[stage].read_bytes())["data_kind"] == "transcript_index"
    assert files["SEGMENT"].read_bytes() == files["TIMELINE"].read_bytes()


def test_indexed_two_call_limit_keeps_all_citations_as_review_only_on_overrun(tmp_path):
    items = cues("Condition.", "Background.", "Example.", "Unrelated.", "Method.", "Filler.", "Result.", *(["More."] * 20))
    args = dict(utterances=items, duration_ms=27000, instruction="剪条件示例和方法结果，不超过 4 秒。",
                output_policy=ROUGH_CUT_POLICY, max_calls=2, **rough_cut_options(37))
    goals = {"type": "json_object", "goals": [
        {"goal_id": "cause", "description": "Condition", "queries": ["condition"]},
        {"goal_id": "solution", "description": "Method", "queries": ["method"]}],
        "constraints": {"keep_explanation_complete": True, "exclude": []}}
    reply = {"type": "json_object", "outputs": [
        output("cause", [("u1", "u3")], ["u1", "u3"], excluded=[{"utterance_id": "u4", "reason": "off topic"}]),
        output("solution", [("u5", "u7")], ["u5", "u7"])]}
    plan, calls = run(tmp_path, [goals, reply], again=True, **args)
    assert len(calls) == 2 and plan["provenance"]["prompt_version"] == "rough-cut-clips-v6"
    row, = plan["outputs"]
    assert not row["enabled"] and row["status"] == "NEEDS_REVIEW"
    assert spans(row) == [(0, 1000), (2000, 3000), (4000, 5000), (6000, 7000)]
    assert row["evidence_utterance_ids"] == ["u1", "u3", "u5", "u7"]
    assert row["excluded"] == reply["outputs"][0]["excluded"] and "缩短" in row["reason"]


def test_confirmed_range_echo_does_not_burn_a_third_call_on_the_sample(tmp_path):
    items = cues("Introduction.", "Stale cache.", "Refresh in the background.",
                 "Reuse only on a schema match.", "On a mismatch fetch a fresh value.")
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(200, json=raw({
                "goals": [{"goal_id": "cache", "description": "schema match", "queries": ["schema match"]}],
                "constraints": {"keep_explanation_complete": True, "exclude": []}}))
        offer = phase_payload(calls[1])["duration_budget"]["compact_combinations"][0]
        part, = offer["ranges"]
        start, end = part["start_utterance_id"], part["end_utterance_id"]
        return httpx.Response(200, json=raw({"combination_id": offer["combination_id"],
                                             "outputs": [output("cache", [(start, end)], [start])]}))

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        args = arguments(tmp_path, client=client, utterances=items, duration_ms=5000,
                         instruction="解释 schema match，最多 3 秒。", output_policy=ROUGH_CUT_POLICY,
                         max_calls=2, **rough_cut_options(37))
        plan = build_clip_plan(**args)
        assert build_clip_plan(**args) == plan
    assert len(calls) == 2
    row, = plan["outputs"]
    assert row["status"] == "FOUND" and not row["enabled"]
    assert len(row["parts"]) == 1 and row["parts"][0]["end_ms"] - row["parts"][0]["start_ms"] <= 3000


def test_compaction_never_joins_outside_accepted_ranges_or_exceeds_the_part_limit():
    items = cues(*["One."] * 31)
    order = {row["utterance_id"]: i for i, row in enumerate(items)}
    row = output("goal", [("u1", "u31")], [f"u{i}" for i in range(1, 32, 2)])
    assert compact_cited_intervals(row, items, order, 15_000) is None
    assert compact_cited_intervals(row, items, order, 16_000) is None
    cut = output("goal", [("u1", "u2"), ("u4", "u5")], ["u1", "u4"])
    assert compact_cited_intervals(cut, items, order, 6000) == [(0, 0), (3, 3)]


def test_overlong_blanket_response_keeps_both_topics_with_explicit_review_and_replay(tmp_path):
    items = cues("Choose the setting.", "It is here.", "Ad break.", "Now show", "the result.", "Thanks!", *(["Other."] * 20))
    goals = {"goals": [
        {"goal_id": "setup", "description": "setting", "queries": ["setting"]},
        {"goal_id": "test", "description": "result", "queries": ["result"]}],
        "constraints": {"keep_explanation_complete": True, "exclude": []}}
    reply = {"outputs": [
        output("setup", [("u1", "u2")], ["u1", "u2"], excluded=[{"utterance_id": "u3", "reason": "ad"}]),
        output("test", [("u4", "u6")], ["u4", "u5", "u6"])]}
    plan, calls = run(tmp_path, [goals, reply], again=True, utterances=items, duration_ms=26000,
                      instruction="Keep the setting and result in at most 3 seconds.",
                      output_policy=ROUGH_CUT_POLICY, max_calls=2, **rough_cut_options(37))
    row, = plan["outputs"]
    assert len(calls) == 2 and not row["enabled"] and row["status"] == "NEEDS_REVIEW"
    assert spans(row) == [(0, 1000), (3000, 5000)]
    assert row["evidence_utterance_ids"] == ["u1", "u4", "u5"]
    assert "去掉 2 条" in row["reason"] and "直接说明" not in row["reason"]
    assert row["excluded"] == reply["outputs"][0]["excluded"]


@pytest.mark.parametrize("tail", ["Only for students.", "价格是 20 元。", "必须先开通。", "no punctuation"])
def test_blanket_trim_does_not_erase_conditions_or_invent_interior_cuts(tail):
    items = cues("Setting.", tail)
    order = {"u1": 0, "u2": 1}
    row = output("g", [("u1", "u2")], ["u1", "u2"])
    goal = {"description": "Setting", "queries": ["setting"]}
    assert trim_blanket_citations([row], [goal], items, order, 1000, set()) is None


def test_blanket_trim_never_reassigns_or_discards_specific_anchors():
    items = cues("Setting.", "Result.")
    order = {"u1": 0, "u2": 1}
    goal = {"description": "Setting", "queries": ["setting"]}
    row = output("g", [("u1", "u2")], ["u1", "u2"])
    assert trim_blanket_citations([row], [goal], items, order, 1000, {"u2"}) is None
    assert trim_blanket_citations([row, row], [goal, goal], items, order, 1000, set()) is None
    row["evidence_utterance_ids"] = ["u1"]
    assert trim_blanket_citations([row], [goal], items, order, 1000, set()) is None
