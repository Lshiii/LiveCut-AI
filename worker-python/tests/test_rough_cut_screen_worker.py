"""Screen protocols reuse published OCR locators without extra OCR or model requests."""
import copy
import json
import threading
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from jsonschema import Draft202012Validator
from livecut.segmentation import SegmentationError
from livecut.worker import (
    AnalysisStageExecutor,
    Lease,
    LeaseGuard,
    WorkerError,
    _native_path,
    _write,
    sha256,
)
from livecut.worker_client import WorkerClient, WorkerClientError
from test_agent_screen_source import published_context
from test_agent_visual import real_source as _real_source
from test_intent import output, raw
from test_rough_cut_vision_routing import CLIP
from test_rough_cut_vision_routing import configured as _configured
from test_worker import claim
from test_worker_presence import PresenceClient, worker

real_source = _real_source
configured = _configured
VERSIONS = (1, 2, 11, 14, 15, 16, 17, 18, 19)


@pytest.mark.parametrize("screen,duration,screen_duration,extra", [
    (None, None, None, ()), (False, False, True, ()), (True, None, None, (19,)),
    (False, True, True, (35,)), (True, False, True, (19,)),
    (True, True, None, (19, 35)), (True, True, False, (19, 35)), (True, True, True, (19, 35, 36)),
])
def test_screen_capability_is_optional_exact_and_after_focus(configured, screen, duration, screen_duration, extra):
    observed = []
    fields = {"speech-lookup": ("speech_lookup_supported", 2),
        "visual-rough-cut": ("visual_rough_cut_supported", 11),
        "visual-rough-cut-guidance": ("visual_rough_cut_guidance_supported", 14),
        "visual-rough-cut-comparison": ("visual_rough_cut_comparison_supported", 15),
        "visual-rough-cut-evidence": ("visual_rough_cut_evidence_supported", 16),
        "visual-rough-cut-long-cue": ("visual_rough_cut_long_cue_supported", 17),
        "visual-rough-cut-focus": ("visual_rough_cut_focus_supported", 18),
        "visual-rough-cut-screen": ("visual_rough_cut_screen_supported", 19),
        "visual-rough-cut-duration": ("visual_rough_cut_duration_supported", 35),
        "visual-rough-cut-screen-duration": ("visual_rough_cut_screen_duration_supported", 36)}
    enabled = {19: screen, 35: duration, 36: screen_duration}

    def receive(request):
        name = request.url.path.rsplit("/", 1)[-1]
        observed.append(name)
        entry = fields.get(name)
        if entry and enabled.get(entry[1], True) is not None:
            return httpx.Response(200, json={entry[0]: enabled.get(entry[1], True), "worker_protocol": entry[1]})
        return httpx.Response(404)

    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))
    try:
        assert client.worker_protocol_versions() == (*VERSIONS[:-1], *extra)
        assert observed.index("visual-rough-cut-focus") < observed.index("visual-rough-cut-screen")
        assert observed.index("visual-rough-cut-focus") < observed.index("visual-rough-cut-duration")
        assert ("visual-rough-cut-screen-duration" in observed) == bool(screen and duration)
    finally:
        client.close()


@pytest.mark.parametrize("body", [
    {"visual_rough_cut_screen_supported": True, "worker_protocol": 18},
    {"visual_rough_cut_screen_supported": 1, "worker_protocol": 19},
    {"visual_rough_cut_screen_supported": True, "worker_protocol": 19, "extra": True},
])
def test_screen_capability_does_not_accept_legacy_or_extra_fields(body):
    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(lambda _: httpx.Response(200, json=body)))
    try:
        with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
            client.visual_rough_cut_screen_supported()
    finally:
        client.close()


@pytest.mark.parametrize("versions,missing", [
    (VERSIONS, 18), ((*VERSIONS[:-1], 35), 18), ((*VERSIONS, 35, 36), 19), ((*VERSIONS, 35, 36), 35),
])
def test_screen_worker_registration_preserves_chain_and_rejects_missing_dependencies(tmp_path, configured, versions, missing):
    client = PresenceClient(idle=True)
    client.worker_protocol_versions = lambda: versions
    assert worker(tmp_path, client, []).run_once() == "idle"
    assert client.registrations[0][3]["supported_protocol_versions"] == list(versions)
    client = PresenceClient(idle=True)
    client.worker_protocol_versions = lambda: tuple(v for v in versions if v != missing)
    with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
        worker(tmp_path, client, []).run_once()
    assert client.registrations == []


@pytest.mark.parametrize("protocol", [11, 14, 15, 16, 17, 18, 35])
def test_non_screen_visual_claims_reject_screen_context(protocol):
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=protocol,
                          config={"clip_request": CLIP | {"screen_context": {}}}))


@pytest.mark.parametrize("clip", [CLIP, CLIP | {"screen_context": None}])
@pytest.mark.parametrize("protocol", [19, 36])
def test_screen_claim_requires_explicit_frozen_context(clip, protocol):
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=protocol, config={"clip_request": clip}))


