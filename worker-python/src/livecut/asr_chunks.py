"""Split verified PCM audio and checkpoint only completed, validated intervals."""

from __future__ import annotations

import os
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .asr import transcribe_file
from .asr_chunk_protocol import ASR_CHUNK_CAP, ASR_CHUNK_MS, CHUNKED_ASR_STRATEGY
from .model_budget import ModelBudgetError
from .worker import WorkerError, _native_path, _read, _write, sha256, shared_path

SAMPLE_RATE = 16_000
FRAMES_PER_MS = SAMPLE_RATE // 1000
WINDOW = ASR_CHUNK_MS * FRAMES_PER_MS
MAX_CHECKPOINT_BYTES = 16_384
MAX_CHUNK_TRANSCRIPT_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class AudioChunk:
    index: int
    start: int
    end: int

    @property
    def chunk_id(self):
        return f"c_{self.index + 1:03d}"

    @property
    def start_ms(self):
        return self.start // FRAMES_PER_MS

    @property
    def end_ms(self):
        return (self.end + FRAMES_PER_MS - 1) // FRAMES_PER_MS


def chunk_plan(frame_count: int, duration_ms: int) -> list[AudioChunk]:
    if type(duration_ms) is not int or duration_ms < 1 or frame_count < 1:
        raise WorkerError("INVALID_ASR_CHUNK_AUDIO")
    if duration_ms > ASR_CHUNK_CAP * ASR_CHUNK_MS:
        raise WorkerError("ASR_CHUNK_LIMIT_EXCEEDED")
    # The already-verified WAV can have a small padding/rounding tail beyond
    # the video clock. Never send that tail or invent a missing audio range.
    frames = min(frame_count, duration_ms * FRAMES_PER_MS)
    return [AudioChunk(index, start, min(start + WINDOW, frames))
            for index, start in enumerate(range(0, frames, WINDOW))]


def write_chunk(source, chunk: AudioChunk, path: Path, guard) -> None:
    source.setpos(chunk.start)
    remaining = chunk.end - chunk.start
    with wave.open(str(_native_path(path)), "wb") as target:
        target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        while remaining:
            guard()
            frames = min(remaining, 64 * 1024)
            samples = source.readframes(frames)
            if len(samples) != frames * 2:
                raise WorkerError("INVALID_ASR_CHUNK_AUDIO")
            target.writeframesraw(samples)
            remaining -= frames


def checked_rows(rows: object, chunk: AudioChunk) -> list[dict]:
    if not isinstance(rows, list):
        raise WorkerError("INVALID_ASR_CHUNK_TRANSCRIPT")
    previous = chunk.start_ms
    fields = {"utterance_id", "source_chunk_id", "start_ms", "end_ms", "text"}
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.keys() != fields:
            raise WorkerError("INVALID_ASR_CHUNK_TRANSCRIPT")
        start, end, value = row["start_ms"], row["end_ms"], row["text"]
        if (type(start) is not int or type(end) is not int or not previous <= start < end <= chunk.end_ms
                or row["source_chunk_id"] != chunk.chunk_id or row["utterance_id"] != f"{chunk.chunk_id}_u{i:06d}"
                or not isinstance(value, str) or not value.strip()):
            raise WorkerError("INVALID_ASR_CHUNK_TRANSCRIPT")
        previous = end
    return rows


def checkpoint_path(context, key, digest, filename: str, max_bytes: int) -> Path:
    lease = context.lease
    prefix = re.escape(f"jobs/{lease.job_id}/stages/{lease.stage_id}/attempts/")
    if (not isinstance(key, str) or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest)
            or not re.fullmatch(prefix + r"[1-9][0-9]*/[A-Za-z0-9_-]{1,100}/asr-chunks/" + filename, key)):
        raise WorkerError("INVALID_ASR_CHUNK_CHECKPOINT")
    path = shared_path(context.storage_root, key, must_exist=True)
    if (_native_path(path).stat().st_size > max_bytes or sha256(path, guard=context.guard.check) != digest
            or path.relative_to(context.storage_root.resolve()).as_posix() != key):
        raise WorkerError("INVALID_ASR_CHUNK_CHECKPOINT")
    return path


