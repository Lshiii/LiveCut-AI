"""Optional rough-cut observations with real local media and synthetic providers."""

import base64
import hashlib
import json
import shutil
import subprocess

import httpx
import pytest
from livecut.agent_frames import actual_position
from livecut.intent import (
    VISUAL_ROUGH_CUT_POLICY,
    VISUAL_ROUGH_CUT_VERSION,
    _select_visual_request,
    _visual_candidates,
    _visual_request,
    build_clip_plan,
    validate_clip_plan,
)
from livecut.intent_retrieval import build_index, retrieve
from livecut.model_budget import ModelBudgetError
from livecut.rough_cut_visual import (
    build_visual_comparison_tool,
    build_visual_tool,
    valid_observation,
)
from livecut.segmentation import SegmentationError
from test_agent_visual import real_source  # noqa: F401
from test_intent import arguments, output, raw


def source_rows():
    return [
        {"utterance_id": f"u{i}", "start_ms": a, "end_ms": b, "text": text, "source_chunk_id": "audio-0"}
        for i, (a, b, text) in enumerate([
            (0, 5000, "Before changing the responsive layout, open the browser."),
            (5000, 8000, "The responsive layout is red in this window."),
            (8000, 12000, "The resized display uses a blue background."),
            (12000, 18000, "Next we discuss the project."),
            (18000, 20000, "Now we finish."),
        ])
    ]


def phase_request(request):
    messages = json.loads(request.content)["input"]["messages"]
    return json.loads(messages[1]["content"])


def check_payload(payload):
    candidate = payload["visual_candidates"][0]
    assert candidate["goal_id"] == "demo" and 1000 <= candidate["end_ms"] - candidate["start_ms"] <= 15000
    visible = {row["utterance_id"] for row in payload["retrieval"]["demo"]["utterances"]}
    assert {candidate["start_utterance_id"], candidate["end_utterance_id"]} <= visible
    return {"goal_id": "demo", "candidate_id": candidate["candidate_id"], "question": "是否能看到红色和蓝色浏览器背景？"}


def reply_text(records, picker, draft=None):
    def provider(request):
        records.append(phase_request(request))
        if len(records) == 1:
            return httpx.Response(200, json=raw({"goals": [
                {"goal_id": "demo", "description": "Responsive browser demonstration", "queries": ["responsive layout red"]}],
                "constraints": {"keep_explanation_complete": True, "exclude": []}}))
        return httpx.Response(200, json=raw({
            "outputs": [draft or output("demo", [("u1", "u1")], ["u1"], title="Responsive browser")],
            "visual_check": picker(records[-1]),
        }))
    return provider


def plan_options(directory, **overrides):
    return arguments(directory, **{
        "utterances": source_rows(), "duration_ms": 20000,
        "instruction": "从课程保留实际改变浏览器画面大小的演示。",
        "output_policy": VISUAL_ROUGH_CUT_POLICY, **overrides,
    })


@pytest.mark.parametrize("cap", [None, 7000])
def test_actual_local_frames_feed_one_bounded_visual_call_and_enforce_duration(tmp_path, request, cap, monkeypatch):
    source = request.getfixturevalue("real_source")
    text_calls, image_calls = [], []

    def visual_provider(request):
        image_calls.append(json.loads(request.content))
        assert len(image_calls) == 1 and request.url.path == "/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "status": "SUPPORTED", "summary": "采样图中的背景存在差异。", "frame_ids": ["f0001", "f0002"],
        })}}]})

    draft = output("demo", [("u0", "u2")], ["u0", "u1", "u2"], title="Responsive browser") if cap else None
    with (httpx.Client(transport=httpx.MockTransport(reply_text(text_calls, check_payload, draft))) as client,
          httpx.Client(transport=httpx.MockTransport(visual_provider)) as vision):
        tool = build_visual_tool(source=source, output_dir=tmp_path, source_hash=hashlib.sha256(source.read_bytes()).hexdigest(),
                                 duration_ms=20000, client=vision, model="mock-vlm", api_key="mock-vision-key",
                                 base_url="https://visual.invalid/v1")
        options = plan_options(tmp_path, client=client, visual_tool=tool, max_calls=3)
        if cap is not None:
            options["instruction"] += "成片不超过7秒。"
        # Exercise a checkpoint created before the adaptive sampler was introduced.
        with monkeypatch.context() as legacy:
            legacy.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **k: None)
            plan = build_clip_plan(**options)
        state_path = tmp_path / "rough-cut-visual" / "state.json"
        state = json.loads(state_path.read_text(encoding="utf-8"))
        del state["timestamps_ms"]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **k: pytest.fail("An old input must stay frozen"))
        assert build_clip_plan(**options) == plan

    assert len(text_calls) == 2 and len(image_calls) == 1
    assert plan["provenance"]["prompt_version"] == VISUAL_ROUGH_CUT_VERSION
    observed = plan["provenance"]["visual_review"]
    assert observed["status"] == "SUPPORTED" and len(observed["frames"]) == 2
    output_plan, = plan["outputs"]
    selected, = output_plan["parts"]
    assert {key: selected[key] for key in ("start_ms", "end_ms")} == observed["candidate"]
    if cap is None:
        assert output_plan["status"] == "FOUND"
    else:
        assert plan["constraints"]["max_duration_ms"] == cap
        assert observed["candidate"]["end_ms"] - observed["candidate"]["start_ms"] == cap
        assert (selected["start_ms"], selected["end_ms"]) == (5000, 12000)
        assert output_plan["status"] == "NEEDS_REVIEW"
    assert output_plan["enabled"] is False
    contents = image_calls[0]["messages"][1]["content"]
    photos = [part for part in contents if part["type"] == "image_url"]
    assert len(photos) == 2
    for frame, photo in zip(observed["frames"], photos, strict=True):
        data = base64.b64decode(photo["image_url"]["url"].split(",", 1)[1], validate=True)
        assert data == (tmp_path / "visual-frames" / (frame["frame_id"] + ".jpg")).read_bytes()
        assert observed["candidate"]["start_ms"] <= actual_position(frame) * 1000 < observed["candidate"]["end_ms"]
    expected_cues = ["u0", "u1", "u2"] if cap is None else ["u1", "u2"]
    assert [cue["utterance_id"] for cue in json.loads(contents[0]["text"])["utterances"]] == expected_cues
    validate_clip_plan(plan, source_rows())


