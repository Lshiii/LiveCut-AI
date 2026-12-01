"""Artifact validation and stage adapters, with explicit local fixtures."""

import json
import os
import shutil
import subprocess
import threading
import wave
from dataclasses import dataclass

import httpx
import pytest
from livecut.worker import (
    AnalysisStageExecutor,
    Lease,
    LeaseGuard,
    StageContext,
    WorkerError,
    _native_path,
    _write,
    sha256,
)
from test_worker import claim


def context(tmp_path, stage_type="MEDIA", artifacts=None):
    source = tmp_path / "videos/video.mp4"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"synthetic media fixture")
    lease = Lease.parse(claim(stage_type=stage_type, source_hash=sha256(source),
                              artifacts=artifacts or []))
    directory = tmp_path / lease.attempt_key
    directory.mkdir(parents=True, exist_ok=True)
    return StageContext(lease, tmp_path, directory, LeaseGuard(lease, threading.Event()))


def predecessor(ctx, stage_type, kind, content):
    stage_id = "previous-" + stage_type
    prefix = f"jobs/{ctx.lease.job_id}/stages/{stage_id}/attempts/1/token-prev"
    directory = ctx.storage_root / prefix
    directory.mkdir(parents=True, exist_ok=True)
    file = directory / "artifact.json"
    file.write_text(json.dumps(content), encoding="utf-8")
    manifest = {"job_id": ctx.lease.job_id, "stage_id": stage_id,
                "video_id": ctx.lease.video_id, "analysis_generation": ctx.lease.generation,
                "stage_type": stage_type, "input_sha256": ctx.lease.source_hash,
                "artifacts": [{"kind": kind, "key": prefix + "/artifact.json", "sha256": sha256(file)}]}
    path = directory / "manifest.json"
    _write(path, manifest)
    ctx.lease.artifacts.append({"stage_id": stage_id, "stage_type": stage_type,
                                "manifest_key": prefix + "/manifest.json", "manifest_hash": sha256(path)})
    return path, file


@pytest.mark.parametrize("judge_model", ["reviewer-model", "wrong-reviewer"])
def test_frozen_clip_reviewer_uses_worker_budget_transport_without_resubmitting_asr(
    tmp_path, monkeypatch, judge_model
):
    from dataclasses import replace

    from livecut.model_budget import transport_factory
    from test_intent import arguments, demand, plan, raw, utterances
    from test_text_resilience import Ledger

    for name, value in {
        "LIVECUT_TEXT_API_KEY": "synthetic-text-key",
        "LIVECUT_TEXT_BASE_URL": "https://planning.example",
        "LIVECUT_TEXT_API_STYLE": "dashscope",
        "LIVECUT_TEXT_FALLBACKS_JSON": "[]",
        "LIVECUT_CLIP_REVIEW_MODEL": judge_model,
        "LIVECUT_CLIP_REVIEW_BASE_URL": "https://review.example/v1",
        "LIVECUT_CLIP_REVIEW_API_STYLE": "openai",
        "LIVECUT_CLIP_REVIEW_API_KEY": "synthetic-review-key",
    }.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease = replace(ctx.lease, required_worker_protocol=9)
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 9000})
    _, transcript = predecessor(ctx, "ASR", "transcript", utterances())
    ctx.lease.config.update(clip_request={
        "request_id": "request-1", "instruction": arguments(tmp_path)["instruction"],
        "source_job_id": "job-1", "source_transcript_key": transcript.relative_to(ctx.storage_root).as_posix(),
        "source_transcript_hash": sha256(transcript), "duration_ms": 9000,
        "max_text_calls": 3, "text_model_id": "primary-model",
        "review_mode": "independent_v1", "review_model_id": "reviewer-model",
    }, text_fallback_models=[])
    hits = []

    def provider(request):
        hits.append(request)
        if len(hits) <= 2:
            return httpx.Response(200, json=raw(demand() if len(hits) == 1 else plan()))
        verdicts = {"verdicts": [
            {"output_id": "output-001", "status": "SUPPORTED", "reason": "原句支持。", "evidence_utterance_ids": ["z10"]},
            {"output_id": "output-002", "status": "DISPUTED", "reason": "漏掉前提。", "evidence_utterance_ids": ["h8"]},
        ]}
        return httpx.Response(200, json={"choices": raw(verdicts)["output"]["choices"]})

    class ApiFixture(Ledger):
        def callback(self, *_):
            return {"outcome": "UPDATED"}

    monkeypatch.setattr("livecut.text_resilience.DeadlineHTTPTransport", lambda: httpx.MockTransport(provider))
    ledger = ApiFixture(limit=3)
    executor = AnalysisStageExecutor(transport_factory=transport_factory(ledger))
    if judge_model == "wrong-reviewer":
        with pytest.raises(WorkerError, match="INVALID_CLIP_REVIEW_CONFIGURATION"):
            executor(ctx)
        assert not hits and not ledger.calls
        return
    manifest = executor(ctx)
    result = json.loads((ctx.directory / "clip-plan.json").read_text(encoding="utf-8"))
    assert result["provenance"]["independent_review"]["model_id"] == "reviewer-model"
    assert [row["status"] for row in result["outputs"]] == ["FOUND", "NEEDS_REVIEW"]
    assert [row["model_id"] for row in ledger.calls.values()] == ["primary-model", "primary-model", "reviewer-model"]
    assert all(row["kind"] == "TEXT" and row["status"] == "SUCCEEDED" for row in ledger.calls.values())
    assert {row["kind"] for row in manifest["artifacts"]} == {
        "clip_plan", "retrieval_index", "retrieval_trace", "text_execution_trace",
    }
    assert len(hits) == 3


