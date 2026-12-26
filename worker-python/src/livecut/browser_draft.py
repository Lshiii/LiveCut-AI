"""Read the local editor's data format without following any paths inside it."""

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .draft_subtitles import browser_cues, render_srt
from .segmentation import SegmentationError
from .srt_transcript import MAX_SRT_CUES

MAX_BYTES = 16 * 1024 * 1024
MAX_MANUAL = 3000


@dataclass(frozen=True)
class BrowserDraft:
    source: dict
    mode: str
    audio: bool
    parts: list[dict]
    captions: str
    review: str | None

    @property
    def duration_ms(self):
        return sum(p["end_ms"] - p["start_ms"] for p in self.parts)


def _require(valid):
    if not valid:
        raise SegmentationError("INVALID_BROWSER_DRAFT", "Choose a LiveCut browser draft JSON (v1 or v2) for an MP4")


def _unique(entries):
    row = dict(entries)
    _require(len(row) == len(entries))
    return row


def _exact(obj, fields):
    _require(isinstance(obj, dict) and set(obj) == set(fields.split()))


def _integer(value, minimum=0):
    return type(value) is int and minimum <= value <= 2**53 - 1


def _filename(name, suffix):
    return (isinstance(name, str) and name.lower().endswith(suffix)
            and not any(c in "/\\" or unicodedata.category(c) in {"Cc", "Cs"} for c in name))


def _review(data):
    _require(isinstance(data, dict) and data.get("kind") == "livecut-local-cut")
    version = data.get("version")
    _require(type(version) is int and version in {1, 2})
    _exact(data, "kind version source edit" + (" review" if version == 2 else ""))
    if version == 1:
        return None
    review = data["review"]
    _exact(review, "status brief reason")
    _require(review["status"] in ("FOUND", "NEEDS_REVIEW"))
    for field, limit in (("brief", 2000), ("reason", 1000)):
        text = review[field]
        _require(isinstance(text, str) and 0 < len(text) <= limit and text.strip()
                 and "\0" not in text and not re.search("[\ud800-\udfff]", text))
    return review["status"]


def _union(ranges):
    parts = []
    for p in sorted(ranges, key=lambda p: p["start_ms"]):
        if parts and p["start_ms"] <= parts[-1]["end_ms"]:
            parts[-1]["end_ms"] = max(parts[-1]["end_ms"], p["end_ms"])
        else:
            parts.append({"start_ms": p["start_ms"], "end_ms": p["end_ms"]})
    return parts


def _retime(cues, parts):
    """Clip at each cut, including cues spanning multiple retained intervals."""
    shifted, active = [], []
    cursor = elapsed = size = 0
    for p in parts:
        start, end = p["start_ms"], p["end_ms"]
        active = [c for c in active if c["end_ms"] > start]
        while cursor < len(cues) and cues[cursor]["start_ms"] < end:
            if cues[cursor]["end_ms"] > start:
                active.append(cues[cursor])
            cursor += 1
        for c in active:
            size += len(c["text"].encode("utf8")) + 64
            if size > MAX_BYTES:
                raise SegmentationError("SRT_TOO_LARGE", "Overlapping captions exceed the local export budget")
            shifted.append({"start_ms": elapsed + max(start, c["start_ms"]) - start,
                            "end_ms": elapsed + min(end, c["end_ms"]) - start, "text": c["text"]})
        elapsed += end - start
    return render_srt(shifted) + "\n" if shifted else ""


def parse_browser_draft(data) -> BrowserDraft:
    status = _review(data)
    source = data["source"]
    _exact(source, "filename sizeBytes sha256 durationMs")
    duration = source["durationMs"]
    _require(_integer(duration, 1) and _integer(source["sizeBytes"], 1)
             and _filename(source["filename"], ".mp4") and isinstance(source["sha256"], str)
             and re.fullmatch("[0-9a-f]{64}", source["sha256"]))
    edit = data["edit"]
    _exact(edit, "mode ranges kept subtitles includeAudio showSubtitles sourceMs")
    mode, ranges, kept = edit["mode"], edit["ranges"], edit["kept"]
    _require(mode in ("manual", "subtitles") and _integer(edit["sourceMs"]) and edit["sourceMs"] <= duration
             and type(edit["includeAudio"]) is bool and type(edit["showSubtitles"]) is bool
             and isinstance(ranges, list) and len(ranges) <= MAX_MANUAL
             and isinstance(kept, list) and len(kept) <= MAX_SRT_CUES)
    for part in ranges:
        _exact(part, "start_ms end_ms")
        _require(_integer(part["start_ms"]) and _integer(part["end_ms"], 1)
                 and part["start_ms"] < part["end_ms"] <= duration)

    cues = []
    attachment = edit["subtitles"]
    if attachment is not None:
        _exact(attachment, "filename text")
        _require(_filename(attachment["filename"], ".srt") and isinstance(attachment["text"], str))
        cues = browser_cues(attachment["text"])
    _require(all(_integer(i, 1) for i in kept) and len(set(kept)) == len(kept))
    ids = set(kept)
    _require(ids <= {cue["id"] for cue in cues if cue["start_ms"] < duration})
    if mode == "subtitles":
        cues = [cue for cue in cues if cue["id"] in ids]
        ranges = [{"start_ms": cue["start_ms"], "end_ms": min(duration, cue["end_ms"])} for cue in cues]
    parts = _union(ranges)
    if not parts:
        raise SegmentationError("EMPTY_EDIT", "No ranges selected in the active editor mode")
    if len(parts) > 12:
        raise SegmentationError("TOO_MANY_PARTS", "This renderer accepts 12 disjoint ranges. Export OTIO for longer timelines")
    return BrowserDraft(source, mode, edit["includeAudio"], parts, _retime(cues, parts), status)


def read_browser_draft(path: Path) -> BrowserDraft:
    if path.suffix.lower() != ".json" or not path.is_file():
        raise SegmentationError("DRAFT_REQUIRED", "Choose the .json downloaded from the local editor")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise SegmentationError("DRAFT_TOO_LARGE", "Draft exceeds 16 MiB")
    try:
        return parse_browser_draft(json.loads(data.decode("utf-8-sig"), object_pairs_hook=_unique))
    except SegmentationError:
        raise
    except (ValueError, RecursionError):
        raise SegmentationError("INVALID_BROWSER_DRAFT", "Cannot read the editor draft as UTF-8 JSON") from None
