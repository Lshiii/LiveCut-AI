"""Test the full Docker workbench launcher without starting containers."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("start_workbench", SCRIPTS / "start-workbench.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)
LOCAL_KEYS = ("LIVECUT_DB_PASSWORD", "LIVECUT_DB_ROOT_PASSWORD", "LIVECUT_WORKER_API_KEY")
SECRET_MARKER = "test-secret-that-must-not-be-printed"


class DockerCommands:
    def __init__(self, port="127.0.0.1:18181", *, engine="linux", context="unix:///var/run/docker.sock",
                 config_ok=True, text_result=None, text_returncode=0, text_error=None):
        self.port = port
        self.engine = engine
        self.context = context
        self.config_ok = config_ok
        self.text_result = text_result
        self.text_returncode = text_returncode
        self.text_error = text_error
        self.commands = []
        self.directories = []
        self.options = []

    def __call__(self, command, **kwargs):
        args = [str(value) for value in command]
        self.commands.append(args)
        self.directories.append(Path(kwargs["cwd"]))
        self.options.append(kwargs)
        code = 0
        if args[1:3] == ["compose", "version"]:
            output = "2.39.0\n"
        elif args[1:3] == ["context", "inspect"]:
            output = self.context + "\n"
        elif args[1:3] == ["context", "show"]:
            output = "default\n"
        elif args[1:2] == ["info"] or args[1:2] == ["version"]:
            output = self.engine + "\n"
        elif args[-2:] == ["config", "--quiet"]:
            output = "" if self.config_ok else SECRET_MARKER
            code = int(not self.config_ok)
        elif args[-3:] == ["port", "workbench", "8080"]:
            output = self.port + "\n"
        elif args[-5:] == ["up", "--build", "--wait", "--wait-timeout", "180"]:
            output = ""
        elif args[-7:] == ["exec", "-T", "worker", "/app/.venv/bin/python", "-m", "livecut", "check-text"]:
            if self.text_error is not None:
                raise self.text_error
            output = self.text_result
            code = self.text_returncode
        else:
            raise AssertionError(f"Unexpected launcher command {args}")
        if not kwargs.get("text", False) and not kwargs.get("encoding"):
            output = output.encode()
        if code and kwargs.get("check"):
            raise subprocess.CalledProcessError(code, args, output=output, stderr=output)
        return subprocess.CompletedProcess(args, code, stdout=output, stderr=SECRET_MARKER)


@contextlib.contextmanager
def loopback(routes):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            status, payload = routes.get(self.path, (404, {}))
            self.send_response(status)
            if status == 302:
                self.send_header("Location", "/redirected")
                body = b""
            else:
                self.send_header("Content-Type", "application/json")
                body = json.dumps(payload).encode()
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            thread.join()


class LauncherTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="livecut-launcher-test-")
        self.addCleanup(directory.cleanup)
        self.env_file = Path(directory.name) / ".env.workbench"

    def invoke(self, *args, docker=None, env=None, browser_ok=True):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (patch.dict(os.environ, env or {}, clear=True), patch.object(subprocess, "run", side_effect=docker),
              patch.object(shutil, "which", return_value="docker"), patch.object(webbrowser, "open", return_value=browser_ok) as opened,
              contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
            if docker is None:
                subprocess.run.side_effect = AssertionError("Unexpected Docker call")
            result = launcher.main(["--env-file", str(self.env_file), *args])
        return result, stdout.getvalue() + stderr.getvalue(), opened.call_args_list

    def test_init_is_exclusive_and_does_not_report_generated_credentials(self):
        status, output, opened = self.invoke("--init")
        self.assertEqual(status, 0, output)
        self.assertEqual(opened, [])
        values = dict(line.split("=", 1) for line in self.env_file.read_text(encoding="utf-8").splitlines()
                      if line.startswith(LOCAL_KEYS))
        self.assertEqual(set(values), set(LOCAL_KEYS))
        self.assertEqual(len(set(values.values())), 3)
        for value in values.values():
            self.assertGreaterEqual(len(value), 32)
            self.assertNotIn(value, output)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.env_file.stat().st_mode), 0o600)
        contents = self.env_file.read_bytes() + b"# keep this local edit\n"
        self.env_file.write_bytes(contents)
        status, output, _ = self.invoke("--init")
        self.assertEqual(status, 0, output)
        self.assertEqual(self.env_file.read_bytes(), contents)

    def test_check_requires_an_existing_configuration_and_does_not_start_services(self):
        status, _, opened = self.invoke("--check")
        self.assertNotEqual(status, 0)
        self.assertFalse(self.env_file.exists())
        self.assertEqual(opened, [])
        self.assertEqual(self.invoke("--init")[0], 0)
        docker = DockerCommands()
        status, output, opened = self.invoke("--check", docker=docker)
        self.assertEqual(status, 0, output)
        self.assertIn("Workbench configuration is valid", output)
        self.assertIn(["--env-file", str(self.env_file)], [
            args[args.index("--env-file"):args.index("--env-file") + 2]
            for args in docker.commands if "--env-file" in args
        ])
        self.assertTrue(all(path == SCRIPTS.parent for path in docker.directories))
        self.assertFalse(any("up" in args for args in docker.commands))
        self.assertFalse(any("exec" in args for args in docker.commands))
        self.assertEqual(opened, [])

    def test_text_check_requires_existing_settings_without_initializing_or_starting(self):
        status, output, opened = self.invoke("--check-text")
        self.assertEqual(status, 1, output)
        self.assertIn("--init", output)
        self.assertFalse(self.env_file.exists())
        self.assertEqual(opened, [])

    def test_text_check_runs_once_in_the_existing_worker_with_a_bounded_timeout(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        docker = DockerCommands(text_result=json.dumps({
            "status": "ok", "code": "READY", "attempts": 1, "http_status": 200,
        }))
        with patch.object(launcher, "get_snapshot", side_effect=AssertionError("Unexpected API call")):
            status, output, opened = self.invoke("--check-text", docker=docker)
        self.assertEqual(status, 0, output)
        self.assertIn("Text check: READY (1 request(s); HTTP 200)", output)
        self.assertIn("running Worker's loaded settings", output)
        self.assertIn("rerun the launcher", output)
        self.assertNotIn(SECRET_MARKER, output)
        self.assertEqual(opened, [])
        self.assertFalse(any("up" in args or "port" in args for args in docker.commands))
        self.assertTrue(all(path == SCRIPTS.parent for path in docker.directories))
        calls = [(args, options) for args, options in zip(docker.commands, docker.options, strict=True)
                 if "exec" in args]
        self.assertEqual(len(calls), 1)
        args, options = calls[0]
        self.assertEqual(args, ["docker", "compose", "--env-file", str(self.env_file), "-f",
                                str(launcher.COMPOSE_FILE), "exec", "-T", "worker",
                                "/app/.venv/bin/python", "-m", "livecut", "check-text"])
        self.assertEqual(options["timeout"], 30)
        self.assertTrue(options["capture_output"])
        self.assertTrue(options["text"])
        self.assertFalse(options["check"])

    def test_text_check_maps_all_redacted_failure_codes_without_echoing_stderr(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        for code in sorted(set(launcher.TEXT_CHECK_HINTS) - {"READY"}):
            with self.subTest(code=code):
                before_request = code in {"MISSING_CONFIG", "INVALID_CONFIG"}
                payload = {"status": "error", "code": code, "attempts": 0 if before_request else 1}
                docker = DockerCommands(text_result=json.dumps(payload), text_returncode=2)
                status, output, opened = self.invoke("--check-text", docker=docker)
                self.assertEqual(status, 1, output)
                self.assertIn("Text check: " + code, output)
                self.assertIn(launcher.TEXT_CHECK_HINTS[code], output)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])
                self.assertEqual(sum("exec" in args for args in docker.commands), 1)
                self.assertFalse(any("up" in args for args in docker.commands))

    def test_text_check_accepts_received_http_errors_and_business_error_envelopes(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        for code, http_status in (("AUTH_REJECTED", 401), ("QUOTA_EXHAUSTED", 200),
                                  ("TIMEOUT", 408), ("SERVICE_ERROR", 599)):
            with self.subTest(code=code, http_status=http_status):
                docker = DockerCommands(text_result=json.dumps({
                    "status": "error", "code": code, "attempts": 1, "http_status": http_status,
                }), text_returncode=2)
                status, output, _ = self.invoke("--check-text", docker=docker)
                self.assertEqual(status, 1, output)
                self.assertIn(f"Text check: {code} (1 request(s); HTTP {http_status})", output)

    def test_text_check_rejects_untrusted_or_inconsistent_results(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        ready = {"status": "ok", "code": "READY", "attempts": 1, "http_status": 200}
        error = {"status": "error", "code": "AUTH_REJECTED", "attempts": 1}
        cases = [
            (SECRET_MARKER, 1), (json.dumps([ready]), 0), ("null", 0), ("", 0),
            (json.dumps(ready) + "\n" + json.dumps(ready), 0),
            ('{"status":"ok","code":"READY","attempts":1,"http_status":200,"code":"READY"}', 0),
            (json.dumps({**ready, "detail": SECRET_MARKER}), 0),
            (json.dumps({key: value for key, value in ready.items() if key != "attempts"}), 0),
            (json.dumps({**ready, "code": SECRET_MARKER}), 0),
            (json.dumps({**ready, "status": "error"}), 0),
            (json.dumps({**ready, "attempts": True}), 0),
            (json.dumps({**ready, "attempts": 1.0}), 0),
            (json.dumps({**ready, "attempts": 0}), 0),
            (json.dumps({**ready, "attempts": 2}), 0),
            (json.dumps({**ready, "http_status": True}), 0),
            (json.dumps({**ready, "http_status": 200.0}), 0),
            (json.dumps({**ready, "http_status": 99}), 0),
            (json.dumps({**ready, "http_status": 600}), 0),
            (json.dumps({**ready, "http_status": 401}), 0),
            (json.dumps({key: value for key, value in ready.items() if key != "http_status"}), 0),
            (json.dumps(ready), 2), (json.dumps(error), 0), (json.dumps(error), 1),
            (json.dumps({**error, "attempts": 0}), 2),
            (json.dumps({**error, "status": "ok"}), 2),
            (json.dumps({"status": "error", "code": "MISSING_CONFIG", "attempts": 0, "http_status": 400}), 2),
            (json.dumps({"status": "error", "code": "INVALID_CONFIG", "attempts": 1}), 2),
            (" " * 4097, 0),
        ]
        for payload, returncode in cases:
            with self.subTest(payload=payload[:100], returncode=returncode):
                docker = DockerCommands(text_result=payload, text_returncode=returncode)
                status, output, opened = self.invoke("--check-text", docker=docker)
                self.assertEqual(status, 1, output)
                self.assertIn("did not return a valid text-check result", output)
                self.assertNotIn("Text check:", output)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])

    def test_text_check_subprocess_failures_are_redacted_and_never_retried(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        errors = [OSError(SECRET_MARKER), subprocess.CalledProcessError(1, [SECRET_MARKER],
                   output=SECRET_MARKER, stderr=SECRET_MARKER),
                  subprocess.TimeoutExpired([SECRET_MARKER], 30, output=SECRET_MARKER, stderr=SECRET_MARKER)]
        for error in errors:
            with self.subTest(error=type(error).__name__):
                docker = DockerCommands(text_error=error)
                status, output, opened = self.invoke("--check-text", docker=docker)
                self.assertEqual(status, 1, output)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])
                self.assertEqual(sum("exec" in args for args in docker.commands), 1)
                self.assertFalse(any("up" in args for args in docker.commands))
                if isinstance(error, subprocess.TimeoutExpired):
                    self.assertIn("A request may have reached the provider", output)
                    self.assertIn("no retry was sent", output)

    def test_text_check_retains_local_engine_and_configuration_preflight(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        for docker in (DockerCommands(context="ssh://remote.invalid"), DockerCommands(engine="windows"),
                       DockerCommands(config_ok=False)):
            with self.subTest(docker=docker):
                status, output, opened = self.invoke("--check-text", docker=docker)
                self.assertEqual(status, 1, output)
                self.assertFalse(any("exec" in args or "up" in args for args in docker.commands))
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])

    def test_text_check_is_mutually_exclusive_with_initialization_and_static_check(self):
        for operation in ("--init", "--check"):
            with self.subTest(operation=operation), self.assertRaises(SystemExit) as caught:
                self.invoke("--check-text", operation)
            self.assertEqual(caught.exception.code, 2)
        self.assertFalse(self.env_file.exists())

    def test_invalid_configuration_and_windows_engine_are_reported_without_raw_diagnostics(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        for docker in (DockerCommands(config_ok=False), DockerCommands(engine="windows")):
            with self.subTest(docker=docker):
                status, output, opened = self.invoke("--check", docker=docker)
                self.assertNotEqual(status, 0, output)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertFalse(any("up" in args for args in docker.commands))
                self.assertEqual(opened, [])

    def test_start_uses_assigned_loopback_port_and_read_only_model_hints(self):
        routes = {
            "/actuator/health": (200, {"status": "UP"}),
            "/api/executors": (200, {
                "workers": [{"worker_id": "workbench-worker", "status": "ONLINE",
                             "stage_types": ["MEDIA", "ASR", "SEGMENT"]}],
                "analysis_readiness": {"text": "CONFIGURED", "asr": "MISSING", "ocr": "MISSING"},
            }),
        }
        with loopback(routes) as (port, requests):
            docker = DockerCommands(port=f"127.0.0.1:{port}")
            status, output, opened = self.invoke(docker=docker)
            self.assertEqual(status, 0, output)
            url = f"http://127.0.0.1:{port}/"
            self.assertIn("Workbench: " + url, output)
            self.assertIn("Text analysis: CONFIGURED", output)
            self.assertIn("Automatic transcription: MISSING", output)
            self.assertIn("Screen-text analysis (OCR + text): MISSING", output)
            self.assertTrue(self.env_file.is_file())
            self.assertTrue(any(args[-5:] == ["up", "--build", "--wait", "--wait-timeout", "180"]
                                for args in docker.commands))
            self.assertEqual(len(opened), 1)
            self.assertEqual(opened[0].args[0], url)
            self.assertEqual(requests, ["/actuator/health", "/api/executors"])
            self.assertFalse(any("exec" in args for args in docker.commands))
            status, _, opened = self.invoke("--no-browser", docker=docker)
            self.assertEqual(status, 0)
            self.assertEqual(opened, [])
            for flags, expected in (((), 0), (("--require-browser",), 1)):
                status, output, opened = self.invoke(*flags, docker=docker, browser_ok=False)
                self.assertEqual(status, expected, output)
                self.assertEqual(opened[0].args, (url,))
                self.assertIn("Workbench: " + url, output)
                self.assertIn("Open the Workbench URL in your browser.", output)

    def test_unverified_ports_and_redirects_never_open_the_browser(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        for port in ("0.0.0.0:18181", "127.0.0.1:0", "127.0.0.1:18181\n127.0.0.1:18182"):
            with self.subTest(port=port):
                status, output, opened = self.invoke(docker=DockerCommands(port=port))
                self.assertNotEqual(status, 0, output)
                self.assertEqual(opened, [])
        with loopback({"/actuator/health": (302, {})}) as (port, requests):
            status, output, opened = self.invoke(docker=DockerCommands(port=f"127.0.0.1:{port}"))
            self.assertNotEqual(status, 0, output)
            self.assertNotIn("/redirected", requests)
            self.assertEqual(opened, [])

    def test_explicit_remote_engine_never_starts_the_stack(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        docker = DockerCommands(context="ssh://remote.invalid")
        status, output, opened = self.invoke(docker=docker)
        self.assertNotEqual(status, 0, output)
        self.assertFalse(any("up" in args for args in docker.commands))
        self.assertEqual(opened, [])
        status, _, opened = self.invoke(env={"DOCKER_HOST": "tcp://192.0.2.1:2375"})
        self.assertNotEqual(status, 0)
        self.assertEqual(opened, [])


@unittest.skipUnless(os.name == "nt", "Windows CMD entry point")
class WindowsEntryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="livecut-windows-launcher-test-")
        self.addCleanup(directory.cleanup)
        self.parent = Path(directory.name)
        self.root = self.parent / "工作台 & (测试!)"
        self.root.mkdir()
        members = {"Start-Workbench.cmd", "scripts/start-workbench.py",
                   "infra/compose.workbench.yml", "infra/.env.workbench.example"}
        archive = os.environ.get("LIVECUT_TEST_WORKBENCH_ARCHIVE")
        if archive:
            with ZipFile(archive) as bundle:
                self.assertEqual(sorted(bundle.namelist()), sorted(members))
                self.assertIsNone(bundle.testzip())
                bundle.extractall(self.root)
        else:
            for name in members:
                target = self.root / name
                target.parent.mkdir(exist_ok=True)
                shutil.copyfile(SCRIPTS.parent / name, target)
        self.wrapper = self.root / "Start-Workbench.cmd"
        self.record = self.root / "invocation.json"
        # The real Python launcher's Docker, readiness and browser behavior is tested above.
        # Record the actual CMD invocation without starting services on the Windows runner.
        (self.root / "scripts/start-workbench.py").write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "from_args = {'args': sys.argv[1:], 'auto_install': os.environ.get('PYTHON_MANAGER_AUTOMATIC_INSTALL')}\n"
            "Path(__file__).resolve().parents[1].joinpath('invocation.json').write_text(json.dumps(from_args))\n"
            "sys.exit(int(os.environ.get('LIVECUT_TEST_LAUNCHER_EXIT', '0')))\n",
            encoding="utf-8",
        )

    def launch(self, *, path=None, status=0, arg="", extra_env=None):
        env = os.environ | {"PATH": str(Path(sys.executable).parent) if path is None else path,
                            "LIVECUT_TEST_LAUNCHER_EXIT": str(status)} | (extra_env or {})
        cmd = Path(os.environ["SystemRoot"]) / "System32/cmd.exe"
        return subprocess.run(f'"{cmd}" /d /s /c ""{self.wrapper}"{arg}"', cwd=self.parent, env=env,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=15)

    def test_invokes_python_from_another_directory_and_preserves_failure(self):
        for expected in (0, 23):
            with self.subTest(expected=expected):
                process = self.launch(status=expected)
                self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
                self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                                 {"args": ["--require-browser"], "auto_install": "false"})

    def test_text_check_passes_only_its_constant_argument_without_pausing(self):
        for argument in (" --check-text", ' "--check-text"'):
            for expected in (0, 1, 2, 23):
                with self.subTest(argument=argument, expected=expected):
                    process = self.launch(status=expected, arg=argument)
                    self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
                    self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                                     {"args": ["--check-text"], "auto_install": "false"})
                    self.assertEqual(process.stdout, b"")
                    self.assertEqual(process.stderr, b"")

    def test_text_check_dependency_failures_also_do_not_pause(self):
        process = self.launch(path="", arg=" --check-text")
        self.assertEqual(process.returncode, 1)
        self.assertIn(b"Python 3.11 or newer", process.stderr)
        self.assertEqual(process.stdout, b"")
        (self.root / "infra/compose.workbench.yml").unlink()
        process = self.launch(arg=" --check-text")
        self.assertEqual(process.returncode, 1)
        self.assertIn(b"Extract the entire LiveCut Workbench ZIP", process.stderr)
        self.assertEqual(process.stdout, b"")
        self.assertFalse(self.record.exists())

    def test_reports_missing_python_and_incomplete_extraction(self):
        process = self.launch(path="")
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        self.assertIn(b"Python 3.11 or newer", process.stderr)
        (self.root / "infra/compose.workbench.yml").unlink()
        process = self.launch()
        self.assertEqual(process.returncode, 1, process.stdout + process.stderr)
        self.assertIn(b"Extract the entire LiveCut Workbench ZIP", process.stderr)
        self.assertFalse(self.record.exists())

    def test_real_py_ignores_an_old_default_without_installing_or_using_direct_python(self):
        py = shutil.which("py.exe")
        if py is None:
            self.skipTest("Official Windows Python launcher is not installed")
        probe_env = os.environ | {"PYTHON_MANAGER_AUTOMATIC_INSTALL": "false"}
        for variable in ("PY_PYTHON", "PY_PYTHON3", "PYTHON_MANAGER_DEFAULT", "PYLAUNCHER_ALLOW_INSTALL",
                         "PYLAUNCHER_ALWAYS_INSTALL", "PYLAUNCHER_DRYRUN"):
            probe_env.pop(variable, None)
        try:
            probe = subprocess.run([py, "-V:3", "-I", "-c", "import sys; sys.exit(sys.version_info < (3, 11))"],
                                   env=probe_env, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            self.skipTest("Python launcher cannot select an installed Python 3.11+ with an explicit tag")
        if probe.returncode != 0:
            self.skipTest("Python launcher needs explicit-tag support and a registered Python 3.11+ for this probe")
        directory = Path(py).parent
        direct = directory / "python.exe"
        windows_alias = Path(os.environ["LOCALAPPDATA"]) / "Microsoft/WindowsApps/python.exe"
        if direct.is_file() and direct != windows_alias:
            self.skipTest("A separate direct Python in the launcher directory would mask this branch")
        # No Python 3.0 is supported. The short -3 selector would consult this
        # default and fail; an explicit installed 3.* tag must ignore it. Keep
        # the actual py.exe and only the entry's rejected Store alias on PATH.
        environment = {"PYLAUNCHER_ALLOW_INSTALL": "1", "PYLAUNCHER_ALWAYS_INSTALL": "1",
                       "PYTHON_MANAGER_AUTOMATIC_INSTALL": "true"}
        for default, expected in (("3.0", 0), ("3.0", 23), ("3.10", 0), ("3.10", 23)):
            for argument in ("", " --check-text"):
                with self.subTest(default=default, expected=expected, argument=argument):
                    process = self.launch(path=str(directory), status=expected, arg=argument,
                                          extra_env=environment | {"PY_PYTHON3": default, "PY_PYTHON": default})
                    self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
                    self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                                     {"args": ["--check-text" if argument else "--require-browser"],
                                      "auto_install": "false"})
                    if argument:
                        self.assertEqual(process.stdout, b"")
                        self.assertEqual(process.stderr, b"")

    def test_arguments_do_not_start_the_workbench(self):
        for argument in (" --check", " --CHECK-TEXT", " --check-text extra", " --check-text --check-text",
                         " --check-text --no-browser", ' --check-text ""', ' ""', ' "--check-text --no-browser"',
                         ' --check-text "extra & echo CLI_MUST_NOT_RUN"'):
            with self.subTest(argument=argument):
                process = self.launch(arg=argument)
                self.assertEqual(process.returncode, 2, process.stdout + process.stderr)
                self.assertIn(b"for command-line options", process.stderr)
                self.assertNotIn(b"CLI_MUST_NOT_RUN", process.stdout)
                self.assertEqual(process.stdout, b"")
                self.assertFalse(self.record.exists())


if __name__ == "__main__":
    unittest.main()
