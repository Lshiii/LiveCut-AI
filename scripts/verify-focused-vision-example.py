"""Reproduce the published CS50 example's frames and render, using only local inputs."""

import argparse
import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

from livecut.agent_frames import FrameStore, visual_arguments
from livecut.media import MediaError, export_composed_clip
from livecut.segmentation import SegmentationError
from livecut.vision import VisionError

SOURCE_SHA256 = "d3b800666a68563c4918373671642acbf6cd213c8bf0afcba672df4bfbb0e542"
SUBTITLES_SHA256 = "28bfbb9b65d69f4c11fb57e70c211ce6f17b50cf54d3ec472be77c6958994d32"
SOURCE_DURATION_MS = 7_411_625
FOCUS_MS = (5_382_000, 5_391_500)
RETAINED = {"start_ms": 5_382_490, "end_ms": 5_388_700}
FRAME_TIMES_MS = (5_385_000, 5_385_500)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def page_color(jpeg: bytes, expected_channel: int) -> list[int]:
    # This rectangle is within the solid browser page in both 640x360 frames.
    sample = subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-f", "mjpeg", "-i", "pipe:0",
        "-vf", "crop=80:80:90:170,scale=1:1:flags=area,format=rgb24", "-frames:v", "1", "-f", "rawvideo", "pipe:1"],
        input=jpeg, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True, timeout=30).stdout
    if len(sample) != 3 or any(sample[expected_channel] - value < 100
                                for channel, value in enumerate(sample) if channel != expected_channel):
        raise ValueError("The sampled page area did not show the expected dominant color")
    return list(sample)


def verify(source: Path, subtitles: Path, output: Path) -> dict:
    if sha256(source) != SOURCE_SHA256:
        raise ValueError("The source does not match the official 360p MP4 used in the example")
    if sha256(subtitles) != SUBTITLES_SHA256:
        raise ValueError("The subtitles do not match the official English SRT used in the example")
    output.mkdir(parents=True, exist_ok=False)

    store = FrameStore(source, output, SOURCE_SHA256, SOURCE_DURATION_MS)
    expected_positions = {ms: Fraction(ms, 1000) for ms in FRAME_TIMES_MS}
    request = visual_arguments("inspect_frames", {"timestamps_ms": list(FRAME_TIMES_MS)}, SOURCE_DURATION_MS)
    frames = store.inspect("inspect_frames", request, expected_positions=expected_positions)
    evidence = [{**frame, "page_color": color, "rgb": page_color(store.read(frame), channel)}
                for frame, color, channel in zip(frames, ("red", "blue"), (0, 2), strict=True)]

    result = export_composed_clip(source, output / "visual-example.mp4", [RETAINED], timeout_seconds=120)
    if (result.video_codec, result.audio_codec) != ("h264", "aac") or abs(result.duration_ms - 6250) > 42:
        raise ValueError("The rendered excerpt does not match the expected H.264/AAC clip duration")
    subprocess.run(["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(result.path),
        "-map", "0:v:0", "-map", "0:a:0", "-f", "null", "-"],
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True, timeout=60)

    proof = {"mode": "offline_media_verification", "model_requests": 0, "source_sha256": SOURCE_SHA256,
             "source_duration_ms": SOURCE_DURATION_MS, "subtitles_sha256": SUBTITLES_SHA256,
             "focus_ms": FOCUS_MS, "retained_part": RETAINED, "frames": evidence,
             "mp4": {"file": result.path.name, "duration_ms": result.duration_ms, "sha256": sha256(result.path),
                     "video_codec": result.video_codec, "audio_codec": result.audio_codec, "full_decode": "passed"}}
    (output / "proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    return proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Official lecture0-360p.mp4")
    parser.add_argument("--subtitles", type=Path, required=True, help="Official English lecture0.srt")
    parser.add_argument("--output", type=Path, required=True, help="New directory for frames, MP4 and proof.json")
    options = parser.parse_args()
    try:
        verify(options.source, options.subtitles, options.output)
    except (OSError, ValueError, MediaError, SegmentationError, VisionError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Verification failed: {error}\n")
    print(f"Verified source frames and MP4. Report: {options.output / 'proof.json'}")


if __name__ == "__main__":
    main()