def test_visual_mode_skip_and_exhausted_text_budget_never_dispatch_a_visual_call(tmp_path):
    def never(*_):
        pytest.fail("A skipped or ineligible check cannot open the visual route")

    def wrong(_):
        return {"goal_id": "demo", "candidate_id": "unseen", "question": "Inspect it?"}

    counts = []
    with httpx.Client(transport=httpx.MockTransport(reply_text(counts, lambda _: None))) as client:
        plan = build_clip_plan(**plan_options(tmp_path / "skip", client=client, visual_tool=never, max_calls=3))
        assert len(counts) == 2 and plan["provenance"]["visual_review"] == {
            "status": "SKIPPED", "question": None, "summary": None, "candidate": None, "frames": [],
        }
    counts = []
    with httpx.Client(transport=httpx.MockTransport(reply_text(counts, wrong))) as client:
        with pytest.raises(SegmentationError, match="max_calls reached"):
            build_clip_plan(**plan_options(tmp_path / "reserved", client=client, visual_tool=never, max_calls=3))
        assert len(counts) == 2
    counts = []
    with httpx.Client(transport=httpx.MockTransport(reply_text(counts, wrong))) as client:
        with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_REQUEST"):
            build_clip_plan(**plan_options(tmp_path / "unknown", client=client, visual_tool=never, max_calls=4))
        assert len(counts) == 3


@pytest.mark.parametrize("over_cap", [False, True])
def test_visual_budget_failure_keeps_only_fitting_text_draft_and_replays_without_rebilling(tmp_path, request, over_cap):
    source = request.getfixturevalue("real_source")
    text_calls, budget_attempts = [], []

    def blocked(request):
        budget_attempts.append(request)
        raise ModelBudgetError("MODEL_BUDGET_EXHAUSTED")

    draft = output("demo", [("u0", "u2")], ["u0", "u1", "u2"], title="Responsive browser") if over_cap else None
    with (httpx.Client(transport=httpx.MockTransport(reply_text(text_calls, check_payload, draft))) as client,
          httpx.Client(transport=httpx.MockTransport(blocked)) as vision):
        tool = build_visual_tool(source=source, output_dir=tmp_path, source_hash=hashlib.sha256(source.read_bytes()).hexdigest(),
                                 duration_ms=20000, client=vision, model="mock-vlm", api_key="mock-vision-key",
                                 base_url="https://visual.invalid/v1")
        options = plan_options(tmp_path, client=client, visual_tool=tool, max_calls=3)
        if over_cap:
            options["instruction"] += "成片不超过7秒。"
        plan = build_clip_plan(**options)
        assert build_clip_plan(**options) == plan
    assert len(text_calls) == 2 and len(budget_attempts) == 1
    observed = plan["provenance"]["visual_review"]
    assert observed["status"] == "UNAVAILABLE" and observed["frames"] == []
    output_plan, = plan["outputs"]
    assert output_plan["status"] == "NEEDS_REVIEW" and not output_plan["enabled"]
    expected_parts = [] if over_cap else [(5000, 8000)]
    assert [(p["start_ms"], p["end_ms"]) for p in output_plan["parts"]] == expected_parts
    if not over_cap:
        output_plan["status"] = "FOUND"
        with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_REVIEW_REQUIRED"):
            validate_clip_plan(plan, source_rows())