def screen_context(tmp_path, source, protocol=19):
    context, analysis = published_context(tmp_path, source)
    original = context.lease.config["agent_turn"]
    clip = CLIP | {"request_id": "cut-with-published-screen", "instruction": "Find the visible cache heading.",
        "source_job_id": context.lease.job_id, "source_transcript_key": original["source_transcript_key"],
        "source_transcript_hash": original["source_transcript_hash"], "duration_ms": original["duration_ms"],
        "text_model_id": "text-model", "screen_context": original["screen_context"]}
    context.lease = replace(context.lease, stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=protocol,
                           config={"clip_request": clip})
    context.guard = LeaseGuard(context.lease, threading.Event())
    return context, analysis


@pytest.mark.parametrize("protocol", [19, 36])
def test_executor_validates_published_screen_and_only_passes_index_to_guidance8(tmp_path, real_source, monkeypatch, configured, protocol):
    context, analysis = screen_context(tmp_path, real_source, protocol)
    planned, transports = [], []
    for name in ("cached_observe_video_ocr", "discover_topics", "transcribe_file"):
        monkeypatch.setattr("livecut.worker." + name, lambda *a, **kw: pytest.fail("Preparation must not run"))
    monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **kw: pytest.fail("Plumbing must not scout"))
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)

    def plan(transcript, duration, brief, directory, **options):
        assert transcript == analysis["utterances"] and duration == analysis["duration_ms"]
        assert options["visual_guidance_version"] == 8
        assert options.get("visual_duration_phrases") is (True if protocol == 36 else None)
        assert "preserve_rough_cut_coverage" not in options
        assert options["screen_index"]["screen_source"] == context.lease.config["clip_request"]["screen_context"]["screen_source"]
        assert options["screen_index"]["rows"][0]["observed_text"] == "UNSPOKEN_SCREEN_TOKEN Cache"
        assert callable(options["visual_tool"]) and callable(options["visual_comparison_tool"])
        planned.append(copy.deepcopy(options["screen_index"]))
        for filename in ("clip-plan.json", "retrieval-index.json", "retrieval-trace.json"):
            _write(directory / filename, {})
        return {"provenance": {"visual_review": {"frames": []}}}

    monkeypatch.setattr("livecut.intent.build_clip_plan", plan)
    def transport(_context, operation):
        transports.append(operation)
        return httpx.MockTransport(lambda _: pytest.fail("No model dispatch in this plumbing test"))
    result = AnalysisStageExecutor(transport_factory=transport)(context)
    assert result["stage_type"] == "VISUAL_ROUGH_CUT" and len(planned) == 1 and transports == ["text"]


