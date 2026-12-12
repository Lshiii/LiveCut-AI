"""A separate, one-attempt image route must not become a text fallback."""
import hashlib
import threading

import httpx
import pytest
from livecut.clip_vision_provider import VISUAL_ROUGH_CUT_POLICY, VISUAL_ROUGH_CUT_STAGE
from livecut.model_budget import BudgetTransport, ModelBudgetError
from livecut.worker import AnalysisStageExecutor, Lease, LeaseGuard, StageContext, WorkerError
from livecut.worker_client import WorkerClient, WorkerClientError
from test_model_budget import BudgetClient
from test_worker import claim
from test_worker_presence import PresenceClient, worker

VISION_URL = "https://vision.example/v1/chat/completions"
MODEL = "shared-model"
CLIP = {"output_policy": VISUAL_ROUGH_CUT_POLICY, "visual_model_id": MODEL, "max_text_calls": 3, "topic_hints": []}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_MODEL", MODEL)
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-vision")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://vision.example/v1")


@pytest.mark.parametrize("stage,protocol,budget,valid", [
    (VISUAL_ROUGH_CUT_STAGE, 11, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 14, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 15, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 16, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 17, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 18, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 19, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 35, 3, True),
    (VISUAL_ROUGH_CUT_STAGE, 36, 3, True),
    ("SEGMENT", 11, 3, False),
    ("SEGMENT", 14, 3, False),
    ("SEGMENT", 15, 3, False),
    ("SEGMENT", 16, 3, False),
    ("SEGMENT", 17, 3, False),
    ("SEGMENT", 18, 3, False),
    ("SEGMENT", 19, 3, False),
    ("SEGMENT", 35, 3, False),
    ("SEGMENT", 36, 3, False),
    (VISUAL_ROUGH_CUT_STAGE, 10, 3, False),
    (VISUAL_ROUGH_CUT_STAGE, 11, 2, False),
    (VISUAL_ROUGH_CUT_STAGE, 14, 2, False),
    (VISUAL_ROUGH_CUT_STAGE, 18, 2, False),
    (VISUAL_ROUGH_CUT_STAGE, 19, 2, False),
    (VISUAL_ROUGH_CUT_STAGE, 35, 2, False),
    (VISUAL_ROUGH_CUT_STAGE, 36, 2, False),
])
def test_visual_policy_is_bound_to_stage_protocol_and_minimum_budget(stage, protocol, budget, valid):
    clip = CLIP | {"max_text_calls": budget} | ({"screen_context": {}} if protocol in (19, 36) else {})
    wire = claim(stage_type=stage, required_worker_protocol=protocol, config={"clip_request": clip})
    if valid:
        assert Lease.parse(wire).stage_type == VISUAL_ROUGH_CUT_STAGE
    else:
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(wire)


@pytest.mark.parametrize("server_ready,guidance_ready,comparison_ready,evidence_ready,long_cue_ready,focus_ready,versions", [
    (False, True, True, True, True, True, (1, 2)),
    (True, None, None, None, None, None, (1, 2, 11)),
    (True, False, None, None, None, None, (1, 2, 11)),
    (True, True, None, None, None, None, (1, 2, 11, 14)),
    (True, True, False, None, None, None, (1, 2, 11, 14)),
    (True, True, True, None, None, None, (1, 2, 11, 14, 15)),
    (True, True, True, False, None, None, (1, 2, 11, 14, 15)),
    (True, True, True, True, None, None, (1, 2, 11, 14, 15, 16)),
    (True, True, True, True, False, True, (1, 2, 11, 14, 15, 16)),
    (True, True, True, True, True, None, (1, 2, 11, 14, 15, 16, 17)),
    (True, True, True, True, True, False, (1, 2, 11, 14, 15, 16, 17)),
    (True, True, True, True, True, True, (1, 2, 11, 14, 15, 16, 17, 18)),
])
def test_visual_protocols_are_negotiated_in_order(configured, server_ready, guidance_ready, comparison_ready,
                                                  evidence_ready, long_cue_ready, focus_ready, versions):
    probes = []

    def route(request):
        path = request.url.path
        if path.endswith("speech-lookup"):
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2})
        if path.endswith("visual-rough-cut"):
            probes.append("legacy")
            return httpx.Response(200, json={"visual_rough_cut_supported": server_ready, "worker_protocol": 11})
        if path.endswith("visual-rough-cut-guidance"):
            probes.append("guidance")
            if guidance_ready is not None:
                return httpx.Response(200, json={"visual_rough_cut_guidance_supported": guidance_ready, "worker_protocol": 14})
        if path.endswith("visual-rough-cut-comparison"):
            probes.append("comparison")
            if comparison_ready is not None:
                return httpx.Response(200, json={"visual_rough_cut_comparison_supported": comparison_ready, "worker_protocol": 15})
        if path.endswith("visual-rough-cut-evidence"):
            probes.append("evidence")
            if evidence_ready is not None:
                return httpx.Response(200, json={"visual_rough_cut_evidence_supported": evidence_ready, "worker_protocol": 16})
        if path.endswith("visual-rough-cut-long-cue"):
            probes.append("long-cue")
            if long_cue_ready is not None:
                return httpx.Response(200, json={"visual_rough_cut_long_cue_supported": long_cue_ready, "worker_protocol": 17})
        if path.endswith("visual-rough-cut-focus"):
            probes.append("focus")
            if focus_ready is not None:
                return httpx.Response(200, json={"visual_rough_cut_focus_supported": focus_ready, "worker_protocol": 18})
        return httpx.Response(404)
    api = WorkerClient("http://localhost", "test-key", transport=httpx.MockTransport(route))
    try:
        assert api.worker_protocol_versions() == versions
        assert probes == (["legacy"] + ["guidance"] * server_ready + ["comparison"] * bool(server_ready and guidance_ready)
                          + ["evidence"] * bool(server_ready and guidance_ready and comparison_ready)
                          + ["long-cue"] * bool(server_ready and guidance_ready and comparison_ready and evidence_ready)
                          + ["focus"] * bool(server_ready and guidance_ready and comparison_ready and evidence_ready and long_cue_ready))
    finally:
        api.close()


