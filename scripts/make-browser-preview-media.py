"""Rebuild the original, silent lesson used by the browser-only preview."""

from __future__ import annotations

import argparse
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_FONT = ROOT / "data/fonts/noto-sans-cjk-sc-2.004/NotoSansCJKsc-Regular.otf"
DEFAULT_VIDEO = ROOT / "frontend/preview/public/sample/lesson.mp4"
WIDTH, HEIGHT, FPS = 960, 540, 24


@dataclass(frozen=True)
class Cue:
    start_ms: int
    end_ms: int
    caption: str
    section: str
    title: str
    detail: str
    cards: tuple[tuple[str, str], tuple[str, str]]
    action: str
    accent: str


CUES = (
    Cue(
        0, 4500, "A fresh cache hit returns immediately.",
        "SERVE CACHE", "Fresh hit", "The cached value is inside\nits freshness window.",
        (("REQUEST", "Get key"), ("CACHE", "Fresh value")),
        "Serve the cached value", "68e4bd",
    ),
    Cue(
        4500, 9000, "A stale hit can return while the cache refreshes.",
        "SERVE AND REFRESH", "Stale hit", "Return the old value.\nSchedule a refresh.",
        (("CACHE", "Stale value"), ("ORIGIN", "Refresh queued")),
        "Reply while refresh starts", "f2bc69",
    ),
    Cue(
        9000, 13500, "A background refresh avoids blocking the request.",
        "UPDATE CACHE", "Background\nrefresh", "Replace the cached value\nafter the origin replies.",
        (("ORIGIN", "Fresh value"), ("CACHE", "Write value")),
        "Update off the request path", "94b9ff",
    ),
    Cue(
        13500, 18500, "Only reuse a stale value if its schema version still matches.",
        "CHECK THE PREMISE", "Version gate", "Staleness is acceptable\nwhen the version matches.",
        (("CACHED SCHEMA", "v7"), ("CURRENT SCHEMA", "v7")),
        "Versions match · allow reuse", "68e4bd",
    ),
    Cue(
        18500, 25000, "If the version changed, fetch a fresh value before replying.",
        "REFETCH ON MISMATCH", "Version changed", "Load the new schema\nand return the fresh value.",
        (("CACHED SCHEMA", "v7"), ("CURRENT SCHEMA", "v8")),
        "Versions differ · fetch first", "ffa396",
    ),
)


def filter_graph(work: Path) -> str:
    filters = []

    def box(x: int, y: int, width: int, height: int, color: str, enabled: str = "1"):
        filters.append(f"drawbox=x={x}:y={y}:w={width}:h={height}:c=0x{color}:t=fill:enable='{enabled}'")

    def text(value: str, x: str | int, y: int, size: int, color: str, enabled: str = "1"):
        file = f"text-{len(filters)}.txt"
        (work / file).write_text(value, encoding="utf-8")
        filters.append(
            f"drawtext=fontfile=font.otf:textfile={file}:expansion=none:"
            f"fontsize={size}:fontcolor=0x{color}:x='{x}':y={y}:line_spacing=7:enable='{enabled}'"
        )

    box(0, 0, WIDTH, 4, "68e4bd")
    text("Caching strategies", 58, 37, 25, "e8eef9")
    text("SYSTEM DESIGN", "w-text_w-58", 44, 14, "9badc7")
    box(58, 80, 844, 1, "293c54")
    box(520, 116, 382, 291, "1c2f48")
    box(521, 117, 380, 289, "111f33")
    box(58, 427, 844, 3, "30435f")
    for cue in CUES[1:]:
        box(58 + round(834 * cue.start_ms / CUES[-1].end_ms), 425, 2, 7, "8da1bb")
    text("●", "58+834*t/25", 421, 13, "68e4bd")
    box(0, 453, WIDTH, HEIGHT - 453, "090e19")

    for cue in CUES:
        start, end = cue.start_ms / 1000, cue.end_ms / 1000
        enabled = f"gte(t,{start})*lt(t,{end})"
        text(cue.section, 58, 125, 16, cue.accent, enabled)
        for index, line in enumerate(cue.title.splitlines()):
            text(line, 58, 164 + index * 58, 49, "f1f4fb", enabled)
        for index, line in enumerate(cue.detail.splitlines()):
            text(line, 60, 307 + index * 34, 24, "aebfd6", enabled)
        for (label, value), y in zip(cue.cards, (138, 232), strict=True):
            box(550, y, 322, 74, "1a2d45", enabled)
            box(550, y, 3, 74, cue.accent, enabled)
            text(label, 566, y + 10, 13, "a3b6cf", enabled)
            text(value, 566, y + 34, 24, "eef3fa", enabled)
        box(550, 351, 322, 1, "2b4261", enabled)
        text(cue.action, 551, 365, 19, cue.accent, enabled)
        text("●", f"840-18*mod(t-{start},1.6)/1.6", 176, 13, cue.accent, enabled)
        text(cue.caption, "(w-text_w)/2", 480, 24, "e9f0fc", enabled)

    return "[0:v]" + ",\n".join(filters) + "[video]\n"


def make_media(ffmpeg: str, font: Path, output: Path) -> None:
    with TemporaryDirectory(prefix="livecut-preview-") as directory:
        work = Path(directory)
        shutil.copyfile(font, work / "font.otf")
        duration = CUES[-1].end_ms / 1000
        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                f"color=c=0x0d1728:s={WIDTH}x{HEIGHT}:r={FPS}:d={duration}",
                "-filter_complex", filter_graph(work), "-map", "[video]",
                "-an", "-codec:v", "libx264", "-preset", "slow", "-crf", "24",
                "-pix_fmt", "yuv420p", "-threads", "1", "-g", str(FPS * 4),
                "-force_key_frames", ",".join(str(cue.start_ms / 1000) for cue in CUES[1:]),
                "-map_metadata", "-1", "-movflags", "+faststart", "lesson.mp4",
            ],
            cwd=work, check=True,
        )
        subprocess.run(
            [
                ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", "2",
                "-i", "lesson.mp4", "-frames:v", "1", "-q:v", "3", "lesson.jpg",
            ],
            cwd=work, check=True,
        )
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(work / "lesson.mp4", output)
        shutil.copyfile(work / "lesson.jpg", output.with_suffix(".jpg"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--font", type=Path, default=DEFAULT_FONT)
    parser.add_argument("--output", type=Path, default=DEFAULT_VIDEO)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args()
    if not args.font.is_file():
        parser.error("Install the pinned caption font with scripts/install-caption-font.py or pass --font.")
    if args.output.suffix.lower() != ".mp4":
        parser.error("--output must be an .mp4 file; the poster uses the same base name.")
    ffmpeg = shutil.which(args.ffmpeg)
    if not ffmpeg:
        parser.error("Install FFmpeg with drawtext and libx264 support, or pass --ffmpeg.")
    make_media(str(Path(ffmpeg).resolve()), args.font.resolve(), args.output.resolve())


if __name__ == "__main__":
    main()
