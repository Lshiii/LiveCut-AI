import json
import threading
import wave
from pathlib import Path

import pytest
from livecut import asr_chunks
from livecut.asr_chunk_protocol import CHUNKED_ASR_PROTOCOL, CHUNKED_ASR_STRATEGY
from livecut.model_budget import BudgetTransport, ModelBudgetError
from livecut.worker import Lease, LeaseGuard, StageContext, WorkerError, _write, sha256
from test_worker import claim


def test_plan_exact_boundaries_and_preflight_limit():
    full = asr_chunks.WINDOW
    plan = asr_chunks.chunk_plan(full + 123, 900010)
    assert [(chunk.start, chunk.end, chunk.start_ms, chunk.end_ms) for chunk in plan] == [
        (0, full, 0, 900000), (full, full + 123, 900000, 900008),
    ]
    assert len(asr_chunks.chunk_plan(10 * full + 16, 9000000)) == 10
    with pytest.raises(WorkerError, match="ASR_CHUNK_LIMIT_EXCEEDED"):
        asr_chunks.chunk_plan(10 * full, 9000001)


def test_chunk_protocol_is_bound_to_frozen_input():
    frozen = {"analysis_mode": "topics", "max_asr_submissions": 10, "asr_strategy": CHUNKED_ASR_STRATEGY}
    assert Lease.parse(claim(stage_type="ASR", config=frozen, required_worker_protocol=31)).required_worker_protocol == 31
    for changes in ({"stage_type": "MEDIA"}, {"config": {"analysis_mode": "topics"}},
                    {"config": {**frozen, "max_asr_submissions": 9}}, {"config": {**frozen, "preparation_reuse": {}}}):
        kwargs = {"stage_type": "ASR", "required_worker_protocol": 31, "config": frozen, **changes}
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(claim(**kwargs))


def test_resume_uses_only_accepted_chunks_and_rejects_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(asr_chunks, "WINDOW", 160)
    audio, media = tmp_path / "source.wav", tmp_path / "media.json"
    source_pcm = b"\x01\x00" * 160 + b"\x02\x00" * 160 + b"\x03\x00" * 5
    with wave.open(str(audio), "wb") as source:
        source.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        source.writeframes(source_pcm)
    _write(media, {"duration_ms": 21})
    ack = {}
    requests = []

    def context(attempt):
        lease = Lease.parse(claim(stage_type="ASR", required_worker_protocol=31, attempt=attempt, run_token=f"token-{attempt}",
                                  config={"asr_strategy": CHUNKED_ASR_STRATEGY, "asr_model": "fixture",
                                          "analysis_mode": "topics", "max_asr_submissions": 10}, input_hash="b" * 64, **ack))
        result = StageContext(lease, tmp_path, tmp_path / lease.attempt_key, LeaseGuard(lease, threading.Event()))
        result.predecessor = lambda _stage, kind: audio if kind == "audio" else media
        result.publish_checkpoint = lambda path: ack.update(checkpoint_key=path.relative_to(tmp_path).as_posix(), checkpoint_hash=sha256(path))
        return result

    def fake_asr(source, _output, *, source_chunk_id, chunk_start_ms, transport, **_options):
        with wave.open(str(source), "rb") as wav:
            samples = wav.readframes(wav.getnframes())
        attempt, round_number = transport
        requests.append((attempt, source_chunk_id, round_number, samples))
        if source_chunk_id == "c_002" and round_number == 0:
            raise ModelBudgetError("ASR_CHUNK_TASK_FAILED" if attempt > 1 else "TASK_FAILED")
        return [{"start_ms": chunk_start_ms, "end_ms": chunk_start_ms + 1, "source_chunk_id": source_chunk_id,
                 "utterance_id": f"{source_chunk_id}_u000001", "text": source_chunk_id}]

    monkeypatch.setattr(asr_chunks, "transcribe_file", fake_asr)

    def factory(ctx, _operation):
        return ctx.lease.attempt, ctx.asr_chunk[-1]

    with pytest.raises(ModelBudgetError, match="^TASK_FAILED$"):
        asr_chunks.transcribe_chunks(context(1), factory)
    assert len(requests) == 2

    # A replacement may not spend the slot needed by the final initial request.
    accepted = ack.copy()
    with monkeypatch.context() as quota:
        quota.setattr(asr_chunks, "ASR_CHUNK_CAP", 3)
        with pytest.raises(WorkerError, match="^ASR_REPLACEMENT_BUDGET_INSUFFICIENT$"):
            asr_chunks.transcribe_chunks(context(2), factory)
    assert ack == accepted
    assert [(attempt, name, ordinal) for attempt, name, ordinal, _ in requests] == [
        (1, "c_001", 0), (1, "c_002", 0), (2, "c_002", 0),
    ]

    result = asr_chunks.transcribe_chunks(context(3), factory)
    assert [(attempt, name, ordinal) for attempt, name, ordinal, _ in requests] == [
        (1, "c_001", 0), (1, "c_002", 0), (2, "c_002", 0), (3, "c_002", 0), (3, "c_002", 1), (3, "c_003", 0),
    ]
    assert requests[0][-1] == source_pcm[:320] and requests[4][-1] == source_pcm[320:640] and requests[5][-1] == source_pcm[640:]
    assert [row["start_ms"] for row in json.loads(Path(result).read_bytes())] == [0, 10, 20]
    pointer = tmp_path / ack["checkpoint_key"]
    first = json.loads(pointer.read_bytes())["completed"][0]
    (tmp_path / first["key"]).write_text('{"rows":[]}', encoding="utf-8")
    with pytest.raises(WorkerError, match="INVALID_ASR_CHUNK_CHECKPOINT"):
        asr_chunks.transcribe_chunks(context(4), factory)
    assert len(requests) == 6


def test_identical_pcm_in_different_intervals_has_distinct_ledger_operations(tmp_path):
    import httpx

    lease = Lease.parse(claim(stage_type="ASR", required_worker_protocol=CHUNKED_ASR_PROTOCOL, input_hash="b" * 64,
                              config={"asr_strategy": CHUNKED_ASR_STRATEGY, "analysis_mode": "topics", "max_asr_submissions": 10}))
    ctx = StageContext(lease, tmp_path, tmp_path, LeaseGuard(lease, threading.Event()), provider_input_hash="c" * 64)
    transport = BudgetTransport(None, ctx, inner=httpx.MockTransport(lambda _: pytest.fail("unexpected provider request")))

    def operation(index, round_number):
        ctx.asr_chunk = (index, index * 16, (index + 1) * 16, round_number)
        identity = transport._asr_identity(httpx.URL("https://asr.example/api/v1/services/audio/asr/transcription"), "fixture", {})
        return transport._reservation_payload("ASR", "fixture", identity)

    original, second, replacement = operation(0, 0), operation(1, 0), operation(0, 1)
    assert original["input_hash"] == replacement["input_hash"] != second["input_hash"]
    assert len({row["request_id"] for row in (original, second, replacement)}) == 3
    assert replacement["operation_key"] == "asr-chunk-0-1-" + original["input_hash"]