def test_unconfigured_worker_does_not_probe_visual_capabilities(monkeypatch):
    monkeypatch.delenv("LIVECUT_AGENT_VISUAL_API_KEY", raising=False)

    def route(request):
        path = request.url.path
        assert "visual-rough-cut" not in path
        if path.endswith("speech-lookup"):
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2})
        return httpx.Response(404)

    api = WorkerClient("http://localhost", "test-key", transport=httpx.MockTransport(route))
    try:
        assert api.worker_protocol_versions() == (1, 2)
    finally:
        api.close()


@pytest.mark.parametrize("method,field,wrong_protocol", [
    ("visual_rough_cut_guidance_supported", "visual_rough_cut_guidance_supported", 11),
    ("visual_rough_cut_focus_supported", "visual_rough_cut_focus_supported", 17),
    ("visual_rough_cut_duration_supported", "visual_rough_cut_duration_supported", 18),
    ("visual_rough_cut_screen_duration_supported", "visual_rough_cut_screen_duration_supported", 19),
])
def test_visual_capability_rejects_a_legacy_protocol_on_new_endpoint(method, field, wrong_protocol):
    api = WorkerClient("http://localhost", "test-key", transport=httpx.MockTransport(lambda _: httpx.Response(
        200, json={field: True, "worker_protocol": wrong_protocol})))
    try:
        with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
            getattr(api, method)()
    finally:
        api.close()


def test_visual_guidance_registration_keeps_srt_protocols_sorted(tmp_path, configured):
    client = PresenceClient(idle=True)
    client.worker_protocol_versions = lambda: (1, 2, 11, 14, 15, 16, 17, 18)
    client.srt_transcript_supported = lambda: True
    client.silent_srt_transcript_supported = lambda: True
    worker(tmp_path, client, []).run_once()
    _, _, stages, options = client.registrations[0]
    assert VISUAL_ROUGH_CUT_STAGE in stages
    assert options["supported_protocol_versions"] == [1, 2, 11, 12, 13, 14, 15, 16, 17, 18]


