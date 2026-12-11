"""Explicit, hash-bound local Whisper inference. No provider transport or submission exists here."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import wave
from array import array
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .asr import ASRError, _atomic_json, _exclusive_output, _read_json
from .local_whisper_protocol import LOCAL_WHISPER_CHECKPOINT_PROTOCOL
from .media import MediaError, _run_process

MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
MODEL_BYTES = 147_951_465
CHUNK_SECONDS = 900
MAX_DURATION_MS = 9_000_000
MAX_TEXT_BYTES = 1024 * 1024
MAX_ROWS = 10_000
SAMPLE_RATE = 16_000
CHUNK_FRAMES = CHUNK_SECONDS * SAMPLE_RATE
_QUIET_PEAK = 8  # Below -72 dBFS, including low-level codec residue.
_QUIET_TAIL_FRAMES = 5 * SAMPLE_RATE
_HASH = re.compile(r"[a-f0-9]{64}")
_CLOCK = r"([0-9]{2,4}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
_TIMING = re.compile(rf"{_CLOCK} *--> *{_CLOCK}")
_CONTROLS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufeff]")
_LOGGER = logging.getLogger(__name__)


def _hash(path: Path, guard) -> str:
    result = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            guard()
            result.update(block)
    guard()
    return result.hexdigest()


def _regular(value: str) -> Path:
    path = Path(value)
    if not path.is_absolute() or path.is_symlink() or not path.is_file():
        raise ASRError("LOCAL_ASR_RUNTIME_UNAVAILABLE", "Local Whisper requires verified absolute regular files")
    return path


@dataclass(frozen=True)
class LocalWhisperRuntime:
    binary: Path
    model: Path
    binary_sha256: str
    language: str


def _execute(command: list[str], *, guard, seconds: float) -> None:
    try:
        _run_process(command, guard=guard, timeout_seconds=seconds, failure_code="LOCAL_ASR_FAILED")
    except MediaError as exc:
        # Native stderr can contain local paths. Only the stable code leaves this adapter.
        raise ASRError(exc.code, "The verified local Whisper process did not complete") from None


def validated_runtime(*, guard=lambda: None, probe: bool = True) -> LocalWhisperRuntime:
    try:
        binary = _regular(os.environ.get("LIVECUT_LOCAL_WHISPER_BIN", ""))
        model = _regular(os.environ.get("LIVECUT_LOCAL_WHISPER_MODEL", ""))
        expected = os.environ.get("LIVECUT_LOCAL_WHISPER_BIN_SHA256", "")
        digest_file = os.environ.get("LIVECUT_LOCAL_WHISPER_BIN_SHA256_FILE", "")
        if digest_file:
            if expected:
                raise ValueError
            identity = _regular(digest_file)
            if identity.stat().st_size > 66:
                raise ValueError
            expected = identity.read_text(encoding="ascii").removesuffix("\n").removesuffix("\r")
        language = os.environ.get("LIVECUT_LOCAL_WHISPER_LANGUAGE", "auto")
        if (not _HASH.fullmatch(expected) or not re.fullmatch(r"auto|[a-z]{2,3}", language)
                or not os.access(binary, os.X_OK) or model.stat().st_size != MODEL_BYTES
                or _hash(binary, guard) != expected or _hash(model, guard) != MODEL_SHA256):
            raise ValueError
        if probe:
            _execute([str(binary), "--help"], guard=guard, seconds=10)
        return LocalWhisperRuntime(binary, model, expected, language)
    except (OSError, UnicodeError, ValueError):
        raise ASRError("LOCAL_ASR_RUNTIME_UNAVAILABLE", "Local Whisper runtime identity is missing or invalid") from None


def _milliseconds(fields) -> int:
    hour, minute, second, ms = map(int, fields)
    return ((hour * 60 + minute) * 60 + second) * 1000 + ms


def subtitle_rows(raw: bytes, duration_ms: int, start_ms: int, chunk: int, first: int) -> list[dict]:
    """Match the standalone helper's strict SRT bounds, including its 20-ms end rounding."""
    def invalid(reason: str, *, cue: int = 0, left: int = 0, right: int = 0, previous: int = 0) -> ASRError:
        _LOGGER.warning("Local Whisper subtitle rejected: %s (chunk=%d cue=%d start_ms=%d end_ms=%d "
                        "previous_end_ms=%d chunk_duration_ms=%d bytes=%d)",
                        reason, chunk, cue, left, right, previous, duration_ms, len(raw))
        return ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper returned invalid subtitle evidence")

    if len(raw) > MAX_TEXT_BYTES:
        raise invalid("size_limit")
    try:
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeError:
        raise invalid("invalid_utf8") from None
    if _CONTROLS.search(text):
        raise invalid("unsupported_character")
    blocks = re.split(r"\n(?:[^\S\n]*\n)+", text.strip()) if text.strip() else []
    if len(blocks) > MAX_ROWS:
        raise invalid("cue_limit")
    rows, previous = [], 0
    for cue, block in enumerate(blocks, 1):
        count, _, rest = block.partition("\n")
        timing, _, words = rest.partition("\n")
        match = _TIMING.fullmatch(timing.strip())
        if not re.fullmatch(r"[0-9]+", count.strip()) or match is None:
            raise invalid("invalid_cue_structure", cue=cue)
        left, right = _milliseconds(match.groups()[:4]), _milliseconds(match.groups()[4:])
        if not previous <= left < right <= duration_ms + 20 or left >= duration_ms:
            raise invalid("invalid_timestamps", cue=cue, left=left, right=right, previous=previous)
        words = words.strip()
        if (not words or len(words.encode("utf-16-le")) // 2 > 2000
                or any(_TIMING.fullmatch(line.strip()) for line in words.split("\n"))):
            raise invalid("invalid_cue_text", cue=cue, left=left, right=right, previous=previous)
        right = min(right, duration_ms)
        rows.append({"utterance_id": f"whisper_u{first + len(rows):06d}",
                     "source_chunk_id": f"local_whisper_c{chunk:03d}",
                     "start_ms": start_ms + left, "end_ms": start_ms + right, "text": words})
        previous = right
    return rows