def test_visual_candidates_distinguish_guided_demonstration_from_prior_explanation():
    sentences = [
        "In the style file, configure the responsive panel with a red or blue background.",
        "The code changes the style when the viewport crosses its width threshold.",
        "Finish setting the display properties before running the example.",
        "Save the file and switch over to the app.",
        "I see a red panel in the app.",
        "Notice what happens when we make the viewport smaller.",
        "Look while I drag the edge.",
        "The responsive panel turns blue.",
        "The next example uses a different setting.",
    ]
    items = [{"utterance_id": f"u{i}", "start_ms": i * 3500, "end_ms": (i + 1) * 3500,
              "text": sentence, "source_chunk_id": "c0"} for i, sentence in enumerate(sentences)]
    goal = {"goal_id": "demo", "queries": ["responsive panel red blue background example"], "section_ids": ["section"]}
    sections = {"section": {"start_ms": 0, "end_ms": items[-1]["end_ms"]}}
    candidates = _visual_candidates([goal], {"demo": {"utterances": items}}, items, sections, 15000)
    assert 1 <= len(candidates) <= 6
    assert (candidates["v001"]["start_utterance_id"], candidates["v001"]["end_utterance_id"]) == ("u4", "u7")
    assert all(candidate["end_ms"] - candidate["start_ms"] <= 15000 for candidate in candidates.values())


def test_visual_retrieval_includes_later_action_after_a_chapter_hit(tmp_path):
    rows = [{"utterance_id": f"u{i}", "start_ms": i * 3500, "end_ms": (i + 1) * 3500,
             "source_chunk_id": "c0", "text": "The speaker is preparing the example."} for i in range(36)]
    rows[3]["text"] = "Open responsive.html to demonstrate the example."
    rows[20]["text"] = "Notice as I drag this browser window."
    rows[21]["text"] = "Look, the background turns blue."
    goal = {"goal_id": "demo", "queries": ["浏览器演示 responsive.html"], "section_ids": ["chapter"]}
    chapter = {"segment_id": "chapter", "start_ms": 0, "end_ms": rows[-1]["end_ms"],
               "start_utterance_id": "u0", "end_utterance_id": "u35"}
    index = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    options = {"rough_cut_duration_ms": rows[-1]["end_ms"], "section_hints": (chapter,)}
    text = retrieve(index, goal["queries"], rows, **options)
    visual = retrieve(index, goal["queries"], rows, chapter_follow_up=True, **options)
    assert "u21" not in {row["utterance_id"] for row in text["utterances"]}
    assert "u21" in {row["utterance_id"] for row in visual["utterances"]}
    candidates = _visual_candidates([goal], {"demo": visual}, rows, {"chapter": chapter}, 15000)
    assert {"u20", "u21"}.issubset({row["utterance_id"] for row in candidates["v001"]["utterances"]})


@pytest.mark.parametrize("scenario,count", [("quiet", 2), ("one-change", 2), ("nearby-changes", 2), ("transient", 4), ("frozen-two", 2),
                                            ("distractor-and-target", 4), ("invalid-wider-pack", 2)])