def test_predecessor_rejects_changed_content(tmp_path):
    ctx = context(tmp_path, "ASR")
    _, file = predecessor(ctx, "MEDIA", "audio", {"fixture": True})
    file.write_text("changed", encoding="utf-8")
    with pytest.raises(WorkerError, match="ARTIFACT_HASH_MISMATCH"):
        ctx.predecessor("MEDIA", "audio")


def test_predecessor_rejects_manifest_for_other_job(tmp_path):
    ctx = context(tmp_path, "ASR")
    path, _ = predecessor(ctx, "MEDIA", "audio", {"fixture": True})
    data = json.loads(path.read_text(encoding="utf-8"))
    data["job_id"] = "another-job"
    _write(path, data)
    ctx.lease.artifacts[0]["manifest_hash"] = sha256(path)
    with pytest.raises(WorkerError, match="ARTIFACT_INPUT_MISMATCH"):
        ctx.predecessor("MEDIA", "audio")


def test_predecessor_rejects_symlink_into_other_attempt_even_inside_storage_root(tmp_path):
    ctx = context(tmp_path, "ASR")
    manifest_path, file = predecessor(ctx, "MEDIA", "audio", {"fixture": True})
    other_attempt = manifest_path.parent.parent.parent / "2" / "token-other"
    other_attempt.mkdir(parents=True)
    (other_attempt / "artifact.json").write_bytes(file.read_bytes())
    link = manifest_path.parent / "linked"
    try:
        link.symlink_to(other_attempt, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("directory symlinks unavailable on this filesystem")
        # Junctions work on Windows without the symlink creation privilege.
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "New-Item -ItemType Junction -Path $env:LIVECUT_TEST_LINK "
             "-Target $env:LIVECUT_TEST_TARGET -ErrorAction Stop | Out-Null"],
            env={**os.environ, "LIVECUT_TEST_LINK": str(link),
                 "LIVECUT_TEST_TARGET": str(other_attempt)},
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if result.returncode:
            pytest.skip("neither directory symlinks nor Windows junctions are available")
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    prefix = manifest_path.parent.relative_to(ctx.storage_root).as_posix()
    data["artifacts"][0]["key"] = prefix + "/linked/artifact.json"
    _write(manifest_path, data)
    ctx.lease.artifacts[0]["manifest_hash"] = sha256(manifest_path)
    # Both the textual prefix and content hash are valid; only realpath
    # confinement to the producing attempt distinguishes this unsafe reference.
    with pytest.raises(WorkerError, match="UNSAFE_STORAGE_KEY"):
        ctx.predecessor("MEDIA", "audio")


def test_media_executor_emits_relative_hashed_artifacts(tmp_path, monkeypatch):
    @dataclass
    class Info:
        path: object
        duration_ms: int = 4000

    ctx = context(tmp_path)
    monkeypatch.setattr("livecut.worker.probe_media", lambda path, **kwargs: Info(path))

    def extract(source, output, **kwargs):
        output.write_bytes(b"fixture-wave")
        return output

    monkeypatch.setattr("livecut.worker.extract_audio", extract)
    manifest = AnalysisStageExecutor()(ctx)
    assert manifest["run_token"] == ctx.lease.run_token
    assert manifest["input_sha256"] == ctx.lease.source_hash
    assert {item["kind"] for item in manifest["artifacts"]} == {"media_info", "audio"}
    for item in manifest["artifacts"]:
        assert not item["key"].startswith("/")
        assert item["sha256"] == sha256(tmp_path / item["key"])


def test_provider_stage_cannot_bypass_durable_budget(tmp_path):
    ctx = context(tmp_path, "ASR")
    predecessor(ctx, "MEDIA", "audio", {"fixture": True})
    with pytest.raises(WorkerError, match="DURABLE_BUDGET_REQUIRED"):
        AnalysisStageExecutor()(ctx)


