"""A user-supplied source range can locate a shot whose details are absent from the transcript."""

import hashlib
import json

import httpx
import pytest
from livecut.intent import VISUAL_ROUGH_CUT_POLICY, build_clip_plan
from livecut.intent_visual_windows import append_focus_candidates
from livecut.rough_cut_visual import build_visual_tool
from test_intent import arguments, output, raw
from test_rough_cut_visual_purpose import purpose_source  # noqa: F401


def cue(number, start, end, text="The presenter advances to the next item."):
    return {"utterance_id": f"line-{number}", "start_ms": start, "end_ms": end,
            "text": text, "source_chunk_id": "audio-0"}


def test_focus_options_are_disjoint_bounded_and_do_not_replace_retrieval_candidates():
    cues = [cue(i, i * 5000, (i + 1) * 5000) for i in range(28)]
    goals = [{"goal_id": "found"}, {"goal_id": "missed"}]
    candidates = {"v001": {"goal_id": "found", "start_ms": 2000, "end_ms": 5000}}
    result = append_focus_candidates(candidates, goals, cues, (10_000, 90_000), 140_000, 8000)
    assert result["v001"] is candidates["v001"]
    assert len(result) == 4
    previous_end = 10_000
    for option in list(result.values())[1:]:
        start, end = option["start_ms"], option["end_ms"]
        assert previous_end <= start < end <= 90_000 and end - start == 5000
        assert option["goal_id"] == "missed" and option["from_user_time_range"] is True
        assert option["utterances"] == [cues[start // 5000]]
        previous_end = end
    for invalid_focus in (None, (0, 120_001), (120_000, 141_000)):
        assert append_focus_candidates(candidates, goals, cues, invalid_focus, 140_000, None) == candidates
    assert append_focus_candidates(candidates, goals, [], (30_000, 32_000), 140_000, None) == candidates


@pytest.mark.parametrize("version,verdict", [(6, None), (7, None), (7, "SUPPORTED"), (7, "MISMATCH")])
def test_unmentioned_picture_can_be_checked_once_without_inventing_speech(tmp_path, request, version, verdict):
    # The only lexical hit is far from the supplied range; the in-range captions do not name the visible detail.
    cues = [cue(i, i * 1000, (i + 1) * 1000, "A color chart is mentioned here." if i == 0 else "Next topic follows.")
            for i in range(28)] + [cue(28, 35_000, 40_000), cue(29, 40_000, 45_000)]
    task = "保留屏幕上出现颜色图的一小段，不超过10秒。\n画面核验范围：00:00:34 到 00:00:46"
    question = "Does the screen show a color chart?"
    source = request.getfixturevalue("purpose_source")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    text_calls, image_calls = [], []

    def planner(request):
        messages = json.loads(request.content)["input"]["messages"]
        payload = json.loads(messages[1]["content"])
        text_calls.append(payload)
        if len(text_calls) == 1:
            return httpx.Response(200, json=raw({"goals": [{"goal_id": "chart", "description": "颜色图演示",
                "queries": ["color chart"]}], "constraints": {
                    "exclude": [], "keep_explanation_complete": False, "max_duration_ms": 10_000}}))
        assert all(line["start_ms"] < 34_000 for line in payload["retrieval"]["chart"]["utterances"])
        draft = output("chart", [], [], status="NOT_FOUND", reason="原句无法确认指定时段是否显示该图。")
        reply = {"outputs": [draft]}
        if version == 6:
            assert payload["visual_candidates"] == []
        else:
            candidate, = payload["visual_candidates"]
            assert candidate["from_user_time_range"] is True
            assert (candidate["start_ms"], candidate["end_ms"]) == (35_000, 45_000)
            if verdict:
                reply["visual_check"] = {"goal_id": "chart", "candidate_id": candidate["candidate_id"],
                                         "question": question, "purpose": "SELECT_INTERVAL"}
        return httpx.Response(200, json=raw(reply))

    def vision(request):
        assert not image_calls
        image_calls.append(json.loads(request.content))
        return httpx.Response(200, json=raw({"status": verdict, "summary": "针对真实取帧的合成测试响应。",
                                            "frame_ids": ["f0001", "f0002"]})["output"])

    def no_comparison(*_args):
        pytest.fail("The planner did not request two candidates")

    with (httpx.Client(transport=httpx.MockTransport(planner)) as text_client,
          httpx.Client(transport=httpx.MockTransport(vision)) as vision_client):
        tool = build_visual_tool(source=source, output_dir=tmp_path, source_hash=source_hash,
            duration_ms=50_000, client=vision_client, model="synthetic-vlm", api_key="synthetic",
            base_url="https://vision.invalid/v1", scout=lambda *_args: None)
        options = arguments(tmp_path, utterances=cues, duration_ms=50_000, instruction=task, source_hash=source_hash,
            max_calls=3, client=text_client, output_policy=VISUAL_ROUGH_CUT_POLICY, visual_guidance_version=version,
            visual_tool=tool, visual_comparison_tool=no_comparison)
        plan = build_clip_plan(**options)
        assert build_clip_plan(**options) == plan

    observation = plan["provenance"]["visual_review"]
    result, = plan["outputs"]
    assert len(text_calls) == 2 and len(image_calls) == int(verdict is not None)
    assert result["enabled"] is False and result["evidence_utterance_ids"] == []
    assert observation["status"] == (verdict or "SKIPPED")
    if verdict:
        assert result["status"] == "NEEDS_REVIEW"
        assert all(35_000 <= frame["timestamp_ms"] < 45_000 for frame in observation["frames"])
        assert len(observation["frames"]) == 2
    if verdict == "SUPPORTED":
        part, = result["parts"]
        assert (part["start_ms"], part["end_ms"]) == (35_000, 45_000)
    else:
        assert result["parts"] == []
