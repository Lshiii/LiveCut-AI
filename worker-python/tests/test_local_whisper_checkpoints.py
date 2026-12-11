"""Real PCM splitting with fake native inference; no model or cloud requests."""
import hashlib
import json
import threading
import wave
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from livecut import local_whisper as local
from livecut.asr import ASRError
from livecut.worker import (
    AnalysisStageExecutor,
    Lease,
    LeaseGuard,
    StageContext,
    StageWorker,
    WorkerError,
    sha256,
)
from livecut.worker_client import WorkerClient, WorkerClientError
from test_local_whisper import FROZEN, runtime
from test_worker import FakeClient, claim, fake_executor
from test_worker_presence import PresenceClient


def fixture(tmp_path, monkeypatch):
    runtime(tmp_path, monkeypatch)
    monkeypatch.setattr(local, "CHUNK_FRAMES", 160)
    audio, media = tmp_path / "audio.wav", tmp_path / "media.json"
    with wave.open(str(audio), "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        out.writeframes(b"\x01\x00" * 160 + b"\x02\x00" * 160 + b"\x03\x00" * 160)
    media.write_text('{"duration_ms":30}')
    accepted, calls, checkpoints = {}, [], []

    def execute(command, **_kwargs):
        if "--help" in command:
            return
        with wave.open(command[command.index("--file") + 1], "rb") as wav:
            calls.append(wav.readframes(wav.getnframes()))
        Path(command[-1]).with_suffix(".srt").write_text("1\n00:00:00,000 --> 00:00:00,010\nEvidence.\n")
    monkeypatch.setattr(local, "_execute", execute)

    def context(attempt=1):
        lease = Lease.parse(claim(stage_type="ASR", required_worker_protocol=33, config=FROZEN,
                                  input_hash="b" * 64, attempt=attempt, run_token=f"token-{attempt}", **accepted))
        ctx = StageContext(lease, tmp_path, tmp_path / lease.attempt_key, LeaseGuard(lease, threading.Event()))
        ctx.predecessor = lambda _stage, kind: audio if kind == "audio" else media

        def publish(path):
            checkpoints.append(json.loads(path.read_bytes()))
            accepted.update(checkpoint_key=path.relative_to(tmp_path).as_posix(), checkpoint_hash=sha256(path))
            ctx.lease = replace(ctx.lease, **accepted)
        ctx.publish_checkpoint = publish
        return ctx
    return context, accepted, calls, checkpoints


def first_chunk(context):
    ctx = context()
    publish = ctx.publish_checkpoint
    def stop(path):
        publish(path)
        raise WorkerError("LEASE_LOST")
    ctx.publish_checkpoint = stop
    with pytest.raises(WorkerError, match="LEASE_LOST"):
        local.transcribe_local(ctx)
    return ctx


def test_33_requires_frozen_local_mode_input_hash_and_separate_capability():
    frozen = {"stage_type": "ASR", "required_worker_protocol": 33, "config": FROZEN, "input_hash": "b" * 64}
    assert Lease.parse(claim(**frozen)).required_worker_protocol == 33
    for change in ({"stage_type": "MEDIA"}, {"config": {}}, {"input_hash": None},
                   {"config": {**FROZEN, "max_asr_submissions": 1}}):
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(claim(**{**frozen, **change}))
    for data, expected in ((None, False), ({"local_whisper_checkpoint_supported": True, "worker_protocol": 33}, True)):
        def respond(request):
            assert request.url.path == "/api/job-capabilities/local-whisper-checkpoint"
            return httpx.Response(404) if data is None else httpx.Response(200, json=data)
        client = WorkerClient("http://localhost", "key", transport=httpx.MockTransport(respond))
        try:
            assert client.local_whisper_checkpoint_supported() is expected
        finally:
            client.close()


def test_retry_reuses_accepted_prefix_without_copying_or_recomputing_and_same_attempt_replay(tmp_path, monkeypatch):
    context, accepted, calls, checkpoints = fixture(tmp_path, monkeypatch)
    first = first_chunk(context)
    original_ref = checkpoints[0]["completed"][0]
    original_bytes = (tmp_path / original_ref["key"]).read_bytes()
    assert len(checkpoints[0]) == 13 and len(calls) == 1
    second = context(2)
    transcript, _ = local.transcribe_local(second)
    assert len(calls) == 3 and [samples[0] for samples in calls] == [1, 2, 3]
    assert checkpoints[-1]["completed"][0] == original_ref
    assert (tmp_path / original_ref["key"]).read_bytes() == original_bytes
    assert not (second.directory / "asr-local/c001").exists()
    rows = json.loads(transcript.read_bytes())
    assert [r["utterance_id"] for r in rows] == [f"whisper_u{i:06d}" for i in range(1, 4)]
    assert [(r["start_ms"], r["end_ms"]) for r in rows] == [(0, 10), (10, 20), (20, 30)]
    assert rows == [row for ref in checkpoints[-1]["completed"] for row in json.loads((tmp_path / ref["key"]).read_bytes())]
    local.transcribe_local(second)
    assert len(calls) == len(checkpoints) == 3
    assert not (first.directory / "asr/transcript.json").exists()
    assert accepted["checkpoint_key"].startswith(second.lease.attempt_key)


@pytest.mark.parametrize("server_accepted", [False, True])
def test_unknown_checkpoint_ack_stops_and_retry_uses_only_servers_pointer(tmp_path, monkeypatch, server_accepted):
    context, accepted, calls, checkpoints = fixture(tmp_path, monkeypatch)
    ctx = context()
    publish = ctx.publish_checkpoint
    def unknown(path):
        if server_accepted:
            publish(path)
        raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True)
    ctx.publish_checkpoint = unknown
    with pytest.raises(WorkerClientError):
        local.transcribe_local(ctx)
    assert len(calls) == 1 and not (ctx.directory / "asr/transcript.json").exists()
    assert bool(accepted) is server_accepted
    # Local files, even a complete valid unaccepted chunk, never authorize reuse.
    local.transcribe_local(context(2))
    assert len(calls) == (3 if server_accepted else 4)
    assert checkpoints[-1]["completed"][0]["key"].startswith(ctx.lease.attempt_key if server_accepted else context(2).lease.attempt_key)


