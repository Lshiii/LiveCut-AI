"""Real-frame pipeline checks; provider replies are synthetic, not accuracy evidence."""

import base64
import hashlib
import json
import shutil
import subprocess
from copy import deepcopy

import httpx
import pytest
from livecut.agent_frames import actual_position
from livecut.intent import VISUAL_ROUGH_CUT_POLICY, build_clip_plan, validate_clip_plan
from livecut.rough_cut_visual import build_visual_comparison_tool, build_visual_tool
from livecut.segmentation import SegmentationError
from test_intent import arguments, output, raw

DURATION = 50_000
QUESTION = "Does the sampled screen show the cache diagram?"
ROWS = [{"utterance_id": f"line-{number}", "start_ms": number * 5000, "end_ms": (number + 1) * 5000,
         "text": f"Look at the cache diagram: explanation step {number}.", "source_chunk_id": "audio-0"}
        for number in range(10)]
LONG_CUE_ROWS = ROWS[:3] + [ROWS[3] | {"end_ms": DURATION}]


@pytest.fixture(scope="module")
def purpose_source(tmp_path_factory):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Real local FFmpeg tools are required")
    source = tmp_path_factory.mktemp("visual-purpose") / "fifty-second-explanation.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=10:duration=50", "-an", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", str(source)], check=True, capture_output=True, timeout=30)
    return source


def _draft(status="FOUND", first=0, last=9):
    return output("diagram", [(f"line-{first}", f"line-{last}")],
                  [f"line-{number}" for number in range(first, last + 1)],
                  status=status, title="完整流程图讲解")


def _messages(request):
    body = json.loads(request.content)
    return body.get("messages") or body["input"]["messages"]


def _never(*_args, **_kwargs):
    pytest.fail("This execution must not open the comparison route")


