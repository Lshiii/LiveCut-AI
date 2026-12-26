"""Local transcript tools, optional cue frames and explicit assembly for an existing assistant.

No model client, credential lookup or server state. The only editable inputs are
a brief and inclusive cue IDs. All timeline coordinates come from the SRT.
"""

import hashlib
import os
import re
import tempfile
import unicodedata
from fractions import Fraction
from pathlib import Path

from .agent_frames import FrameStore, actual_position
from .intent_retrieval import _chunks, retrieve
from .local_draft import EDITOR, check_video, read_source, source_identity, write_draft
from .media import MediaError
from .rough_cut_duration_limit import assistant_edit_limit
from .segmentation import SegmentationError, _json
from .transcript_index import index_segments
from .vision import VisionError

_RANGE = re.compile(r"([1-9][0-9]{0,4})(?:-([1-9][0-9]{0,4}))?")
_PAGE_CHARS = 8000
_PAGE_ROWS = 60


def add_commands(sub):
    inspect = sub.add_parser("inspect", help="Read an offline outline, search for cues or inspect their context")
    assemble = sub.add_parser("assemble", help="Check cue selections and create a local draft without a model")
    for cmd in (inspect, assemble):
        cmd.add_argument("video", type=Path, help="Original H.264 MP4, optionally with AAC")
        cmd.add_argument("--subtitles", type=Path, help="UTF-8 SRT, defaults to the video name with .srt")
    mode = inspect.add_mutually_exclusive_group()
    mode.add_argument("--query", action="append", help="One search term or phrase, repeat up to three times")
    mode.add_argument("--read", metavar="FIRST-LAST", help="Read inclusive cue IDs in order, up to 60 per page")
    mode.add_argument("--frames", type=int, nargs="+", metavar="ID",
                      help="Save one local JPEG per cue, 1–4 ascending IDs. Requires --source-id and --out")
    inspect.add_argument("--source-id", help="Require the same video and subtitles as a previous inspection")
    inspect.add_argument("--out", type=Path, help="New private directory, only for --frames")
    assemble.add_argument("--source-id", required=True, help="source_id from inspect for the same video and subtitles")
    assemble.add_argument("--brief", required=True, help="The user's editing request, saved in the draft")
    assemble.add_argument("--pick", action="append", required=True, metavar="FIRST-LAST",
                          help="One inclusive cue range or single ID, repeat up to 12 times in source order")
    assemble.add_argument("--max-seconds", type=int, help="Optional hard ceiling in addition to a limit in the brief")
    assemble.add_argument("--check", action="store_true", help="Return duration and join context without writing files")
    assemble.add_argument("--out", type=Path, default=Path("livecut-draft"), help="New private output directory")


def _ids(value: str, count: int) -> tuple[int, int]:
    match = _RANGE.fullmatch(value)
    if match:
        first, last = int(match[1]), int(match[2] or match[1])
        if first <= last <= count:
            return first, last
    raise SegmentationError("INVALID_CUE_RANGE", f"Use cue IDs from 1 to {count}, for example 1 or 1-2")


def _cue(row: dict) -> dict:
    # read_draft_srt assigns sequential srt_uNNNNNN identities in validated block order.
    return {"id": int(row["utterance_id"][5:]), "start_ms": row["start_ms"],
            "end_ms": row["end_ms"], "text": row["text"]}


def _page(rows, first, last):
    cues, size = [], 0
    for index in range(first - 1, last):
        cue = _cue(rows[index])
        size += len(cue["text"])
        if size > _PAGE_CHARS or len(cues) >= _PAGE_ROWS:
            return {"cues": cues, "next_read": f"{index + 1}-{last}"}
        cues.append(cue)
    return {"cues": cues, "next_read": None}


def _text(text: str, limit: int):
    return (1 <= len(text.strip()) <= limit and "\0" not in text
            and not any(unicodedata.category(c) == "Cs" for c in text))


