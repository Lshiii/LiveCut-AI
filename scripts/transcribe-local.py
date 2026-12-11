"""Create a UTF-8 Workbench SRT from a local MP4 with whisper.cpp or Docker."""

import argparse
import csv
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from collections.abc import Callable
from contextlib import contextmanager
from decimal import ROUND_CEILING, Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

MAX_DURATION_MS = 150 * 60 * 1000
MAX_SRT_BYTES = 1024 * 1024
MAX_CUES = 10_000
MAX_CUE_UNITS = 2_000
SAMPLE_RATE = 16_000
CHUNK_SECONDS = 15 * 60
# Whisper emits 10-ms timestamps. Allow rounding up to two ticks at the end only.
END_TOLERANCE_MS = 20
TIMESTAMP = r"([0-9]{2,4}):([0-5][0-9]):([0-5][0-9])[,\.]([0-9]{3})"
TIMING_LINE = re.compile(rf"{TIMESTAMP} *--> *{TIMESTAMP}")
UNSUPPORTED_CHARACTERS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\ufeff]")
DOCKERFILE = "infra/docker-local-asr.Dockerfile"
LOCAL_DOCKER = re.compile(r"unix:///[^\r\n\x00]+|npipe:(?://|////)\./pipe/[^/\\\r\n\x00]+", re.I)
DEFAULT_MODEL_URL = ("https://huggingface.co/ggerganov/whisper.cpp/resolve/"
                     "0b364b566045a405be7225ee1e415a073e04da77/ggml-base.bin")
DEFAULT_MODEL_BYTES = 147_951_465
DEFAULT_MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"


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


def subtitle_cues(raw: bytes, duration_ms: int, *, allow_empty: bool = False) -> list[tuple[int, int, str]]:
    if len(raw) > MAX_SRT_BYTES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 1 MiB.")
    try:
        data = raw.decode("utf-8-sig").replace("\r\n", "\n")
    except UnicodeDecodeError as error:
        raise TranscriptionError("The transcription tool did not produce UTF-8 subtitles.") from error
    if UNSUPPORTED_CHARACTERS.search(data):
        raise TranscriptionError("The generated subtitles contain unsupported control characters.")

    blocks = re.split(r"\n(?:[^\S\n]*\n)+", data.strip()) if data.strip() else []
    if not blocks and not allow_empty:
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
        cues.append((start, end, text))
        previous_end = end
    return cues


def render_srt(cues: list[tuple[int, int, str]]) -> bytes:
    if not cues:
        raise TranscriptionError("No subtitle cues were generated. Check the audio, language and model.")
    if len(cues) > MAX_CUES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 10,000 cues.")
    encoded = "\n".join(f"{number}\n{timestamp(start)} --> {timestamp(end)}\n{text}\n"
                        for number, (start, end, text) in enumerate(cues, 1)).encode("utf-8")
    if len(encoded) > MAX_SRT_BYTES:
        raise TranscriptionError("The generated subtitles exceed the Workbench limit of 1 MiB.")
    return encoded


def checked_srt(raw: bytes, duration_ms: int) -> tuple[bytes, int]:
    cues = subtitle_cues(raw, duration_ms)
    return render_srt(cues), len(cues)


def publish_file(temporary: Path, output: Path) -> None:
    if os.name == "nt":
        temporary.rename(output)
    else:
        # A same-directory hard link publishes a complete file without replacing another writer's output.
        os.link(temporary, output)


def publish_new(output: Path, payload: bytes) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".livecut-srt-", dir=output.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        publish_file(temporary, output)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_srt(output: Path, payload: bytes) -> None:
    try:
        publish_new(output, payload)
    except FileExistsError as error:
        raise TranscriptionError("The output SRT already exists. Choose a new --output path.") from error
    except OSError as error:
        raise TranscriptionError("Could not save the SRT safely. Choose a writable local output folder.") from error


