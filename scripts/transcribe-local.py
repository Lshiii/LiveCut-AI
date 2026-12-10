"""Create a UTF-8 Workbench SRT from a local MP4 using an installed whisper.cpp CLI."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path

MAX_DURATION_MS = 150 * 60 * 1000
MAX_SRT_BYTES = 1024 * 1024
MAX_CUES = 10_000
MAX_CUE_UNITS = 2_000
# Whisper emits 10-ms timestamps. Allow rounding up to two ticks at the end only.
END_TOLERANCE_MS = 20
TIMESTAMP = r"([0-9]{2,4}):([0-5][0-9]):([0-5][0-9])[,\.]([0-9]{3})"
TIMING_LINE = re.compile(rf"{TIMESTAMP} *--> *{TIMESTAMP}")
UNSUPPORTED_CHARACTERS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ufeff]")


class TranscriptionError(Exception):
    """An error message suitable for the terminal."""


def run_tool(arguments: list[str], *, step: str, seconds: int, capture: bool = False) -> bytes:
    try:
        result = subprocess.run(arguments, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE if capture else subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=seconds, check=True)
    except subprocess.TimeoutExpired as error:
        raise TranscriptionError(f"{step} timed out after {seconds} seconds.") from error
    except subprocess.CalledProcessError as error:
        raise TranscriptionError(f"{step} failed (exit {error.returncode}). "
                                 "Check the tool, input file and available disk space.") from error
    except OSError as error:
        raise TranscriptionError(f"Could not launch the tool for {step.lower()}.") from error
    return result.stdout


def executable(value: str) -> str:
    argument = os.path.expanduser(value)
    found = shutil.which(argument)
    if found is None:
        raise TranscriptionError("A required tool is missing. Install ffmpeg, ffprobe and whisper-cli, "
                                 "or pass their executable paths.")
    resolved = Path(found).resolve()
    if os.name == "nt" and resolved.suffix.lower() not in {".exe", ".com"}:
        raise TranscriptionError("On Windows, supply the executable file for each tool.")
    return str(resolved)


def probe_duration(ffprobe: str, source: Path) -> int:
    info = run_tool([ffprobe, "-v", "error", "-f", "mov", "-protocol_whitelist", "file", "-enable_drefs", "0",
                     "-show_entries", "format=duration:stream=codec_type:stream_disposition=attached_pic",
                     "-of", "json", str(source)], step="Media inspection", seconds=30, capture=True)
    try:
        media = json.loads(info)
        streams = media["streams"]
        duration = Decimal(str(media["format"]["duration"]))
        if not duration.is_finite() or duration <= 0:
            raise ValueError
        video = any(stream["codec_type"] == "video" and not stream.get("disposition", {}).get("attached_pic", 0)
                    for stream in streams)
        audio = any(stream["codec_type"] == "audio" for stream in streams)
    except (KeyError, TypeError, ValueError, InvalidOperation, RecursionError) as error:
        raise TranscriptionError("Could not read a valid MP4 timeline and duration.") from error
    if not video or not audio:
        raise TranscriptionError("Choose an MP4 with a video track and an audio track to transcribe.")
    if duration > MAX_DURATION_MS // 1000:
        raise TranscriptionError("The video exceeds the 150-minute limit for this command.")
    return int((duration * 1000).to_integral_value(rounding=ROUND_CEILING))


def timestamp_ms(fields: tuple[str, ...]) -> int:
    hours, minutes, seconds, millis = map(int, fields)
    return (hours * 3600 + minutes * 60 + seconds) * 1000 + millis


def timestamp(ms: int) -> str:
    whole_seconds, millis = divmod(ms, 1000)
    minutes, second = divmod(whole_seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d},{millis:03d}"


def checked_srt(raw: bytes, duration_ms: int) -> tuple[bytes, int]:
    if len(raw) > MAX_SRT_BYTES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 1 MiB.")
    try:
        data = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        raise TranscriptionError("The transcription tool did not produce UTF-8 subtitles.") from error
    if UNSUPPORTED_CHARACTERS.search(data):
        raise TranscriptionError("The generated subtitles contain unsupported control characters.")

    blocks = re.split(r"\n(?:[^\S\n]*\n)+", data.strip()) if data.strip() else []
    if not blocks:
        raise TranscriptionError("No subtitle cues were generated. Check the audio, language and model.")
    if len(blocks) > MAX_CUES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 10,000 cues.")
    cues = []
    previous_end = 0
    for number, block in enumerate(blocks, 1):
        counter, _, rest = block.partition("\n")
        clock, _, text = rest.partition("\n")
        match = TIMING_LINE.fullmatch(clock.strip())
        if not re.fullmatch(r"[0-9]+", counter.strip()) or match is None:
            raise TranscriptionError(f"Generated subtitle cue {number} has an invalid timestamp.")
        start = timestamp_ms(match.groups()[:4])
        end = timestamp_ms(match.groups()[4:])
        if end > duration_ms + END_TOLERANCE_MS or start >= duration_ms:
            raise TranscriptionError(f"Generated subtitle cue {number} falls outside the original video.")
        end = min(end, duration_ms)
        if start < previous_end or end <= start:
            raise TranscriptionError(f"Generated subtitle cue {number} overlaps or has no playback range.")
        text = text.strip()
        if not text or len(text.encode("utf-16-le")) // 2 > MAX_CUE_UNITS:
            raise TranscriptionError(f"Generated subtitle cue {number} has no text or exceeds 2,000 characters.")
        if any(TIMING_LINE.fullmatch(line.strip()) for line in text.split("\n")):
            raise TranscriptionError(f"Generated subtitle cue {number} is missing a separator.")
        cues.append(f"{number}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n")
        previous_end = end

    encoded = "\n".join(cues).encode("utf-8")
    if len(encoded) > MAX_SRT_BYTES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 1 MiB.")
    return encoded, len(cues)


def save_srt(output: Path, payload: bytes) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".livecut-srt-", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            temporary.rename(output)
        else:
            # A same-directory hard link publishes a complete file without replacing another writer's output.
            os.link(temporary, output)
    except FileExistsError as error:
        raise TranscriptionError("The output SRT already exists. Choose a new --output path.") from error
    except OSError as error:
        raise TranscriptionError("Could not save the SRT safely. Choose a writable local output folder.") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def source_identity(path: Path) -> tuple[int, int, int, int]:
    state = path.stat()
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns


def transcribe(args: argparse.Namespace) -> None:
    source = args.video.expanduser().resolve(strict=True)
    model = args.model.expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".mp4":
        raise TranscriptionError("Choose an existing local MP4 file.")
    if not model.is_file():
        raise TranscriptionError("Choose an existing local whisper.cpp model file.")
    output = args.output.expanduser().absolute() if args.output else source.with_suffix(".srt")
    if output.suffix.lower() != ".srt" or not output.parent.is_dir():
        raise TranscriptionError("Choose an .srt output path in an existing local folder.")
    if os.path.lexists(output):
        raise TranscriptionError("The output SRT already exists. Choose a new --output path.")

    ffprobe, ffmpeg, whisper = (executable(tool) for tool in (args.ffprobe, args.ffmpeg, args.whisper))
    identity = source_identity(source)
    duration = probe_duration(ffprobe, source)
    with tempfile.TemporaryDirectory(prefix="livecut-transcription-") as directory:
        wav = Path(directory) / "audio.wav"
        srt_base = Path(directory) / "subtitles"
        print("Extracting the first audio track…", flush=True)
        run_tool([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", "mov", "-protocol_whitelist", "file", "-enable_drefs", "0",
                  "-copyts", "-start_at_zero", "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn",
                  "-af", "aresample=16000:async=1:first_pts=0", "-t", f"{Decimal(duration) / 1000:.3f}",
                  "-c:a", "pcm_s16le", "-ac", "1", "-ar", "16000", str(wav)],
                 step="Audio extraction", seconds=600)
        try:
            with wave.open(str(wav), "rb") as audio:
                if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 16000) or not audio.getnframes():
                    raise wave.Error
        except (OSError, EOFError, wave.Error) as error:
            raise TranscriptionError("The first audio track did not produce readable 16 kHz mono audio.") from error
        print("Transcribing locally with whisper.cpp…", flush=True)
        run_tool([whisper, "--model", str(model), "--file", str(wav), "--language", args.language,
                  "--no-gpu", "--no-prints", "--output-srt", "--output-file", str(srt_base)],
                 step="Local speech recognition", seconds=3 * 60 * 60)
        try:
            with srt_base.with_suffix(".srt").open("rb") as stream:
                payload, count = checked_srt(stream.read(MAX_SRT_BYTES + 1), duration)
        except FileNotFoundError as error:
            raise TranscriptionError("Whisper did not create an SRT. Check the local model and whisper-cli version.") from error
        if source_identity(source) != identity:
            raise TranscriptionError("The source video changed during transcription. Run again with the current file.")
        save_srt(output, payload)
    print(f"Saved {count} subtitle cues to {output}")
    print("Select the original MP4 and this SRT under 已有字幕 (Existing subtitles) in LiveCut AI.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, metavar="INPUT.mp4", help="Original local MP4 with a speech track")
    parser.add_argument("--model", type=Path, required=True, help="Local whisper.cpp model file (GGML .bin)")
    parser.add_argument("--whisper", default="whisper-cli", help="Path to whisper-cli if it is not on PATH")
    parser.add_argument("--ffmpeg", default="ffmpeg", help="Path to ffmpeg if it is not on PATH")
    parser.add_argument("--ffprobe", default="ffprobe", help="Path to ffprobe if it is not on PATH")
    parser.add_argument("--language", default="auto", help="Whisper language code, for example auto, zh or en")
    parser.add_argument("--output", type=Path, help="New .srt path (defaults beside the original MP4)")
    args = parser.parse_args()
    if re.fullmatch(r"[a-z]{2,3}|auto", args.language) is None:
        parser.error("--language must be auto or a lowercase Whisper language code such as zh or en")
    try:
        transcribe(args)
    except TranscriptionError as error:
        print(f"Transcription stopped. {error}", file=sys.stderr)
        return 1
    except (OSError, ValueError, RuntimeError):
        print("Transcription stopped. Check that the video, model and output folder are accessible.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Transcription cancelled.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