@pytest.mark.parametrize("changed", ["source_hash", "input_hash", "language", "audio"])
def test_retry_rejects_source_or_runtime_identity_changes_before_inference(tmp_path, monkeypatch, changed):
    context, _, calls, _ = fixture(tmp_path, monkeypatch)
    first_chunk(context)
    ctx = context(2)
    if changed in {"source_hash", "input_hash"}:
        ctx.lease = replace(ctx.lease, **{changed: "c" * 64})
    elif changed == "language":
        monkeypatch.setenv("LIVECUT_LOCAL_WHISPER_LANGUAGE", "en")
    else:
        audio = tmp_path / "audio.wav"
        audio.write_bytes(audio.read_bytes()[:-2] + b"\x04\x00")
    with pytest.raises(ASRError) as error:
        local.transcribe_local(ctx)
    assert error.value.code == "LOCAL_ASR_INPUT_CHANGED" and len(calls) == 1


@pytest.mark.parametrize("damage", ["index", "chunk_hash", "chunk_rows", "future_owner", "other_stage", "same_attempt_token", "shape", "bool_identity"])
def test_rejected_checkpoint_evidence_cannot_trigger_new_inference(tmp_path, monkeypatch, damage):
    context, accepted, calls, _ = fixture(tmp_path, monkeypatch)
    first_chunk(context)
    path = tmp_path / accepted["checkpoint_key"]
    data = json.loads(path.read_bytes())
    ref = data["completed"][0]
    if damage == "index":
        ref["index"] = True
    elif damage == "chunk_hash":
        ref["sha256"] = "f" * 64
    elif damage == "chunk_rows":
        chunk = tmp_path / ref["key"]
        chunk.write_text('[{"unexpected":true}]')
        ref["sha256"] = sha256(chunk)
    elif damage in {"future_owner", "other_stage", "same_attempt_token"}:
        old = ref["key"]
        ref["key"] = old.replace("attempts/1/token-1", "attempts/3/token-3" if damage == "future_owner" else "attempts/2/foreign") if damage != "other_stage" else old.replace("stages/stage-1", "stages/foreign")
    elif damage == "shape":
        data["extra"] = 1
    else:
        data["schema_version"] = True
    path.write_text(json.dumps(data))
    accepted["checkpoint_hash"] = sha256(path)
    with pytest.raises(ASRError):
        local.transcribe_local(context(2))
    assert len(calls) == 1


@pytest.mark.parametrize("damage", ["hash", "oversized", "duplicate_key", "symlink"])
def test_checkpoint_file_integrity_is_checked_before_read_or_inference(tmp_path, monkeypatch, damage):
    context, accepted, calls, _ = fixture(tmp_path, monkeypatch)
    first_chunk(context)
    path = tmp_path / accepted["checkpoint_key"]
    if damage == "hash":
        accepted["checkpoint_hash"] = "f" * 64
    elif damage == "oversized":
        path.write_bytes(b" " * 16_385)
        accepted["checkpoint_hash"] = sha256(path)
    elif damage == "duplicate_key":
        path.write_text(path.read_text().replace('"schema_version":', '"schema_version":"duplicate","schema_version":'))
        accepted["checkpoint_hash"] = sha256(path)
    else:
        original = path.with_name("original.json")
        path.rename(original)
        try:
            path.symlink_to(original)
        except OSError:
            pytest.skip("Creating symbolic links is not available on this host")
    with pytest.raises(ASRError):
        local.transcribe_local(context(2))
    assert len(calls) == 1


