"""Screen text locates candidate frames independently of speech retrieval."""

import hashlib
import json

import httpx
import pytest
from livecut.intent import VISUAL_ROUGH_CUT_POLICY, _goals, build_clip_plan
from livecut.intent_visual_windows import append_screen_candidates, screen_queries
from livecut.rough_cut_visual import build_visual_tool
from livecut.segmentation import SegmentationError
from test_intent import arguments, output, raw
from test_rough_cut_visual_purpose import purpose_source  # noqa: F401


def cue(number, start, end, text="The presenter moves on."):
    return {"utterance_id": f"line-{number}", "start_ms": start, "end_ms": end,
            "text": text, "source_chunk_id": "audio-0"}


def screen_row(number, requested, pts, body):
    return {"ocr_frame_id": f"ocr_{number:06d}", "requested_ms": requested, "ocr_timestamp_ms": pts * 100,
            "source_pts": pts, "source_time_base": "1/10", "observed_text": body, "ocr_sha256": "a" * 64}


def index_for(*rows):
    return {"rows": list(rows), "index_hash": "b" * 64, "screen_source": {"text_frame_count": len(rows)}}


def test_v19_accepts_only_the_exact_observed_json_mode_marker():
    goal = {"goal_id": "label", "description": "Clip the label", "queries": ["example"]}
    accepted = {"goals": [goal], "constraints": {"exclude": [], "keep_explanation_complete": False}}
    decorated = accepted | {"type": "json_object"}
    assert _goals(raw(decorated), allow_screen_queries=True) == accepted
    with pytest.raises(SegmentationError, match="GOAL_STRUCTURE"):
        _goals(raw(decorated))
    for other in ({"type": "arbitrary"}, {"type": "json_object", "unexpected": "x"}):
        with pytest.raises(SegmentationError, match="GOAL_STRUCTURE"):
            _goals(raw(accepted | other), allow_screen_queries=True)


def test_ocr_uses_exact_time_window_and_source_cue_bounds():
    cues = [cue(i, i * 5000, (i + 1) * 5000) for i in range(30)]
    index = index_for(screen_row(1, 38_001, 381, "Callout META_MODE"),
                      screen_row(2, 40_000, 400, "Other label"),
                      screen_row(3, 51_000, 510, "Callout META_MODE"),
                      screen_row(4, 70_000, 700, "Callout META_MODE"))
    goals = [{"goal_id": "label", "queries": ["video explanation"], "screen_queries": ["META_MODE"]}]
    existing = {"v001": {"goal_id": "label"}}
    result = append_screen_candidates(existing, goals, cues, index, (35_000, 60_000), 150_000, 8000)
    assert result["v001"] is existing["v001"] and len(result) == 3
    left, right = result["v002"], result["v003"]
    assert (left["start_ms"], left["end_ms"]) == (35_000, 40_000)
    assert (right["start_ms"], right["end_ms"]) == (50_000, 55_000)
    assert left["screen_locator"]["requested_ms"] == 38_001
    assert left["screen_locator"]["source_pts"] == 381
    assert append_screen_candidates(existing, goals, cues, index, (38_100, 40_000), 150_000, None) == existing
    assert append_screen_candidates(existing, goals, [cue(1, 0, 150_000)], index, None, 150_000, None) == existing
    assert screen_queries(["x " * 9, 9, "META_MODE"]) == ["META_MODE"]


