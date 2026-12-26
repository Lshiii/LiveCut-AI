"""Offline, opt-in source subtitles for assistant-led and prompted editing."""

import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import wave
from pathlib import Path

from . import sense_voice_model as model
from .asr import ASRError, _atomic_json, _exclusive_output
from .draft_subtitles import read_draft_srt, render_srt
from .local_draft import STAGING, _write_once, check_video, private_entry, probe_video, video_id
from .media import MediaError, extract_audio
from .segmentation import SegmentationError, _json
from .speech_timing import MAX_MS, SAMPLE_RATE, recognize, window_ms
from .srt_transcript import MAX_SRT_CUES, MAX_SRT_TEXT_BYTES

_LIMIT = 150 * 60_000
_SAMPLES_PER_MS = SAMPLE_RATE // 1000
_STATE = ".livecut-asr.json"
_SRT = "source.srt"
_PROTOCOL = "sensevoice-onsets-v1"


def add_command(sub):
    cmd = sub.add_parser("captions", help="Make or resume local MP4 subtitles on CPU with SenseVoiceSmall")
    cmd.add_argument("video", type=Path, help="Original H.264 MP4 with AAC audio, up to 150 minutes")
    cmd.add_argument("--out", type=Path, default=Path("livecut-transcript"),
                     help="Private directory for source.srt and progress (default: livecut-transcript)")
    add_options(cmd)
    cmd.add_argument("--check", action="store_true", help="Check input, dependencies and weights without downloading or writing")


def add_options(cmd, *, optional=False):
    cmd.add_argument("--language", choices=["auto", "zh", "en", "ja", "ko", "yue"],
                     default=None if optional else "auto", help="Speech language (default: auto)")
    cmd.add_argument("--model-dir", type=Path, help="Folder with model.int8.onnx and tokens.txt")
    cmd.add_argument("--download-model", action="store_true",
                     help="Fetch the verified sherpa-onnx release once if absent (156 MiB, no media sent)")


def _say(message):
    print(message, file=sys.stderr, flush=True)


def _signature(record):
    return hashlib.sha256(_json(record).encode()).hexdigest()


def _validate_rows(rows, start, end):
    if not isinstance(rows, list):
        raise ValueError
    for row in rows:
        if (not isinstance(row, dict) or row.keys() != {"start_ms", "end_ms", "text"}
                or type(row["start_ms"]) is not int or type(row["end_ms"]) is not int
                or not start <= row["start_ms"] < row["end_ms"] <= end
                or not isinstance(row["text"], str) or not row["text"].strip()
                or row["text"].strip() != row["text"] or "\n" in row["text"] or "\r" in row["text"]):
            raise ValueError
        start = row["end_ms"]


def _load(path: Path, identity: dict):
    if not path.exists():
        return 0, 0, []
    try:
        if path.stat().st_size > 4 * MAX_SRT_TEXT_BYTES:
            raise ValueError
        record = json.loads(path.read_bytes())
        if (not isinstance(record, dict) or record.pop("digest") != _signature(record)
                or record["identity"] != identity):
            raise ValueError
        at, count, rows = record["next_ms"], record["chunks"], record["rows"]
        if (type(at) is not int or not 0 < at <= identity["duration_ms"]
                or type(count) is not int or count < 1 or at > count * MAX_MS
                or (count - 1) * 10_000 >= at or not isinstance(rows, list) or len(rows) > MAX_SRT_CUES):
            raise ValueError
        _validate_rows(rows, 0, at)
        return at, count, rows
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        raise ASRError("INVALID_CHECKPOINT",
                       "Progress is damaged or belongs to different media or settings. Use another --out") from None


def _save(path, identity, at, count, rows):
    if len(rows) > MAX_SRT_CUES or len(render_srt(rows).encode("utf-8")) > MAX_SRT_TEXT_BYTES:
        raise ASRError("SRT_TOO_LARGE", "Use a shorter source. The limit is 10,000 cues and 1 MiB")
    record = {"identity": identity, "next_ms": at, "chunks": count, "rows": rows}
    _atomic_json(path, {**record, "digest": _signature(record)}, prefix=STAGING)


