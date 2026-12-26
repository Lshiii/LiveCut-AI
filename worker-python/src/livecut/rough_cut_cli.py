"""Produce an editable local draft using the workbench's indexed planner."""

import hashlib
import json
import os
import shutil
import stat
import sys
import tempfile
import unicodedata
from pathlib import Path

from .analysis_readiness import _configured_text_model, _key_state
from .clip_rough_cut_protocol import (
    EDITORIAL_ROUGH_CUT_PROTOCOL,
    INDEXED_ROUGH_CUT_PROTOCOL,
    rough_cut_options,
)
from .draft_subtitles import draft_edit, read_draft_srt, render_srt
from .intent import ROUGH_CUT_POLICY, build_clip_plan
from .media import MediaError, _require_aligned_timeline, export_composed_clip, probe_media
from .rough_cut_duration_limit import rough_cut_edit_limit, rough_cut_max_duration_v2
from .segmentation import (
    SegmentationError,
    _configured_text_endpoint,
    _discovery_directory_lock,
    _json,
    _save,
    _text_api_key,
)
from .srt_transcript import MAX_SRT_TEXT_BYTES
from .text_resilience import _MANAGED_LOCAL_MODEL
from .transcript_index import index_segments

EDITOR = "https://lshiii.github.io/LiveCut-AI/local.html"


def add_command(sub):
    cut = sub.add_parser("rough-cut", help="Turn an MP4, SRT and brief into an editable local draft",
                         description="Send the brief and selected text to your configured text model. "
                                     "Video stays on this computer. Use --check first for an offline input check.")
    cut.add_argument("video", type=Path, help="H.264 MP4, optionally with AAC audio")
    cut.add_argument("--brief", required=True, help="What to keep, what to skip and a duration target")
    cut.add_argument("--subtitles", type=Path, help="UTF-8 SRT, defaults to the video name with .srt")
    cut.add_argument("--out", type=Path, default=Path("livecut-draft"),
                     help="New private directory or the same run for safe reuse (default: livecut-draft)")
    cut.add_argument("--max-calls", type=int, default=2, metavar="N",
                     help="Total text call ceiling including format repair, 2 to 4 (default: 2)")
    cut.add_argument("--check", action="store_true", help="Validate input and index locally, no requests or files")
    cut.add_argument("--preview", action="store_true", help="Also encode an unapproved preview.mp4 with FFmpeg")


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _video_id(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _private_entry(path: Path) -> bool:
    """Writable run files must not alias unrelated files or Windows junctions."""
    entry = path.lstat()
    return (not getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(entry.st_mode) or (stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1)))


def _check_directory(out: Path) -> None:
    if not _private_entry(out) or not out.is_dir():
        raise SegmentationError("OUTPUT_CONFLICT", "Use a private --out directory")
    state = out / ".livecut"
    for path in out.iterdir():
        if not _private_entry(path) or (path.name != ".discovery.lock" and not state.is_dir()):
            raise SegmentationError("OUTPUT_CONFLICT", "Choose a fresh directory or reuse your original run")
    if state.is_dir():
        pending = [state]
        while pending:
            for path in pending.pop().iterdir():
                if not _private_entry(path):
                    raise SegmentationError("OUTPUT_CONFLICT", "Unexpected link or special file in .livecut")
                if path.is_dir():
                    pending.append(path)


def _private_run(out: Path, binding: dict) -> tuple[Path, int]:
    state = out / ".livecut"
    marker = state / "run.json"
    if not state.exists():
        if any(p.name != ".discovery.lock" for p in out.iterdir()):
            raise SegmentationError("OUTPUT_CONFLICT", "Use a new --out directory for the draft")
        state.mkdir(mode=0o700)
        _save(marker, {**binding, "protocol": EDITORIAL_ROUGH_CUT_PROTOCOL})
        return state, EDITORIAL_ROUGH_CUT_PROTOCOL
    if state.is_symlink() or not state.is_dir():
        raise SegmentationError("OUTPUT_CONFLICT", "Choose a fresh output directory")
    # Only use a run we created. Never interpret a missing ledger as a fresh request.
    try:
        saved = json.loads(marker.read_bytes())
        if not isinstance(saved, dict):
            raise ValueError
        protocol = saved.pop("protocol", INDEXED_ROUGH_CUT_PROTOCOL)
        if (type(protocol) is not int or protocol not in {INDEXED_ROUGH_CUT_PROTOCOL, EDITORIAL_ROUGH_CUT_PROTOCOL}
                or saved != binding or not (state / "intent/state.json").is_file()):
            raise ValueError
    except (OSError, ValueError):
        raise SegmentationError("INVALID_CHECKPOINT",
                                "A different or incomplete run exists. Check the prior run before choosing a new --out") from None
    return state, protocol