@pytest.mark.parametrize("version,decision", [(7, "skip"), (8, "skip"), (8, "SUPPORTED"), (8, "MISMATCH"), (8, "two_changes")])
def test_unspoken_screen_label_can_make_candidate_without_adding_provider_round(tmp_path, request, version, decision):
    source = request.getfixturevalue("purpose_source")
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    cues = [cue(i, i * 1000, (i + 1) * 1000, "A color chart is mentioned here." if i == 0 else "Next topic follows.")
            for i in range(28)] + [cue(28, 35_000, 40_000), cue(29, 40_000, 45_000)]
    instruction = "保留屏幕上出现 META_MODE 的一小段，不超过10秒。"
    screen = index_for(screen_row(1, 39_001, 391, "Settings panel META_MODE"))
    text_calls, image_calls = [], []

    def planner(request):
        messages = json.loads(request.content)["input"]["messages"]
        payload = json.loads(messages[1]["content"])
        text_calls.append(payload)
        if len(text_calls) == 1:
            goal = {"goal_id": "chart", "description": "保留 META_MODE 的画面", "queries": ["color chart"]}
            if version == 8:
                goal["screen_queries"] = ["META_MODE"]
            demand = {"goals": [goal], "constraints": {
                "exclude": [], "keep_explanation_complete": False, "max_duration_ms": 10_000}}
            if version == 8 and decision == "skip":
                demand["type"] = "json_object"
            return httpx.Response(200, json=raw(demand))
        assert all(line["start_ms"] < 35_000 for line in payload["retrieval"]["chart"]["utterances"])
        options = [candidate for candidate in payload["visual_candidates"] if "screen_sample" in candidate]
        draft = output("chart", [], [], status="NOT_FOUND", reason="原句未提到画面标记。")
        reply = {"outputs": [draft]}
        if version == 7:
            assert options == []
        else:
            candidate, = options
            assert candidate["screen_sample"] == {"requested_ms": 39_001, "observed_text": "Settings panel META_MODE"}
            assert "screen_locator" not in candidate
            if decision != "skip":
                reply["visual_check"] = {"goal_id": "chart", "candidate_id": candidate["candidate_id"],
                    "question": "Does an actual frame show META_MODE?", "purpose": "SELECT_INTERVAL"}
                if decision == "two_changes":
                    reply["visual_check"]["alternate_candidate_ids"] = []
        return httpx.Response(200, json=raw(reply))

    def vision(request):
        assert not image_calls
        assert b"Settings panel" not in request.content
        image_calls.append(json.loads(request.content))
        return httpx.Response(200, json=raw({"status": decision, "summary": "Synthetic VLM reply for real frames.",
                                            "frame_ids": ["f0001", "f0002"]})["output"])

    def unused(*_args):
        pytest.fail("No comparison or adaptive scout requested for the exact OCR anchor")

    with (httpx.Client(transport=httpx.MockTransport(planner)) as text_client,
          httpx.Client(transport=httpx.MockTransport(vision)) as vision_client):
        tool = build_visual_tool(source=source, output_dir=tmp_path, source_hash=source_hash,
            duration_ms=50_000, client=vision_client, model="synthetic-vlm", api_key="synthetic",
            base_url="https://vision.invalid/v1", scout=unused)
        options = arguments(tmp_path, utterances=cues, duration_ms=50_000, instruction=instruction, source_hash=source_hash,
            max_calls=3, client=text_client, output_policy=VISUAL_ROUGH_CUT_POLICY, visual_guidance_version=version,
            visual_tool=tool, visual_scout=unused, visual_comparison_tool=unused,
            screen_index=screen if version == 8 else None)
        plan = build_clip_plan(**options)
        assert build_clip_plan(**options) == plan
        if version == 8:
            with pytest.raises(SegmentationError) as error:
                build_clip_plan(**(options | {"screen_index": screen | {"index_hash": "7" * 64}}))
            assert error.value.code == "INVALID_CHECKPOINT"

    assert len(text_calls) == 2 and len(image_calls) == int(decision in {"SUPPORTED", "MISMATCH"})
    observation = plan["provenance"]["visual_review"]
    assert observation["status"] == {"skip": "SKIPPED", "two_changes": "UNAVAILABLE"}.get(decision, decision)
    result, = plan["outputs"]
    assert result["evidence_utterance_ids"] == [] and not result["enabled"]
    if decision in {"SUPPORTED", "MISMATCH"}:
        assert any(frame["timestamp_ms"] == 39_100 for frame in observation["frames"])
    if decision == "SUPPORTED":
        assert result["status"] == "NEEDS_REVIEW" and result["parts"]
    else:
        assert not result["parts"]