def _new_folder(path: Path):
    out = path.expanduser().absolute()
    try:
        out.mkdir(mode=0o700, parents=True, exist_ok=False)
    except FileExistsError:
        raise SegmentationError("OUTPUT_CONFLICT", "Keeping existing files. Choose a new directory with --out") from None
    return out


def _frames(args, rows, source, video, probe):
    ids = args.frames
    if (not args.source_id or not args.out or not 1 <= len(ids) <= 4
            or ids != sorted(set(ids)) or not 1 <= ids[0] <= ids[-1] <= len(rows)):
        raise SegmentationError("INVALID_FRAME_REQUEST", "Provide --source-id, --out and 1–4 ordered, distinct cue IDs")
    if args.out.expanduser().exists() or args.out.expanduser().is_symlink():
        raise SegmentationError("OUTPUT_CONFLICT", "Choose a new --out directory for these frames")
    selected = [rows[i - 1] for i in ids]
    times = [(r["start_ms"] + r["end_ms"]) // 2 for r in selected]
    with tempfile.TemporaryDirectory() as cache:
        store = FrameStore(video, Path(cache), source["sha256"], source["durationMs"],
                           ffmpeg_path=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"), ffprobe_path=probe)
        frames = store.inspect("inspect_frames", {"timestamps_ms": times})
        images = []
        for row, frame in zip(selected, frames, strict=True):
            if not Fraction(row["start_ms"], 1000) <= actual_position(frame) < Fraction(row["end_ms"], 1000):
                raise SegmentationError("FRAME_OUTSIDE_CUE", "No verified midpoint frame in this cue. Try its neighbor")
            images.append(store.read(frame))
    out = _new_folder(args.out)
    result = []
    for cue_id, frame, image in zip(ids, frames, images, strict=True):
        filename = f"cue-{cue_id}.jpg"
        with (out / filename).open("xb") as stream:
            stream.write(image)
        result.append({"id": cue_id, "filename": filename,
                       **{k: v for k, v in frame.items() if k != "frame_id"}})
    return {"status": "frames", "output_directory": str(out), "frames": result}


def _inspect(args, rows):
    if args.read is not None:
        return {"status": "context", **_page(rows, *_ids(args.read, len(rows)))}
    if args.query:
        if len(args.query) > 3 or not all(_text(q, 300) for q in args.query):
            raise SegmentationError("INVALID_QUERY", "Use one to three queries of 1–300 characters")
        # Rank the topics independently so a frequent term cannot monopolize the page.
        index = {"retrieval_mode": "bm25", "chunks": _chunks(rows, 500, 4)}
        matches, visible = [], {}
        for query in args.query:
            hit = retrieve(index, [query], rows, top_k=4, context_before=2, context_after=2,
                           max_visible_chars=_PAGE_CHARS // len(args.query))
            cues = [_cue(row) for row in hit["utterances"]]
            visible.update((cue["id"], cue) for cue in cues)
            matches.append({"query": query, "cues": [cue["id"] for cue in cues],
                            "context_truncated": hit["context_truncated"]})
        return {"status": "search", "matches": matches, "cues": [visible[i] for i in sorted(visible)]}
    if len(rows) <= _PAGE_ROWS and sum(len(row["text"]) for row in rows) <= _PAGE_CHARS:
        return {"status": "context", **_page(rows, 1, len(rows))}
    passages = []
    first = 1
    for section in index_segments(rows):
        last = first + len(section["audio_evidence_utterance_ids"]) - 1
        passages.append({"read": f"{first}-{last}", "start_ms": section["start_ms"],
                         "end_ms": section["end_ms"], "excerpt": section["title"]})
        first = last + 1
    return {"status": "outline", "passages": passages}


def _edge(rows, index, tail=False):
    if not 0 <= index < len(rows):
        return None
    text = rows[index]["text"]
    if len(text) > 120:
        text = "…" + text[-119:] if tail else text[:119] + "…"
    return {"id": index + 1, "text": text}


def review_cues(rows, selections):
    """Map inclusive, non-overlapping cue IDs to original intervals and join context."""
    if not 1 <= len(selections) <= 12:
        raise SegmentationError("PART_LIMIT", "Keep between 1 and 12 selections")
    previous, total, parts, review = 0, 0, [], []
    for pick in selections:
        first, last = _ids(pick, len(rows))
        if first <= previous:
            raise SegmentationError("CUE_ORDER", "Keep non-overlapping selections in source order")
        start, end = rows[first - 1]["start_ms"], rows[last - 1]["end_ms"]
        gap = max((rows[i]["start_ms"] - rows[i - 1]["end_ms"] for i in range(first, last)), default=0)
        review.append({"pick": pick, "start_ms": start, "end_ms": end, "duration_ms": end - start,
                       "longest_uncaptioned_gap_ms": gap, "before": _edge(rows, first - 2, True),
                       "first": _edge(rows, first - 1), "last": _edge(rows, last - 1, True),
                       "after": _edge(rows, last)})
        parts.append({"start_ms": start, "end_ms": end})
        total += end - start
        previous = last
    return total, parts, review


def _assemble(args, rows, source, audio, report):
    brief = args.brief.strip()
    if not _text(brief, 2000) or args.max_seconds is not None and args.max_seconds < 1:
        raise SegmentationError("INVALID_INPUT", "Supply a brief of 1–2,000 characters and a positive duration")
    limit = assistant_edit_limit(brief)
    if args.max_seconds is not None:
        cap = args.max_seconds * 1000
        limit = min(limit, cap) if limit is not None else cap
    total, parts, joins = review_cues(rows, args.pick)
    report.update(edit_duration_ms=total, requested_limit_ms=limit, joins=joins, parts=len(parts),
                  approved=False, selection="NEEDS_REVIEW")
    if limit is not None and total > limit:
        return {**report, "status": "error", "error_code": "DURATION_EXCEEDED", "over_by_ms": total - limit,
                "message": "Shorten the selection by whole cues and recheck the joins"}
    if args.check:
        return {**report, "status": "checked"}
    out = _new_folder(args.out)
    reason = ("助手按字幕选段，需核对上下文和衔接。" if re.search("[\u3400-\u9fff]", brief)
              else "Selected by an assistant from subtitles. Review context and joins.")
    write_draft(out, source, brief, rows, {"status": "NEEDS_REVIEW", "reason": reason, "parts": parts}, audio)
    return {**report, "status": "draft", "editor": EDITOR, "output_directory": str(out)}


def command(args) -> dict:
    try:
        video = args.video.expanduser()
        probe = os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe")
        original, info, rows = read_source(video, args.subtitles, probe)
        source = source_identity(video, info)
        check_video(video, original)
        # Bind to the actual video and normalized cue order, text and timing. A rename or
        # line-ending change is harmless. A changed word or frame requires a fresh review.
        identity = _json(["cue-selection-v1", source["sha256"], info.duration_ms, rows])
        report = {"source_id": hashlib.sha256(identity.encode()).hexdigest(), "duration_ms": info.duration_ms,
                  "subtitle_count": len(rows), "new_text_calls": 0}
        if args.source_id is not None and args.source_id != report["source_id"]:
            raise SegmentationError("SOURCE_MISMATCH", "The video or transcript differs. Inspect the intended pair again")
        if args.command == "inspect":
            if args.frames is not None:
                return {**report, **_frames(args, rows, source, video, probe)}
            if args.out is not None:
                raise SegmentationError("INVALID_INPUT", "Only inspect --frames writes to --out")
            return {**report, **_inspect(args, rows)}
        return _assemble(args, rows, source, info.audio_codec is not None, report)
    except (SegmentationError, MediaError, VisionError) as exc:
        return {"status": "error", "error_code": exc.code, "message": str(exc)}
    except (ValueError, OSError, RecursionError):
        return {"status": "error", "error_code": "LOCAL_DRAFT_ERROR",
                "message": "Check local files, media tools and the output directory"}
