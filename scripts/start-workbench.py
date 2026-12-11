"""Initialize and start the full LiveCut workbench with local Docker Compose."""

import argparse
import getpass
import hashlib
import http.client
import json
import os
import re
import runpy
import secrets
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import warnings
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
ENV_TEMPLATE = ROOT / "infra" / ".env.workbench.example"
COMPOSE_FILE = ROOT / "infra" / "compose.workbench.yml"
DEMO_COMPOSE_FILE = ROOT / "docker-demo.compose.json"
DEMO_SOURCE_FILE = ROOT / "infra" / "compose.demo.yml"
DEMO_PROJECT = "livecut-demo-remote"
DEFAULT_ENV_FILE = ROOT / ".env.workbench"
LOCAL_SECRETS = ("LIVECUT_DB_PASSWORD", "LIVECUT_DB_ROOT_PASSWORD", "LIVECUT_WORKER_API_KEY")
LOOPBACK = "127.0.0.1"
LOCAL_MODEL_SERVICE = "local-model"
LOCAL_MODEL_URL = f"http://{LOOPBACK}:11434/v1"
DEFAULT_GGUF_MODEL_URL = ("https://huggingface.co/bartowski/Qwen_Qwen3-4B-Instruct-2507-GGUF/resolve/"
                          "ae44f08e1392f39c0e474af10c3ff8355c8b6688/Qwen_Qwen3-4B-Instruct-2507-Q4_K_M.gguf")
DEFAULT_GGUF_MODEL_BYTES = 2_497_280_736
DEFAULT_GGUF_MODEL_SHA256 = "2fde00ce69dd4899c70d020845e2638353015bba0fdf161b3eb965f2bca4464e"
DEFAULT_GGUF_MODEL_FILENAME = f"Qwen_Qwen3-4B-Instruct-2507-Q4_K_M-{DEFAULT_GGUF_MODEL_SHA256[:12]}.gguf"
DEFAULT_GGUF_CACHE = Path("~/.cache/livecut-ai/gguf")
DEFAULT_WHISPER_CACHE = Path("~/.cache/livecut-ai/whisper")
LOCAL_WHISPER_CAPABILITY = "/api/job-capabilities/local-whisper"
READINESS_STATES = {"CONFIGURED", "MISSING", "INVALID", "UNKNOWN"}
MAX_RESPONSE_BYTES = 1024 * 1024
MIN_COMPOSE_VERSION = (2, 17, 0)
TEXT_CHECK_TIMEOUT = 30
TEXT_CONFIG_BEGIN = "# BEGIN LiveCut text provider (managed by --configure-text)"
TEXT_CONFIG_END = "# END LiveCut text provider"
TEXT_CONFIG_FIELDS = ("LIVECUT_TEXT_API_STYLE", "LIVECUT_TEXT_BASE_URL", "LIVECUT_TEXT_MODEL", "LIVECUT_TEXT_API_KEY")
TEXT_CHECK_HINTS = {
    "READY": "The running Worker can use its configured text model.",
    "MISSING_CONFIG": "Add the text provider settings to the existing settings file.",
    "INVALID_CONFIG": "Correct the text model, endpoint, and API-style settings.",
    "AUTH_REJECTED": "Check the text provider API key and its model permissions.",
    "NOT_FOUND": "Check the text endpoint and model name.",
    "QUOTA_EXHAUSTED": "Check the text provider account balance and quota.",
    "RATE_LIMITED": "The text provider is rate limiting requests. Wait before another explicit check.",
    "REQUEST_REJECTED": "Check that the configured endpoint supports this text model and API style.",
    "SERVICE_ERROR": "The text provider reported a service error. Check its service status.",
    "TIMEOUT": "The text request timed out. Check the provider connection before another explicit check.",
    "TRANSPORT_ERROR": "Check the running Worker's network access to the text provider.",
    "INVALID_RESPONSE": "The text provider did not return a valid text response. Check its API compatibility.",
}


class LaunchError(Exception):
    """A startup error safe to print without displaying subprocess output."""

    def __init__(self, message: str, code: str | None = None):
        super().__init__(message)
        self.code = code


def initialize(path: Path) -> bool:
    temporary = None
    try:
        if path.is_file():
            return False
        contents = ENV_TEMPLATE.read_text(encoding="utf-8")
        for key in LOCAL_SECRETS:
            contents, count = re.subn(f"^{key}=$", f"{key}={secrets.token_urlsafe(32)}", contents, flags=re.M)
            if count != 1:
                raise LaunchError("The Workbench settings template is missing a unique local credential field.")

        # Write a complete file before claiming its final name. Neither publication operation replaces an existing path.
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".env.workbench-", delete=False) as stream:
            temporary = Path(stream.name)
            if os.name == "posix":
                os.fchmod(stream.fileno(), 0o600)
            stream.write(contents.encode("utf-8"))
        try:
            if os.name == "nt":
                temporary.rename(path)
            else:
                os.link(temporary, path)
        except FileExistsError:
            if path.is_file():
                return False
            raise
    except (OSError, UnicodeError) as error:
        raise LaunchError("Could not initialize the Workbench settings file. Check its path and permissions.") from error
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return True


def probe(command: list[str], message: str, *, code: str | None = None,
          env: dict[str, str] | None = None, timeout: int = 12) -> str:
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout, check=True, env=env)
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(message, code) from error
    return result.stdout.strip()