def test_adaptive_real_jpeg_coverage_is_bounded_to_one_visual_call_and_replays(tmp_path, monkeypatch, scenario, count):
    import shutil
    import subprocess

    from livecut.agent_frames import FrameStore, validate_frame
    from livecut.rough_cut_visual import _scout_transition
    from livecut.vision import VisionError

    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("Real FFmpeg tools are required for transient visual sampling")
    distractor = scenario in {"distractor-and-target", "invalid-wider-pack"}
    background = "black" if distractor else "red"
    filters = {
        "quiet": "null",
        "one-change": "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,7)'",
        "nearby-changes": "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,4)*lt(t,4.5)'",
        "transient": "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,4)*lt(t,7)'",
        "frozen-two": "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,4)*lt(t,7)'",
    }.get(scenario, "drawbox=x=0:y=0:w=iw:h=ih:color=white:t=fill:enable='gte(t,4)',"
                   "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,8)'")
    source = tmp_path / "synthetic-changes.mp4"
    subprocess.run([
        ffmpeg, "-v", "error", "-nostdin", "-f", "lavfi", "-i", f"color=c={background}:s=160x90:r=24:d=14",
        "-vf", filters,
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(source),
    ], check=True, capture_output=True, timeout=30)

    def pixel_at(milliseconds):
        return subprocess.run([
            ffmpeg, "-v", "error", "-nostdin", "-ss", str(milliseconds / 1000), "-i", str(source),
            "-frames:v", "1", "-vf", "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
        ], check=True, capture_output=True, timeout=15).stdout

    def jpeg_pixel(data):
        return subprocess.run([
            ffmpeg, "-v", "error", "-nostdin", "-f", "image2pipe", "-i", "pipe:0", "-frames:v", "1",
            "-vf", "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1",
        ], input=data, check=True, capture_output=True, timeout=15).stdout

    def color(pixel):
        assert len(pixel) == 3
        red, green, blue = pixel
        if max(pixel) < 30:
            return "black"
        if min(pixel) > 220:
            return "white"
        if red > 150 and red > blue + 100 and green < 80:
            return "red"
        if blue > 150 and blue > red + 100 and green < 80:
            return "blue"
        pytest.fail(f"Synthetic source produced an unexpected RGB color: {tuple(pixel)}")

    start, end = 340, 13660
    # Endpoints miss a transient interior; strongest-only sampling misses the later target after a distractor.
    if scenario == "transient":
        assert [color(pixel_at(stamp)) for stamp in (start + 1000, end - 1000)] == ["red", "red"]
        assert color(pixel_at(5000)) == "blue"
    if scenario == "invalid-wider-pack":
        original = FrameStore.inspect
        def fail_four(store, name, arguments, **kwargs):
            if len(arguments["timestamps_ms"]) == 4:
                raise VisionError("DUPLICATE_VISUAL_PTS", "Synthetic wider-pack PTS collision before publication")
            return original(store, name, arguments, **kwargs)
        monkeypatch.setattr(FrameStore, "inspect", fail_four)
    if scenario == "frozen-two":
        def old_strongest_only(*args, **kwargs):
            sampled = _scout_transition(*args, **kwargs)
            assert len(sampled["timestamps_ms"]) == 4
            return {"timestamps_ms": sampled["fallback_timestamps_ms"]}
        monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", old_strongest_only)
    image_calls = []

    def visual_provider(request):
        image_calls.append(json.loads(request.content))
        assert len(image_calls) == 1 and request.url.path == "/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "status": "SUPPORTED", "summary": "这是采样流程的模拟视觉响应，不评测模型判断。", "frame_ids": ["f0001", "f0002"],
        })}}]})

    candidate = {"goal_id": "demo", "start_ms": start, "end_ms": end, "utterances": [
        {"utterance_id": "u0", "start_ms": start, "end_ms": end, "text": "观察演示中的背景变化。", "source_chunk_id": "c0"},
    ]}
    goal = {"goal_id": "demo", "description": "核对演示画面"}
    options = dict(source=source, output_dir=tmp_path, source_hash=hashlib.sha256(source.read_bytes()).hexdigest(),
                   duration_ms=14000, model="mock-vlm", api_key="mock-vision-key", base_url="https://visual.invalid/v1",
                   ffmpeg_path=ffmpeg, ffprobe_path=ffprobe)
    args = ("核对候选中的画面。", goal, candidate, "采样图中能看到哪些背景？")
    with httpx.Client(transport=httpx.MockTransport(visual_provider)) as vision:
        observed = build_visual_tool(client=vision, **options)(*args)
    assert observed["status"] == "SUPPORTED" and len(observed["frames"]) == count and len(image_calls) == 1
    contents = image_calls[0]["messages"][1]["content"]
    photos = [part for part in contents if part["type"] == "image_url"]
    assert len(photos) == count
    observed_colors = []
    previous = -1
    for frame, photo in zip(observed["frames"], photos, strict=True):
        validate_frame(frame, 14000)
        actual_ms = actual_position(frame) * 1000
        assert frame["requested_ms"] <= actual_ms < frame["requested_ms"] + (42 if scenario == "quiet" else 1)
        assert start <= actual_ms < end and actual_ms > previous
        previous = actual_ms
        data = base64.b64decode(photo["image_url"]["url"].split(",", 1)[1], validate=True)
        assert data == (tmp_path / "visual-frames" / (frame["frame_id"] + ".jpg")).read_bytes()
        assert hashlib.sha256(data).hexdigest() == frame["sha256"]
        assert any(part["type"] == "text" and f"FRAME {frame['frame_id']} actual_timestamp_ms={frame['timestamp_ms']}" in part["text"]
                   for part in contents)
        actual_color = color(jpeg_pixel(data))
        if distractor:
            expected = "black" if actual_ms < 4000 else "white" if actual_ms < 8000 else "blue"
        else:
            blue = (scenario == "one-change" and actual_ms >= 7000
                    or scenario in {"transient", "frozen-two"} and 4000 <= actual_ms < 7000
                    or scenario == "nearby-changes" and 4000 <= actual_ms < 4500)
            expected = "blue" if blue else "red"
        assert actual_color == expected
        observed_colors.append(actual_color)
    expected_colors = {"black", "white", "blue"} if distractor else {"red", "blue"}
    if scenario == "quiet":
        expected_colors = {"red"}
    if scenario == "invalid-wider-pack":
        expected_colors = {"black", "white"}
    assert set(observed_colors) == expected_colors
    state_path = tmp_path / "rough-cut-visual" / "state.json"
    checkpoint = json.loads(state_path.read_text(encoding="utf-8"))
    if scenario == "distractor-and-target":
        by_time = {frame["requested_ms"]: value for frame, value in zip(observed["frames"], observed_colors, strict=True)}
        assert [by_time[stamp] for stamp in checkpoint["fallback_timestamps_ms"]] == ["black", "white"]
    if count == 2:
        assert "fallback_timestamps_ms" not in checkpoint and "sample_positions_ms" not in checkpoint

    def never_dispatch(_):
        pytest.fail("A checkpoint replay must not dispatch another visual request")

    monkeypatch.setattr("livecut.agent_frames._extract_frame", lambda *a, **k: pytest.fail("A cached JPEG was regenerated"))
    monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **k: pytest.fail("Frozen sampling was recomputed"))
    with httpx.Client(transport=httpx.MockTransport(never_dispatch)) as replay:
        assert build_visual_tool(client=replay, **options)(*args) == observed
    checkpoint = json.loads(state_path.read_text(encoding="utf-8"))
    assert len(checkpoint["calls"]) == len(image_calls) == 1


@pytest.mark.parametrize("alternatives", [None, "v002", ["v002", "v002"], ["v001"], ["foreign"],
                                          ["unseen"], [False], [{}], [["v002"]], ["v002"] * 3])