def _run(directory, source, *, purpose="VERIFY_EXISTING", text_status="FOUND", verdict="SUPPORTED",
         outside=False, conflicting=None, version=5, max_calls=3, cap=60, shorter=False, compare=False,
         long_cue=False):
    text_calls, image_calls, picked = [], [], {}
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    rows = LONG_CUE_ROWS if long_cue else ROWS
    replaying = False

    def scout(*_args):
        assert not replaying, "An accepted visual checkpoint must not rescout the source"
        return None

    def planner(request):
        messages = _messages(request)
        payload = json.loads(messages[1]["content"])
        text_calls.append(payload)
        if len(text_calls) == 1:
            return httpx.Response(200, json=raw({"goals": [{"goal_id": "diagram",
                "description": "保留完整流程图讲解", "queries": ["cache diagram"]}],
                "constraints": {"keep_explanation_complete": True, "exclude": [], "max_duration_ms": cap * 1000}}))
        candidates = payload["visual_candidates"]
        if long_cue:
            draft = {"outputs": [_draft(text_status, last=2 if outside else 3)]}
            if version == 5:
                assert candidates == [], "An interior source range is unavailable to the old protocol"
                return httpx.Response(200, json=raw(draft))
            candidate, = candidates
            assert candidate["verification_only"] is True and candidate["comparison_partner_ids"] == []
            picked.update(candidate)
            check = {"goal_id": "diagram", "candidate_id": candidate["candidate_id"], "question": QUESTION,
                     "compare_candidate_id": candidate["candidate_id"]}
            if purpose is not None:
                check["purpose"] = purpose
            return httpx.Response(200, json=raw(draft | {"visual_check": check}))
        assert candidates and all(candidate["end_ms"] - candidate["start_ms"] <= 15_000 for candidate in candidates)
        if outside or shorter:
            candidate = max(candidates, key=lambda row: row["start_ms"])
            assert candidate["start_ms"] >= 15_000
        elif compare:
            candidate = min(candidates, key=lambda row: row["start_ms"])
        else:
            candidate = min(candidates, key=lambda row: row["end_ms"] - row["start_ms"])
        picked.update(candidate)
        check = {"goal_id": "diagram", "candidate_id": candidate["candidate_id"], "question": QUESTION}
        if purpose is not None:
            check["purpose"] = purpose
        if conflicting or compare:
            partner = next(row for row in candidates if row["candidate_id"] != candidate["candidate_id"]
                           and (row["end_ms"] <= candidate["start_ms"] or row["start_ms"] >= candidate["end_ms"]))
            check["compare_candidate_id" if conflicting == "compare" or compare else "alternate_candidate_ids"] = (
                partner["candidate_id"] if conflicting == "compare" or compare else [partner["candidate_id"]])
        reply = {"outputs": [_draft(text_status, last=2 if outside else 9)], "visual_check": check}
        if shorter:
            reply["shorter_outputs"] = [_draft("NEEDS_REVIEW", last=2)]
        return httpx.Response(200, json=raw(reply))

    def vision(request):
        image_calls.append(json.loads(request.content))
        assert len(image_calls) == 1, "The same attempt must dispatch at most one vision request"
        if verdict == "UNAVAILABLE":
            return httpx.Response(503, json={"error": {"message": "Synthetic unavailable provider"}})
        if verdict == "UNKNOWN":
            raise httpx.ReadTimeout("Synthetic response lost after dispatch", request=request)
        if compare:
            value = {"primary": {"status": "MISMATCH", "summary": "Synthetic primary verdict.", "frame_ids": ["f0001"]},
                     "alternate": {"status": "SUPPORTED", "summary": "Synthetic alternate verdict.", "frame_ids": ["f0003"]}}
        else:
            value = {"status": verdict, "summary": "Synthetic frame verdict; not a semantic accuracy measurement.",
                     "frame_ids": ["f0001", "f0002"]}
        return httpx.Response(200, json=raw(value)["output"])

    with (httpx.Client(transport=httpx.MockTransport(planner)) as text_client,
          httpx.Client(transport=httpx.MockTransport(vision)) as image_client):
        factory_options = {"source": source, "output_dir": directory, "source_hash": source_hash,
                           "duration_ms": DURATION, "client": image_client, "model": "synthetic-vlm",
                           "api_key": "fixture-vision-key", "base_url": "https://vision.invalid/v1", "scout": scout}
        brief = f"保留展示流程图的完整讲解，不超过{cap}秒。"
        if long_cue:
            brief += "\n画面核验范围：00:00:27 到 00:00:39"
        options = arguments(directory, utterances=deepcopy(rows), duration_ms=DURATION, source_hash=source_hash,
            instruction=brief, max_calls=max_calls, client=text_client,
            output_policy=VISUAL_ROUGH_CUT_POLICY, visual_guidance_version=version,
            visual_tool=build_visual_tool(**factory_options),
            visual_comparison_tool=build_visual_comparison_tool(**factory_options) if compare else _never)
        plan = build_clip_plan(**options)
        replaying = True
        assert build_clip_plan(**options) == plan, "Replay must keep the accepted draft and evidence"
    assert len(text_calls) == 2, "Verification must not consume another text repair or planning request"
    validate_clip_plan(plan, rows, allow_long_cue_windows=version == 6)
    return plan, text_calls, image_calls, picked


def _assert_parts(plan, first=0, last=9):
    result, = plan["outputs"]
    assert result["parts"] == [{"start_utterance_id": f"line-{first}", "end_utterance_id": f"line-{last}",
                                "start_ms": first * 5000, "end_ms": (last + 1) * 5000}]
    assert result["evidence_utterance_ids"] == [f"line-{number}" for number in range(first, last + 1)]
    assert result["enabled"] is False
    return result


