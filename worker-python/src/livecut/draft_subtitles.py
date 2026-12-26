"""Source-timed subtitles for the standalone rough cut and the browser editor."""

import re
from pathlib import Path

from .segmentation import SegmentationError
from .srt_transcript import MAX_SRT_CUES, MAX_SRT_TEXT_BYTES, validate_srt_rows

_CLOCK = r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9])[,.]([0-9]{3})"
_TIMING = re.compile(_CLOCK + r"[ \t]*-->[ \t]*" + _CLOCK)
_BROWSER_TIMING = re.compile(r"(?:[0-9]+[ \t]+)?" + _TIMING.pattern +
                             r"(?:[ \t]+X1:-?[0-9]+[ \t]+X2:-?[0-9]+[ \t]+Y1:-?[0-9]+[ \t]+Y2:-?[0-9]+)?")


def _milliseconds(fields):
    h, m, s, ms = map(int, fields)
    return ((h * 60 + m) * 60 + s) * 1000 + ms


def read_draft_srt(path: Path, duration_ms: int) -> list[dict]:
    """Accept ordered UTF-8 SubRip. No sorting, clipping or implicit text repair."""
    if not path.is_file() or path.suffix.lower() != ".srt":
        raise SegmentationError("SRT_REQUIRED", "Use --subtitles with UTF-8 SRT, or run livecut captions to transcribe locally")
    with path.open("rb") as stream:
        data = stream.read(MAX_SRT_TEXT_BYTES + 1)
    if len(data) > MAX_SRT_TEXT_BYTES:
        raise SegmentationError("SRT_TOO_LARGE", "Subtitles must fit in 1 MiB")
    try:
        text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n").strip()
    except UnicodeDecodeError:
        raise SegmentationError("SRT_ENCODING", "Convert your subtitles to UTF-8") from None
    rows = []
    previous = 0
    for i, start, end, caption in _blocks(text, _TIMING):
        if not previous <= start < end <= duration_ms:
            raise SegmentationError("SRT_TIMING", f"Check the order, overlap and source duration at cue {i}")
        rows.append({"utterance_id": f"srt_u{i:06d}", "source_chunk_id": "uploaded_srt",
                     "text": caption, "start_ms": start, "end_ms": end})
        previous = end
    return validate_srt_rows(rows, duration_ms)


def _blocks(text, timing):
    blocks = re.split(r"\n(?:[ \t]*\n)+", text, maxsplit=MAX_SRT_CUES)
    if not text or len(blocks) > MAX_SRT_CUES:
        raise SegmentationError("SRT_COUNT", "Expected 1 to 10,000 subtitles")
    for i, block in enumerate(blocks, 1):
        lines = block.split("\n")
        if re.fullmatch("[0-9]+", lines[0].strip()):
            lines = lines[1:]
        limit = 100 if timing is _TIMING else 256
        match = timing.fullmatch(lines[0].strip()) if lines and len(lines[0]) <= limit else None
        caption = "\n".join(lines[1:]).strip()
        if (not match or not caption or any("-->" in line and timing.fullmatch(line.strip()) for line in lines[1:])):
            raise SegmentationError("SRT_FORMAT", f"Check the timing, text and blank separator of cue {i}")
        start, end = _milliseconds(match.groups()[:4]), _milliseconds(match.groups()[4:])
        yield i, start, end, caption


def browser_cues(text: str) -> list[dict]:
    """Match localCut.ts. Cue IDs follow file order, including overlapping speakers."""
    if len(text.encode("utf8")) > MAX_SRT_TEXT_BYTES or "\0" in text:
        raise SegmentationError("SRT_FORMAT", "Expected at most 1 MiB of UTF-8 browser captions")
    normalized = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    cues = []
    for i, start, end, caption in _blocks(normalized, _BROWSER_TIMING):
        if not start < end <= 2**53 - 1:
            raise SegmentationError("SRT_TIMING", f"Invalid browser cue {i}")
        cues.append({"id": i, "text": caption, "start_ms": start, "end_ms": end})
    return sorted(cues, key=lambda c: c["start_ms"])


def _stamp(milliseconds: int) -> str:
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{ms:03}"


def render_srt(rows: list[dict]) -> str:
    return "\n".join(
        f"{i}\n{_stamp(row['start_ms'])} --> {_stamp(row['end_ms'])}\n{row['text']}\n"
        for i, row in enumerate(rows, 1)
    )


def draft_edit(rows: list[dict], output: dict, audio: bool) -> tuple[dict, str]:
    """The exact intervals preserve natural pauses. Caption mode also carries the selected cues."""
    intervals, kept, shifted = [], [], []
    cursor = elapsed = 0
    for part in output["parts"]:
        start, end = part["start_ms"], part["end_ms"]
        intervals.append({"start_ms": start, "end_ms": end})
        while cursor < len(rows) and rows[cursor]["start_ms"] < end:
            row = rows[cursor]
            if row["start_ms"] >= start:
                kept.append(cursor + 1)
                shifted.append({"start_ms": elapsed + row["start_ms"] - start,
                                "end_ms": elapsed + row["end_ms"] - start, "text": row["text"]})
            cursor += 1
        elapsed += end - start
    edit = {
        "mode": "manual", "ranges": intervals, "kept": kept,
        "subtitles": {"filename": "source.srt", "text": render_srt(rows)},
        "includeAudio": audio, "showSubtitles": True, "sourceMs": intervals[0]["start_ms"],
    }
    return edit, render_srt(shifted)