def prompt_text_settings() -> dict[str, str]:
    print("Choose a text provider:")
    print("  1. DashScope (qwen-plus)")
    print("  2. DeepSeek (deepseek-flash)")
    print("  3. OpenAI-compatible HTTPS endpoint")
    try:
        choice = input("Provider [1/2/3]: ").strip()
        if choice == "1":
            style, base_url, default_model = "dashscope", "", "qwen-plus"
        elif choice == "2":
            style, base_url, default_model = "openai", "https://api.deepseek.com", "deepseek-flash"
        elif choice == "3":
            style, default_model = "openai", ""
            base_url = input("Provider HTTPS base URL: ").strip()
            try:
                endpoint = urlsplit(base_url)
                if (endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None
                        or endpoint.port == 0 or not re.fullmatch(r"[!-~]+", base_url)
                        or any(char in base_url for char in "?#\\")):
                    raise ValueError
            except ValueError as error:
                raise LaunchError("Enter an HTTPS provider URL with a valid port and no credentials, query or fragment.") from error
        else:
            raise LaunchError("Choose provider 1, 2 or 3.")
        prompt = f"Model ID [{default_model}]: " if default_model else "Model ID: "
        model = input(prompt).strip() or default_model
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", model):
            raise LaunchError("Enter a model ID with 1–128 supported characters (letters, digits, underscore, dot, colon or hyphen).")
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            key = getpass.getpass("Text API key (hidden): ")
        if not re.fullmatch(r"[!-~]+", key):
            raise LaunchError("Enter a nonempty API key without spaces or control characters.")
    except (EOFError, getpass.GetPassWarning) as error:
        raise LaunchError("Open an interactive terminal that can hide API key input, then try --configure-text again.") from error
    return dict(zip(TEXT_CONFIG_FIELDS, (style, base_url, model, key)))


def render_text_settings(original: bytes, values: dict[str, str]) -> bytes:
    encoding = "utf-8-sig" if original.startswith(b"\xef\xbb\xbf") else "utf-8"
    text = original.decode(encoding)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines(keepends=True)
    begins = [index for index, line in enumerate(lines) if line.rstrip("\r\n") == TEXT_CONFIG_BEGIN]
    ends = [index for index, line in enumerate(lines) if line.rstrip("\r\n") == TEXT_CONFIG_END]
    block = [TEXT_CONFIG_BEGIN]
    for field, value in values.items():
        # Compose expands dollar signs inside double-quoted dotenv entries.
        quoted = json.dumps(value).replace("$", "$$")
        block.append(f"{field}={quoted}")
    block.append(TEXT_CONFIG_END)
    rendered = newline.join(block) + newline
    if not begins and not ends:
        separator = newline if text and not text.endswith("\n") else ""
        return (text + separator + rendered).encode(encoding)
    if len(begins) == len(ends) == 1 and begins[0] < ends[0]:
        begin, end = begins[0], ends[0]
        fields = [line.partition("=")[0] for line in lines[begin + 1:end]]
        if len(fields) == len(TEXT_CONFIG_FIELDS) and set(fields) == set(TEXT_CONFIG_FIELDS):
            return ("".join(lines[:begin]) + rendered + "".join(lines[end + 1:])).encode(encoding)
    raise LaunchError("The managed text-provider block was edited. Resolve its markers or edit the provider settings manually.")


def configure_text(settings: Path) -> None:
    values = prompt_text_settings()
    initialize(settings)
    target = settings.resolve(strict=True)
    original = target.read_bytes()
    candidate = render_text_settings(original, values)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".env.workbench-", delete=False) as stream:
            temporary = Path(stream.name)
            if os.name == "posix":
                os.fchmod(stream.fileno(), 0o600)
            stream.write(candidate)
        invalid = "Docker Compose could not validate the text configuration. Check that Compose is installed and the settings file is valid."
        rendered = probe(["docker", "compose", "--env-file", str(temporary), "-f", str(COMPOSE_FILE),
                          "config", "--format", "json"], invalid)
        try:
            config = json.loads(rendered)
            environment = config["services"]["worker"]["environment"]
            if not isinstance(environment, dict):
                raise TypeError
        except (KeyError, ValueError, TypeError, RecursionError) as error:
            raise LaunchError(invalid) from error
        # The rendered Compose file escapes dollar signs so it could be loaded again.
        if any(environment.get(field) != value.replace("$", "$$") for field, value in values.items()):
            raise LaunchError("The text settings were overridden by the current terminal or later settings. "
                              "Clear the override and try again.")
        if target.read_bytes() != original or settings.resolve(strict=True) != target:
            raise LaunchError("The settings file changed during validation. Run --configure-text again.")
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    print(f"Text provider saved in {settings}.")
    print("Speech transcription uses a separate setting.")


def is_local_engine(endpoint: str) -> bool:
    return bool(re.fullmatch(r"unix:///[^\r\n\x00]+|npipe:(?://|////)\./pipe/[^/\\\r\n\x00]+",
                             endpoint, flags=re.IGNORECASE))


def preflight_engine(report: dict | None = None) -> None:
    local_required = "Choose a local Docker context using a Unix socket or Windows named pipe."
    if os.environ.get("DOCKER_HOST") and not is_local_engine(os.environ["DOCKER_HOST"]):
        raise LaunchError(local_required, "DOCKER_NON_LOCAL")
    version = probe(["docker", "compose", "version", "--short"], "Docker with Compose is required.",
                    code="COMPOSE_UNAVAILABLE")
    match = re.fullmatch(r"v?([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})(?:[-+][A-Za-z0-9.+-]{1,48})?", version)
    if not match:
        raise LaunchError("Could not identify the Docker Compose version. Use Compose 2.17 or newer.", "COMPOSE_VERSION_UNKNOWN")
    numbers = tuple(map(int, match.groups()))
    if report is not None:
        report["compose_version"] = ".".join(map(str, numbers))
    if numbers < MIN_COMPOSE_VERSION:
        raise LaunchError("Docker Compose is too old. Install Compose 2.17 or newer.", "COMPOSE_TOO_OLD")
    endpoint = probe(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], local_required,
                     code="DOCKER_CONTEXT_UNAVAILABLE")
    if not is_local_engine(endpoint):
        raise LaunchError(local_required, "DOCKER_NON_LOCAL")
    engine_required = "Start the local Docker engine in Linux container mode, then try again."
    engine = probe(["docker", "info", "--format", "{{.OSType}}"], engine_required, code="DOCKER_ENGINE_UNAVAILABLE")
    if report is not None:
        report["docker_engine"] = {"linux": "LINUX", "windows": "WINDOWS"}.get(engine, "UNKNOWN")
    if engine != "linux":
        raise LaunchError(engine_required, "DOCKER_NOT_LINUX")


