"""Initialize and start the full LiveCut workbench with local Docker Compose."""

import argparse
import http.client
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_TEMPLATE = ROOT / "infra" / ".env.workbench.example"
COMPOSE_FILE = ROOT / "infra" / "compose.workbench.yml"
DEFAULT_ENV_FILE = ROOT / ".env.workbench"
LOCAL_SECRETS = ("LIVECUT_DB_PASSWORD", "LIVECUT_DB_ROOT_PASSWORD", "LIVECUT_WORKER_API_KEY")
LOOPBACK = "127.0.0.1"
READINESS_STATES = {"CONFIGURED", "MISSING", "INVALID", "UNKNOWN"}
MAX_RESPONSE_BYTES = 1024 * 1024
TEXT_CHECK_TIMEOUT = 30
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


def probe(command: list[str], message: str) -> str:
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                encoding="utf-8", errors="replace", timeout=12, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(message) from error
    return result.stdout.strip()


def is_local_engine(endpoint: str) -> bool:
    return bool(re.fullmatch(r"unix:///[^\r\n\x00]+|npipe:(?://|////)\./pipe/[^/\\\r\n\x00]+",
                             endpoint, flags=re.IGNORECASE))


def preflight(compose: list[str]) -> None:
    local_required = "Choose a local Docker context using a Unix socket or Windows named pipe."
    if os.environ.get("DOCKER_HOST") and not is_local_engine(os.environ["DOCKER_HOST"]):
        raise LaunchError(local_required)
    probe(["docker", "compose", "version", "--short"], "Docker with Compose is required.")
    endpoint = probe(["docker", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"], local_required)
    if not is_local_engine(endpoint):
        raise LaunchError(local_required)
    engine_required = "Start the local Docker engine in Linux container mode, then try again."
    if probe(["docker", "info", "--format", "{{.OSType}}"], engine_required) != "linux":
        raise LaunchError(engine_required)
    probe([*compose, "config", "--quiet"], "Invalid Workbench Compose settings. Check the settings file and local credential fields.")


def check_text(compose: list[str]) -> dict:
    """Run one explicit check in the existing Worker and accept only its redacted result."""
    failure = ("The running Worker did not return a valid text-check result. "
               "Start or update the Workbench with the launcher, then retry --check-text explicitly.")
    try:
        result = subprocess.run(
            [*compose, "exec", "-T", "worker", "/app/.venv/bin/python", "-m", "livecut", "check-text"],
            cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=TEXT_CHECK_TIMEOUT, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise LaunchError("The text-check command exceeded 30 seconds. A request may have reached the provider. "
                          "Check the running Worker before another explicit check; no retry was sent.") from error
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(failure) from error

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


def start(compose: list[str]) -> int:
    start_error = "The Workbench did not start. Check the Docker Compose progress above."
    try:
        subprocess.run([*compose, "up", "--build", "--wait", "--wait-timeout", "180"], cwd=ROOT, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        raise LaunchError(start_error) from error

    port_error = "Docker Compose did not publish a single Workbench port on 127.0.0.1."
    binding = probe([*compose, "port", "workbench", "8080"], port_error)
    match = re.fullmatch(r"127\.0\.0\.1:([1-9][0-9]{0,4})", binding)
    if not match or int(match[1]) > 65535:
        raise LaunchError(port_error)
    return int(match[1])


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    operations = parser.add_mutually_exclusive_group()
    operations.add_argument("--init", action="store_true", help="Create the settings file if it is missing.")
    operations.add_argument("--check", action="store_true", help="Check Docker and the existing settings file.")
    operations.add_argument("--check-text", action="store_true",
                            help="Explicitly test the running Worker's text provider (at most one request; no startup).")
    parser.add_argument("--env-file", type=Path, default=DEFAULT_ENV_FILE,
                        help="Settings file (defaults to .env.workbench in the repository root).")
    browser = parser.add_mutually_exclusive_group()
    browser.add_argument("--no-browser", action="store_true", help="Print the URL without opening a browser.")
    browser.add_argument("--require-browser", action="store_true", help="Return an error if the browser cannot be opened.")
    args = parser.parse_args(argv)
    settings = args.env_file.absolute()
    compose = ["docker", "compose", "--env-file", str(settings), "-f", str(COMPOSE_FILE)]
    try:
        if args.check or args.check_text:
            if not settings.is_file():
                raise LaunchError("The settings file is missing. Create it with --init first.")
        else:
            created = initialize(settings)
            print(f"{'Created' if created else 'Using existing'} settings file: {settings}", flush=True)
            if args.init:
                return 0

        preflight(compose)
        if args.check:
            print("Docker Compose and the Linux engine are ready. Workbench configuration is valid.")
            return 0
        if args.check_text:
            result = check_text(compose)
            http_status = f"; HTTP {result['http_status']}" if "http_status" in result else ""
            print(f"Text check: {result['code']} ({result['attempts']} request(s){http_status}).")
            print(TEXT_CHECK_HINTS[result["code"]])
            print("This checks the running Worker's loaded settings. If you changed .env.workbench, "
                  "rerun the launcher to apply them before another explicit check.")
            return 0 if result["status"] == "ok" else 1

        port = start(compose)
        states = readiness(port)
        url = f"http://{LOOPBACK}:{port}/"
        print(f"Workbench: {url}")
        print(f"Text analysis: {status(states, 'text')}")
        print(f"Automatic transcription: {status(states, 'asr')}")
        print(f"Screen-text analysis (OCR + text): {status(states, 'ocr')}")
        print("These states describe local configuration. Providers are contacted during analysis.", flush=True)
        if not args.no_browser:
            try:
                opened = webbrowser.open(url)
            except (OSError, webbrowser.Error):
                opened = False
            if not opened:
                print("Open the Workbench URL in your browser.")
                if args.require_browser:
                    return 1
        return 0
    except LaunchError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except OSError:
        print("Error: Could not access the Workbench settings file.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Workbench startup interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