@pytest.mark.parametrize("protocol,version,maximum", [
    (18, "rough-cut-visual-v1", 30_000), (19, "rough-cut-visual-v1", 30_000),
    (30, "rough-cut-clips-v4", 90_000), (34, "rough-cut-clips-v5", 90_000),
    (35, "rough-cut-visual-v2", 90_000), (36, "rough-cut-visual-v2", 90_000),
])
def test_frozen_worker_lease_binds_prompt_and_time_limit_through_replay(
        tmp_path, real_source, monkeypatch, configured, protocol, version, maximum):
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "synthetic-text")
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "dashscope")
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "https://synthetic.invalid")
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)
    context, _ = screen_context(tmp_path, real_source, protocol)
    clip = context.lease.config["clip_request"]
    clip["instruction"] = "讲清缓存失效的原因和解决方法，成片1分钟30秒以内。"
    screen = protocol in (19, 36)
    if not screen:
        del clip["screen_context"]
    visual = protocol not in (30, 34)
    if not visual:
        context.lease = replace(context.lease, stage_type="SEGMENT")
        context.guard = LeaseGuard(context.lease, threading.Event())
        del clip["visual_model_id"]
        clip.update(output_policy="whole_video_rough_cut_v1", max_text_calls=2)

    calls, image_calls = [], []

    def provide(request):
        messages = json.loads(request.content)["input"]["messages"]
        calls.append(json.loads(messages[1]["content"]))
        if len(calls) == 1:
            goal = {"goal_id": "cause", "description": "缓存失效", "queries": ["缓存失效"]}
            if screen:
                goal["screen_queries"] = ["Cache"]
            return httpx.Response(200, json=raw({"goals": [goal],
                "constraints": {"keep_explanation_complete": True, "exclude": []}}))
        assert len(calls) == 2
        selection = {"outputs": [output("cause", [("z0", "c2")], ["z0", "c2"])]}
        if visual:
            candidate = next(c for c in calls[-1]["visual_candidates"] if bool(c.get("screen_sample")) == screen)
            selection["visual_check"] = {"goal_id": "cause", "candidate_id": candidate["candidate_id"],
                                         "question": "Is the example on screen?", "purpose": "SELECT_INTERVAL"}
        else:
            # The alternate keeps the failure cause but omits the requested fix.
            selection["shorter_outputs"] = [output("cause", [("z0", "z0")], ["z0"])]
        return httpx.Response(200, json=raw(selection))

    def observe(request):
        assert "UNSPOKEN_SCREEN_TOKEN" not in request.content.decode()
        image_calls.append(json.loads(request.content))
        return httpx.Response(200, json=raw({"status": "SUPPORTED", "summary": "Synthetic verdict.",
                                             "frame_ids": ["f0001", "f0002"]})["output"])

    def transport(_context, operation):
        assert operation in {"text", "clip-vision"}
        return httpx.MockTransport(provide if operation == "text" else observe)

    executor = AnalysisStageExecutor(transport_factory=transport)
    manifest = executor(context)
    assert executor(context) == manifest and len(calls) == 2
    assert len(image_calls) == int(visual)
    assert calls[0]["explicit_max_duration_ms"] == maximum
    artifact = next(row for row in manifest["artifacts"] if row["kind"] == "clip_plan")
    plan = json.loads(_native_path(context.storage_root / artifact["key"]).read_bytes())
    assert plan["provenance"]["prompt_version"] == version
    assert plan["constraints"]["max_duration_ms"] == maximum
    assert plan["outputs"][0]["status"] == ("NEEDS_REVIEW" if screen else "FOUND")
    if visual:
        review = plan["provenance"]["visual_review"]
        assert review["status"] == "SUPPORTED" and len(review["frames"]) in (2, 4)
        assert len([row for row in manifest["artifacts"] if row["kind"] == "clip_visual_frame"]) == len(review["frames"])
    else:
        assert plan["outputs"][0]["parts"][0]["end_utterance_id"] == ("z0" if protocol == 30 else "c2")
    schema = json.loads((Path(__file__).resolve().parents[2] / "contracts/clip-plan.schema.json").read_bytes())
    validator = Draft202012Validator(schema)
    validator.validate(plan)
    # A visual plan cannot be relabelled as a transcript-only plan or vice versa.
    plan["provenance"]["prompt_version"] = "rough-cut-clips-v5" if visual else "rough-cut-visual-v2"
    assert not validator.is_valid(plan)
    if protocol in (18, 19, 30):
        successor = {18: 35, 19: 36, 30: 34}[protocol]
        context.lease = replace(context.lease, required_worker_protocol=successor)
        context.guard = LeaseGuard(context.lease, threading.Event())
        with pytest.raises(SegmentationError, match="different inputs"):
            executor(context)
        assert len(calls) == 2 and len(image_calls) == int(visual)


@pytest.mark.parametrize("protocol", [19, 36])
@pytest.mark.parametrize("change", ["jpeg", "observations", "segment_source", "generation", "missing_segment",
    "missing_timeline", "analysis_hash", "unbound_analysis", "transcript"])
def test_untrusted_screen_source_fails_before_transport(tmp_path, real_source, monkeypatch, change, protocol):
    context, analysis = screen_context(tmp_path, real_source, protocol)
    clip = context.lease.config["clip_request"]
    screen = clip["screen_context"]
    directory = context.storage_root / screen["segment"]["manifest_key"]
    if change == "jpeg":
        _native_path(directory.parent / "ocr/frames/ocr_000001.jpg").write_bytes(b"changed")
    elif change == "observations":
        _native_path(directory.parent / "ocr/observations.json").unlink()
    elif change == "segment_source":
        screen["segment"]["input_sha256"] = "0" * 64
    elif change == "generation":
        screen["segment"]["analysis_generation"] += 1
    elif change.startswith("missing_"):
        context.lease.artifacts[:] = [ref for ref in context.lease.artifacts if ref["stage_type"] != change[8:].upper()]
    elif change == "analysis_hash":
        screen["analysis"]["sha256"] = "0" * 64
    elif change == "unbound_analysis":
        _write(context.storage_root / "same-analysis.json", analysis)
        screen["analysis"] = {"key": "same-analysis.json", "sha256": sha256(context.storage_root / "same-analysis.json")}
    else:
        path = context.predecessor("ASR", "transcript")
        rows = json.loads(_native_path(path).read_bytes())
        rows[0]["text"] = "Different transcript after a valid source manifest check"
        _write(path, rows)
        ref = next(row for row in context.lease.artifacts if row["stage_type"] == "ASR")
        manifest_path = context.storage_root / ref["manifest_key"]
        manifest = json.loads(_native_path(manifest_path).read_bytes())
        manifest["artifacts"][0]["sha256"] = clip["source_transcript_hash"] = sha256(path)
        _write(manifest_path, manifest)
        ref["manifest_hash"] = sha256(manifest_path)
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)
    def transport(*_):
        pytest.fail("Invalid published context must fail before transport construction")
    with pytest.raises(Exception) as raised:
        AnalysisStageExecutor(transport_factory=transport)(context)
    assert getattr(raised.value, "code", None) in {"AGENT_SCREEN_SOURCE_INVALID", "MISSING_PREDECESSOR", "ARTIFACT_HASH_MISMATCH"}