def test_v3_alternatives_reject_wrong_types_duplicates_primary_and_foreign_goals(alternatives):
    candidates = {identifier: {"candidate_id": identifier, "goal_id": goal} for identifier, goal in
                  (("v001", "one"), ("v002", "one"), ("foreign", "other"))}
    request = {"goal_id": "one", "candidate_id": "v001", "question": "Does the panel open then close?",
               "alternate_candidate_ids": alternatives}
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_REQUEST"):
        _visual_request(request, candidates, allow_alternates=True)


def test_v2_rejects_new_fields_and_v3_accepts_only_exact_same_goal_shortlist():
    candidates = {identifier: {"candidate_id": identifier, "goal_id": "one"} for identifier in ("v001", "v002", "v003")}
    request = {"goal_id": "one", "candidate_id": "v001", "question": "Open then close?", "alternate_candidate_ids": ["v002", "v003"]}
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_REQUEST"):
        _visual_request(request, candidates)
    assert _visual_request(request, candidates, allow_alternates=True)[2] == ["v002", "v003"]
    assert _visual_request(request | {"alternate_candidate_ids": []}, candidates, allow_alternates=True)[2] == []
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_REQUEST"):
        _visual_request(request | {"other": 1}, candidates, allow_alternates=True)


def test_v3_no_qualified_change_pack_keeps_primary_and_replay_binds_shortlist_order(tmp_path):
    candidates = {identifier: {"candidate_id": identifier, "goal_id": "one", "start_ms": index * 4000,
                               "end_ms": (index + 1) * 4000} for index, identifier in enumerate(("v001", "v002", "v003"))}
    request = candidates["v001"], "Does it open then close?", ["v002", "v003"]
    calls = []
    def scout(start, end):
        calls.append((start, end))
        # Four images without two separated transitions are not a qualifying proposal.
        return {"timestamps_ms": [start, start + 100, start + 200, start + 300]}
    chosen, required = _select_visual_request(request, candidates, tmp_path, "binding", scout)
    assert chosen == request[:2] and required and len(calls) == 3
    def never(*args):
        pytest.fail("A frozen ordered selection must not scout again")
    assert _select_visual_request(request, candidates, tmp_path, "binding", never) == (chosen, required)
    with pytest.raises(SegmentationError, match="Frozen visual candidate selection changed"):
        _select_visual_request((request[0], request[1], ["v003", "v002"]), candidates, tmp_path, "binding", never)


def test_v3_tightens_empty_text_draft_only_when_both_change_positions_survive(tmp_path):
    primary = {"candidate_id": "v001", "goal_id": "panel", "start_ms": 0, "end_ms": 12000}
    early_motion = {"candidate_id": "v002", "goal_id": "panel", "start_ms": 3000, "end_ms": 12000,
                    "parent_candidate_id": "v001"}
    same_late_motion = {"candidate_id": "v003", "goal_id": "panel", "start_ms": 6000, "end_ms": 12000,
                        "parent_candidate_id": "v001"}
    candidates = {candidate["candidate_id"]: candidate for candidate in (primary, early_motion, same_late_motion)}
    shifts = {0: [6800, 7300, 9800, 10300], 3000: [4500, 5000, 6800, 7300],
              6000: [6950, 7450, 9600, 10100]}
    calls = []

    def scout(start, end):
        calls.append((start, end))
        return {"timestamps_ms": shifts[start]}

    request = (primary, "Do we see the later panel open, then close?", [])
    picked, needs_four = _select_visual_request(request, candidates, tmp_path, "current", scout, allow_tightening=True)
    assert picked == (same_late_motion, request[1]) and needs_four
    assert calls == [(0, 12000), (6000, 12000)]
    assert _select_visual_request(request, candidates, tmp_path, "current", scout, allow_tightening=True) == (picked, needs_four)
    assert len(calls) == 2

    shifts[6000] = [6200, 6700, 8250, 8750]
    different = tmp_path / "different"
    different.mkdir()
    picked, needs_four = _select_visual_request(request, candidates, different, "current", scout, allow_tightening=True)
    assert picked == request[:2] and needs_four
    assert calls[-3:] == [(0, 12000), (6000, 12000), (3000, 12000)]

    still = tmp_path / "still"
    still.mkdir()
    unchanged = (primary, "Is the panel open?")
    picked, needs_four = _select_visual_request(unchanged, candidates, still, "current", scout, allow_tightening=True)
    assert picked == unchanged and not needs_four and len(calls) == 5