def _assert_real_images(directory, plan, calls):
    assert len(calls) == 1
    content = calls[0]["messages"][1]["content"]
    photos = [part for part in content if part["type"] == "image_url"]
    comparison = plan["provenance"].get("visual_comparison")
    observations = [comparison[label] for label in ("primary", "alternative")] if comparison else [
        plan["provenance"]["visual_review"]]
    frames = [frame for observation in observations for frame in observation["frames"]]
    assert len(frames) == len(photos) in (2, 4)
    for observation in observations:
        interval = observation["candidate"]
        assert len(observation["frames"]) == 2 and interval["end_ms"] - interval["start_ms"] <= 15_000
        for frame in observation["frames"]:
            assert interval["start_ms"] <= actual_position(frame) * 1000 < interval["end_ms"]
            assert actual_position(frame) * 1000 == frame["requested_ms"], "Fixture requests use exact source PTS"
    for frame, photo in zip(frames, photos, strict=True):
        data = base64.b64decode(photo["image_url"]["url"].split(",", 1)[1], validate=True)
        assert data == (directory / "visual-frames" / (frame["frame_id"] + ".jpg")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == frame["sha256"]


@pytest.mark.parametrize("purpose", ["VERIFY_EXISTING", None])
@pytest.mark.parametrize("status", ["FOUND", "NEEDS_REVIEW"])
def test_supported_verify_preserves_fifty_second_material_and_every_original_evidence_id(
        tmp_path, purpose_source, purpose, status):
    plan, _text, images, candidate = _run(tmp_path, purpose_source, purpose=purpose, text_status=status)
    result = _assert_parts(plan)
    assert result["status"] == status, "Seeing a frame must not upgrade the planner's incomplete explanation"
    observation = plan["provenance"]["visual_review"]
    assert observation["status"] == "SUPPORTED"
    assert observation["candidate"] == {key: candidate[key] for key in ("start_ms", "end_ms")}
    assert observation["candidate"]["end_ms"] - observation["candidate"]["start_ms"] < DURATION
    _assert_real_images(tmp_path, plan, images)


@pytest.mark.parametrize("verdict", ["MISMATCH", "INSUFFICIENT", "UNAVAILABLE", "UNKNOWN"])
def test_unsuccessful_verify_retains_full_material_and_demotes_it(tmp_path, purpose_source, verdict):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, verdict=verdict)
    assert _assert_parts(plan)["status"] == "NEEDS_REVIEW"
    expected = "UNAVAILABLE" if verdict == "UNKNOWN" else verdict
    assert plan["provenance"]["visual_review"]["status"] == expected
    assert len(images) == 1
    if expected != "UNAVAILABLE":
        _assert_real_images(tmp_path, plan, images)
    else:
        assert plan["provenance"]["visual_review"]["frames"] == []
    if verdict == "UNKNOWN":
        checkpoint = json.loads((tmp_path / "rough-cut-visual" / "state.json").read_text(encoding="utf-8"))
        assert len(checkpoint["calls"]) == 1 and checkpoint["calls"][0]["status"] == "uncertain"


@pytest.mark.parametrize("text_status", ["FOUND", "NEEDS_REVIEW"])
def test_explicit_verify_outside_retained_part_is_unavailable_without_repair_or_vision(
        tmp_path, purpose_source, text_status):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, text_status=text_status, outside=True)
    assert _assert_parts(plan, last=2)["status"] == "NEEDS_REVIEW"
    observation = plan["provenance"]["visual_review"]
    assert observation["status"] == "UNAVAILABLE" and observation["frames"] == []
    assert observation["summary"] and images == []


def test_verify_uses_the_fitted_draft_after_duration_selection(tmp_path, purpose_source):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, text_status="NEEDS_REVIEW", cap=20, shorter=True)
    assert _assert_parts(plan, last=2)["status"] == "NEEDS_REVIEW"
    assert plan["provenance"]["visual_review"]["status"] == "UNAVAILABLE"
    assert images == [], "A window contained only in the discarded long draft is not eligible"


@pytest.mark.parametrize("conflicting", ["compare", "shortlist"])
def test_explicit_verify_ignores_optional_selection_hints_and_checks_primary_only(tmp_path, purpose_source, conflicting):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, conflicting=conflicting)
    assert _assert_parts(plan)["status"] == "FOUND"
    assert "visual_comparison" not in plan["provenance"]
    _assert_real_images(tmp_path, plan, images)


@pytest.mark.parametrize("purpose,version", [("SELECT_INTERVAL", 5), (None, 4)])
def test_explicit_select_and_legacy_default_still_choose_the_short_interval(tmp_path, purpose_source, purpose, version):
    plan, _text, images, candidate = _run(tmp_path, purpose_source, purpose=purpose, version=version)
    assert plan["outputs"][0]["parts"] == [{key: candidate[key] for key in (
        "start_utterance_id", "end_utterance_id", "start_ms", "end_ms")}]
    assert plan["outputs"][0]["status"] == "NEEDS_REVIEW"
    _assert_real_images(tmp_path, plan, images)