def _decode(wav, engine, np, path, identity, at, count, rows, guard):
    end = identity["duration_ms"]
    with wave.open(str(wav), "rb") as source:
        while at < end:
            guard()
            if at * _SAMPLES_PER_MS > source.getnframes():
                raise ASRError("ASR_TIMING", "Audio ended before the final window")
            source.setpos(at * _SAMPLES_PER_MS)
            pcm = source.readframes(MAX_MS * SAMPLE_RATE // 1000)
            length = window_ms(pcm, end - at, np)
            stop = at + length
            additions = recognize(engine, pcm[:length * _SAMPLES_PER_MS * 2], at, stop, np)
            _validate_rows(additions, at, stop)
            guard()
            _save(path, identity, stop, count + 1, rows + additions)
            at, count = stop, count + 1
            rows.extend(additions)
            _say(f"Local speech {at / end:.1%} · {at / 1000:.1f}s · {len(rows)} cues")
    return count


def _check_directory(out):
    if not private_entry(out) or not out.is_dir():
        raise ASRError("OUTPUT_CONFLICT", "Use a private output directory")
    for p in out.iterdir():
        # A kill during fsync can leave staging files behind. Never trust or
        # clean up such files, resume from the last committed checkpoint only.
        scratch = re.fullmatch(re.escape(STAGING) + r"[a-z0-9_]{8}\.tmp", p.name)
        if not private_entry(p) or p.is_dir() or (p.name not in {_SRT, _STATE, ".asr.lock"} and not scratch):
            raise ASRError("OUTPUT_CONFLICT", "Choose a fresh --out directory or resume the original run")


def make_captions(args, out: Path):
    video = args.video.expanduser()
    probe = os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe")
    ffmpeg = os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg")
    original, info = probe_video(video, probe)
    if not info.audio_codec:
        raise ASRError("NO_AUDIO", "Use a video with an audio track or supply its matching SRT")
    if info.duration_ms > _LIMIT:
        raise ASRError("DURATION_LIMIT", "Choose a video of up to 150 minutes")
    directory = (args.model_dir or model.CACHE).expanduser().absolute()
    language = args.language or "auto"
    modules = model.dependencies()
    report = {"model": "SenseVoiceSmall", "duration_ms": info.duration_ms, "language": language,
              "new_text_calls": 0, "cloud_asr_calls": 0}
    if args.check:
        return {**report, "status": "checked", "model_ready": model.model_ready(directory),
                "runtime_ready": modules is not None, "ffmpeg_ready": bool(shutil.which(ffmpeg))}
    if not modules:
        raise ASRError("SPEECH_EXTRA_REQUIRED",
                       "Run with uv run --locked --no-dev --extra speech python -m livecut … "
                       "If already installed, check that Python can load numpy and sherpa_onnx on this device")
    if not shutil.which(ffmpeg):
        raise ASRError("FFMPEG_REQUIRED", "Install FFmpeg or set LIVECUT_FFMPEG_PATH")
    identity = {"source": video_id(info.path), "duration_ms": info.duration_ms, "language": language,
                "model": model.FILES["model.int8.onnx"][1], "runtime": model.RUNTIME, "protocol": _PROTOCOL}
    out.mkdir(mode=0o700, exist_ok=True, parents=True)
    state, srt = out / _STATE, out / _SRT
    _check_directory(out)

    def guard():
        check_video(video, original)

    with _exclusive_output(out):
        guard()
        at, reused, rows = _load(state, identity)
        count = reused
        if at < info.duration_ms and srt.exists():
            raise ASRError("OUTPUT_CONFLICT", "Keeping the existing source.srt. Choose another --out directory")
        if at < info.duration_ms:
            model.prepare_model(directory, args.download_model)
            _say(f"SenseVoiceSmall · Alibaba Group FunAudioLLM / FunASR · CPU · resuming at {at / 1000:.1f}s")
            engine = model.recognizer(directory, language, modules)
            with tempfile.TemporaryDirectory(prefix="livecut-speech-") as workspace:
                wav = extract_audio(info.path, Path(workspace) / "speech.wav",
                                    ffprobe_path=probe, ffmpeg_path=ffmpeg, guard=guard)
                count = _decode(wav, engine, modules[0], state, identity, at, reused, rows, guard)
        if not rows:
            raise ASRError("NO_SPEECH", "No speech was detected. Try a different source or language")
        payload = render_srt(rows)
        with tempfile.TemporaryDirectory(prefix="livecut-srt-") as workspace:
            candidate = Path(workspace) / _SRT
            candidate.write_bytes(payload.encode("utf-8"))
            verified = read_draft_srt(candidate, info.duration_ms)
        guard()
        _write_once(srt, payload)
    return {**report, "status": "ready", "subtitles": str(srt), "subtitle_count": len(rows),
            "source_sha256": identity["source"], "transcript_sha256": _signature(verified),
            "reused_chunks": reused, "new_chunks": count - reused,
            "review": "Check names, numbers and cut points against the recording"}


def command(args):
    try:
        return make_captions(args, args.out.expanduser().absolute())
    except (ASRError, MediaError, SegmentationError) as exc:
        return {"status": "error", "error_code": exc.code, "message": str(exc)}
    except (ValueError, OSError, RecursionError, wave.Error, EOFError):
        return {"status": "error", "error_code": "LOCAL_ASR_FAILED",
                "message": "Check media, local files and the output directory. Retry with the same settings"}