def test_v3_contained_candidates_only_shift_verified_start_to_next_or_final_utterance():
    rows = [{"utterance_id": f"source_{index}", "start_ms": index * 4000, "end_ms": (index + 1) * 4000,
             "text": text, "source_chunk_id": "chunk"} for index, text in enumerate((
                 "Notice the panel.", "Watch the operation.", "Look at the screen."))]
    goals = [{"goal_id": "panel", "queries": ["panel operation"]}]
    retrieval = {"panel": {"utterances": rows}}
    legacy = _visual_candidates(goals, retrieval, rows, {}, 15000)
    refined = _visual_candidates(goals, retrieval, rows, {}, 15000, right_refinements=True)
    assert {identifier: refined[identifier] for identifier in legacy} == legacy
    assert 0 < len(refined) - len(legacy) <= 2 * len(legacy)
    for identifier in refined.keys() - legacy.keys():
        candidate = refined[identifier]
        parent = legacy[candidate["parent_candidate_id"]]
        assert parent["start_ms"] < candidate["start_ms"] < candidate["end_ms"] == parent["end_ms"]
        assert candidate["start_utterance_id"] in {parent["utterances"][1]["utterance_id"], parent["utterances"][-1]["utterance_id"]}
        assert candidate["utterances"] == [row for row in parent["utterances"] if row["start_ms"] >= candidate["start_ms"]]
    assert any(candidate["start_utterance_id"] == candidate["end_utterance_id"] == "source_2" for candidate in refined.values())


def test_default_and_explicit_v2_keep_identical_paid_payloads_and_config_hash(tmp_path):
    saved = []
    for name, options in (("default", {}), ("explicit", {"visual_guidance_version": 2})):
        records = []
        directory = tmp_path / name
        with httpx.Client(transport=httpx.MockTransport(reply_text(records, lambda _: None))) as client:
            build_clip_plan(**plan_options(directory, client=client, max_calls=3, **options))
        saved.append((json.loads((directory / "intent/state.json").read_text())["config_hash"],
                      [(directory / f"intent/phase-{phase}-input.json").read_bytes() for phase in (0, 1)]))
        assert not (directory / "intent/visual-selection.json").exists()
    assert saved[0] == saved[1]


@pytest.mark.parametrize("frame_count", [2, 4])
def test_v3_scouts_after_paid_plan_selects_later_contained_range_and_freezes_replay(tmp_path, request, monkeypatch, frame_count):
    source = request.getfixturevalue("real_source")
    rows = [{"utterance_id": f"line_{index}", "start_ms": index * 4000, "end_ms": (index + 1) * 4000,
             "text": text, "source_chunk_id": "chunk"} for index, text in enumerate((
                 "Notice the earlier panel operation.", "The first demonstration ends here.",
                 "Look at the next panel opening and closing."))]
    brief = "只保留前一次结束后紧接着那一次侧栏打开再关闭，15秒以内。用截图核对两处变化。"
    text_calls, vision_calls, scout_calls, picked = [], [], [], {}
    replaying = False
    def text_provider(request):
        body = json.loads(request.content)
        text_calls.append(body)
        messages = body["input"]["messages"]
        payload = json.loads(messages[1]["content"])
        if len(text_calls) == 1:
            assert "goals 只列最终要保留的素材" in messages[0]["content"]
            return httpx.Response(200, json=raw({"goals": [{"goal_id": "panel", "description": brief,
                "queries": ["panel operation"]}], "constraints": {"keep_explanation_complete": True, "exclude": []}}))
        assert "候选排列顺序不表示优先级" in messages[0]["content"]
        assert payload["duration_budget"]["goals"] == [{"goal_number": 1, "goal_id": "panel", "soft_share_ms": 15000}]
        primary = min(payload["visual_candidates"], key=lambda candidate: candidate["start_ms"])
        later = next(candidate for candidate in payload["visual_candidates"] if candidate["start_ms"] == 8000 and candidate["end_ms"] == 12000)
        picked.update(primary=primary, later=later)
        return httpx.Response(200, json=raw({"outputs": [output("panel", [("line_2", "line_2")], ["line_2"])],
            "visual_check": {"goal_id": "panel", "candidate_id": primary["candidate_id"],
                "question": "Does the later panel open and then close?", "alternate_candidate_ids": [later["candidate_id"]]}}))
    def scout(start, end):
        assert not replaying and len(text_calls) == 2
        before = (tmp_path / "intent/phase-1-input.json").read_bytes()
        scout_calls.append((start, end))
        stamps = [start, start + 500] if start != 8000 else [start, start + 500, start + 1500, start + 2000]
        assert (tmp_path / "intent/phase-1-input.json").read_bytes() == before
        return {"timestamps_ms": stamps}
    def tool_samples(source, start, end, **kwargs):
        return {"timestamps_ms": ([start, start + 500] if frame_count == 2 else [start, start + 500, start + 1500, start + 2000])}
    monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", tool_samples)
    def visual_provider(request):
        frozen = json.loads((tmp_path / "intent/visual-selection.json").read_text())
        assert frozen["selected_candidate_id"] == picked["later"]["candidate_id"]
        vision_calls.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
            "status": "SUPPORTED", "summary": "Mock verdict tests orchestration, not visual accuracy.", "frame_ids": ["f0001", "f0002"]})}}]})
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    with (httpx.Client(transport=httpx.MockTransport(text_provider)) as text_client,
          httpx.Client(transport=httpx.MockTransport(visual_provider)) as vision_client):
        tool = build_visual_tool(source=source, output_dir=tmp_path, source_hash=source_hash, duration_ms=20000,
            client=vision_client, model="mock-vlm", api_key="fixture-key", base_url="https://visual.invalid/v1")
        options = plan_options(tmp_path, client=text_client, max_calls=3, utterances=rows, source_hash=source_hash,
            instruction=brief, visual_tool=tool, visual_guidance_version=3, visual_scout=scout)
        result = build_clip_plan(**options)
        assert scout_calls == [(picked["primary"]["start_ms"], picked["primary"]["end_ms"]), (8000, 12000)]
        review = result["provenance"]["visual_review"]
        assert review["candidate"] == {"start_ms": 8000, "end_ms": 12000}
        assert review["status"] == ("SUPPORTED" if frame_count == 4 else "INSUFFICIENT")
        if frame_count == 2:
            assert result["outputs"][0]["status"] == "NEEDS_REVIEW"
        replaying = True
        monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **k: pytest.fail("Replay rescanned source"))
        assert build_clip_plan(**options) == result
    assert len(text_calls) == 2 and len(vision_calls) == 1
    validate_clip_plan(result, rows)


