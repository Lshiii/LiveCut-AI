"""Explicit, hash-bound local Whisper inference. No provider transport or submission exists here."""
from __future__ import annotations

import hashlib
import os
import re
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path

from .asr import ASRError, _atomic_json, _exclusive_output, _read_json
from .media import MediaError, _run_process

MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
MODEL_BYTES = 147_951_465
CHUNK_SECONDS = 900
MAX_DURATION_MS = 9_000_000
MAX_TEXT_BYTES = 1024 * 1024
MAX_ROWS = 10_000
SAMPLE_RATE = 16_000
CHUNK_FRAMES = CHUNK_SECONDS * SAMPLE_RATE
_HASH = re.compile(r"[a-f0-9]{64}")
_CLOCK = r"([0-9]{2,4}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})"
_TIMING = re.compile(rf"{_CLOCK} *--> *{_CLOCK}")
_CONTROLS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ud800-\udfff\ufeff]")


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
    try:
        if len(raw) > MAX_TEXT_BYTES:
            raise ValueError
        text = raw.decode("utf-8-sig").replace("\r\n", "\n")
        if _CONTROLS.search(text):
            raise ValueError
        blocks = re.split(r"\n(?:[^\S\n]*\n)+", text.strip()) if text.strip() else []
        if len(blocks) > MAX_ROWS:
            raise ValueError
        rows, previous = [], 0
        for block in blocks:
            count, _, rest = block.partition("\n")
            timing, _, words = rest.partition("\n")
            match = _TIMING.fullmatch(timing.strip())
            if not re.fullmatch(r"[0-9]+", count.strip()) or match is None:
                raise ValueError
            left, right = _milliseconds(match.groups()[:4]), _milliseconds(match.groups()[4:])
            words = words.strip()
            if (not previous <= left < right <= duration_ms + 20 or left >= duration_ms or not words
                    or len(words.encode("utf-16-le")) // 2 > 2000
                    or any(_TIMING.fullmatch(line.strip()) for line in words.split("\n"))):
                raise ValueError
            right = min(right, duration_ms)
            rows.append({"utterance_id": f"whisper_u{first + len(rows):06d}",
                         "source_chunk_id": f"local_whisper_c{chunk:03d}",
                         "start_ms": start_ms + left, "end_ms": start_ms + right, "text": words})
            previous = right
        return rows
    except (UnicodeError, ValueError):
        raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper returned invalid subtitle evidence") from None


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
        identity = {"schema_version": "1.0", "audio_sha256": audio_hash, "duration_ms": duration,
                    "frame_count": frames, "binary_sha256": runtime.binary_sha256, "model_sha256": MODEL_SHA256,
                    "language": runtime.language, "chunk_seconds": CHUNK_SECONDS,
                    "attempt": context.lease.attempt, "run_token": context.lease.run_token}
        state_path = directory / "state.json"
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
            if index < len(state["completed"]):
                record = state["completed"][index]
                if (not isinstance(record, dict) or record.keys() != {"file", "sha256"} or record["file"] != filename
                        or result.is_symlink() or not result.is_file() or result.stat().st_size > 4 * MAX_TEXT_BYTES
                        or _hash(result, guard) != record["sha256"]):
                    raise ASRError("INVALID_CHECKPOINT", "Local Whisper checkpoint is missing or changed")
                part = _cached_rows(_read_json(result), chunk=index + 1, start=left, end=right, first=len(rows) + 1)
            else:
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
                    _execute([str(runtime.binary), "--model", str(runtime.model), "--file", str(wav),
                              "--language", runtime.language, "--no-gpu", "--no-prints", "--threads", "2",
                              "--output-srt", "--output-file", str(prefix)],
                             guard=guard, seconds=min(1800, context.guard.remaining_seconds()))
                    subtitle = prefix.with_suffix(".srt")
                    if subtitle.is_symlink() or not subtitle.is_file() or subtitle.stat().st_size > MAX_TEXT_BYTES:
                        raise ASRError("INVALID_LOCAL_ASR_TRANSCRIPT", "Local Whisper did not publish bounded subtitles")
                    part = subtitle_rows(subtitle.read_bytes(), right - left, left, index + 1, len(rows) + 1)
                guard()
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
