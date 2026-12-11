import hashlib
import json
import sys
import threading
import time
import wave
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from livecut import local_whisper as local
from livecut.asr import ASRError
from livecut.local_whisper_protocol import LOCAL_WHISPER_PROTOCOL
from livecut.worker import (
    AnalysisStageExecutor,
    Lease,
    LeaseGuard,
    StageContext,
    StageWorker,
    WorkerError,
)
from livecut.worker_client import WorkerClient, WorkerClientError
from test_worker import claim
from test_worker_presence import PresenceClient

FROZEN = {"analysis_mode": "topics", "asr_strategy": "local_whisper_v1",
          "asr_model": "whisper.cpp", "max_asr_submissions": 0}


def runtime(tmp_path, monkeypatch):
    binary, model = tmp_path / "whisper-cli", tmp_path / "model.bin"
    binary.write_bytes(b"fixture binary")
    binary.chmod(0o755)
    model.write_bytes(b"fixture model")
    monkeypatch.setattr(local, "MODEL_BYTES", model.stat().st_size)
    monkeypatch.setattr(local, "MODEL_SHA256", hashlib.sha256(model.read_bytes()).hexdigest())
    monkeypatch.setenv("LIVECUT_LOCAL_WHISPER_BIN", str(binary))
    monkeypatch.setenv("LIVECUT_LOCAL_WHISPER_MODEL", str(model))
    monkeypatch.setenv("LIVECUT_LOCAL_WHISPER_BIN_SHA256", hashlib.sha256(binary.read_bytes()).hexdigest())
    monkeypatch.delenv("LIVECUT_LOCAL_WHISPER_BIN_SHA256_FILE", raising=False)
    monkeypatch.delenv("LIVECUT_LOCAL_WHISPER_LANGUAGE", raising=False)
    monkeypatch.setattr(local, "_execute", lambda *_args, **_kwargs: None)
    return binary, model


def context(tmp_path):
    audio, media = tmp_path / "audio.wav", tmp_path / "media.json"
    with wave.open(str(audio), "wb") as source:
        source.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        source.writeframes(b"\x01\x00" * 480)
    media.write_text('{"duration_ms":30}')
    lease = Lease.parse(claim(stage_type="ASR", required_worker_protocol=LOCAL_WHISPER_PROTOCOL, config=FROZEN))
    ctx = StageContext(lease, tmp_path, tmp_path / lease.attempt_key, LeaseGuard(lease, threading.Event()))
    ctx.predecessor = lambda _stage, kind: audio if kind == "audio" else media
    ctx.source_path = lambda **_kwargs: audio
    return ctx


def test_protocol_requires_explicit_local_mode_zero_cloud_budget_and_no_foreign_sources():
    assert Lease.parse(claim(stage_type="ASR", required_worker_protocol=32, config=FROZEN)).required_worker_protocol == 32
    for changes in ({"config": {}}, {"stage_type": "MEDIA"}, {"required_worker_protocol": 31},
                    {"config": {**FROZEN, "max_asr_submissions": 1}}, {"config": {**FROZEN, "asr_model": "paraformer-v2"}},
                    {"config": {**FROZEN, "preparation_reuse": {}}}, {"checkpoint_key": "old", "checkpoint_hash": "a" * 64}):
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(claim(**{"stage_type": "ASR", "required_worker_protocol": 32, "config": FROZEN, **changes}))


def test_runtime_requires_measured_binary_and_pinned_model_and_supports_digest_file(tmp_path, monkeypatch):
    binary, model = runtime(tmp_path, monkeypatch)
    expected = local.validated_runtime()
    identity = tmp_path / "runtime.sha256"
    identity.write_text(expected.binary_sha256 + "\n", encoding="ascii")
    monkeypatch.delenv("LIVECUT_LOCAL_WHISPER_BIN_SHA256")
    monkeypatch.setenv("LIVECUT_LOCAL_WHISPER_BIN_SHA256_FILE", str(identity))
    assert local.validated_runtime() == expected
    binary.write_bytes(b"changed binary")
    with pytest.raises(ASRError, match="Local Whisper runtime identity"):
        local.validated_runtime()
    binary.write_bytes(b"fixture binary")
    model.write_bytes(b"changed model")
    with pytest.raises(ASRError):
        local.validated_runtime()