def preflight_config(compose: list[str], env: dict[str, str] | None = None) -> None:
    probe([*compose, "config", "--quiet"], "Invalid Workbench Compose settings. Check the settings file and local credential fields.",
          code="SETTINGS_INVALID", env=env)


def compose_environment() -> dict[str, str]:
    # Keep the inference service opt-in even if a shell or dotenv file enables profiles.
    return {**os.environ, "COMPOSE_PROFILES": "", "LIVECUT_LOCAL_MODEL_FILE": "", "LIVECUT_LOCAL_MODEL_ALIAS": "",
            "LIVECUT_WORKBENCH_BUILD_TARGET": "workbench", "LIVECUT_WORKBENCH_IMAGE_SUFFIX": ""}


def prompt_local_model() -> Path:
    try:
        value = input("Path to the local .gguf model: ").strip()
    except EOFError as error:
        raise LaunchError("Open an interactive terminal and try --select-local-model again.") from error
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if not value:
        raise LaunchError("No local model was selected.")
    return Path(value)


def remembered_model(preference: Path, invalid: str) -> Path | None:
    try:
        with preference.open("rb") as stream:
            raw = stream.read(32769)
        if len(raw) > 32768:
            raise ValueError
        value = json.loads(raw)
        if not isinstance(value, str) or not Path(value).is_absolute() or "\x00" in value:
            raise ValueError
        return Path(value)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, RecursionError) as error:
        raise LaunchError(invalid) from error


def remember_model(preference: Path, model: Path) -> None:
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=preference.parent, prefix=".env.workbench-local-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write((json.dumps(str(model)) + "\n").encode("ascii"))
        temporary.replace(preference)
    except OSError as error:
        raise LaunchError("The Workbench started, but could not save the local model selection.") from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def remembered_local_model(preference: Path) -> Path | None:
    return remembered_model(preference, "The saved local text model setting is invalid. Run --select-local-model or --use-hosted.")


def prepare_local_asr(preference: Path, *, setup: bool, cache: Path) -> Path | None:
    model = None if setup else remembered_model(preference, "The saved Whisper model setting is invalid. "
                                               "Run --setup-local-asr or --disable-local-asr.")
    if not setup and model is None:
        return None
    helper = ROOT / "scripts" / "transcribe-local.py"
    if not helper.is_file():
        raise LaunchError("The Whisper setup helper is missing. Extract the current Workbench ZIP.")
    tools = runpy.run_path(str(helper))
    try:
        if setup:
            model = tools["download_whisper_model"](cache)
        if not tools["verified_cached_model"](model):
            raise LaunchError("The saved Whisper model is missing. Run --setup-local-asr or --disable-local-asr.")
        if os.name == "posix":
            # The file was verified above. The model bytes are public and mounted read-only.
            with model.open("rb") as stream:
                permissions = os.fstat(stream.fileno()).st_mode & 0o777
                if permissions & 0o444 != 0o444:
                    os.fchmod(stream.fileno(), permissions | 0o444)
        return model
    except (OSError, RuntimeError, tools["TranscriptionError"]) as error:
        if isinstance(error, tools["TranscriptionError"]):
            raise LaunchError(str(error)) from None
        raise LaunchError("Could not read the verified Whisper cache. Check its permissions or run --setup-local-asr.") from None