def test_empty_silent_prefix_can_be_committed_and_resumed_without_restarting_ids(tmp_path, monkeypatch):
    context, _, calls, checkpoints = fixture(tmp_path, monkeypatch)
    inference = local._execute
    def silent(command, **kwargs):
        inference(command, **kwargs)
        if "--file" in command and len(calls) == 1:
            Path(command[-1]).with_suffix(".srt").write_bytes(b"")
    monkeypatch.setattr(local, "_execute", silent)
    first_chunk(context)
    assert json.loads((tmp_path / checkpoints[0]["completed"][0]["key"]).read_bytes()) == []
    transcript, _ = local.transcribe_local(context(2))
    rows = json.loads(transcript.read_bytes())
    assert len(calls) == 3 and [row["utterance_id"] for row in rows] == ["whisper_u000001", "whisper_u000002"]
    assert rows[0]["source_chunk_id"] == "local_whisper_c002"


def test_source_changed_during_inference_cannot_publish_a_checkpoint(tmp_path, monkeypatch):
    context, accepted, calls, _ = fixture(tmp_path, monkeypatch)
    inference = local._execute
    def changed(command, **kwargs):
        inference(command, **kwargs)
        if "--file" in command:
            audio = tmp_path / "audio.wav"
            audio.write_bytes(audio.read_bytes()[:-2] + b"\x05\x00")
    monkeypatch.setattr(local, "_execute", changed)
    with pytest.raises(ASRError) as error:
        local.transcribe_local(context())
    assert error.value.code == "LOCAL_ASR_INPUT_CHANGED" and len(calls) == 1 and not accepted


def test_local_checkpoint_registration_is_gated_by_runtime_and_backend_capability(tmp_path, monkeypatch):
    for runtime_ready, backend_ready in ((False, True), (True, False), (True, True)):
        client = PresenceClient(idle=True)
        client.local_whisper_supported = lambda: True
        client.local_whisper_checkpoint_supported = lambda: backend_ready
        executor = AnalysisStageExecutor()
        monkeypatch.setattr(executor, "local_whisper_supported", lambda **_: runtime_ready)
        worker = StageWorker(client, tmp_path / "storage", tmp_path / f"journal-{runtime_ready}-{backend_ready}",
                             "worker", executor, heartbeat_seconds=.02)
        assert worker.run_once(stage_type="ASR") == "idle"
        protocols = client.registrations[0][3].get("supported_protocol_versions", [1])
        assert (33 in protocols) is (runtime_ready and backend_ready)


@pytest.mark.parametrize("valid", [True, False])
def test_worker_only_adopts_checkpoint_pointer_after_valid_receipt(tmp_path, valid):
    client = FakeClient()
    client.reply = claim(stage_type="ASR", required_worker_protocol=33, config=FROZEN, input_hash="b" * 64)
    client.ready = lambda **_: {"items": [{"id": "stage-1", "stage_type": "ASR", "required_worker_protocol": 33}]}
    original_callback, observations = client.callback, []
    def callback(action, stage_id, payload):
        if action == "checkpoint":
            return {"outcome": "ACCEPTED", "stage": {**client.reply,
                    "id": stage_id, "checkpoint_key": payload["checkpoint_key"] if valid else "wrong"}}
        return original_callback(action, stage_id, payload)
    client.callback = callback
    def execute(ctx):
        path = ctx.directory / "asr-local" / ("checkpoint-" + "a" * 32 + ".json")
        path.parent.mkdir(parents=True)
        path.write_text("{}")
        ctx.publish_checkpoint(path)
        observations.append((ctx.lease.checkpoint_key, ctx.lease.checkpoint_hash))
        return fake_executor([])(ctx)
    worker = StageWorker(client, tmp_path / "storage", tmp_path / "journal", "worker", execute, registry_enabled=False)
    worker._protocol_versions = (1, 33)
    assert worker.run_once(stage_type="ASR") == ("completed" if valid else "failed")
    assert bool(observations) is valid
    if valid:
        key, digest = observations[0]
        assert key.startswith("jobs/job-1/stages/stage-1/attempts/1/token-1/asr-local/")
        assert digest == hashlib.sha256(b"{}").hexdigest()
    else:
        assert client.callbacks[-1][2]["error_code"] == "INVALID_ASR_CHECKPOINT_RECEIPT"