def test_source_hash_mismatch_fails_before_stage(tmp_path):
    ctx = context(tmp_path)
    (tmp_path / ctx.lease.source_key).write_bytes(b"modified")
    with pytest.raises(WorkerError, match="SOURCE_HASH_MISMATCH"):
        AnalysisStageExecutor()(ctx)


@pytest.mark.parametrize("field,value", [("video_id", "video-other"), ("analysis_generation", 2)])
def test_timeline_rejects_result_for_wrong_video_or_generation(tmp_path, field, value):
    ctx = context(tmp_path, "TIMELINE")
    # Simulated adapter output, never evidence of a real model execution.
    result = {"schema_version": "2.0", "data_kind": "model_result", "job_id": ctx.lease.job_id,
              "video_id": ctx.lease.video_id, "analysis_generation": ctx.lease.generation,
              "duration_ms": 1000, "transcript_version": "mock", "pipeline_version": "mock",
              "product_discovery_version": "mock", "review_status": "DRAFT",
              "provenance": {"asr_model_id": "mock", "text_model_id": "mock",
                             "vision_model_id": None, "prompt_version": "mock", "config_hash": "mock"},
              "products": [], "utterances": [], "frames": [], "segments": []}
    result[field] = value
    predecessor(ctx, "SEGMENT", "analysis_result", result)
    with pytest.raises(WorkerError, match="ARTIFACT_INPUT_MISMATCH"):
        AnalysisStageExecutor()(ctx)


def test_real_ffmpeg_worker_media_supports_deep_attempt_directory(tmp_path):
    ffmpeg = os.environ.get("LIVECUT_FFMPEG_PATH") or shutil.which("ffmpeg")
    ffprobe = os.environ.get("LIVECUT_FFPROBE_PATH") or shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("real FFmpeg and ffprobe are required for the deep-path integration check")
    root = tmp_path
    while len(str(root)) < 270:
        root = root / ("deep-fixture-" + "x" * 25)
    source = root / "videos/synthetic-1s.mp4"
    _native_path(source.parent).mkdir(parents=True, exist_ok=True)
    generated = subprocess.run([
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
        "color=c=red:s=64x64:d=1:r=10", "-f", "lavfi", "-i",
        "sine=frequency=440:sample_rate=16000:duration=1", "-c:v", "libx264",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(_native_path(source)),
    ], capture_output=True, timeout=30)
    assert generated.returncode == 0
    lease = Lease.parse(claim(source_key="videos/synthetic-1s.mp4", source_hash=sha256(source)))
    directory = root / lease.attempt_key
    _native_path(directory).mkdir(parents=True, exist_ok=True)
    ctx = StageContext(lease, root, directory, LeaseGuard(lease, threading.Event()))
    manifest = AnalysisStageExecutor(ffmpeg_path=ffmpeg, ffprobe_path=ffprobe)(ctx)
    assert len(str(directory)) > 300
    for artifact in manifest["artifacts"]:
        assert artifact["sha256"] == sha256(root / artifact["key"])
    with wave.open(str(_native_path(directory / "audio.wav")), "rb") as audio:
        assert audio.getframerate() == 16000 and audio.getnchannels() == 1
        # AAC decoding in FFmpeg builds can retain trailing packet padding.
        # The one-second signal must remain, with at most one 1024-sample frame.
        assert 16000 <= audio.getnframes() <= 16000 + 1024


def test_topic_stage_uses_budgeted_text_client_and_publishes_independent_contract(tmp_path, monkeypatch):
    from livecut.topic_contracts import validate_topic_result
    from test_topics import raw, topic, utterances

    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config.update(analysis_mode="topics", visual_provider="none", max_text_calls=2)
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", utterances())
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-key")
    monkeypatch.setattr("livecut.worker.cached_observe_video_ocr", lambda *a, **k: pytest.fail("OCR disabled"))
    requests, factories = [], []
    def provider(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=raw({"topics": [topic("u0", "u1"), topic("u2", "u3", "缓存击穿")]}))
    def transport(stage_context, kind):
        factories.append((stage_context, kind))
        return httpx.MockTransport(provider)

    executor = AnalysisStageExecutor(transport_factory=transport)
    manifest = executor(ctx)
    assert executor(ctx) == manifest
    assert factories == [(ctx, "text"), (ctx, "text")] and len(requests) == 1
    assert [item["kind"] for item in manifest["artifacts"]] == ["analysis_result"]
    artifact = manifest["artifacts"][0]
    prediction = json.loads((tmp_path / artifact["key"]).read_text(encoding="utf-8"))
    validate_topic_result(prediction)
    assert prediction["analysis_mode"] == "topics" and "products" not in prediction
    assert len(prediction["segments"]) == 2 and prediction["job_id"] == ctx.lease.job_id
    timeline = context(tmp_path / "timeline", "TIMELINE")
    timeline.lease.config["analysis_mode"] = "topics"
    predecessor(timeline, "SEGMENT", "analysis_result", prediction)
    final = AnalysisStageExecutor()(timeline)
    result = json.loads((timeline.storage_root / final["artifacts"][0]["key"]).read_text(encoding="utf-8"))
    assert result == prediction