def local_model_settings(model: Path, *, pinned_download: bool = False) -> tuple[Path, str]:
    invalid = "Choose a readable, single-file .gguf chat model with JSON response support."
    try:
        source = model.expanduser().resolve(strict=True)
        if (not source.is_file() or source.suffix.lower() != ".gguf"
                or re.search(r"-\d{5}-of-\d{5}\.gguf$", source.name, re.IGNORECASE)):
            raise LaunchError(invalid)
        with source.open("rb") as stream:
            before = os.fstat(stream.fileno())
            if stream.read(4) != b"GGUF":
                raise LaunchError(invalid)
            stream.seek(0)
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
            after = source.stat()
            if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != (
                    after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
                raise LaunchError("The GGUF file changed while reading it. Try again after it has finished downloading.")
            if pinned_download and before.st_size == DEFAULT_GGUF_MODEL_BYTES and digest == DEFAULT_GGUF_MODEL_SHA256:
                # Repair an earlier private cache entry only after verifying the public model's bytes.
                if os.name == "posix" and before.st_mode & 0o444 != 0o444:
                    os.fchmod(stream.fileno(), (before.st_mode & 0o777) | 0o444)
    except (OSError, RuntimeError, ValueError) as error:
        raise LaunchError(invalid) from error
    return source, "livecut-local-" + digest


class GgufDownloadRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        try:
            endpoint = urlsplit(newurl)
            host = endpoint.hostname or ""
            if (endpoint.scheme != "https" or endpoint.username is not None or endpoint.password is not None
                    or endpoint.port not in (None, 443)
                    or not (host in {"huggingface.co", "hf.co"} or host.endswith(".hf.co"))):
                raise ValueError
        except ValueError:
            raise LaunchError("The model download redirected outside Hugging Face HTTPS.") from None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def checked_default_gguf(target: Path) -> tuple[Path, str]:
    message = ("The cached Qwen model failed size or SHA-256 verification. "
               "Choose another --gguf-cache or use --select-local-model for your own GGUF.")
    try:
        if target.is_symlink() or not target.is_file() or target.stat().st_size != DEFAULT_GGUF_MODEL_BYTES:
            raise LaunchError(message)
        source, alias = local_model_settings(target, pinned_download=True)
        if alias != "livecut-local-" + DEFAULT_GGUF_MODEL_SHA256:
            raise LaunchError(message)
    except (OSError, LaunchError):
        raise LaunchError(message) from None
    return source, alias


def publish_default_gguf(temporary: Path, target: Path) -> None:
    # Both operations fail if another process claimed the final cache path first.
    if os.name == "nt":
        temporary.rename(target)
    else:
        os.link(temporary, target)


def open_cache_file(path: Path):
    flags = os.O_RDWR | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        before = path.lstat()
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise OSError("Unsafe cache entry")
        descriptor = os.open(path, flags)
    try:
        opened, current = os.fstat(descriptor), path.lstat()
        if (not stat.S_ISREG(current.st_mode) or opened.st_nlink != 1
                or (opened.st_dev, opened.st_ino) != (current.st_dev, current.st_ino)):
            raise OSError("Unsafe cache entry")
        return os.fdopen(descriptor, "r+b")
    except BaseException:
        os.close(descriptor)
        raise


@contextmanager
def lock_gguf_cache(path: Path):
    with open_cache_file(path) as stream:
        try:
            if os.name == "nt":
                import msvcrt

                # The byte-range lock can cover the first byte of an empty file.
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise LaunchError("Another launcher is downloading this Qwen model. Wait for it or use another --gguf-cache.") from None
        yield


def qwen_response_range(response, offset: int) -> tuple[int, int]:
    headers = getattr(response, "headers", {})
    content_range = headers.get("Content-Range")
    invalid = "The Qwen download returned an unexpected byte range. Rerun setup to retry."
    if response.status == 200 and content_range is None:
        start, end = 0, DEFAULT_GGUF_MODEL_BYTES - 1
    elif response.status == 206:
        match = re.fullmatch(r"bytes ([0-9]{1,20})-([0-9]{1,20})/([0-9]{1,20})", content_range or "")
        if not match:
            raise LaunchError(invalid)
        start, end, total = map(int, match.groups())
        if start != offset or not start <= end < total or total != DEFAULT_GGUF_MODEL_BYTES:
            raise LaunchError(invalid)
    else:
        raise LaunchError(invalid)
    if (headers.get("Content-Encoding", "identity").lower() != "identity"
            or headers.get("Content-Length") not in (None, str(end - start + 1))):
        raise LaunchError(invalid)
    return start, end


def download_gguf(stream, received: int) -> None:
    mib = 1024 * 1024
    interval = 128 * mib
    next_progress = (received // interval + 1) * interval
    if received:
        print(f"Resuming the Qwen3-4B download at {received // mib} of {DEFAULT_GGUF_MODEL_BYTES // mib} MiB.", flush=True)
    else:
        print("Downloading the pinned Qwen3-4B GGUF (about 2.5 GB)…", flush=True)
    deadline = time.monotonic() + 35 * 60
    opener = urllib.request.build_opener(GgufDownloadRedirects())
    while received < DEFAULT_GGUF_MODEL_BYTES:
        if time.monotonic() >= deadline:
            raise LaunchError("The Qwen download timed out. Rerun the same setup command to resume.")
        request = urllib.request.Request(DEFAULT_GGUF_MODEL_URL, headers={
            "User-Agent": "LiveCut-AI/workbench", "Accept-Encoding": "identity", "Range": f"bytes={received}-",
        })
        with opener.open(request, timeout=25) as response:
            start, end = qwen_response_range(response, received)
            if start != received:
                print("The download server returned the full model. Restarting the download from byte zero.", flush=True)
                stream.seek(0)
                stream.truncate()
                received, next_progress = 0, interval
            while received <= end:
                if time.monotonic() >= deadline:
                    raise LaunchError("The Qwen download timed out. Rerun the same setup command to resume.")
                data = response.read1(min(mib, end - received + 2))
                if not data:
                    raise LaunchError("The Qwen download ended early. Rerun the same setup command to resume.")
                if len(data) > end - received + 1:
                    stream.truncate(start)
                    raise LaunchError("The Qwen download exceeded its advertised byte range. Rerun setup to retry.")
                stream.write(data)
                received += len(data)
                if received >= next_progress:
                    print(f"Downloaded {received // mib} of {DEFAULT_GGUF_MODEL_BYTES // mib} MiB.", flush=True)
                    next_progress += interval
            # Some transports cannot detect an oversized unframed body from Content-Length.
            if response.read1(1):
                stream.truncate(start)
                raise LaunchError("The Qwen download exceeded its advertised byte range. Rerun setup to retry.")
        stream.flush()


def prepare_default_local_model(cache: Path) -> tuple[Path, str]:
    """Download one pinned model to its cache, or verify the existing cache entry."""
    try:
        directory = cache.expanduser().resolve()
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / DEFAULT_GGUF_MODEL_FILENAME
        if os.path.lexists(target):
            result = checked_default_gguf(target)
            print("Using the verified cached Qwen3-4B model.", flush=True)
            return result

        partial = target.with_suffix(".gguf.part")
        with lock_gguf_cache(target.with_suffix(".gguf.lock")):
            if os.path.lexists(target):
                return checked_default_gguf(target)
            discard = False
            try:
                with open_cache_file(partial) as stream:
                    received = stream.seek(0, os.SEEK_END)
                    if received > DEFAULT_GGUF_MODEL_BYTES:
                        stream.seek(0)
                        stream.truncate()
                        received = 0
                    try:
                        if received < DEFAULT_GGUF_MODEL_BYTES:
                            download_gguf(stream, received)
                    finally:
                        discard = stream.seek(0, os.SEEK_END) == 0
                    if stream.tell() != DEFAULT_GGUF_MODEL_BYTES:
                        discard = True
                        raise LaunchError("The downloaded Qwen model did not match its expected size. Rerun setup to download it again.")
                    stream.seek(0)
                    if hashlib.file_digest(stream, "sha256").hexdigest() != DEFAULT_GGUF_MODEL_SHA256:
                        discard = True
                        raise LaunchError("The downloaded Qwen model did not match its expected size and SHA-256. Rerun setup to download it again.")
                    stream.seek(0)
                    if stream.read(4) != b"GGUF":
                        discard = True
                        raise LaunchError("The downloaded Qwen model is not a readable GGUF file.")
                    if os.name == "posix":
                        # The llama.cpp service uses a separate UID and mounts this public model read-only.
                        os.fchmod(stream.fileno(), 0o644)
                    os.fsync(stream.fileno())
                try:
                    publish_default_gguf(partial, target)
                except FileExistsError:
                    discard = True
                    return checked_default_gguf(target)
                discard = True
                print("The Qwen3-4B model passed SHA-256 verification.", flush=True)
                return target, "livecut-local-" + DEFAULT_GGUF_MODEL_SHA256
            finally:
                if discard:
                    partial.unlink(missing_ok=True)
    except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError, ssl.SSLError):
        raise LaunchError("Could not download the Qwen model. Check your network and rerun the same setup command "
                          "to resume, or supply a GGUF file with --select-local-model.") from None
    except (OSError, RuntimeError):
        raise LaunchError("Could not write the Qwen model cache. Check free space and directory permissions "
                          "or choose another --gguf-cache.") from None


def start_with_local_models(compose: list[str], env: dict[str, str],
                            text_model: tuple[Path, str] | None, speech_model: Path | None) -> int:
    worker = {}
    profiles = []
    if text_model is not None:
        source, model = text_model
        env = {**env, "LIVECUT_LOCAL_MODEL_FILE": str(source), "LIVECUT_LOCAL_MODEL_ALIAS": model,
               "LIVECUT_TEXT_API_STYLE": "local-openai", "LIVECUT_TEXT_BASE_URL": LOCAL_MODEL_URL,
               "LIVECUT_TEXT_MODEL": model, "LIVECUT_TEXT_API_KEY": "", "LIVECUT_TEXT_FALLBACK_MODELS": "",
               "LIVECUT_TEXT_FALLBACKS_JSON": "[]", "LIVECUT_TEXT_FALLBACK_API_KEY": ""}
        worker["depends_on"] = {LOCAL_MODEL_SERVICE: {"condition": "service_healthy", "restart": True}}
        profiles = ["--profile", LOCAL_MODEL_SERVICE]
    if speech_model is not None:
        env = {**env, "LIVECUT_WORKBENCH_BUILD_TARGET": "workbench-local-asr",
               "LIVECUT_WORKBENCH_IMAGE_SUFFIX": "-whisper", "LIVECUT_LOCAL_WHISPER_BIND": str(speech_model)}
        worker["environment"] = {
            "LIVECUT_LOCAL_WHISPER_BIN": "/usr/local/bin/whisper-cli",
            "LIVECUT_LOCAL_WHISPER_BIN_SHA256_FILE": "/usr/local/share/livecut/whisper-cli.sha256",
            "LIVECUT_LOCAL_WHISPER_MODEL": "/models/whisper-base.bin",
        }
        worker["volumes"] = [{"type": "bind", "source": "${LIVECUT_LOCAL_WHISPER_BIND:?Choose a verified Whisper model}",
                              "target": "/models/whisper-base.bin", "read_only": True,
                              "bind": {"create_host_path": False}}]
    with tempfile.TemporaryDirectory(prefix="livecut-model-") as directory:
        overlay = Path(directory) / "compose.json"
        overlay.write_text(json.dumps({"services": {"worker": worker}}), encoding="utf-8")
        command = [*compose, "-f", str(overlay), *profiles]
        preflight_config(command, env)
        if text_model is None:
            stop_local_text(compose, env)
        return start(command, env)


def stop_local_text(compose: list[str], env: dict[str, str]) -> None:
    probe([*compose, "--profile", LOCAL_MODEL_SERVICE, "stop", "--timeout", "5", LOCAL_MODEL_SERVICE],
          "Could not stop the previous local model container. Check the Docker Compose project.", env=env)


def check_local_asr(port: int) -> None:
    for poll in range(12):
        try:
            available = get_snapshot(port, LOCAL_WHISPER_CAPABILITY)
        except LaunchError:
            break
        if available.get("local_whisper_supported") is not True or available.get("worker_protocol") != 32:
            break
        if available.get("worker_available") is True:
            return
        if poll < 11:
            time.sleep(1)
    raise LaunchError("The Workbench Worker did not announce local Whisper. Check Docker logs for the worker, "
                      "use the current Workbench ZIP, or run --disable-local-asr.")


def packaged_revision() -> str | None:
    # The published launcher bundles include normalized Compose JSON. A checkout uses YAML.
    try:
        with COMPOSE_FILE.open("rb") as stream:
            raw = stream.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            return None
        build = json.loads(raw)["services"]["workbench"]["build"]
        context = build["context"]
        label = build["labels"]["org.opencontainers.image.revision"]
        if isinstance(context, str):
            match = re.fullmatch(r"https://github\.com/Lshiii/LiveCut-AI\.git#([a-f0-9]{40})", context)
            if match and match[1] == label:
                return match[1]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        pass
    return None


def diagnose(settings: Path, compose: list[str], env: dict[str, str]) -> int:
    platform = {"win32": "windows", "darwin": "macos", "linux": "linux"}.get(sys.platform, "other")
    has_settings = settings.is_file()
    report = {"schema": 1, "platform": platform, "python_version": ".".join(map(str, sys.version_info[:3])),
              "workbench_revision": packaged_revision(), "compose_version": None, "docker_engine": "NOT_CHECKED",
              "settings": "NOT_CHECKED" if has_settings else "MISSING", "result": "SETTINGS_MISSING"}
    try:
        preflight_engine(report)
        if has_settings:
            preflight_config(compose, env)
            report.update(settings="VALID", result="READY")
    except LaunchError as error:
        report["result"] = error.code
        if error.code == "SETTINGS_INVALID":
            report["settings"] = "INVALID"
        elif error.code == "DOCKER_NON_LOCAL":
            report["docker_engine"] = "NON_LOCAL"
        elif error.code in {"DOCKER_CONTEXT_UNAVAILABLE", "DOCKER_ENGINE_UNAVAILABLE"}:
            report["docker_engine"] = "UNAVAILABLE"
    print(json.dumps(report))
    return 0 if report["result"] in {"READY", "SETTINGS_MISSING"} else 1


def check_text(compose: list[str], env: dict[str, str], local_model: str | None = None) -> dict:
    """Run one explicit check in the existing Worker and accept only its redacted result."""
    failure = ("The running Worker did not return a valid text-check result. "
               "Start or update the Workbench with the launcher, then retry --check-text explicitly.")
    python_args = ["-m", "livecut", "check-text"]
    if local_model is not None:
        # Check the running container's configuration before dispatching. A pending or
        # failed local launch must not make the explicit local check contact its old cloud provider.
        check_loaded = (
            "import os, sys\n"
            "from livecut.cli import main\n"
            "if (os.getenv('LIVECUT_TEXT_API_STYLE'), os.getenv('LIVECUT_TEXT_BASE_URL'), "
            "os.getenv('LIVECUT_TEXT_MODEL')) != ('local-openai', sys.argv[1], sys.argv[2]):\n"
            "    raise SystemExit(3)\n"
            "raise SystemExit(main(['check-text']))\n"
        )
        python_args = ["-c", check_loaded, LOCAL_MODEL_URL, local_model]
    try:
        result = subprocess.run(
            [*compose, "exec", "-T", "worker", "/app/.venv/bin/python", *python_args],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=TEXT_CHECK_TIMEOUT, check=False, env=env,
        )
    except subprocess.TimeoutExpired as error:
        raise LaunchError("The text-check command exceeded 30 seconds. A request may have reached the provider. "
                          "Check the running Worker before another explicit check; no retry was sent.") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(failure) from error
    if local_model is not None and result.returncode == 3:
        raise LaunchError("The running Worker is not using this GGUF model. Start with --local-model first "
                          "or choose --select-local-model to save it.")

    def unique_fields(pairs):
        fields = {}
        for key, value in pairs:
            if key in fields:
                raise ValueError("Duplicate field")
            fields[key] = value
        return fields

    # Never display subprocess stdout/stderr: even a failed container command can include credentials.
    try:
        if not isinstance(result.stdout, str) or len(result.stdout) > 4096:
            raise ValueError("Invalid result size")
        snapshot = json.loads(result.stdout, object_pairs_hook=unique_fields)
        required = {"status", "code", "attempts"}
        if not isinstance(snapshot, dict) or not required <= snapshot.keys() <= required | {"http_status"}:
            raise ValueError("Invalid fields")
        code, attempts = snapshot["code"], snapshot["attempts"]
        if not isinstance(code, str) or code not in TEXT_CHECK_HINTS or type(attempts) is not int:
            raise ValueError("Invalid result")
        if "http_status" in snapshot and (
            type(snapshot["http_status"]) is not int or not 100 <= snapshot["http_status"] <= 599
        ):
            raise ValueError("Invalid HTTP status")
        if code == "READY":
            valid = (snapshot["status"] == "ok" and attempts == 1 and result.returncode == 0
                     and 200 <= snapshot.get("http_status", 0) <= 299)
        else:
            before_request = code in {"MISSING_CONFIG", "INVALID_CONFIG"}
            valid = (snapshot["status"] == "error" and result.returncode == 2
                     and attempts == (0 if before_request else 1)
                     and (not before_request or "http_status" not in snapshot))
        if not valid:
            raise ValueError("Inconsistent result")
    except (ValueError, TypeError, RecursionError) as error:
        raise LaunchError(failure) from error
    return snapshot


def compose_up(compose: list[str], env: dict[str, str], start_error: str) -> None:
    try:
        subprocess.run([*compose, "up", "--build", "--wait", "--wait-timeout", "180"], cwd=ROOT, check=True, env=env)
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(start_error) from error


def published_port(compose: list[str], env: dict[str, str], service: str) -> int:
    name = "Workbench" if service == "workbench" else "demo"
    port_error = f"Docker Compose did not publish a single {name} port on 127.0.0.1."
    binding = probe([*compose, "port", service, "8080"], port_error, env=env)
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", binding)
    if not match or int(match[1]) > 65535:
        raise LaunchError(port_error)
    return int(match[1])


def start(compose: list[str], env: dict[str, str]) -> int:
    compose_up(compose, env, "The Workbench did not start. Check the Docker Compose progress above.")
    return published_port(compose, env, "workbench")


def get_snapshot(port: int, path: str) -> dict:
    # Direct HTTPConnection deliberately ignores proxy environment variables and never follows redirects.
    connection = http.client.HTTPConnection(LOOPBACK, port, timeout=4)
    failure = "The Workbench did not return a valid local readiness response."
    try:
        connection.request("GET", path, headers={"Accept": "application/json"})
        response = connection.getresponse()
        if response.status != 200:
            raise LaunchError(failure)
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise LaunchError(failure)
        snapshot = json.loads(raw)
        if not isinstance(snapshot, dict):
            raise LaunchError(failure)
        return snapshot
    except (OSError, ValueError, RecursionError, http.client.HTTPException) as error:
        raise LaunchError(failure) from error
    finally:
        connection.close()


def readiness(port: int) -> dict:
    if get_snapshot(port, "/actuator/health").get("status") != "UP":
        raise LaunchError("The Workbench API is not healthy on its published loopback port.")
    snapshot = get_snapshot(port, "/api/executors")
    workers = snapshot.get("workers")
    if not isinstance(workers, list) or not any(
        isinstance(worker, dict) and worker.get("worker_id") == "workbench-worker"
        and worker.get("status") == "ONLINE" for worker in workers
    ):
        raise LaunchError("The Workbench has no online workbench-worker.")
    states = snapshot.get("analysis_readiness")
    return states if isinstance(states, dict) else {}


def status(states: dict, key: str) -> str:
    value = states.get(key)
    return value if isinstance(value, str) and value in READINESS_STATES else "UNKNOWN"


def open_browser(url: str, args: argparse.Namespace, name: str) -> int:
    if args.no_browser:
        return 0
    try:
        opened = webbrowser.open(url)
    except (OSError, webbrowser.Error):
        opened = False
    if not opened:
        print(f"Open the {name} URL in your browser.")
    return int(args.require_browser and not opened)


def run_demo(args: argparse.Namespace) -> int:
    file = DEMO_COMPOSE_FILE if DEMO_COMPOSE_FILE.is_file() else DEMO_SOURCE_FILE
    if not file.is_file():
        raise LaunchError("The demo configuration is missing. Extract the full current Workbench ZIP.")
    preflight_engine()
    compose = ["docker", "compose", "-p", DEMO_PROJECT, "-f", str(file)]
    # Keep the demo independent of production profiles, settings, and model credentials.
    env = {key: value for key, value in os.environ.items()
           if not key.upper().startswith(("COMPOSE_", "LIVECUT_", "DASHSCOPE_", "OSS_"))}
    env.update(COMPOSE_DISABLE_ENV_FILE="1", LIVECUT_DEMO_HOST_PORT=os.environ.get("LIVECUT_DEMO_HOST_PORT", "18180"))
    if args.stop_demo:
        probe([*compose, "down"], "Could not stop the isolated demo. Check Docker Compose.", env=env, timeout=60)
        print("Stopped the isolated demo.")
        return 0

    print("Starting the isolated demo with the synthetic lesson and preset clip candidates.", flush=True)
    compose_up(compose, env, "The isolated demo did not start. Check Docker Compose progress.")
    port = published_port(compose, env, "demo")
    invalid = "Could not verify the isolated demo and its prepared sample. Check Docker Compose logs."
    path = probe([*compose, "exec", "-T", "demo", "cat", "/tmp/livecut-demo-ready"], invalid, env=env)
    match = re.fullmatch(r"/\?job=([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", path)
    if not match or get_snapshot(port, "/api/workbench-mode") != {"demo": True}:
        raise LaunchError(invalid)
    job = get_snapshot(port, f"/api/jobs/{match[1]}")
    if job.get("id") != match[1] or job.get("status") != "REVIEW_READY":
        raise LaunchError(invalid)
    url = f"http://{LOOPBACK}:{port}{path}"
    print(f"Demo: {url}\nTo stop it, run the launcher with --stop-demo.", flush=True)
    return open_browser(url, args, "demo")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_mutually_exclusive_group()
    operations.add_argument("--init", action="store_true", help="Create the settings file if it is missing.")
    operations.add_argument("--check", action="store_true", help="Check Docker and the existing settings file.")
    operations.add_argument("--diagnose", action="store_true", help="Print a shareable local setup report without starting services.")
    operations.add_argument("--check-text", action="store_true",
                            help="Explicitly test the running Worker's text provider (at most one request; no startup).")
    operations.add_argument("--configure-text", action="store_true",
                            help="Set up a hosted text provider interactively without starting services.")
    operations.add_argument("--setup", action="store_true",
                            help="Configure a hosted text provider and start the Workbench without a model test request.")
    operations.add_argument("--select-local-model", action="store_true",
                            help="Choose a GGUF file interactively, start the Workbench, and remember the model.")
    operations.add_argument("--setup-local-model", action="store_true",
                            help="Download and verify the pinned Qwen3-4B GGUF (about 2.5 GB), then start and remember it.")
    operations.add_argument("--use-hosted", action="store_true",
                            help="Start with the saved hosted configuration and use it for future launches.")
    operations.add_argument("--demo", action="store_true", help="Start the isolated demo with preset clip candidates.")
    operations.add_argument("--stop-demo", action="store_true", help="Stop the isolated demo and discard its temporary state.")
    parser.add_argument("--local-model", type=Path, metavar="MODEL.GGUF",
                        help="Start with a local text model, or use with --check-text to check the running model.")
    parser.add_argument("--gguf-cache", type=Path, metavar="DIRECTORY",
                        help="Use this directory for --setup-local-model (default: ~/.cache/livecut-ai/gguf).")
    speech = parser.add_mutually_exclusive_group()
    speech.add_argument("--setup-local-asr", action="store_true",
                        help="Download and verify local multilingual Whisper, start the Workbench and remember it.")
    speech.add_argument("--disable-local-asr", action="store_true",
                        help="Start the Workbench without local Whisper and forget the saved speech model selection.")
    parser.add_argument("--whisper-cache", type=Path, metavar="DIRECTORY",
                        help="Use this directory for --setup-local-asr (default: ~/.cache/livecut-ai/whisper).")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE,
                        help="Settings file (defaults to .env.workbench in the repository root).")
    browser = parser.add_mutually_exclusive_group()
    browser.add_argument("--no-browser", action="store_true", help="Print the URL without opening a browser.")
    browser.add_argument("--require-browser", action="store_true", help="Return an error if the browser cannot be opened.")
    args = parser.parse_args(argv)
    hosted = args.setup or args.use_hosted
    if args.local_model is not None and (
        args.init or args.check or args.diagnose or args.configure_text or hosted or args.select_local_model
        or args.setup_local_model or args.demo or args.stop_demo
    ):
        parser.error("--local-model can be used by itself or with --check-text")
    if args.gguf_cache is not None and not args.setup_local_model:
        parser.error("--gguf-cache requires --setup-local-model")
    if (args.setup_local_asr or args.disable_local_asr) and (
        args.init or args.check or args.diagnose or args.check_text or args.configure_text or args.demo or args.stop_demo
    ):
        parser.error("Local Whisper options require a Workbench startup")
    if args.whisper_cache is not None and not args.setup_local_asr:
        parser.error("--whisper-cache requires --setup-local-asr")
    try:
        if args.demo or args.stop_demo:
            return run_demo(args)
        settings = args.env_file.absolute()
        preference = settings.with_name(settings.name + ".local-model.json")
        speech_preference = settings.with_name(settings.name + ".local-asr.json")
        compose = ["docker", "compose", "--env-file", str(settings), "-f", str(COMPOSE_FILE)]
        env = compose_environment()
        if args.diagnose:
            return diagnose(settings, compose, env)
        if args.configure_text:
            configure_text(settings)
            print("Run the launcher with --use-hosted to apply it. After startup, use --check-text to test the connection.")
            return 0
        model = args.local_model
        saved = None
        if args.setup_local_model:
            preflight_engine()
            local = prepare_default_local_model(args.gguf_cache or DEFAULT_GGUF_CACHE)
        else:
            if args.select_local_model:
                model = prompt_local_model()
            elif model is None and not (hosted or args.init or args.check):
                saved = remembered_local_model(preference)
                model = saved
            try:
                local = local_model_settings(model) if model is not None else None
            except LaunchError as error:
                if saved is not None:
                    raise LaunchError("The remembered GGUF could not be read. Run --select-local-model or --use-hosted.") from error
                raise
        if args.setup:
            preflight_engine()
            configure_text(settings)
        elif args.check or args.check_text:
            if not settings.is_file():
                raise LaunchError("The settings file is missing. Create it with --init first.")
        else:
            created = initialize(settings)
            print(f"{'Created' if created else 'Using existing'} settings file: {settings}", flush=True)
            if args.init:
                return 0

        if not (args.setup or args.setup_local_model):
            preflight_engine()
        if args.check:
            preflight_config(compose, env)
            print("Docker Compose and the Linux engine are ready. Workbench configuration is valid.")
            return 0
        if args.check_text:
            preflight_config(compose, env)
            result = check_text(compose, env, local[1] if local else None)
            http_status = f"; HTTP {result['http_status']}" if "http_status" in result else ""
            print(f"Text check: {result['code']} ({result['attempts']} request(s){http_status}).")
            print(TEXT_CHECK_HINTS[result["code"]])
            print("This checks the running Worker's loaded settings. If you changed .env.workbench, "
                  "rerun the launcher to apply them before another explicit check.")
            return 0 if result["status"] == "ok" else 1

        speech_model = None if args.disable_local_asr else prepare_local_asr(
            speech_preference, setup=args.setup_local_asr, cache=args.whisper_cache or DEFAULT_WHISPER_CACHE,
        )
        if local:
            print("Starting the Workbench with the selected local text model.", flush=True)
        if speech_model:
            print("Starting the Workbench with local Whisper transcription.", flush=True)
        if local or speech_model:
            port = start_with_local_models(compose, env, local, speech_model)
        else:
            preflight_config(compose, env)
            stop_local_text(compose, env)
            port = start(compose, env)
        states = readiness(port)
        if speech_model:
            check_local_asr(port)
            if args.setup_local_asr:
                remember_model(speech_preference, speech_model)
                print("Local Whisper selected for future launches.")
        elif args.disable_local_asr:
            speech_preference.unlink(missing_ok=True)
        if args.select_local_model or args.setup_local_model:
            if status(states, "text") != "CONFIGURED":
                raise LaunchError("The local text model is not ready. The saved selection was kept.")
            remember_model(preference, local[0])
            print("Local model selected for future launches.")
        elif hosted:
            preference.unlink(missing_ok=True)
        url = f"http://{LOOPBACK}:{port}/"
        print(f"Workbench: {url}")
        print(f"Text analysis: {status(states, 'text')}")
        print(f"Automatic transcription: {status(states, 'asr')}")
        if speech_model:
            print("Local Whisper transcription: READY")
        print(f"Screen-text analysis (OCR + text): {status(states, 'ocr')}")
        if status(states, "text") in {"MISSING", "INVALID"}:
            print("Run --setup for hosted text analysis, or --setup-local-model to download and use the local Qwen GGUF.")
        print("These states describe local configuration. Providers are contacted during analysis.", flush=True)
        return open_browser(url, args, "Workbench")
    except LaunchError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError):
        print("Error: Could not access the Workbench settings file.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Workbench startup interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
