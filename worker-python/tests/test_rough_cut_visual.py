"""Optional rough-cut observations with real local media and synthetic providers."""

import base64
import hashlib
import json

import httpx
import pytest
from livecut.agent_frames import actual_position
from livecut.intent import (
    VISUAL_ROUGH_CUT_POLICY,
    VISUAL_ROUGH_CUT_VERSION,
    _visual_candidates,
    build_clip_plan,
    validate_clip_plan,
)
from livecut.intent_retrieval import build_index, retrieve
from livecut.model_budget import ModelBudgetError
from livecut.rough_cut_visual import build_visual_tool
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