def test_topic_stage_still_requires_durable_budget(tmp_path):
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config.update(analysis_mode="topics", visual_provider="none")
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", [])
    with pytest.raises(WorkerError, match="DURABLE_BUDGET_REQUIRED"):
        AnalysisStageExecutor()(ctx)


@pytest.mark.parametrize("mode,remaining,expected", [
    ("topics", 600, {"connect": 30, "read": 300, "write": 30, "pool": 30}),
    ("topics", 45, {"connect": 30, "read": 45, "write": 30, "pool": 30}),
    ("topics", 7.5, {"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}),
    ("commerce", 600, {"connect": 120, "read": 120, "write": 120, "pool": 120}),
    ("commerce", 7.5, {"connect": 7.5, "read": 7.5, "write": 7.5, "pool": 7.5}),
    (None, 600, {"connect": 120, "read": 120, "write": 120, "pool": 120}),
])
def test_segment_transport_receives_mode_specific_bounded_timeouts(tmp_path, monkeypatch, mode, remaining, expected):
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config["visual_provider"] = "none"
    if mode is not None:
        ctx.lease.config["analysis_mode"] = mode
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", [])
    monkeypatch.setattr(ctx.guard, "remaining_seconds", lambda: remaining)
    seen = []

    def provider(request):
        seen.append(request.extensions["timeout"])
        return httpx.Response(200, json={"fixture": True})

    def discover(*args, client, **kwargs):
        # Probe the actual HTTPX client/transport boundary without a live model.
        client.post("https://provider.example/fixture", json={"fixture": True})
        _write(ctx.directory / "analysis-result.json", {"fixture": True})

    monkeypatch.setattr("livecut.worker.discover_topics", discover)
    monkeypatch.setattr("livecut.worker.discover_products", discover)
    AnalysisStageExecutor(transport_factory=lambda *args: httpx.MockTransport(provider))(ctx)
    assert seen == [expected]


def test_topic_timeout_shrinks_between_requests_in_the_same_stage(tmp_path, monkeypatch):
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config.update(analysis_mode="topics", visual_provider="none")
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", [])
    remaining = [600]
    monkeypatch.setattr(ctx.guard, "remaining_seconds", lambda: remaining[0])
    seen = []

    def provider(request):
        seen.append(request.extensions["timeout"])
        remaining[0] = 12.5
        return httpx.Response(200, json={"fixture": True})

    def discover(*args, client, **kwargs):
        for _ in range(2):
            client.post("https://provider.example/fixture", json={"fixture": True})
        _write(ctx.directory / "analysis-result.json", {"fixture": True})

    monkeypatch.setattr("livecut.worker.discover_topics", discover)
    AnalysisStageExecutor(transport_factory=lambda *args: httpx.MockTransport(provider))(ctx)
    assert seen == [
        {"connect": 30, "read": 300, "write": 30, "pool": 30},
        {"connect": 12.5, "read": 12.5, "write": 12.5, "pool": 12.5},
    ]


def test_topic_deadline_stops_the_next_request_before_transport_dispatch(tmp_path, monkeypatch):
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config.update(analysis_mode="topics", visual_provider="none")
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", [])
    expired = [False]
    seen = []

    def remaining():
        if expired[0]:
            raise WorkerError("HARD_DEADLINE_EXCEEDED")
        return 600

    monkeypatch.setattr(ctx.guard, "remaining_seconds", remaining)

    def provider(request):
        seen.append(request)
        expired[0] = True
        return httpx.Response(200, json={"fixture": True})

    def discover(*args, client, **kwargs):
        for _ in range(2):
            client.post("https://provider.example/fixture", json={"fixture": True})

    monkeypatch.setattr("livecut.worker.discover_topics", discover)
    with pytest.raises(WorkerError, match="HARD_DEADLINE_EXCEEDED"):
        AnalysisStageExecutor(transport_factory=lambda *args: httpx.MockTransport(provider))(ctx)
    assert len(seen) == 1
    assert not (ctx.directory / "analysis-result.json").exists()


def test_timeline_does_not_interpret_unknown_analysis_mode_as_commerce(tmp_path):
    ctx = context(tmp_path, "TIMELINE")
    ctx.lease.config["analysis_mode"] = "unknown"
    predecessor(ctx, "SEGMENT", "analysis_result", {})
    with pytest.raises(WorkerError, match="UNSUPPORTED_ANALYSIS_MODE"):
        AnalysisStageExecutor()(ctx)
