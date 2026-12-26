"""Export an edited local browser draft. No service, model or credentials needed."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

from .browser_draft import read_browser_draft
from .local_draft import check_video, video_id
from .local_draft import stamp as file_stamp
from .media import MediaError, _require_aligned_timeline, export_composed_clip, probe_media
from .segmentation import SegmentationError


def publish_files(out: Path, items: list[Path]) -> None:
    """Reserve the destination only after validation. Never overwrite a concurrent edit."""
    try:
        out.mkdir(mode=0o700)
    except FileExistsError:
        raise SegmentationError("OUTPUT_CONFLICT", "Output appeared during export. Choose a new --out") from None
    for item in items:
        destination = out / item.name
        if os.name == "nt":
            item.rename(destination)
        else:
            os.link(item, destination)


def render(video: Path, draft_path: Path, out: Path, *, check: bool = False) -> dict:
    draft_stamp = file_stamp(draft_path) if draft_path.is_file() else None
    draft = read_browser_draft(draft_path)
    if not check and (out.exists() or out.is_symlink()):
        raise SegmentationError("OUTPUT_CONFLICT", "Keeping existing files. Choose a new directory with --out")
    if not video.is_file() or video.stat().st_size != draft.source["sizeBytes"]:
        raise SegmentationError("SOURCE_MISMATCH", "Select the original video used to create this draft")
    stamp = file_stamp(video)
    print("Checking source identity and selected intervals…", file=sys.stderr, flush=True)
    if video_id(video) != draft.source["sha256"]:
        raise SegmentationError("SOURCE_MISMATCH", "The video hash does not match the draft")
    probe = os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe")
    ffmpeg = os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg")
    info = probe_media(video, ffprobe_path=probe)
    _require_aligned_timeline(info)
    check_video(video, stamp)
    # Browser clocks floor durations. ffprobe rounds the final fraction up.
    if (abs(draft.source["durationMs"] - info.duration_ms) > 100
            or draft.parts[-1]["end_ms"] > info.duration_ms):
        raise SegmentationError("DURATION_MISMATCH", "Video and draft have different clocks. Check the original edit")
    if not shutil.which(ffmpeg):
        raise SegmentationError("FFMPEG_REQUIRED", "Install FFmpeg or set LIVECUT_FFMPEG_PATH")
    report = {"status": "checked", "mode": draft.mode, "source_verified": True, "parts": len(draft.parts),
              "edit_duration_ms": draft.duration_ms, "audio": draft.audio and info.audio_codec is not None,
              "captions": bool(draft.captions), "new_text_calls": 0, "initial_review": draft.review}
    if check:
        return report
    print(f"Rendering {len(draft.parts)} ranges locally with FFmpeg…", file=sys.stderr, flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".livecut-") as parent:
        sandbox = Path(parent)
        movie = sandbox / "cut.mp4"
        result = export_composed_clip(
            video, movie, draft.parts, ffprobe_path=probe, ffmpeg_path=ffmpeg,
            include_audio=draft.audio, timeout_seconds=max(300, draft.duration_ms / 1000 * 3),
        )
        if draft.captions:
            (sandbox / "cut.srt").write_bytes(draft.captions.encode("utf8"))
        check_video(video, stamp)
        if not draft_path.is_file() or file_stamp(draft_path) != draft_stamp:
            raise SegmentationError("DRAFT_CHANGED", "The draft changed during export. Save and retry")
        publish_files(out, [movie, sandbox / "cut.srt"] if draft.captions else [movie])
    return {**report, "status": "rendered", "output_directory": str(out), "duration_ms": result.duration_ms}


def command(args) -> dict:
    try:
        return render(args.video.expanduser(), args.draft.expanduser(), args.out.expanduser().absolute(), check=args.check)
    except (SegmentationError, MediaError) as exc:
        return {"status": "error", "error_code": exc.code, "message": str(exc)}
    except (OSError, ValueError, RecursionError):
        return {"status": "error", "error_code": "RENDER_DRAFT_ERROR",
                "message": "Check local files, FFmpeg, free space and the output directory"}