def test_missing_purpose_with_comparison_still_selects_one_supported_interval(tmp_path, purpose_source):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, purpose=None, compare=True)
    comparison = plan["provenance"]["visual_comparison"]
    assert comparison["selected"] == "ALTERNATIVE"
    chosen = comparison["alternative"]["candidate"]
    assert [{key: part[key] for key in ("start_ms", "end_ms")} for part in plan["outputs"][0]["parts"]] == [chosen]
    _assert_real_images(tmp_path, plan, images)


def test_missing_purpose_outside_draft_keeps_the_existing_select_behavior(tmp_path, purpose_source):
    plan, _text, images, candidate = _run(tmp_path, purpose_source, purpose=None, outside=True)
    assert plan["outputs"][0]["parts"] == [{key: candidate[key] for key in (
        "start_utterance_id", "end_utterance_id", "start_ms", "end_ms")}]
    _assert_real_images(tmp_path, plan, images)


def test_missing_purpose_with_shortlist_keeps_the_two_change_quality_guard(tmp_path, purpose_source):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, purpose=None, conflicting="shortlist")
    assert _assert_parts(plan)["status"] == "NEEDS_REVIEW"
    assert plan["provenance"]["visual_review"]["status"] == "INSUFFICIENT"
    assert "visual_comparison" not in plan["provenance"]
    _assert_real_images(tmp_path, plan, images)


@pytest.mark.parametrize("purpose", ["VERIFY_EXISTING", "SELECT_INTERVAL", None])
def test_interior_window_checks_real_images_without_replacing_original_cue(tmp_path, purpose_source, purpose):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, version=6, purpose=purpose, long_cue=True)
    result, = plan["outputs"]
    assert result["parts"] == [{"start_utterance_id": "line-0", "end_utterance_id": "line-3",
                                "start_ms": 0, "end_ms": DURATION}]
    assert result["evidence_utterance_ids"] == [r["utterance_id"] for r in LONG_CUE_ROWS]
    assert result["status"] == "FOUND" and "visual_comparison" not in plan["provenance"]
    observation = plan["provenance"]["visual_review"]
    assert observation["status"] == "SUPPORTED" and observation["candidate"] == {"start_ms": 27000, "end_ms": 39000}
    _assert_real_images(tmp_path, plan, images)
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_SOURCE"):
        validate_clip_plan(plan, LONG_CUE_ROWS)
    omitted = deepcopy(plan)
    omitted["outputs"][0]["parts"] = [{"start_utterance_id": "line-0", "end_utterance_id": "line-2",
                                       "start_ms": 0, "end_ms": 15000}]
    omitted["outputs"][0]["evidence_utterance_ids"] = result["evidence_utterance_ids"][:3]
    # A real observation cannot be attached to an unrelated initial cut.
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_SOURCE"):
        validate_clip_plan(omitted, LONG_CUE_ROWS, allow_long_cue_windows=True)
    validate_clip_plan(omitted, LONG_CUE_ROWS, allow_long_cue_windows=True, allow_enabled=True)


def test_interior_window_outside_retained_cue_cannot_call_vision(tmp_path, purpose_source):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, version=6, purpose="SELECT_INTERVAL",
                                          long_cue=True, outside=True)
    assert _assert_parts(plan, last=2)["status"] == "NEEDS_REVIEW"
    review = plan["provenance"]["visual_review"]
    assert review["status"] == "UNAVAILABLE" and review["frames"] == [] and not images


def test_old_protocol_keeps_original_draft_without_interior_sampling(tmp_path, purpose_source):
    plan, _text, images, _candidate = _run(tmp_path, purpose_source, version=5, long_cue=True)
    assert plan["outputs"][0]["parts"][0]["end_ms"] == DURATION
    assert plan["provenance"]["visual_review"]["status"] == "SKIPPED" and not images


def test_legacy_v4_rejects_new_purpose_instead_of_reinterpreting_its_response(tmp_path, purpose_source):
    with pytest.raises(SegmentationError) as error:
        _run(tmp_path, purpose_source, version=4, max_calls=4)
    assert "ROUGH_CUT_VISUAL_REQUEST" in str(error.value)
    checkpoint = json.loads((tmp_path / "intent" / "state.json").read_text(encoding="utf-8"))
    assert len(checkpoint["calls"]) == 3 and checkpoint["calls"][-1]["validation_rule"] == "ROUGH_CUT_VISUAL_REQUEST"
    assert not (tmp_path / "rough-cut-visual").exists()
