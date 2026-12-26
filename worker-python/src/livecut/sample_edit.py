"""Make the first cut from the bundled silent lesson, entirely offline."""

import os
import shutil
import sys
import tempfile
from pathlib import Path

from .assistant_cut import review_cues
from .bundled import SAMPLE
from .local_draft import EDITOR, read_source, source_identity, write_draft
from .media import MediaError
from .render_draft import publish_files, render
from .segmentation import SegmentationError


def add_command(sub):
    demo = sub.add_parser("demo", help="Cut the bundled 25-second lesson, offline and without a model",
                          description="Render the silent sample from numbered subtitles. "
                                      "Edit the draft in your browser or try --pick 4-5.")
    demo.add_argument("--pick", action="append", metavar="FIRST[-LAST]",
                      help="Keep these cue IDs (1–5) in order. Repeat for separate clips. Default: --pick 2 --pick 4-5")
    demo.add_argument("--out", type=Path, default=Path("livecut-demo"),
                      help="New directory for original, editable draft, MP4 and SRT (default: livecut-demo)")


def _demo(args) -> dict:
    out = args.out.expanduser().absolute()
    if out.exists() or out.is_symlink():
        raise SegmentationError("OUTPUT_CONFLICT", "Keeping existing files. Choose a new directory with --out")
    probe = os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe")
    if not shutil.which(probe) or not shutil.which(os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg")):
        raise SegmentationError("FFMPEG_REQUIRED", "Install FFmpeg including ffprobe, then run demo again")
    picks = args.pick or ["2", "4-5"]
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".livecut-demo-") as folder:
        stage = Path(folder)
        video, subtitles = stage / "lesson.mp4", stage / "lesson.srt"
        for target in (video, subtitles):
            shutil.copyfile(SAMPLE / target.name, target)
        _, info, rows = read_source(video, subtitles, probe)
        _, parts, _ = review_cues(rows, picks)
        print(f"Silent sample. Keeping cues {', '.join(picks)}. No model calls.", file=sys.stderr, flush=True)
        write_draft(stage, source_identity(video, info), "Keep sample cues " + ", ".join(picks), rows,
                    {"status": "NEEDS_REVIEW", "reason": "Offline example with explicit cue IDs. Check the joins.",
                     "parts": parts}, audio=False)
        draft = stage / "livecut-browser-draft.json"
        result = render(video, draft, stage / "render")
        publish_files(out, [video, subtitles, draft, stage / "render/cut.mp4", stage / "render/cut.srt"])
    print(f"Play {out / 'cut.mp4'} with cut.srt. To edit, drop lesson.mp4 and {draft.name} into {EDITOR}.",
          file=sys.stderr)
    return {**result, "sample": True, "selection": "manual" if args.pick else "preset", "picks": picks,
            "approved": False, "source_duration_ms": info.duration_ms, "output_directory": str(out), "editor": EDITOR}


def command(args) -> dict:
    try:
        return _demo(args)
    except (SegmentationError, MediaError) as exc:
        return {"status": "error", "error_code": exc.code, "message": str(exc)}
    except (OSError, ValueError):
        return {"status": "error", "error_code": "DEMO_ERROR",
                "message": "Check the sample package, output folder, free space and local FFmpeg installation"}