@pytest.mark.parametrize("protocol", [11, 14, 15, 16, 17, 18, 35])
def test_executor_shares_only_guided_scouts_with_visual_tool(tmp_path, configured, monkeypatch, protocol):
    source = tmp_path / "videos" / "video.mp4"
    source.parent.mkdir()
    source.write_bytes(b"source")
    transcript = tmp_path / "transcript.json"
    transcript.write_text("[]", encoding="utf-8")
    media = tmp_path / "media.json"
    media.write_text('{"duration_ms":20000}', encoding="utf-8")
    directory = tmp_path / "attempt"
    directory.mkdir()
    config = CLIP | {"request_id": "cut-1", "instruction": "Find the second color change.",
        "source_job_id": "job-1", "source_transcript_key": "transcript.json",
        "source_transcript_hash": hashlib.sha256(transcript.read_bytes()).hexdigest(),
        "duration_ms": 20000, "text_model_id": "text"}
    lease = Lease.parse(claim(stage_type=VISUAL_ROUGH_CUT_STAGE, required_worker_protocol=protocol,
                             source_hash=hashlib.sha256(source.read_bytes()).hexdigest(),
                             config={"clip_request": config}))
    stop = threading.Event()
    context = StageContext(lease, tmp_path, directory, LeaseGuard(lease, stop))
    monkeypatch.setattr(context, "predecessor", lambda stage, _kind: {"ASR": transcript, "MEDIA": media}[stage])
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)
    scanned = []

    def scan(path, start, end, *, ffmpeg_path, guard):
        assert path.read_bytes() == source.read_bytes() and ffmpeg_path == "fixture-ffmpeg"
        guard()
        scanned.append((start, end))
        return {"timestamps_ms": [start, end - 1]} if start < 1000 else None

    def visual_tool(*, scout, **_kwargs):
        if protocol >= 14:
            assert scout(500, 2500) == {"timestamps_ms": [500, 2499]}
        else:
            assert scout is None
        return lambda *_args: None

    def comparison_tool(*, scout, **_kwargs):
        assert scout(500, 2500) == {"timestamps_ms": [500, 2499]}
        return lambda *_args: ("first", "second")

    def plan(_transcript, _duration, _brief, output_dir, **options):
        assert options.get("visual_duration_phrases") is (True if protocol == 35 else None)
        assert "preserve_rough_cut_coverage" not in options and "screen_index" not in options
        if protocol >= 14:
            assert options["visual_guidance_version"] == (7 if protocol == 35 else protocol - 11)
            scout = options["visual_scout"]
            scout(500, 2500)["timestamps_ms"].append(0)
            assert scout(1000, 3000) is None and scout(1000, 3000) is None
            with pytest.raises(WorkerError, match="INVALID_VISUAL_ROUGH_CUT_INPUT"):
                scout(0, 15001)
            stop.set()
            try:
                with pytest.raises(WorkerError, match="WORKER_STOPPED"):
                    scout(500, 2500)
            finally:
                stop.clear()
        else:
            assert "visual_scout" not in options and "visual_guidance_version" not in options
        assert ("visual_comparison_tool" in options) == (protocol >= 15)
        if protocol >= 15:
            assert options["visual_comparison_tool"]("brief", {}, {}, {}, "question") == ("first", "second")
        else:
            options["visual_tool"]("brief", {}, {}, "question")
        for filename in ("clip-plan.json", "retrieval-index.json", "retrieval-trace.json"):
            (output_dir / filename).write_text("{}", encoding="utf-8")
        return {"provenance": {"visual_review": {"frames": []}}}

    monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", scan)
    monkeypatch.setattr("livecut.rough_cut_visual.build_visual_tool", visual_tool)
    monkeypatch.setattr("livecut.rough_cut_visual.build_visual_comparison_tool", comparison_tool)
    monkeypatch.setattr("livecut.intent.build_clip_plan", plan)
    executor = AnalysisStageExecutor(ffmpeg_path="fixture-ffmpeg", transport_factory=lambda *_: httpx.MockTransport(
        lambda _request: pytest.fail("A mocked planning adapter must not call a provider")))
    result = executor(context)
    assert result["stage_type"] == VISUAL_ROUGH_CUT_STAGE
    assert scanned == ([(500, 2500), (1000, 3000)] if protocol >= 14 else [])


def _context(tmp_path, protocol=11):
    clip = CLIP | ({"screen_context": {}} if protocol in (19, 36) else {})
    lease = Lease.parse(claim(stage_type=VISUAL_ROUGH_CUT_STAGE, required_worker_protocol=protocol, config={"clip_request": clip}))
    return StageContext(lease, tmp_path, tmp_path / "attempt", LeaseGuard(lease, threading.Event()))


def _pictures(count=2):
    content = [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,example{i}"}} for i in range(count)]
    return {"model": MODEL, "messages": [{"role": "user", "content": content}]}


@pytest.mark.parametrize("protocol,count", [(11, 2), (14, 4), (15, 4), (16, 4), (17, 4), (18, 4), (19, 4), (35, 4), (36, 4)])
def test_image_role_freezes_endpoint_model_count_and_operation_identity(tmp_path, configured, protocol, count):
    events = []
    ledger = BudgetClient(events)

    def provider(_):
        events.append("provider")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop"}]})

    headers = {"Authorization": "Bearer synthetic-vision"}
    with httpx.Client(transport=BudgetTransport(ledger, _context(tmp_path, protocol), clip_vision=True,
                                               inner=httpx.MockTransport(provider))) as client:
        for url, body in ((VISION_URL, _pictures(5)), (VISION_URL, _pictures(1)), ("https://other.example/v1/chat/completions", _pictures())):
            with pytest.raises(ModelBudgetError, match="INVALID_CLIP_VISION_REQUEST"):
                client.post(url, headers=headers, json=body)
        assert not events
        for _ in range(2):
            assert client.post(VISION_URL, headers=headers, json=_pictures(count)).status_code == 200
    assert events == ["reserve", "DISPATCHING", "provider", "SUCCEEDED", "reserve"]
    assert all(row["kind"] == "TEXT" and row["operation_key"] == "clip-vision-" + row["input_hash"]
               for row in ledger.reservations)


def test_text_role_blocks_pictures_even_when_model_ids_match(tmp_path, configured):
    events = []
    ledger = BudgetClient(events)
    with httpx.Client(transport=BudgetTransport(ledger, _context(tmp_path),
                                               inner=httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": []})))) as client:
        with pytest.raises(ModelBudgetError, match="MODEL_OPERATION_NOT_ALLOWED"):
            client.post(VISION_URL, json=_pictures())
        assert not events
        client.post(VISION_URL, json={"model": MODEL, "messages": [{"role": "user", "content": "plain prompt"}]})
    assert ledger.reservations[0]["operation_key"].startswith("text-")