def test_local_marker_cannot_fall_through_to_a_cloud_execution_path(tmp_path):
    ctx = context(tmp_path)
    ctx.lease = replace(ctx.lease, required_worker_protocol=1)
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        AnalysisStageExecutor(transport_factory=lambda *_: pytest.fail("Cloud fallback is forbidden"))(ctx)


def test_empty_speech_and_over_limit_media_never_publish_a_transcript(tmp_path, monkeypatch):
    runtime(tmp_path, monkeypatch)
    ctx = context(tmp_path)
    def empty(command, **_kwargs):
        if "--output-file" in command:
            Path(command[-1]).with_suffix(".srt").write_bytes(b"")
    monkeypatch.setattr(local, "_execute", empty)
    with pytest.raises(ASRError) as failure:
        local.transcribe_local(ctx)
    assert failure.value.code == "EMPTY_LOCAL_ASR_TRANSCRIPT"
    assert not (ctx.directory / "asr/transcript.json").exists()
    (tmp_path / "media.json").write_text('{"duration_ms":9000001}')
    with pytest.raises(ASRError) as failure:
        local.transcribe_local(ctx)
    assert failure.value.code == "LOCAL_ASR_DURATION_LIMIT"


def test_speech_input_trims_only_long_quiet_tails_and_keeps_global_chunk_positions(tmp_path, monkeypatch):
    runtime(tmp_path, monkeypatch)
    ctx = context(tmp_path)
    rate = local.SAMPLE_RATE
    monkeypatch.setattr(local, "CHUNK_FRAMES", 8 * rate)
    spoken = b"\x00\x04" * rate
    quiet = b"\x00\x00" * rate
    codec_residue = b"\x04\x00" + quiet[2:]
    with wave.open(str(tmp_path / "audio.wav"), "wb") as source:
        source.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        source.writeframes(spoken + quiet * 6 + codec_residue + quiet * 8 + quiet + spoken + quiet * 2)
    (tmp_path / "media.json").write_text('{"duration_ms":20000}')
    chunks = []

    def execute(command, **_kwargs):
        if "--output-file" in command:
            with wave.open(command[command.index("--file") + 1], "rb") as source:
                chunks.append(source.readframes(source.getnframes()))
            Path(command[-1]).with_suffix(".srt").write_text("1\n00:00:00,100 --> 00:00:00,450\nEvidence.\n")

    monkeypatch.setattr(local, "_execute", execute)
    transcript, _ = local.transcribe_local(ctx)
    assert chunks == [spoken + quiet, quiet + spoken + quiet * 2]
    rows = json.loads(transcript.read_bytes())
    assert [(row["start_ms"], row["source_chunk_id"]) for row in rows] == [
        (100, "local_whisper_c001"), (16100, "local_whisper_c003")]
    assert json.loads((ctx.directory / "asr-local/completed-c002.json").read_bytes()) == []


def test_local_pipeline_replays_only_validated_chunks_and_never_constructs_provider_transport(tmp_path, monkeypatch):
    runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "CHUNK_FRAMES", 160)
    ctx = context(tmp_path)
    calls = []

    def execute(command, **_kwargs):
        if "--help" in command:
            return
        calls.append(command)
        assert "--no-gpu" in command and "--output-srt" in command
        prefix = Path(command[command.index("--output-file") + 1])
        prefix.with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,010\nReal fixture words.\n")

    monkeypatch.setattr(local, "_execute", execute)
    executor = AnalysisStageExecutor(transport_factory=lambda *_args: pytest.fail("Local ASR must never dispatch a provider"))
    manifest = executor(ctx)
    assert {a["kind"] for a in manifest["artifacts"]} == {"transcript", "asr_runtime"}
    rows = json.loads((ctx.directory / "asr/transcript.json").read_bytes())
    assert [(r["start_ms"], r["end_ms"], r["utterance_id"]) for r in rows] == [
        (0, 10, "whisper_u000001"), (10, 20, "whisper_u000002"), (20, 30, "whisper_u000003")]
    proof = json.loads((ctx.directory / "asr/runtime.json").read_bytes())
    assert proof["backend"] == "whisper.cpp" and proof["model_sha256"] == local.MODEL_SHA256
    assert proof["audio_sha256"] == hashlib.sha256((tmp_path / "audio.wav").read_bytes()).hexdigest()
    assert proof["transcript_sha256"] == hashlib.sha256((ctx.directory / "asr/transcript.json").read_bytes()).hexdigest()
    assert len(calls) == 3
    executor(ctx)
    assert len(calls) == 3
    (ctx.directory / "asr-local/completed-c002.json").write_text("[]")
    with pytest.raises(ASRError, match="checkpoint is missing or changed"):
        executor(ctx)
    assert len(calls) == 3