def source_identity(path: Path) -> tuple[int, int, int, int]:
    state = path.stat()
    return state.st_dev, state.st_ino, state.st_size, state.st_mtime_ns


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def whisper_subtitles(whisper: str, model: Path, wav: Path, srt_base: Path, language: str, *, seconds: int) -> bytes:
    target = srt_base.with_suffix(".srt")
    target.unlink(missing_ok=True)
    run_tool([whisper, "--model", str(model), "--file", str(wav), "--language", language,
              "--no-gpu", "--no-prints", "--output-srt", "--output-file", str(srt_base)],
             step="Local speech recognition", seconds=seconds)
    try:
        with target.open("rb") as stream:
            return stream.read(MAX_SRT_BYTES + 1)
    except FileNotFoundError as error:
        raise TranscriptionError("Whisper did not create an SRT. Check the local model and whisper-cli version.") from error


def read_checkpoint(entry: Path, limit: int) -> bytes:
    if entry.is_symlink() or not entry.is_file():
        raise TranscriptionError("The subtitle checkpoint is invalid. Choose a new --output path.")
    with entry.open("rb") as stream:
        return stream.read(limit + 1)


@contextmanager
def checkpoint_lock(checkpoint: Path):
    checkpoint.mkdir(mode=0o700, exist_ok=True)
    lock = checkpoint / ".lock"
    if checkpoint.is_symlink() or not checkpoint.is_dir() or lock.is_symlink():
        raise TranscriptionError("The subtitle checkpoint is invalid. Choose a new --output path.")
    with lock.open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise TranscriptionError("Another transcription is using this checkpoint. Wait or choose a new --output path.") from error
        yield


