"""OCR locators are only local anchors; all model images are real source JPEGs."""

import base64
import hashlib
import json
from fractions import Fraction

import httpx
import pytest
from livecut.agent_frames import FrameStore, actual_position
from livecut.rough_cut_visual import (
    build_visual_comparison_tool,
    build_visual_tool,
    valid_observation,
)
from livecut.segmentation import SegmentationError
from test_rough_cut_visual import (
    comparison_candidates,
    comparison_options,
    comparison_reply,
)
from test_rough_cut_visual import (
    comparison_source as comparison_source,
)

BRIEF = "Keep the page showing the requested status."
GOAL = {"goal_id": "demo"}
QUESTION = "What status appears on this page?"
UNTRUSTED_TEXT = "private OCR glyphs must not be forwarded to this route"


def screen_candidate(candidate, requested, physical, *, frame=1):
    return {**candidate, "screen_locator": {
        "ocr_frame_id": f"ocr_{frame:06d}", "requested_ms": requested,
        "source_pts": physical * 1000, "source_time_base": "1/1000000", "observed_text": UNTRUSTED_TEXT,
    }}


def never(*_):
    pytest.fail("The OCR locator must neither scout nor substitute a fresh model request")


def assert_exact_jpegs(directory, call, frames):
    content = call["messages"][1]["content"]
    assert UNTRUSTED_TEXT not in json.dumps(call)
    assert "screen_locator" not in content[0]["text"]
    photos = [part for part in content if part["type"] == "image_url"]
    assert len(photos) == len(frames)
    for part, frame in zip(photos, frames, strict=True):
        data = base64.b64decode(part["image_url"]["url"].split(",", 1)[1], validate=True)
        assert data == (directory / "visual-frames" / (frame["frame_id"] + ".jpg")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == frame["sha256"]


def test_screen_locator_uses_exact_fraction_and_keeps_provider_and_checkpoint_private(tmp_path, comparison_source):
    first, _ = comparison_candidates()
    candidate = screen_candidate(first, 2023, 2050)
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        assert len(calls) == 1
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "status": "SUPPORTED", "summary": "Synthetic source evidence", "frame_ids": ["f0002"],
        })}}]})

    options = comparison_options(comparison_source, tmp_path, scout=never)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = build_visual_tool(client=client, **options)(BRIEF, GOAL, candidate, QUESTION)
    assert result["status"] == "SUPPORTED"
    frames = result["frames"]
    assert [(row["requested_ms"], actual_position(row)) for row in frames] == [(0, 0), (2023, Fraction(41, 20))]
    assert_exact_jpegs(tmp_path, calls[0], frames)

    state_path = tmp_path / "rough-cut-visual" / "state.json"
    original = state_path.read_bytes()
    assert UNTRUSTED_TEXT.encode() not in original
    checkpoint = json.loads(original)
    assert checkpoint["timestamps_ms"] == [0, 2023]
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        replay = build_visual_tool(client=client, **options)
        assert replay(BRIEF, GOAL, candidate, QUESTION) == result
        changed = {**candidate, "screen_locator": {**candidate["screen_locator"], "ocr_frame_id": "ocr_000003"}}
        with pytest.raises(SegmentationError, match="checkpoint does not match"):
            replay(BRIEF, GOAL, changed, QUESTION)
        altered = {**checkpoint, "timestamps_ms": [10, 2023]}
        state_path.write_text(json.dumps(altered), encoding="utf-8")
        with pytest.raises(SegmentationError, match="checkpoint does not match"):
            replay(BRIEF, GOAL, candidate, QUESTION)


