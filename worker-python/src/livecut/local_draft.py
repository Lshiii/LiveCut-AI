"""Shared local source checks and file format for assistant and provider drafts."""

import hashlib
import os
import stat
import tempfile
import unicodedata
from pathlib import Path

from .draft_subtitles import draft_edit, read_draft_srt, render_srt
from .media import _require_aligned_timeline, probe_media
from .segmentation import SegmentationError, _json
from .srt_transcript import MAX_SRT_TEXT_BYTES

EDITOR = "https://lshiii.github.io/LiveCut-AI/local.html"
STAGING = ".livecut-local-"


def private_entry(path: Path) -> bool:
    """Writable run files must not alias unrelated files or Windows junctions."""
    entry = path.lstat()
    return (not getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and (stat.S_ISDIR(entry.st_mode) or (stat.S_ISREG(entry.st_mode) and entry.st_nlink == 1)))


def video_id(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stamp(path: Path):
    data = path.stat()
    return data.st_dev, data.st_ino, data.st_size, data.st_mtime_ns


def check_video(video: Path, original) -> None:
    if stamp(video) != original:
        raise SegmentationError("SOURCE_CHANGED", "The input video changed. Restore the original before resuming")


def probe_video(video: Path, probe: str):
    if (video.suffix.lower() != ".mp4" or "\\" in video.name
            or any(unicodedata.category(c) in {"Cc", "Cs"} for c in video.name)):
        raise SegmentationError("INVALID_INPUT", "Use a browser-compatible MP4 filename")
    original = stamp(video) if video.is_file() else None
    info = probe_media(video, ffprobe_path=probe)
    _require_aligned_timeline(info)
    return original, info


def read_source(video: Path, subtitles: Path | None, probe: str):
    original, info = probe_video(video, probe)
    items = read_draft_srt(subtitles.expanduser() if subtitles else video.with_suffix(".srt"), info.duration_ms)
    if len(render_srt(items).encode("utf-8")) > MAX_SRT_TEXT_BYTES:
        raise SegmentationError("SRT_TOO_LARGE", "Numbered browser subtitles must fit in 1 MiB")
    return original, info, items


def source_identity(video: Path, info) -> dict:
    return {"durationMs": info.duration_ms, "sizeBytes": info.size_bytes,
            "filename": video.name, "sha256": video_id(info.path)}


def _write_once(path: Path, text: str):
    data = text.encode("utf-8")
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=STAGING, suffix=".tmp", delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish only complete files. Both operations fail if a user edit won the race.
        if os.name == "nt":
            os.rename(temp, path)
        else:
            os.link(temp, path)
    except FileExistsError:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != len(data) or path.read_bytes() != data:
            raise SegmentationError("OUTPUT_CONFLICT", f"Keeping the existing {path.name}. Move it and rerun") from None
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def write_draft(out: Path, source: dict, instruction: str, items: list[dict], output: dict, audio: bool) -> list[dict]:
    edit, srt = draft_edit(items, output, audio)
    draft = {"kind": "livecut-local-cut", "version": 2, "source": source, "edit": edit,
             "review": {"status": output["status"], "brief": instruction, "reason": output["reason"]}}
    _write_once(out / "livecut-browser-draft.json", _json(draft) + "\n")
    _write_once(out / "draft.srt", srt)
    return edit["ranges"]