def test_stop_before_second_chunk_keeps_only_completed_local_evidence(tmp_path, monkeypatch):
    runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "CHUNK_FRAMES", 160)
    ctx = context(tmp_path)
    calls = 0

    def execute(command, **_kwargs):
        nonlocal calls
        if "--help" in command:
            return
        calls += 1
        if calls == 2:
            raise WorkerError("LEASE_LOST")
        Path(command[-1]).with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,010\nEvidence.\n")

    monkeypatch.setattr(local, "_execute", execute)
    with pytest.raises(WorkerError, match="LEASE_LOST"):
        local.transcribe_local(ctx)
    assert len(json.loads((ctx.directory / "asr-local/state.json").read_bytes())["completed"]) == 1
    assert not (ctx.directory / "asr/transcript.json").exists()
    assert not list((ctx.directory / "asr-local").glob(".chunk-*"))


@pytest.mark.parametrize("raw", [b"1\n00:00:00,000 --> 00:00:00,031\nText\n", b"not SRT", b"\xff",
                                b"1\n00:00:00,000 --> 00:00:00,005\nText\n\n2\n00:00:00,004 --> 00:00:00,009\nOther"])
def test_invalid_local_output_cannot_become_source_evidence(raw):
    with pytest.raises(ASRError, match="invalid subtitle evidence"):
        local.subtitle_rows(raw, 10, 0, 1, 1)


def test_registration_advertises_32_only_for_a_validated_runtime(tmp_path, monkeypatch):
    for available in (False, True):
        client = PresenceClient(idle=True)
        client.local_whisper_supported = lambda: True
        if available:
            monkeypatch.setattr(local, "validated_runtime", lambda **_: object())
        else:
            def invalid(**_kwargs):
                raise ASRError("LOCAL_ASR_RUNTIME_UNAVAILABLE", "Unavailable")
            monkeypatch.setattr(local, "validated_runtime", invalid)
        runner = StageWorker(client, tmp_path / "storage", tmp_path / f"journal-{available}", "worker-local",
                             AnalysisStageExecutor(), heartbeat_seconds=.02)
        assert runner.run_once(stage_type="ASR") == "idle"
        protocols = client.registrations[0][3].get("supported_protocol_versions", [1])
        assert (32 in protocols) is available


def test_capability_can_bootstrap_without_an_already_registered_local_worker():
    client = WorkerClient("http://localhost", "key", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"local_whisper_supported": True, "worker_protocol": 32, "worker_available": False})))
    assert client.local_whisper_supported()
    client.close()
    client = WorkerClient("http://localhost", "key", transport=httpx.MockTransport(
        lambda _: httpx.Response(200, json={"local_whisper_supported": True, "worker_protocol": 31, "worker_available": True})))
    with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
        client.local_whisper_supported()
    client.close()


def test_native_process_is_reaped_when_the_execution_guard_stops(monkeypatch):
    import livecut.media as media

    real_popen, children = media.subprocess.Popen, []
    def record(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        children.append(process)
        return process
    monkeypatch.setattr(media.subprocess, "Popen", record)
    started = time.monotonic()
    def guard():
        if time.monotonic() - started > .1:
            raise WorkerError("WORKER_STOPPED")
    with pytest.raises(WorkerError, match="WORKER_STOPPED"):
        local._execute([sys.executable, "-I", "-c", "import time;time.sleep(30)"], guard=guard, seconds=5)
    assert children and all(child.poll() is not None for child in children)
