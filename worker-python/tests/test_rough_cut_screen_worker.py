"""v19 reuses published OCR locators; it never runs OCR or sends a model request here."""
import copy
import json
import threading
from dataclasses import replace

import httpx
import pytest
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
from test_rough_cut_vision_routing import CLIP
from test_rough_cut_vision_routing import configured as _configured
from test_worker import claim
from test_worker_presence import PresenceClient, worker

real_source = _real_source
configured = _configured
VERSIONS = (1, 2, 11, 14, 15, 16, 17, 18, 19)


@pytest.mark.parametrize("screen", [None, False, True])
def test_screen_capability_is_optional_exact_and_after_focus(configured, screen):
    observed = []
    fields = {"speech-lookup": ("speech_lookup_supported", 2),
        "visual-rough-cut": ("visual_rough_cut_supported", 11),
        "visual-rough-cut-guidance": ("visual_rough_cut_guidance_supported", 14),
        "visual-rough-cut-comparison": ("visual_rough_cut_comparison_supported", 15),
        "visual-rough-cut-evidence": ("visual_rough_cut_evidence_supported", 16),
        "visual-rough-cut-long-cue": ("visual_rough_cut_long_cue_supported", 17),
        "visual-rough-cut-focus": ("visual_rough_cut_focus_supported", 18),
        "visual-rough-cut-screen": ("visual_rough_cut_screen_supported", 19)}

    def receive(request):
        name = request.url.path.rsplit("/", 1)[-1]
        observed.append(name)
        entry = fields.get(name)
        if entry and not (name == "visual-rough-cut-screen" and screen is None):
            return httpx.Response(200, json={entry[0]: screen if entry[1] == 19 else True, "worker_protocol": entry[1]})
        return httpx.Response(404)

    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))
    try:
        assert client.worker_protocol_versions() == (VERSIONS if screen else VERSIONS[:-1])
        assert observed[-2:] == ["visual-rough-cut-focus", "visual-rough-cut-screen"]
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


def test_screen_worker_registration_preserves_chain_and_rejects_missing_focus(tmp_path, configured):
    client = PresenceClient(idle=True)
    client.worker_protocol_versions = lambda: VERSIONS
    assert worker(tmp_path, client, []).run_once() == "idle"
    assert client.registrations[0][3]["supported_protocol_versions"] == list(VERSIONS)
    client = PresenceClient(idle=True)
    client.worker_protocol_versions = lambda: tuple(v for v in VERSIONS if v != 18)
    with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
        worker(tmp_path, client, []).run_once()
    assert client.registrations == []


@pytest.mark.parametrize("protocol", [11, 14, 15, 16, 17, 18])
def test_legacy_visual_claims_reject_screen_context(protocol):
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=protocol,
                          config={"clip_request": CLIP | {"screen_context": {}}}))


@pytest.mark.parametrize("clip", [CLIP, CLIP | {"screen_context": None}])
def test_screen_claim_requires_explicit_frozen_context(clip):
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=19, config={"clip_request": clip}))


def screen_context(tmp_path, source):
    context, analysis = published_context(tmp_path, source)
    original = context.lease.config["agent_turn"]
    clip = CLIP | {"request_id": "cut-with-published-screen", "instruction": "Find the visible cache heading.",
        "source_job_id": context.lease.job_id, "source_transcript_key": original["source_transcript_key"],
        "source_transcript_hash": original["source_transcript_hash"], "duration_ms": original["duration_ms"],
        "text_model_id": "text-model", "screen_context": original["screen_context"]}
    context.lease = replace(context.lease, stage_type="VISUAL_ROUGH_CUT", required_worker_protocol=19,
                           config={"clip_request": clip})
    context.guard = LeaseGuard(context.lease, threading.Event())
    return context, analysis


def test_executor_validates_published_screen_and_only_passes_index_to_guidance8(tmp_path, real_source, monkeypatch, configured):
    context, analysis = screen_context(tmp_path, real_source)
    planned, transports = [], []
    for name in ("cached_observe_video_ocr", "discover_topics", "transcribe_file"):
        monkeypatch.setattr("livecut.worker." + name, lambda *a, **kw: pytest.fail("Preparation must not run"))
    monkeypatch.setattr("livecut.rough_cut_visual._scout_transition", lambda *a, **kw: pytest.fail("Plumbing must not scout"))
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)

    def plan(transcript, duration, brief, directory, **options):
        assert transcript == analysis["utterances"] and duration == analysis["duration_ms"]
        assert options["visual_guidance_version"] == 8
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


@pytest.mark.parametrize("change", ["jpeg", "observations", "segment_source", "generation", "missing_segment",
    "missing_timeline", "analysis_hash", "unbound_analysis", "transcript"])
def test_untrusted_screen_source_fails_before_transport(tmp_path, real_source, monkeypatch, change):
    context, analysis = screen_context(tmp_path, real_source)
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