def resume_subtitles(checkpoint: Path, source: Path, model: Path, whisper: str, wav: Path, language: str,
                     duration: int, verify_inputs: Callable[[], None]) -> tuple[bytes, int]:
    directory = wav.parent
    span = CHUNK_SECONDS * SAMPLE_RATE
    cues = []
    with wave.open(str(wav), "rb") as audio:
        frames = min(audio.getnframes(), duration * (SAMPLE_RATE // 1000))
        signature = (json.dumps({
            "version": 1, "source": digest(source), "audio": digest(wav), "model": digest(model),
            "whisper": digest(Path(whisper)), "language": language,
            "chunk_seconds": CHUNK_SECONDS, "duration_ms": duration,
        }, sort_keys=True) + "\n").encode()
        verify_inputs()
        manifest = checkpoint / "input.json"
        try:
            publish_new(manifest, signature)
        except FileExistsError:
            if read_checkpoint(manifest, len(signature)) != signature:
                raise TranscriptionError("The subtitle checkpoint belongs to a different input or model configuration. "
                                         "Choose a new --output path.")

        count = (frames + span - 1) // span
        for index, start in enumerate(range(0, frames, span), 1):
            entry = checkpoint / f"chunk-{index:02d}.srt"
            end = min(start + span, frames)
            offset = start * 1000 // SAMPLE_RATE
            limit = (end * 1000 + SAMPLE_RATE - 1) // SAMPLE_RATE - offset
            if os.path.lexists(entry):
                raw = read_checkpoint(entry, MAX_SRT_BYTES)
                local_cues = subtitle_cues(raw, limit, allow_empty=True)
                print(f"Chunk {index}/{count}: reused.", flush=True)
            else:
                print(f"Chunk {index}/{count}: transcribing from {timestamp(offset)}…", flush=True)
                audio.setpos(start)
                clip = directory / "chunk.wav"
                with wave.open(str(clip), "wb") as chunk:
                    chunk.setnchannels(1)
                    chunk.setsampwidth(2)
                    chunk.setframerate(SAMPLE_RATE)
                    chunk.writeframes(audio.readframes(end - start))
                try:
                    raw = whisper_subtitles(whisper, model, clip, directory / "subtitles", language, seconds=1800)
                    local_cues = subtitle_cues(raw, limit, allow_empty=True)
                except TranscriptionError as error:
                    raise TranscriptionError(f"Chunk {index}/{count}: {error} Rerun the same command to resume.") from error
                verify_inputs()
                publish_new(entry, raw)
            cues.extend((offset + left, offset + right, text) for left, right, text in local_cues)
    return render_srt(cues), len(cues)


def clear_checkpoint(checkpoint: Path) -> None:
    # Only remove files owned by this command; leave any unrelated files alone.
    try:
        for path in checkpoint.iterdir():
            if path.name in {"input.json", ".lock"} or re.fullmatch(r"chunk-[0-9]{2,}\.srt", path.name):
                path.unlink(missing_ok=True)
        checkpoint.rmdir()
    except OSError:
        print("Saved the final SRT. The checkpoint directory could not be removed.", file=sys.stderr)


def transcription_paths(args: argparse.Namespace) -> tuple[Path, Path]:
    source = args.video.expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() != ".mp4":
        raise TranscriptionError("Choose an existing local MP4 file.")
    output = args.output.expanduser().absolute() if args.output else source.with_suffix(".srt")
    if output.suffix.lower() != ".srt" or not output.parent.is_dir():
        raise TranscriptionError("Choose an .srt output path in an existing local folder.")
    if os.path.lexists(output):
        raise TranscriptionError("The output SRT already exists. Choose a new --output path.")
    return source, output


def local_model_path(path: Path) -> Path:
    model = path.expanduser().resolve(strict=True)
    if not model.is_file():
        raise TranscriptionError("Choose an existing local whisper.cpp model file.")
    return model


def transcribe(args: argparse.Namespace) -> None:
    source, output = transcription_paths(args)
    model = local_model_path(args.model)
    ffprobe, ffmpeg, whisper = (executable(tool) for tool in (args.ffprobe, args.ffmpeg, args.whisper))
    identity = source_identity(source)
    model_identity = source_identity(model)

    def verify_inputs():
        if source_identity(source) != identity or source_identity(model) != model_identity:
            raise TranscriptionError("The source video or model changed during transcription. Run again with the current files.")

    duration = probe_duration(ffprobe, source)
    with tempfile.TemporaryDirectory(prefix="livecut-transcription-") as directory:
        wav = Path(directory) / "audio.wav"
        print("Extracting the first audio track…", flush=True)
        run_tool([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-f", "mov", "-protocol_whitelist", "file", "-enable_drefs", "0",
                  "-copyts", "-start_at_zero", "-i", str(source), "-map", "0:a:0", "-vn", "-sn", "-dn",
                  "-af", "aresample=16000:async=1:first_pts=0", "-t", f"{Decimal(duration) / 1000:.3f}",
                  "-c:a", "pcm_s16le", "-ac", "1", "-ar", "16000", str(wav)],
                 step="Audio extraction", seconds=600)
        try:
            with wave.open(str(wav), "rb") as audio:
                if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, SAMPLE_RATE) or not audio.getnframes():
                    raise wave.Error
        except (OSError, EOFError, wave.Error) as error:
            raise TranscriptionError("The first audio track did not produce readable 16 kHz mono audio.") from error
        if getattr(args, "resume", False):
            print("Checking the files for resumable transcription…", flush=True)
            checkpoint = output.with_name(output.name + ".livecut-chunks")
            with checkpoint_lock(checkpoint):
                if os.path.lexists(output):
                    raise TranscriptionError("The output SRT already exists. Choose a new --output path.")
                payload, count = resume_subtitles(checkpoint, source, model, whisper, wav, args.language, duration, verify_inputs)
                verify_inputs()
                save_srt(output, payload)
            clear_checkpoint(checkpoint)
        else:
            print("Transcribing locally with whisper.cpp…", flush=True)
            raw = whisper_subtitles(whisper, model, wav, Path(directory) / "subtitles", args.language, seconds=3 * 60 * 60)
            payload, count = checked_srt(raw, duration)
            verify_inputs()
            save_srt(output, payload)
    print(f"Saved {count} subtitle cues to {output}")
    print("Select the original MP4 and this SRT under 已有字幕 (Existing subtitles) in LiveCut AI.")


def docker_mount(source: Path, target: str, *, readonly: bool = False) -> str:
    if any(character in str(source) for character in "\r\n\x00"):
        raise TranscriptionError("Choose a Docker bind path without newline characters.")
    fields = ["type=bind", f"source={source}", f"target={target}"]
    if readonly:
        fields.append("readonly")
    line = io.StringIO()
    csv.writer(line).writerow(fields)
    return line.getvalue().removesuffix("\r\n")


class ModelDownloadRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise TranscriptionError("The Whisper model download attempted to leave HTTPS.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def verified_cached_model(target: Path) -> bool:
    if not os.path.lexists(target):
        return False
    if (target.is_symlink() or not target.is_file() or target.stat().st_size != DEFAULT_MODEL_BYTES
            or digest(target) != DEFAULT_MODEL_SHA256):
        raise TranscriptionError("The cached Whisper model failed verification. "
                                 "Choose another --model-cache directory or supply a verified file with --model.")
    return True


def download_whisper_model(directory: Path) -> Path:
    directory = directory.expanduser().resolve()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"ggml-base-{DEFAULT_MODEL_SHA256[:12]}.bin"
    if verified_cached_model(target):
        print("Using the verified cached Whisper model.", flush=True)
        return target
    print("Downloading the pinned multilingual Whisper model (about 142 MiB)…", flush=True)
    temporary = None
    try:
        opener = urllib.request.build_opener(ModelDownloadRedirects())
        request = urllib.request.Request(DEFAULT_MODEL_URL, headers={"User-Agent": "LiveCut-AI/local-asr"})
        limit = time.monotonic() + 300
        with tempfile.NamedTemporaryFile(prefix=".whisper-", suffix=".part", dir=directory, delete=False) as stream:
            temporary = Path(stream.name)
            received, hashed = 0, hashlib.sha256()
            with opener.open(request, timeout=25) as response:
                while received <= DEFAULT_MODEL_BYTES:
                    if time.monotonic() >= limit:
                        raise TranscriptionError("The Whisper model download timed out. Try again.")
                    chunk = response.read1(min(1024 * 1024, DEFAULT_MODEL_BYTES - received + 1))
                    if not chunk:
                        break
                    received += len(chunk)
                    hashed.update(chunk)
                    stream.write(chunk)
            if received != DEFAULT_MODEL_BYTES or hashed.hexdigest() != DEFAULT_MODEL_SHA256:
                raise TranscriptionError("The downloaded Whisper model did not match its expected size and SHA-256.")
            stream.flush()
            os.fsync(stream.fileno())
        try:
            publish_file(temporary, target)
        except FileExistsError:
            if not verified_cached_model(target):
                raise TranscriptionError("The Whisper model cache changed during download. Try again.") from None
        return target
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError):
        raise TranscriptionError("Could not complete the Whisper model download. Try again or supply --model.") from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def transcribe_with_docker(args: argparse.Namespace) -> int:
    source, output = transcription_paths(args)
    model = local_model_path(args.model) if args.model is not None else None
    root = Path(__file__).resolve().parents[1]
    recipe = root / DOCKERFILE
    inputs = (recipe, recipe.with_suffix(recipe.suffix + ".dockerignore"), root / "infra/build-whisper.sh", Path(__file__).resolve())
    if not all(path.is_file() for path in inputs):
        raise TranscriptionError("Use the current Workbench ZIP or a full checkout for Docker transcription.")
    endpoint = os.environ.get("DOCKER_HOST")
    if not endpoint or os.environ.get("DOCKER_CONTEXT"):
        endpoint = run_tool(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                            step="Docker context inspection", seconds=12, capture=True).decode().strip()
    if not LOCAL_DOCKER.fullmatch(endpoint):
        raise TranscriptionError("Select a local Docker context using a Unix socket or Windows named pipe.")
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"DOCKER_HOST", "DOCKER_CONTEXT", "BUILDX_BUILDER"}}
    docker = ["docker", "--host", endpoint]

    def inspect(*arguments: str) -> subprocess.CompletedProcess:
        return subprocess.run([*docker, *arguments], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", env=env, timeout=12)

    info = inspect("info", "--format", "{{.OSType}} {{json .SecurityOptions}}")
    if info.returncode or not info.stdout.startswith("linux "):
        raise TranscriptionError("Start your local Docker engine in Linux container mode and try again.")
    security = json.loads(info.stdout.removeprefix("linux "))
    if model is None:
        cache = args.model_cache or Path.home() / ".cache" / "livecut-ai" / "whisper"
        model = download_whisper_model(cache)
    mounts = [
        docker_mount(source, "/input/source.mp4", readonly=True),
        docker_mount(model, "/input/model.bin", readonly=True),
        docker_mount(output.parent.resolve(strict=True), "/output"),
    ]
    fingerprint = hashlib.sha256()
    for path in inputs:
        fingerprint.update(bytes.fromhex(digest(path)))
    tag = "livecut-local-asr:" + fingerprint.hexdigest()[:24]
    image = inspect("image", "inspect", "--format", "{{.Id}}", tag)
    if image.returncode:
        print("Building the local Whisper image. The first build needs internet access.", flush=True)
        built = subprocess.run([*docker, "build", "-f", DOCKERFILE, "-t", tag, "."],
                               cwd=root, env={**env, "DOCKER_BUILDKIT": "1"})
        if built.returncode:
            raise TranscriptionError("Docker could not build the local Whisper image.")
        image = inspect("image", "inspect", "--format", "{{.Id}}", tag)
    image_id = image.stdout.strip()
    if image.returncode or not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise TranscriptionError("Could not identify the local Whisper image.")

    command = [*docker, "run", "--rm", "--init", "--pull=never", "--network", "none",
               "--read-only", "--tmpfs", "/tmp:rw,size=384m",
               "--cap-drop", "ALL", "--security-opt", "no-new-privileges"]
    if os.name == "posix" and not any("name=rootless" in option for option in security or []):
        command += ["--user", f"{os.getuid()}:{os.getgid()}"]
    for mount in mounts:
        command += ["--mount", mount]
    command += [image_id, "/input/source.mp4", "--model", "/input/model.bin",
                "--output", f"/output/{output.name}", "--language", args.language]
    if args.resume:
        command.append("--resume")
    print(f"Writing subtitles to {output}.", flush=True)
    return subprocess.run(command, env=env).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path, metavar="INPUT.mp4", help="Original local MP4 with a speech track")
    models = parser.add_mutually_exclusive_group(required=True)
    models.add_argument("--model", type=Path, help="Local whisper.cpp model file (GGML .bin)")
    models.add_argument("--download-model", action="store_true", help="Download and cache the verified multilingual model")
    parser.add_argument("--model-cache", type=Path, help="Cache folder for --download-model (default ~/.cache/livecut-ai/whisper)")
    parser.add_argument("--docker", action="store_true", help="Use Docker for Whisper, FFmpeg and ffprobe")
    parser.add_argument("--whisper", help="Native whisper-cli path if it is not on PATH")
    parser.add_argument("--ffmpeg", help="Native ffmpeg path if it is not on PATH")
    parser.add_argument("--ffprobe", help="Native ffprobe path if it is not on PATH")
    parser.add_argument("--language", default="auto", help="Whisper language code, for example auto, zh or en")
    parser.add_argument("--resume", action="store_true", help="Save completed 15-minute chunks and reuse them on retry")
    parser.add_argument("--output", type=Path, help="New .srt path (defaults beside the original MP4)")
    args = parser.parse_args()
    if re.fullmatch(r"[a-z]{2,3}|auto", args.language) is None:
        parser.error("--language must be auto or a lowercase Whisper language code such as zh or en")
    if args.download_model and not args.docker:
        parser.error("--download-model requires --docker")
    if args.model_cache is not None and not args.download_model:
        parser.error("--model-cache requires --download-model")
    if args.docker and any(value is not None for value in (args.whisper, args.ffmpeg, args.ffprobe)):
        parser.error("--docker supplies its own tools; omit --whisper, --ffmpeg and --ffprobe")
    args.whisper = args.whisper if args.whisper is not None else "whisper-cli"
    args.ffmpeg = args.ffmpeg if args.ffmpeg is not None else "ffmpeg"
    args.ffprobe = args.ffprobe if args.ffprobe is not None else "ffprobe"
    try:
        if args.docker:
            return transcribe_with_docker(args)
        transcribe(args)
    except TranscriptionError as error:
        print(f"Transcription stopped. {error}", file=sys.stderr)
        return 1
    except subprocess.TimeoutExpired:
        print("Transcription stopped. The local Docker engine did not respond.", file=sys.stderr)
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