def test_two_ocr_candidates_keep_four_real_frames_and_frozen_request(tmp_path, comparison_source):
    primary, alternate = comparison_candidates()
    candidates = [screen_candidate(primary, 2023, 2050), screen_candidate(alternate, 5323, 5350, frame=2)]
    calls = []

    def provider(request):
        calls.append(json.loads(request.content))
        assert len(calls) == 1
        return httpx.Response(200, json=comparison_reply())

    options = comparison_options(comparison_source, tmp_path, scout=never)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = build_visual_comparison_tool(client=client, **options)(BRIEF, GOAL, *candidates, QUESTION)
    assert [outcome["status"] for outcome in result] == ["MISMATCH", "SUPPORTED"]
    frames = [frame for item in result for frame in item["frames"]]
    assert_exact_jpegs(tmp_path, calls[0], frames)
    assert [(row["requested_ms"], actual_position(row)) for row in frames] == [
        (0, 0), (2023, Fraction(41, 20)), (5323, Fraction(107, 20)), (7000, 7),
    ]
    for index, (candidate, outcome) in enumerate(zip(candidates, result, strict=True)):
        observation = {**outcome, "question": QUESTION, "candidate": {key: candidate[key] for key in ("start_ms", "end_ms")}}
        assert valid_observation(observation, 8000, first_frame_number=1 + index * 2)
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        replay = build_visual_comparison_tool(client=client, **options)
        assert replay(BRIEF, GOAL, *candidates, QUESTION) == result
        edited = {**candidates[1], "screen_locator": {**candidates[1]["screen_locator"], "observed_text": "changed OCR"}}
        with pytest.raises(SegmentationError, match="checkpoint does not match"):
            replay(BRIEF, GOAL, candidates[0], edited, QUESTION)


@pytest.mark.parametrize("paired", [False, True])
def test_ocr_exact_pts_mismatch_ignores_matching_rounded_millisecond_and_never_dispatches(tmp_path, comparison_source, paired):
    first, second = comparison_candidates()
    candidate = screen_candidate(second if paired else first, 5323 if paired else 2023, 5350 if paired else 2050)
    candidate["screen_locator"]["source_pts"] += 1  # 1 µs mismatch with the same rounded timestamp
    options = comparison_options(comparison_source, tmp_path, scout=never)
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        if paired:
            observe = build_visual_comparison_tool(client=client, **options)
            args = BRIEF, GOAL, screen_candidate(first, 2023, 2050, frame=2), candidate, QUESTION
            state_path = tmp_path / "rough-cut-visual-comparison" / "state.json"
        else:
            observe = build_visual_tool(client=client, **options)
            args = BRIEF, GOAL, candidate, QUESTION
            state_path = tmp_path / "rough-cut-visual" / "state.json"
        result = observe(*args)
        assert observe(*args) == result
    for verdict in result if paired else [result]:
        assert verdict["status"] == "UNAVAILABLE" and verdict["frames"] == []
    state = json.loads(state_path.read_bytes())
    assert state["calls"] == [] and state["payload_sha256"] is None
    assert len(list((tmp_path / "visual-frames").glob("*.jpg"))) == (2 if paired else 0)


@pytest.mark.parametrize("bad", ["missing", "too-short", "out-of-range", "wrong-timebase", "bool-time"])
def test_bad_ocr_locator_returns_unavailable_before_frame_extraction(tmp_path, comparison_source, bad, monkeypatch):
    first, _ = comparison_candidates()
    candidate = screen_candidate(first, 200, 200)
    locator = candidate["screen_locator"]
    if bad == "missing":
        del locator["ocr_frame_id"]
    elif bad == "too-short":
        candidate["end_ms"] = 999
    elif bad == "out-of-range":
        locator["requested_ms"] = 4000
    elif bad == "wrong-timebase":
        locator["source_time_base"] = "1/0"
    else:
        locator["requested_ms"] = True
    monkeypatch.setattr(FrameStore, "inspect", never)
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        observe = build_visual_tool(client=client, **comparison_options(comparison_source, tmp_path, scout=never))
        outcome = observe(BRIEF, GOAL, candidate, QUESTION)
    assert outcome["status"] == "UNAVAILABLE" and outcome["frames"] == []


def test_partial_exact_frames_require_explicit_nonempty_subset(tmp_path, comparison_source):
    source_hash = hashlib.sha256(comparison_source.read_bytes()).hexdigest()
    frames = FrameStore(comparison_source, tmp_path, source_hash, 8000)
    args = {"timestamps_ms": [0, 2023]}
    for expected, permitted in [({2023: Fraction(41, 20)}, False), ({}, True), (None, True), ({2050: Fraction(41, 20)}, True)]:
        with pytest.raises(SegmentationError) as raised:
            frames.inspect("inspect_frames", args, expected_positions=expected, allow_partial_expected_positions=permitted)
        assert raised.value.code == "INVALID_SCREEN_FRAME_REQUEST"
    assert not list((tmp_path / "visual-frames").iterdir())
