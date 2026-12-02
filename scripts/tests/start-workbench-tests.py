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
import tempfile
import threading
import unittest
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("start_workbench", SCRIPTS / "start-workbench.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)
LOCAL_KEYS = ("LIVECUT_DB_PASSWORD", "LIVECUT_DB_ROOT_PASSWORD", "LIVECUT_WORKER_API_KEY")
SECRET_MARKER = "test-secret-that-must-not-be-printed"


class DockerCommands:
    def __init__(self, port="127.0.0.1:18181", *, engine="linux", context="unix:///var/run/docker.sock",
                 config_ok=True):
        self.port = port
        self.engine = engine
        self.context = context
        self.config_ok = config_ok
        self.commands = []
        self.directories = []

    def __call__(self, command, **kwargs):
        args = [str(value) for value in command]
        self.commands.append(args)
        self.directories.append(Path(kwargs["cwd"]))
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
        else:
            raise AssertionError(f"Unexpected launcher command {args}")
        if not kwargs.get("text", False) and not kwargs.get("encoding"):
            output = output.encode()
        if code and kwargs.get("check"):
            raise subprocess.CalledProcessError(code, args, output=output, stderr=output)
        return subprocess.CompletedProcess(args, code, stdout=output, stderr=output)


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

    def invoke(self, *args, docker=None, env=None):
        stdout, stderr = io.StringIO(), io.StringIO()
        with (patch.dict(os.environ, env or {}, clear=True), patch.object(subprocess, "run", side_effect=docker),
              patch.object(shutil, "which", return_value="docker"), patch.object(webbrowser, "open", return_value=True) as opened,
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
        self.assertEqual(opened, [])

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
            status, _, opened = self.invoke("--no-browser", docker=docker)
            self.assertEqual(status, 0)
            self.assertEqual(opened, [])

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


if __name__ == "__main__":
    unittest.main()