def _write_once(path: Path, text: str):
    data = text.encode("utf-8")
    try:
        with path.open("xb") as stream:
            stream.write(data)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
            raise SegmentationError("OUTPUT_CONFLICT", f"Keeping the existing {path.name}. Move it and rerun") from None


def _provider() -> tuple[str, str, bool]:
    try:
        model = _configured_text_model()
        endpoint = _configured_text_endpoint()
        key = _text_api_key(None, endpoint)
    except ValueError:
        raise SegmentationError("INVALID_PROVIDER", "Check LIVECUT_TEXT_MODEL, LIVECUT_TEXT_API_STYLE and LIVECUT_TEXT_BASE_URL") from None
    return model, endpoint, key is None or _key_state(key) == "CONFIGURED"


def _read_calls(state: Path) -> list[dict]:
    try:
        calls = json.loads((state / "intent/state.json").read_bytes())["calls"]
        return calls if isinstance(calls, list) else []
    except (OSError, ValueError, TypeError, KeyError):
        return []


def _plan(state, identity, source, instruction, items, hints, settings, max_calls, protocol):
    model, endpoint, _ = settings
    profile = "direct-local-v3" if endpoint.startswith("http://") and _MANAGED_LOCAL_MODEL.fullmatch(model) else None
    before = len(_read_calls(state))
    _say(f"Planning the draft with up to {max_calls} text calls ({before} already recorded)…")
    try:
        plan = build_clip_plan(
            items, source["durationMs"], instruction, state,
            request_id=identity, job_id=identity, video_id=source["sha256"],
            source_hash=source["sha256"], transcript_hash=_digest(_json(items).encode()),
            output_policy=ROUGH_CUT_POLICY, topic_hints=hints, model=model,
            max_calls=max_calls, timeout_seconds=90, local_prompt_profile=profile,
            **rough_cut_options(protocol),
        )
    except SegmentationError as exc:
        calls = _read_calls(state)
        messages = {
            "CALL_STATE_UNCERTAIN": "A prior call has an unknown outcome. No automatic resend",
            "PROVIDER_ERROR": "Text provider request failed. Check the local ledger and provider before a fresh run",
            "BUDGET_EXHAUSTED": "Text call limit reached before validation completed. Check the local ledger",
            "INVALID_CHECKPOINT": "The recorded inputs or results no longer match",
        }
        # Never echo provider input, output, account details or URLs to the terminal.
        raise SegmentationError(exc.code, messages.get(exc.code, "Could not validate this rough cut"),
                                diagnostic={"recorded_calls": len(calls)}) from None
    total = len(_read_calls(state))
    return plan["outputs"][0], {"text_calls": total, "new_text_calls": total - before}


def _stamp(path: Path):
    data = path.stat()
    return data.st_dev, data.st_ino, data.st_size, data.st_mtime_ns


def _check_video(video: Path, stamp) -> None:
    if _stamp(video) != stamp:
        raise SegmentationError("SOURCE_CHANGED", "The input video changed. Restore the original before resuming")


def _preview(state, video, stamp, ranges, probe, ffmpeg) -> Path:
    movie = state.parent / "preview.mp4"
    marker = state / "preview.json"
    key = _digest(_json(ranges).encode())
    conflict = SegmentationError("OUTPUT_CONFLICT", "Keeping existing preview.mp4. Move it and rerun")
    if movie.exists() or movie.is_symlink():
        if (movie.is_symlink() or not movie.is_file() or not marker.is_file()
                or json.loads(marker.read_bytes()) != {"edit": key, "sha256": _video_id(movie)}):
            raise conflict
        return movie
    _say("Rendering a local preview for review…")
    with tempfile.TemporaryDirectory(dir=state) as sandbox:
        rendered = Path(sandbox) / "preview.mp4"
        export_composed_clip(video, rendered, ranges, ffprobe_path=probe, ffmpeg_path=ffmpeg)
        _check_video(video, stamp)
        digest = _video_id(rendered)
        try:
            # Publish atomically, never overwrite a file that appeared during encoding.
            if os.name == "nt":
                rendered.rename(movie)
            else:
                os.link(rendered, movie)
        except FileExistsError:
            raise conflict from None
    _save(marker, {"edit": key, "sha256": digest})
    return movie