def load_completed(context, identity: dict, chunks: list[AudioChunk]) -> tuple[list[dict], list[dict]]:
    """Load only the cumulative pointer accepted by Java; keys from local files are untrusted."""
    lease = context.lease
    if lease.checkpoint_key is None and lease.checkpoint_hash is None:
        return [], []
    path = checkpoint_path(context, lease.checkpoint_key, lease.checkpoint_hash,
                           r"checkpoint-[a-f0-9]{32}\.json", MAX_CHECKPOINT_BYTES)
    data = _read(path)
    references = data.get("completed")
    if ({key: value for key, value in data.items() if key != "completed"} != identity
            or not isinstance(references, list) or not 1 <= len(references) <= len(chunks)):
        raise WorkerError("INVALID_ASR_CHUNK_CHECKPOINT")
    rows = []
    for chunk, reference in zip(chunks, references):
        if (not isinstance(reference, dict) or reference.keys() != {"index", "round", "key", "sha256"}
                or type(reference["index"]) is not int or reference["index"] != chunk.index
                or type(reference["round"]) is not int or reference["round"] not in (0, 1)):
            raise WorkerError("INVALID_ASR_CHUNK_CHECKPOINT")
        result = checkpoint_path(context, reference["key"], reference["sha256"],
                                 chunk.chunk_id + r"/completed-[a-f0-9]{32}\.json", MAX_CHUNK_TRANSCRIPT_BYTES)
        rows.extend(checked_rows(_read(result).get("rows"), chunk))
    return references, rows


def run_chunk(context, factory, chunk: AudioChunk, path: Path, directory: Path, *, replacement_budget: bool) -> tuple[list[dict], int]:
    lease = context.lease
    context.provider_input_hash = sha256(path, guard=context.guard.check)

    def execute(round_number: int):
        context.asr_chunk = (chunk.index, chunk.start, chunk.end, round_number)
        remaining = context.guard.remaining_seconds()
        transport = factory(context, "asr")
        return transcribe_file(_native_path(path), _native_path(directory / f"round-{round_number}"),
                               model=lease.config["asr_model"], transport=transport,
                               base_url=os.environ.get("LIVECUT_ASR_BASE_URL"), source_chunk_id=chunk.chunk_id,
                               chunk_start_ms=chunk.start_ms, timeout_seconds=remaining,
                               request_timeout_seconds=min(30, remaining))

    try:
        try:
            return execute(0), 0
        except ModelBudgetError as error:
            if error.code != "ASR_CHUNK_TASK_FAILED" or lease.attempt <= 1:
                raise
            if not replacement_budget:
                raise WorkerError("ASR_REPLACEMENT_BUDGET_INSUFFICIENT") from None
            return execute(1), 1
    finally:
        context.asr_chunk = None
        context.provider_input_hash = None


def transcribe_chunks(context, factory) -> Path:
    if context.publish_checkpoint is None:
        raise WorkerError("ASR_CHECKPOINT_UNAVAILABLE")
    lease, guard = context.lease, context.guard.check
    audio = context.predecessor("MEDIA", "audio")
    info = _read(context.predecessor("MEDIA", "media_info"))
    if not isinstance(lease.input_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", lease.input_hash):
        raise WorkerError("INVALID_ASR_CHUNK_IDENTITY")
    directory = context.directory / "asr-chunks"
    try:
        source = wave.open(str(_native_path(audio)), "rb")
    except (wave.Error, EOFError, OSError):
        raise WorkerError("INVALID_ASR_CHUNK_AUDIO") from None
    with source:
        if (source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, SAMPLE_RATE, "NONE"):
            raise WorkerError("INVALID_ASR_CHUNK_AUDIO")
        chunks = chunk_plan(source.getnframes(), info.get("duration_ms"))
        identity = {"strategy": CHUNKED_ASR_STRATEGY, "video_sha256": lease.source_hash,
                    "audio_sha256": sha256(audio, guard=guard), "stage_input_hash": lease.input_hash,
                    "duration_ms": info["duration_ms"], "frame_count": source.getnframes(), "chunk_count": len(chunks)}
        completed, merged = load_completed(context, identity, chunks)
        for chunk in chunks[len(completed):]:
            guard()
            chunk_dir = directory / chunk.chunk_id
            _native_path(chunk_dir).mkdir(parents=True, exist_ok=True)
            path = chunk_dir / "audio.wav"
            try:
                write_chunk(source, chunk, path, guard)
                replacement_budget = len(chunks) + sum(ref["round"] for ref in completed) < ASR_CHUNK_CAP
                rows, round_number = run_chunk(context, factory, chunk, path, chunk_dir, replacement_budget=replacement_budget)
                rows = checked_rows(rows, chunk)
                result = chunk_dir / f"completed-{uuid4().hex}.json"
                _write(result, {"rows": rows}, guard=guard)
                if _native_path(result).stat().st_size > MAX_CHUNK_TRANSCRIPT_BYTES:
                    raise WorkerError("INVALID_ASR_CHUNK_TRANSCRIPT")
                artifact = context.artifact("asr_chunk", result)
                completed.append({"index": chunk.index, "round": round_number, "key": artifact["key"], "sha256": artifact["sha256"]})
                checkpoint = directory / f"checkpoint-{uuid4().hex}.json"
                _write(checkpoint, {**identity, "completed": completed}, guard=guard)
                context.publish_checkpoint(checkpoint)
                merged.extend(rows)
            finally:
                _native_path(path).unlink(missing_ok=True)
    output = context.directory / "asr" / "transcript.json"
    _write(output, merged, guard=guard)
    return output