@pytest.fixture(scope="module")
def comparison_source(tmp_path_factory):
    """Two real, disjoint color regions; provider replies below remain synthetic."""
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("Real FFmpeg tools are required for comparison evidence")
    source = tmp_path_factory.mktemp("comparison-source") / "red-then-blue.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-f", "lavfi", "-i", "color=c=red:s=160x90:r=20:d=8",
                    "-vf", "drawbox=x=0:y=0:w=iw:h=ih:color=blue:t=fill:enable='gte(t,4)'",
                    "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(source)],
                   check=True, capture_output=True, timeout=30)
    return source


def comparison_candidates():
    return [{"candidate_id": label, "goal_id": "demo", "start_ms": start, "end_ms": start + 4000,
             "utterances": [{"utterance_id": label, "start_ms": start, "end_ms": start + 4000,
                             "text": "The same spoken clue appears twice.", "source_chunk_id": "c0"}]}
            for label, start in (("earlier", 0), ("later", 4000))]


def comparison_options(source, directory, **overrides):
    return {"source": source, "output_dir": directory, "source_hash": hashlib.sha256(source.read_bytes()).hexdigest(),
            "duration_ms": 8000, "model": "synthetic-vlm", "api_key": "synthetic-key",
            "base_url": "https://visual.invalid/v1", **overrides}


def comparison_reply(primary="MISMATCH", alternate="SUPPORTED"):
    return {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
        "primary": {"status": primary, "summary": "Synthetic primary verdict.", "frame_ids": ["f0001"]},
        "alternate": {"status": alternate, "summary": "Synthetic alternate verdict.", "frame_ids": ["f0003"]},
    })}}]}