def _cached_rows(rows, *, chunk: int, start: int, end: int, first: int) -> list[dict]:
    if not isinstance(rows, list):
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint rows are invalid")
    previous = start
    for number, row in enumerate(rows, first):
        if (not isinstance(row, dict) or row.keys() != {"utterance_id", "source_chunk_id", "start_ms", "end_ms", "text"}
                or row["utterance_id"] != f"whisper_u{number:06d}" or row["source_chunk_id"] != f"local_whisper_c{chunk:03d}"
                or type(row["start_ms"]) is not int or type(row["end_ms"]) is not int
                or not previous <= row["start_ms"] < row["end_ms"] <= end
                or not isinstance(row["text"], str) or not row["text"].strip() or _CONTROLS.search(row["text"])
                or len(row["text"].encode("utf-16-le")) // 2 > 2000):
            raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint rows are invalid")
        previous = row["end_ms"]
    return rows


def _checkpoint_path(context, key, digest, filename: str, limit: int) -> Path:
    from .worker import shared_path

    lease = context.lease
    prefix = re.escape(f"jobs/{lease.job_id}/stages/{lease.stage_id}/attempts/")
    match = re.fullmatch(prefix + r"([1-9][0-9]*)/([A-Za-z0-9_-]{1,100})/asr-local/" + filename, key) if isinstance(key, str) and len(key) <= 1024 else None
    if (match is None or not isinstance(digest, str) or not _HASH.fullmatch(digest)
            or int(match[1]) > lease.attempt or int(match[1]) == lease.attempt and match[2] != lease.run_token):
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint owner is invalid")
    path = shared_path(context.storage_root, key, must_exist=True)
    if (path.relative_to(context.storage_root.resolve()).as_posix() != key
            or path.stat().st_size > limit or _hash(path, context.guard.check) != digest):
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint is unsafe or changed")
    return path


def _read_checkpoint(path: Path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError
            result[key] = value
        return result

    try:
        return json.loads(path.read_bytes(), object_pairs_hook=unique,
                          parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (OSError, ValueError, UnicodeError):
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint JSON is invalid") from None


def _load_completed(context, identity: dict) -> tuple[list[dict], list[list[dict]]]:
    """Only Java's accepted cumulative pointer can authorize historical reuse."""
    lease = context.lease
    if lease.checkpoint_key is None and lease.checkpoint_hash is None:
        return [], []
    path = _checkpoint_path(context, lease.checkpoint_key, lease.checkpoint_hash,
                            r"checkpoint-[a-f0-9]{32}\.json", 16_384)
    data = _read_checkpoint(path)
    if not isinstance(data, dict) or data.keys() != {*identity, "completed"}:
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint shape is invalid")
    if any(type(data[key]) is not type(value) or data[key] != value for key, value in identity.items()):
        raise ASRError("LOCAL_ASR_INPUT_CHANGED", "Local Whisper checkpoint source or runtime changed")
    references = data["completed"]
    if not isinstance(references, list) or not 1 <= len(references) <= identity["chunk_count"]:
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint prefix is invalid")
    parts, count = [], 0
    for index, record in enumerate(references):
        context.guard.check()
        if (not isinstance(record, dict) or record.keys() != {"index", "key", "sha256"}
                or type(record["index"]) is not int or record["index"] != index):
            raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint prefix is invalid")
        path = _checkpoint_path(context, record["key"], record["sha256"],
                                rf"c{index + 1:03d}/completed-[a-f0-9]{{32}}\.json", 4 * MAX_TEXT_BYTES)
        begin, stop = index * CHUNK_FRAMES, min((index + 1) * CHUNK_FRAMES, identity["frame_count"])
        part = _cached_rows(_read_checkpoint(path), chunk=index + 1, start=begin // 16,
                            end=(stop + 15) // 16, first=count + 1)
        parts.append(part)
        count += len(part)
    return references, parts


def _write_once(path: Path, value, guard, limit: int) -> None:
    """Unique names are never replaced; unaccepted partial files are never discovered."""
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(raw) > limit:
        raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint is oversized")
    guard()
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as target:
            target.write(raw)
            target.flush()
            os.fsync(target.fileno())
    except OSError:
        raise ASRError("STORAGE_ERROR", "Unable to persist a local Whisper checkpoint") from None
    guard()


def _speech_input_end(source, begin: int, stop: int, guard) -> int:
    """Leave one second of context after audio and skip only a long quiet tail."""
    if stop - begin < _QUIET_TAIL_FRAMES:
        return stop
    cursor = stop
    while cursor > begin:
        guard()
        block = max(begin, cursor - SAMPLE_RATE)
        source.setpos(block)
        raw = source.readframes(cursor - block)
        if len(raw) != (cursor - block) * 2:
            raise ASRError("INVALID_AUDIO", "Source PCM was truncated")
        samples = array("h", raw)
        if sys.byteorder != "little":
            samples.byteswap()
        if min(samples) < -_QUIET_PEAK or max(samples) > _QUIET_PEAK:
            return min(stop, cursor + SAMPLE_RATE) if stop - cursor >= _QUIET_TAIL_FRAMES else stop
        cursor = block
    return begin


def transcribe_local(context) -> tuple[Path, Path]:
    guard = context.guard.check
    guard()
    runtime = validated_runtime(guard=guard)
    audio = context.predecessor("MEDIA", "audio")
    media = _read_json(context.predecessor("MEDIA", "media_info"))
    duration = media.get("duration_ms")
    if type(duration) is not int or not 1 <= duration <= MAX_DURATION_MS:
        raise ASRError("LOCAL_ASR_DURATION_LIMIT", "Local Whisper supports at most 150 minutes")
    audio_hash = _hash(audio, guard)
    directory = context.directory / "asr-local"
    directory.mkdir(parents=True, exist_ok=True)
    with _exclusive_output(directory), wave.open(str(audio), "rb") as source:
        if ((source.getnchannels(), source.getsampwidth(), source.getframerate(), source.getcomptype()) != (1, 2, SAMPLE_RATE, "NONE")
                or abs(source.getnframes() / 16 - duration) > 100):
            raise ASRError("INVALID_AUDIO", "Local Whisper requires verified 16kHz mono PCM16 audio")
        frames = min(source.getnframes(), duration * 16)
        if frames < 1:
            raise ASRError("INVALID_AUDIO", "Local Whisper requires nonempty audio")
        durable = context.lease.required_worker_protocol == LOCAL_WHISPER_CHECKPOINT_PROTOCOL
        if durable and (context.publish_checkpoint is None or not isinstance(context.lease.input_hash, str)
                        or not _HASH.fullmatch(context.lease.input_hash)):
            raise ASRError("INVALID_CHECKPOINT", "Local Whisper requires a leased checkpoint publisher")
        identity = {"schema_version": "1.0", "audio_sha256": audio_hash, "duration_ms": duration,
                    "frame_count": frames, "binary_sha256": runtime.binary_sha256, "model_sha256": MODEL_SHA256,
                    "language": runtime.language, "chunk_seconds": CHUNK_SECONDS,
                    "attempt": context.lease.attempt, "run_token": context.lease.run_token}
        state_path = directory / "state.json"
        if durable:
            identity.pop("attempt")
            identity.pop("run_token")
            identity.update(strategy="local_whisper_checkpoint_v1", video_sha256=context.lease.source_hash,
                            stage_input_hash=context.lease.input_hash, chunk_count=(frames + CHUNK_FRAMES - 1) // CHUNK_FRAMES)
            completed, cached_parts = _load_completed(context, identity)
        else:
            if state_path.exists() and (state_path.is_symlink() or not state_path.is_file() or state_path.stat().st_size > 16_384):
                raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint is unsafe or oversized")
            state = _read_json(state_path) if state_path.exists() else {"identity": identity, "completed": []}
            if (not isinstance(state, dict) or state.keys() != {"identity", "completed"}
                    or state["identity"] != identity or not isinstance(state["completed"], list)
                    or len(state["completed"]) > (frames + CHUNK_FRAMES - 1) // CHUNK_FRAMES):
                raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint identity changed")
        rows = []
        for index, begin in enumerate(range(0, frames, CHUNK_FRAMES)):
            guard()
            stop = min(begin + CHUNK_FRAMES, frames)
            left, right = begin // 16, (stop + 15) // 16
            filename = f"completed-c{index + 1:03d}.json"
            result = directory / filename
            if durable and index < len(cached_parts):
                part = cached_parts[index]
            elif not durable and index < len(state["completed"]):
                record = state["completed"][index]
                if (not isinstance(record, dict) or record.keys() != {"file", "sha256"} or record["file"] != filename
                        or result.is_symlink() or not result.is_file() or result.stat().st_size > 4 * MAX_TEXT_BYTES
                        or _hash(result, guard) != record["sha256"]):
                    raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint is missing or changed")
                part = _cached_rows(_read_json(result), chunk=index + 1, start=left, end=right, first=len(rows) + 1)
            else:
                speech_end = _speech_input_end(source, begin, stop, guard)
                part = []
                if speech_end > begin:
                    part = _transcribe_chunk(source, begin, speech_end, index, len(rows) + 1, runtime,
                                             directory, guard, context.guard.remaining_seconds)
                guard()
                if durable:
                    if (len(rows) + len(part) > MAX_ROWS
                            or sum(len(row["text"].encode("utf-8")) for row in rows + part) > MAX_TEXT_BYTES):
                        raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper transcript exceeds the supported limits")
                    if _hash(audio, guard) != audio_hash or validated_runtime(guard=guard, probe=False) != runtime:
                        raise ASRError("LOCAL_ASR_INPUT_CHANGED", "Local Whisper source or runtime changed")
                    result = directory / f"c{index + 1:03d}" / f"completed-{uuid4().hex}.json"
                    _write_once(result, part, guard, 4 * MAX_TEXT_BYTES)
                    reference = context.artifact("asr_chunk", result)
                    next_completed = [*completed, {"index": index, "key": reference["key"], "sha256": reference["sha256"]}]
                    checkpoint = directory / f"checkpoint-{uuid4().hex}.json"
                    _write_once(checkpoint, {**identity, "completed": next_completed}, guard, 16_384)
                    context.publish_checkpoint(checkpoint)
                    guard()
                    completed = next_completed
                else:
                    _atomic_json(result, part)
                    state["completed"].append({"file": filename, "sha256": _hash(result, guard)})
                    _atomic_json(state_path, state)
            rows.extend(part)
            if len(rows) > MAX_ROWS or sum(len(row["text"].encode("utf-8")) for row in rows) > MAX_TEXT_BYTES:
                raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper transcript exceeds the supported limits")
        if not rows:
            raise ASRError("EMPTY_LOCAL_ASR_TRANSCRIPT", "No speech was transcribed")
        if _hash(audio, guard) != audio_hash or validated_runtime(guard=guard, probe=False) != runtime:
            raise ASRError("LOCAL_ASR_INPUT_CHANGED", "Local Whisper source or runtime changed")
        output = context.directory / "asr"
        output.mkdir(parents=True, exist_ok=True)
        transcript, provenance = output / "transcript.json", output / "runtime.json"
        guard()
        _atomic_json(transcript, rows)
        _atomic_json(provenance, {"schema_version": "1.0", "backend": "whisper.cpp",
                     "binary_sha256": runtime.binary_sha256, "model_sha256": MODEL_SHA256,
                     "model_size_bytes": MODEL_BYTES, "audio_sha256": audio_hash, "language": runtime.language,
                     "chunk_seconds": CHUNK_SECONDS, "transcript_sha256": _hash(transcript, guard)})
        guard()
        return transcript, provenance


def _transcribe_chunk(source, begin, stop, index, first, runtime, directory, guard, remaining_seconds):
    with tempfile.TemporaryDirectory(prefix=".chunk-", dir=directory) as temporary:
        wav, prefix = Path(temporary) / "audio.wav", Path(temporary) / "result"
        source.setpos(begin)
        remaining = stop - begin
        with wave.open(str(wav), "wb") as target:
            target.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            while remaining:
                guard()
                count = min(remaining, 64 * 1024)
                samples = source.readframes(count)
                if len(samples) != count * 2:
                    raise ASRError("INVALID_AUDIO", "Source PCM was truncated")
                target.writeframesraw(samples)
                remaining -= count
        chunk = index + 1
        _execute([str(runtime.binary), "--model", str(runtime.model), "--file", str(wav),
                  "--language", runtime.language, "--no-gpu", "--no-prints", "--threads", "2",
                  "--output-srt", "--output-file", str(prefix)],
                 guard=guard, seconds=min(1800, remaining_seconds()))
        subtitle = prefix.with_suffix(".srt")
        if subtitle.is_symlink() or not subtitle.is_file():
            _LOGGER.warning("Local Whisper did not create a regular subtitle file (chunk=%d)", chunk)
            raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper did not publish bounded subtitles")
        if subtitle.stat().st_size > MAX_TEXT_BYTES:
            _LOGGER.warning("Local Whisper exceeded the subtitle file size limit (chunk=%d)", chunk)
            raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper did not publish bounded subtitles")
        left = begin // 16
        return subtitle_rows(subtitle.read_bytes(), (stop + 15) // 16 - left, left, chunk, first)