def run(args) -> dict:
    instruction = args.brief.strip()
    if (not 1 <= len(instruction) <= 2000 or not 2 <= args.max_calls <= 4
            or "\0" in instruction or any(unicodedata.category(c) == "Cs" for c in instruction)):
        raise SegmentationError("INVALID_INPUT", "Use a brief of 1–2,000 characters and a total of 2–4 calls")
    _say("Checking media, subtitles and source timing…")
    probe = os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe")
    ffmpeg = os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg")
    if args.preview and not shutil.which(ffmpeg):
        raise SegmentationError("FFMPEG_REQUIRED", "Install FFmpeg, set LIVECUT_FFMPEG_PATH or omit --preview")
    video = args.video.expanduser()
    if (video.suffix.lower() != ".mp4" or "\\" in video.name
            or any(unicodedata.category(c) in {"Cc", "Cs"} for c in video.name)):
        raise SegmentationError("INVALID_INPUT", "Use a browser-compatible MP4 filename")
    stamp = _stamp(video) if video.is_file() else None
    info = probe_media(video, ffprobe_path=probe)
    _require_aligned_timeline(info)
    subtitles = args.subtitles.expanduser() if args.subtitles else video.with_suffix(".srt")
    items = read_draft_srt(subtitles, info.duration_ms)
    if len(render_srt(items).encode("utf-8")) > MAX_SRT_TEXT_BYTES:
        raise SegmentationError("SRT_TOO_LARGE", "Numbered browser subtitles must fit in 1 MiB")
    hints = [{key: v for key, v in row.items() if key not in {"keywords", "audio_evidence_utterance_ids"}}
             for row in index_segments(items)]
    report = {"duration_ms": info.duration_ms, "subtitle_count": len(items), "passages": len(hints),
              "requested_limit_ms": rough_cut_edit_limit(instruction), "max_text_calls": args.max_calls}
    if args.check:
        try:
            configured = _provider()[2]
        except SegmentationError:
            configured = False
        return {**report, "status": "checked", "new_text_calls": 0,
                "provider_configured": configured, "provider_verified": False}
    settings = _provider()
    if not settings[2]:
        raise SegmentationError("MISSING_API_KEY", "Configure a text provider or use --check for an offline check")
    source = {"durationMs": info.duration_ms, "sizeBytes": info.size_bytes,
              "filename": video.name, "sha256": _video_id(info.path)}
    binding = {"schema": 1, "source": source, "instruction_sha256": _digest(instruction.encode()),
               "model": settings[0], "endpoint_sha256": _digest(settings[1].encode()),
               "transcript_sha256": _digest(_json(items).encode()), "max_calls": args.max_calls}
    out = args.out.expanduser().absolute()
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_video(video, stamp)
    _check_directory(out)
    with _discovery_directory_lock(out):
        state, protocol = _private_run(out, binding)
        if protocol == INDEXED_ROUGH_CUT_PROTOCOL:
            report["requested_limit_ms"] = rough_cut_max_duration_v2(instruction)
        output, counts = _plan(state, _digest(_json(binding).encode()), source, instruction,
                               items, hints, settings, args.max_calls, protocol)
        report.update(counts, output_directory=str(out), selection=output["status"], approved=False)
        if not output["parts"]:
            return {**report, "status": "no_selection", "parts": 0, "next": "Review .livecut/clip-plan.json"}
        _check_video(video, stamp)
        edit, srt = draft_edit(items, output, info.audio_codec is not None)
        ranges = edit["ranges"]
        draft = {"kind": "livecut-local-cut", "version": 2, "source": source, "edit": edit,
                 "review": {"status": output["status"], "brief": instruction, "reason": output["reason"]}}
        _write_once(out / "livecut-browser-draft.json", _json(draft) + "\n")
        _write_once(out / "draft.srt", srt)
        report.update(status="draft", editor=EDITOR, parts=len(ranges),
                      edit_duration_ms=sum(p["end_ms"] - p["start_ms"] for p in ranges))
        if args.preview:
            report["preview"] = str(_preview(state, video, stamp, ranges, probe, ffmpeg))
        _say("Review livecut-browser-draft.json with the original video in the local editor.")
        return report


def command(args) -> dict:
    try:
        return run(args)
    except (SegmentationError, MediaError) as exc:
        result = {"status": "error", "error_code": exc.code, "message": str(exc)}
        if hasattr(exc, "diagnostic") and "recorded_calls" in exc.diagnostic:
            result["recorded_calls"] = exc.diagnostic["recorded_calls"]
        return result
    except (ValueError, OSError, UnicodeError, RecursionError):
        return {"status": "error", "error_code": "LOCAL_DRAFT_ERROR",
                "message": "Check local files, media tools and the output directory"}