@pytest.mark.parametrize("reverse", [False, True])
def test_comparison_one_http_request_has_two_real_jpegs_per_candidate_and_frozen_replay(tmp_path, comparison_source, reverse):
    source = comparison_source
    candidates = comparison_candidates()[:: -1 if reverse else 1]
    calls, scouting = [], []

    def scout(start, end):
        scouting.append((start, end))
        # Four-frame proposals use the same strongest pair, keeping the whole request to four JPEGs.
        return {"timestamps_ms": [start + 500, start + 1000, start + 2500, start + 3000],
                "fallback_timestamps_ms": [start + 1000, start + 3000]}

    def provider(request):
        calls.append(json.loads(request.content))
        assert len(calls) == 1 and request.url.path == "/v1/chat/completions"
        return httpx.Response(200, json=comparison_reply())

    args = ("Keep the blue scene.", {"goal_id": "demo"}, *candidates, "Does this candidate show a blue screen?")
    options = comparison_options(source, tmp_path, scout=scout)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = build_visual_comparison_tool(client=client, **options)(*args)
    assert [verdict["status"] for verdict in result] == ["MISMATCH", "SUPPORTED"]
    assert scouting == [(candidate["start_ms"], candidate["end_ms"]) for candidate in candidates]
    content = calls[0]["messages"][1]["content"]
    assert [part["text"] for part in content if part.get("text", "").startswith("CANDIDATE ")] == [
        "CANDIDATE primary", "CANDIDATE alternate"]
    photos = [part for part in content if part["type"] == "image_url"]
    assert len(photos) == 4
    for group, (candidate, verdict) in enumerate(zip(candidates, result, strict=True)):
        assert len(verdict["frames"]) == 2
        observation = {**verdict, "question": args[-1], "candidate": {key: candidate[key] for key in ("start_ms", "end_ms")}}
        assert valid_observation(observation, 8000, first_frame_number=1 + group * 2)
        if group:
            assert not valid_observation(observation, 8000), "Legacy validation must still start at f0001"
        for offset, frame in enumerate(verdict["frames"]):
            expected_ms = candidate["start_ms"] + (1000, 3000)[offset]
            assert actual_position(frame) * 1000 == expected_ms
            data = base64.b64decode(photos[group * 2 + offset]["image_url"]["url"].split(",", 1)[1], validate=True)
            assert data == (tmp_path / "visual-frames" / (frame["frame_id"] + ".jpg")).read_bytes()
            assert hashlib.sha256(data).hexdigest() == frame["sha256"]
            pixel = subprocess.run(["ffmpeg", "-v", "error", "-f", "image2pipe", "-i", "pipe:0", "-vf", "scale=1:1",
                                    "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                                   input=data, check=True, capture_output=True, timeout=15).stdout
            assert pixel[0 if expected_ms < 4000 else 2] > 200
            assert pixel[2 if expected_ms < 4000 else 0] < 20
    checkpoint = tmp_path / "rough-cut-visual-comparison" / "state.json"
    before = checkpoint.read_bytes()
    assert len(json.loads(before)["calls"]) == 1
    def never(*_):
        pytest.fail("A comparison replay must not scout or call a provider")
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        assert build_visual_comparison_tool(client=client, **{**options, "scout": never})(*args) == result
        with pytest.raises(SegmentationError) as error:
            build_visual_comparison_tool(client=client, **options)(*args[:-1], "A different visual predicate?")
        assert error.value.code == "INVALID_VISUAL_CACHE"
    assert checkpoint.read_bytes() == before


@pytest.mark.parametrize("invalid", ["overlap", "same", "foreign-goal", "out-of-bounds"])
def test_comparison_rejects_invalid_ranges_before_sampling_or_dispatch(tmp_path, invalid):
    primary, alternate = comparison_candidates()
    if invalid == "overlap":
        alternate["start_ms"] = 3999
    elif invalid == "same":
        alternate = primary
    elif invalid == "foreign-goal":
        alternate["goal_id"] = "other"
    else:
        alternate["end_ms"] = 8001
    def never(*_):
        pytest.fail("Invalid comparison cannot sample or dispatch")
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        tool = build_visual_comparison_tool(source=tmp_path / "absent.mp4", output_dir=tmp_path,
            source_hash="a" * 64, duration_ms=8000, client=client, model="fixture", api_key="fixture-key",
            base_url="https://visual.invalid/v1", scout=never)
        with pytest.raises(SegmentationError) as error:
            tool("brief", {"goal_id": "demo"}, primary, alternate, "What is visible?")
        assert error.value.code == "INVALID_VISUAL_REQUEST"


@pytest.mark.parametrize("failure", ["cross-group", "malformed", "uncertain", "budget"])
def test_comparison_bad_or_unknown_response_never_retries_either_candidate(tmp_path, comparison_source, failure):
    calls = []
    def provider(request):
        calls.append(request)
        if failure == "uncertain":
            raise httpx.ReadTimeout("Synthetic unknown outcome", request=request)
        if failure == "budget":
            raise ModelBudgetError("MODEL_BUDGET_EXHAUSTED")
        response = comparison_reply()
        if failure == "cross-group":
            value = json.loads(response["choices"][0]["message"]["content"])
            value["alternate"]["frame_ids"] = ["f0001"]
            response["choices"][0]["message"]["content"] = json.dumps(value)
        else:
            response["choices"][0]["message"]["content"] = "{}"
        return httpx.Response(200, json=response)
    args = ("brief", {"goal_id": "demo"}, *comparison_candidates(), "What is visible?")
    options = comparison_options(comparison_source, tmp_path, scout=lambda *_: None)
    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        result = build_visual_comparison_tool(client=client, **options)(*args)
        assert all(verdict["status"] == "UNAVAILABLE" and verdict["frames"] == [] for verdict in result)
        assert build_visual_comparison_tool(client=client, **options)(*args) == result
    assert len(calls) == 1
    state_path = tmp_path / "rough-cut-visual-comparison" / "state.json"
    state = json.loads(state_path.read_text())
    assert len(state["calls"]) == 1
    if failure in {"uncertain", "budget"}:
        # Model a process that died after dispatch but before saving the friendly unavailable result.
        del state["unavailable"]
        state_path.write_text(json.dumps(state), encoding="utf-8")
        with httpx.Client(transport=httpx.MockTransport(lambda _: pytest.fail("Unknown dispatch was repeated"))) as client:
            client.livecut_resumable_text = True
            outcome = build_visual_comparison_tool(client=client, **options)(*args)
        assert all(verdict["status"] == "UNAVAILABLE" for verdict in outcome)


def test_comparison_one_missing_pack_returns_both_unavailable_without_provider(tmp_path, comparison_source, monkeypatch):
    from livecut.agent_frames import FrameStore
    from livecut.vision import VisionError

    original = FrameStore.inspect
    def missing(self, name, arguments, **kwargs):
        if arguments["timestamps_ms"][0] >= 4000:
            raise VisionError("INVALID_VISUAL_FRAME", "Synthetic second pack failure")
        return original(self, name, arguments, **kwargs)
    monkeypatch.setattr(FrameStore, "inspect", missing)
    def never(*_):
        pytest.fail("Incomplete packs cannot dispatch a comparison")
    args = ("brief", {"goal_id": "demo"}, *comparison_candidates(), "What is visible?")
    options = comparison_options(comparison_source, tmp_path, scout=lambda *_: None)
    with httpx.Client(transport=httpx.MockTransport(never)) as client:
        tool = build_visual_comparison_tool(client=client, **options)
        result = tool(*args)
        assert all(verdict["status"] == "UNAVAILABLE" and verdict["frames"] == [] for verdict in result)
        monkeypatch.setattr(FrameStore, "inspect", never)
        assert tool(*args) == result
    assert json.loads((tmp_path / "rough-cut-visual-comparison" / "state.json").read_text())["calls"] == []
