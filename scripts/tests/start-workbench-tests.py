"""Test the full Docker workbench launcher without starting containers."""
from __future__ import annotations

import contextlib
import hashlib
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
import urllib.error
import warnings
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

SCRIPTS = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("start_workbench", SCRIPTS / "start-workbench.py")
launcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(launcher)
LOCAL_KEYS = ("LIVECUT_DB_PASSWORD", "LIVECUT_DB_ROOT_PASSWORD", "LIVECUT_WORKER_API_KEY")
SECRET_MARKER = "test-secret-that-must-not-be-printed"
DEMO_JOB = "c6645b14-bbde-4226-bdc4-553adf1abc85"


class DockerCommands:
    def __init__(self, port="127.0.0.1:18181", *, engine="linux", context="unix:///var/run/docker.sock",
                 compose_version="2.39.0", unavailable_command=None, config_ok=True, config_json=None,
                 text_result=None, text_returncode=0, text_error=None, demo_path=f"/?job={DEMO_JOB}"):
        self.port = port
        self.engine = engine
        self.context = context
        self.compose_version = compose_version
        self.unavailable_command = unavailable_command
        self.config_ok = config_ok
        self.config_json = config_json
        self.text_result = text_result
        self.text_returncode = text_returncode
        self.text_error = text_error
        self.demo_path = demo_path
        self.commands = []
        self.directories = []
        self.options = []

    def __call__(self, command, **kwargs):
        args = [str(value) for value in command]
        self.commands.append(args)
        self.directories.append(Path(kwargs["cwd"]))
        self.options.append(kwargs)
        if self.unavailable_command is not None and args[1] == self.unavailable_command:
            raise OSError(SECRET_MARKER)
        code = 0
        if args[1:3] == ["compose", "version"]:
            output = self.compose_version + "\n"
        elif args[1:3] == ["context", "inspect"]:
            output = self.context + "\n"
        elif args[1:3] == ["context", "show"]:
            output = "default\n"
        elif args[1:2] == ["info"] or args[1:2] == ["version"]:
            output = self.engine + "\n"
        elif args[-2:] == ["config", "--quiet"]:
            output = "" if self.config_ok else SECRET_MARKER
            code = int(not self.config_ok)
        elif args[-3:] == ["config", "--format", "json"]:
            output = self.config_json(args, kwargs) if callable(self.config_json) else self.config_json
            output = output if isinstance(output, str) else json.dumps(output)
            code = int(not self.config_ok)
        elif args[-3:] in (["port", "workbench", "8080"], ["port", "demo", "8080"]):
            output = self.port + "\n"
        elif args[-5:] == ["exec", "-T", "demo", "cat", "/tmp/livecut-demo-ready"]:
            output = self.demo_path + "\n"
        elif args[-4:] == ["stop", "--timeout", "5", "local-model"] or args[-1] == "down":
            output = ""
        elif args[-5:] == ["up", "--build", "--wait", "--wait-timeout", "180"]:
            output = ""
        elif args[-8:-4] == ["exec", "-T", "worker", "/app/.venv/bin/python"] or args[-7:] == [
                "exec", "-T", "worker", "/app/.venv/bin/python", "-m", "livecut", "check-text"]:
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
              patch.object(shutil, "which", return_value="docker"),
              patch.object(webbrowser, "open", return_value=browser_ok,
                           side_effect=browser_ok if callable(browser_ok) else None) as opened,
              contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr)):
            if docker is None:
                subprocess.run.side_effect = AssertionError("Unexpected Docker call")
            result = launcher.main(["--env-file", str(self.env_file), *args])
        return result, stdout.getvalue() + stderr.getvalue(), opened.call_args_list

    def configure(self, answers, *, key=SECRET_MARKER, docker=None, env=None, operation="--configure-text",
                  launch_options=(), browser_ok=True):
        with (patch("builtins.input", side_effect=answers),
              patch("getpass.getpass", side_effect=key if isinstance(key, BaseException) or callable(key) else None,
                    return_value=key) as secure):
            result = self.invoke(operation, *launch_options, docker=docker, env=env, browser_ok=browser_ok)
        return (*result, secure.call_count)

    @staticmethod
    def configured_worker(style, base, model, key=SECRET_MARKER):
        return {"services": {"worker": {"environment": {
            "LIVECUT_TEXT_API_STYLE": style, "LIVECUT_TEXT_BASE_URL": base,
            "LIVECUT_TEXT_MODEL": model, "LIVECUT_TEXT_API_KEY": key.replace("$", "$$"),
        }}, "workbench": {"environment": {"LIVECUT_TEXT_MODEL": model}}}}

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

    def test_demo_launches_the_prepared_job_without_workbench_settings(self):
        file = self.env_file.with_name("docker-demo.compose.json")
        file.write_text("{}", encoding="utf-8")
        job_path = f"/api/jobs/{DEMO_JOB}"
        routes = {"/api/workbench-mode": (200, {"demo": True}),
                  job_path: (200, {"id": DEMO_JOB, "status": "REVIEW_READY"})}
        env = {"COMPOSE_PROJECT_NAME": "workbench", "COMPOSE_FILE": "other.yml", "COMPOSE_PROFILES": "other",
               "LIVECUT_TEXT_API_KEY": SECRET_MARKER, "DASHSCOPE_API_KEY": SECRET_MARKER,
               "OSS_ACCESS_KEY_SECRET": SECRET_MARKER, "LIVECUT_DEMO_HOST_PORT": "18189"}
        with patch.object(launcher, "DEMO_COMPOSE_FILE", file), loopback(routes) as (port, requests):
            docker = DockerCommands(port=f"127.0.0.1:{port}")
            result, output, opened = self.invoke("--demo", docker=docker, env=env)
        url = f"http://127.0.0.1:{port}/?job={DEMO_JOB}"
        self.assertEqual(result, 0, output)
        self.assertIn(url, output)
        self.assertEqual(opened[0].args, (url,))
        self.assertEqual(requests, ["/api/workbench-mode", job_path])
        for command, options in zip(docker.commands[-3:], docker.options[-3:], strict=True):
            self.assertEqual(command[:6], ["docker", "compose", "-p", "livecut-demo-remote", "-f", str(file)])
            self.assertEqual(options["env"], {"COMPOSE_DISABLE_ENV_FILE": "1", "LIVECUT_DEMO_HOST_PORT": "18189"})
        self.assertEqual(list(self.env_file.parent.iterdir()), [file])

    def test_demo_never_opens_an_unverified_job(self):
        file = self.env_file.with_name("docker-demo.compose.json")
        file.write_text("{}", encoding="utf-8")
        for binding, path, mode, job_status in (
            ("0.0.0.0:18180", f"/?job={DEMO_JOB}", True, "REVIEW_READY"),
            ("127.0.0.1:18180", "https://example.invalid/", True, "REVIEW_READY"),
            ("127.0.0.1:18180", f"/?job={DEMO_JOB}", False, "REVIEW_READY"),
            ("127.0.0.1:18180", f"/?job={DEMO_JOB}", True, "RUNNING"),
        ):
            with (self.subTest(binding=binding, path=path, mode=mode, job_status=job_status),
                  patch.object(launcher, "DEMO_COMPOSE_FILE", file),
                  patch.object(launcher, "get_snapshot", side_effect=[{"demo": mode}, {"id": DEMO_JOB, "status": job_status}])):
                result, output, opened = self.invoke("--demo", docker=DockerCommands(port=binding, demo_path=path))
                self.assertEqual(result, 1, output)
                self.assertEqual(opened, [])
                self.assertNotIn("example.invalid", output)

    def test_stop_demo_only_stops_its_compose_project(self):
        file = self.env_file.with_name("docker-demo.compose.json")
        file.write_text("{}", encoding="utf-8")
        docker = DockerCommands()
        with patch.object(launcher, "DEMO_COMPOSE_FILE", file):
            result, output, opened = self.invoke("--stop-demo", docker=docker)
        self.assertEqual(result, 0, output)
        self.assertEqual(opened, [])
        self.assertEqual(len(docker.commands), 4)
        self.assertEqual(docker.commands[-1], ["docker", "compose", "-p", "livecut-demo-remote", "-f", str(file), "down"])
        self.assertFalse(self.env_file.exists())

    def diagnose(self, docker, *, env=None):
        with (patch("builtins.input", side_effect=AssertionError("Unexpected prompt")),
              patch("getpass.getpass", side_effect=AssertionError("Unexpected key prompt")),
              patch.object(launcher, "get_snapshot", side_effect=AssertionError("Unexpected API call"))):
            exit_code, output, opened = self.invoke("--diagnose", docker=docker, env=env)
        self.assertEqual(opened, [])
        self.assertNotIn(SECRET_MARKER, output)
        self.assertNotIn(str(self.env_file.parent), output)
        self.assertEqual(len(output.splitlines()), 1, output)
        report = json.loads(output)
        self.assertEqual(set(report), {"schema", "platform", "python_version", "workbench_revision", "compose_version",
                                       "docker_engine", "settings", "result"})
        self.assertEqual(report["schema"], 1)
        self.assertEqual(report["python_version"], ".".join(map(str, sys.version_info[:3])))
        self.assertEqual(report["platform"], {"win32": "windows", "darwin": "macos", "linux": "linux"}.get(sys.platform, "other"))
        self.assertFalse(any("up" in args or "exec" in args for args in docker.commands))
        return exit_code, report

    def test_diagnose_is_shareable_and_read_only_with_missing_or_existing_settings(self):
        docker = DockerCommands(compose_version="v5.0.2", context="npipe:////./pipe/dockerDesktopLinuxEngine")
        exit_code, report = self.diagnose(docker, env={"LIVECUT_TEXT_API_KEY": SECRET_MARKER})
        self.assertEqual(exit_code, 0)
        self.assertEqual(report["result"], "SETTINGS_MISSING")
        self.assertEqual(report["settings"], "MISSING")
        self.assertEqual(report["docker_engine"], "LINUX")
        self.assertEqual(report["compose_version"], "5.0.2")
        self.assertIsNone(report["workbench_revision"])
        self.assertEqual([args[1] for args in docker.commands], ["compose", "context", "info"])
        self.assertFalse(self.env_file.exists())
        self.assertEqual(list(self.env_file.parent.iterdir()), [])

        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes() + f"\nLIVECUT_TEXT_API_KEY={SECRET_MARKER}\n".encode()
        self.env_file.write_bytes(original)
        for valid in (True, False):
            with self.subTest(valid=valid):
                docker = DockerCommands(compose_version="2.39.4-desktop.1", config_ok=valid)
                exit_code, report = self.diagnose(docker)
                self.assertEqual(exit_code, 0 if valid else 1)
                self.assertEqual(report["result"], "READY" if valid else "SETTINGS_INVALID")
                self.assertEqual(report["settings"], "VALID" if valid else "INVALID")
                self.assertEqual(report["docker_engine"], "LINUX")
                self.assertEqual(report["compose_version"], "2.39.4")
                self.assertEqual(docker.commands[-1][-2:], ["config", "--quiet"])
                self.assertEqual(docker.commands[-1][docker.commands[-1].index("--env-file") + 1], str(self.env_file))
                self.assertEqual(len(docker.commands), 4)
                self.assertEqual(self.env_file.read_bytes(), original)
                self.assertEqual(list(self.env_file.parent.iterdir()), [self.env_file])

    def test_diagnose_distinguishes_setup_blockers_without_leaking_subprocess_or_shell_values(self):
        cases = [
            ("missing Compose", {"unavailable_command": "compose"}, {}, "COMPOSE_UNAVAILABLE", None, "NOT_CHECKED", 1),
            ("unrecognized version", {"compose_version": f"2.17.0 {SECRET_MARKER}"}, {},
             "COMPOSE_VERSION_UNKNOWN", None, "NOT_CHECKED", 1),
            ("old version", {"compose_version": "v2.16.9"}, {}, "COMPOSE_TOO_OLD", "2.16.9", "NOT_CHECKED", 1),
            ("explicit remote override", {}, {"DOCKER_HOST": f"ssh://{SECRET_MARKER}.invalid"},
             "DOCKER_NON_LOCAL", None, "NON_LOCAL", 0),
            ("remote active context", {"context": f"ssh://{SECRET_MARKER}.invalid"}, {},
             "DOCKER_NON_LOCAL", "2.39.0", "NON_LOCAL", 2),
            ("context access failure", {"unavailable_command": "context"}, {},
             "DOCKER_CONTEXT_UNAVAILABLE", "2.39.0", "UNAVAILABLE", 2),
            ("engine not running", {"unavailable_command": "info"}, {},
             "DOCKER_ENGINE_UNAVAILABLE", "2.39.0", "UNAVAILABLE", 3),
            ("Windows containers", {"engine": "windows"}, {}, "DOCKER_NOT_LINUX", "2.39.0", "WINDOWS", 3),
            ("unrecognized Docker engine", {"engine": SECRET_MARKER}, {},
             "DOCKER_NOT_LINUX", "2.39.0", "UNKNOWN", 3),
        ]
        for existing in (False, True):
            original = f"# local configuration\nLIVECUT_TEXT_API_KEY={SECRET_MARKER}\n".encode() if existing else None
            if original:
                self.env_file.write_bytes(original)
            for name, options, env, result, version, engine, command_count in cases:
                with self.subTest(name=name, existing=existing):
                    docker = DockerCommands(**options)
                    exit_code, report = self.diagnose(docker, env=env)
                    self.assertEqual(exit_code, 1)
                    self.assertEqual(report["result"], result)
                    self.assertEqual(report["compose_version"], version)
                    self.assertEqual(report["docker_engine"], engine)
                    self.assertEqual(report["settings"], "NOT_CHECKED" if existing else "MISSING")
                    self.assertEqual(len(docker.commands), command_count)
                    self.assertEqual(self.env_file.read_bytes() if self.env_file.exists() else None, original)

    def test_diagnose_only_discloses_a_commit_pinned_to_the_official_workbench_build_context(self):
        path = self.env_file.parent / "compose.workbench.yml"
        revision = "a90f74a3b7d8711ccea48744b01b5782047863e7"
        official = "https://github.com/Lshiii/LiveCut-AI.git"
        contexts = [
            (f"{official}#{revision}", revision, revision),
            (f"{official}#{revision}", "c" * 40, None),
            ("..", revision, None),
            (f"{official}#main", revision, None),
            (f"{official}#{revision}:subdirectory", revision, None),
            (f"{official}#{revision.upper()}", revision.upper(), None),
            (f"{official}.invalid#{revision}", revision, None),
            (f"https://{SECRET_MARKER}@github.com/Lshiii/LiveCut-AI.git#{revision}", revision, None),
        ]
        with patch.object(launcher, "COMPOSE_FILE", path):
            for context, label, expected in contexts:
                with self.subTest(context=context, label=label):
                    build = {"context": context, "labels": {"org.opencontainers.image.revision": label}}
                    config = {"services": {"workbench": {"build": build}}}
                    path.write_text(json.dumps(config), encoding="utf-8")
                    exit_code, report = self.diagnose(DockerCommands())
                    self.assertEqual(exit_code, 0)
                    self.assertEqual(report["workbench_revision"], expected)
            path.write_text(f"invalid: {SECRET_MARKER}", encoding="utf-8")
            _, report = self.diagnose(DockerCommands())
            self.assertIsNone(report["workbench_revision"])

    def test_compose_minimum_applies_before_model_prompt_configuration_or_start(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes()
        for arguments in [("--setup",), ("--check",), ("--check-text",), ()]:
            with self.subTest(arguments=arguments):
                docker = DockerCommands(compose_version="2.16.9")
                with patch("builtins.input", side_effect=AssertionError("Unexpected prompt")):
                    exit_code, output, opened = self.invoke(*arguments, docker=docker)
                self.assertEqual(exit_code, 1)
                self.assertIn("2.17", output)
                self.assertEqual(len(docker.commands), 1)
                self.assertEqual(docker.commands[0][1:], ["compose", "version", "--short"])
                self.assertEqual(opened, [])
                self.assertEqual(self.env_file.read_bytes(), original)

    def test_diagnose_is_mutually_exclusive_with_other_operations(self):
        for operation in ("--init", "--check", "--check-text", "--configure-text", "--setup"):
            with self.subTest(operation=operation), self.assertRaises(SystemExit) as raised:
                self.invoke("--diagnose", operation)
            self.assertEqual(raised.exception.code, 2)
        self.assertFalse(self.env_file.exists())

    def test_configure_text_initializes_missing_settings_and_validates_once_without_starting(self):
        staged = []

        def render(args, options):
            candidate = Path(args[args.index("--env-file") + 1])
            self.assertNotEqual(candidate, self.env_file)
            self.assertTrue(candidate.parent.samefile(self.env_file.parent))
            self.assertTrue(self.env_file.is_file(), "Initialization precedes staged Compose validation")
            original = self.env_file.read_bytes()
            self.assertNotIn(SECRET_MARKER.encode(), original, "The new key is not published before validation")
            self.assertIn(SECRET_MARKER.encode(), candidate.read_bytes())
            staged.append(candidate)
            self.assertTrue(options["capture_output"])
            self.assertTrue(options["check"])
            self.assertLessEqual(options["timeout"], 12)
            return self.configured_worker("dashscope", "", "qwen-plus")

        docker = DockerCommands(config_json=render)
        status, output, opened, prompted = self.configure(["1", ""], docker=docker)
        self.assertEqual(status, 0, output)
        self.assertEqual(prompted, 1)
        self.assertEqual(opened, [])
        self.assertEqual(len(docker.commands), 1)
        self.assertEqual(docker.commands[0][-3:], ["config", "--format", "json"])
        self.assertTrue(all(path == SCRIPTS.parent for path in docker.directories))
        updated = self.env_file.read_bytes()
        self.assertEqual(updated.count(launcher.TEXT_CONFIG_BEGIN.encode()), 1)
        self.assertEqual(updated.count(launcher.TEXT_CONFIG_END.encode()), 1)
        self.assertIn(b"DASHSCOPE_API_KEY=\n", updated, "Text-only setup does not opt into paid automatic transcription")
        self.assertNotIn(SECRET_MARKER, output)
        self.assertIn("--check-text", output)
        self.assertTrue(all(not candidate.exists() for candidate in staged))

    def test_configure_text_preserves_other_bytes_and_atomically_replaces_only_its_managed_block(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes() + "# 保留其他配置\r\nUNRELATED='original value'\r\n".encode()
        self.env_file.write_bytes(original)
        secret = SECRET_MARKER + "$literal"
        staged = []

        def render(args, _options):
            self.assertEqual(self.env_file.read_bytes(), original)
            candidate = Path(args[args.index("--env-file") + 1])
            staged.append(candidate)
            self.assertTrue(candidate.read_bytes().startswith(original))
            self.assertIn(b"$$literal", candidate.read_bytes())
            return self.configured_worker("openai", "https://api.deepseek.com", "deepseek-flash", secret)

        docker = DockerCommands(config_json=render)
        with patch.object(os, "replace", wraps=os.replace) as replace:
            status, output, opened, _ = self.configure(["2", ""], key=secret, docker=docker)
        self.assertEqual(status, 0, output)
        self.assertEqual(opened, [])
        self.assertEqual(replace.call_count, 1)
        self.assertEqual(Path(replace.call_args.args[0]), staged[0])
        self.assertTrue(Path(replace.call_args.args[1]).samefile(self.env_file))
        self.assertNotIn(secret, output)
        self.assertNotIn(SECRET_MARKER, output)
        first = self.env_file.read_bytes()
        suffix = b"# another local setting after the managed block\r\nKEEP_AFTER=yes\r\n"
        self.env_file.write_bytes(first + suffix)
        docker = DockerCommands(config_json=self.configured_worker("openai", "https://provider.example/v1", "custom-model"))
        status, output, _, _ = self.configure(["3", "https://provider.example/v1", "custom-model"], docker=docker)
        self.assertEqual(status, 0, output)
        updated = self.env_file.read_bytes()
        self.assertTrue(updated.startswith(original))
        self.assertTrue(updated.endswith(suffix))
        self.assertEqual(updated.count(launcher.TEXT_CONFIG_BEGIN.encode()), 1)
        self.assertEqual(updated.count(launcher.TEXT_CONFIG_END.encode()), 1)
        self.assertNotIn(b"$$literal", updated)
        self.assertTrue(all(not candidate.exists() for candidate in staged))

    def test_configure_text_rejects_unsafe_input_before_initializing_or_contacting_docker(self):
        cases = [
            (["4"], SECRET_MARKER), (["1", "bad model"], SECRET_MARKER),
            (["3", "http://provider.example/v1"], SECRET_MARKER),
            (["3", "https://user:password@provider.example/v1"], SECRET_MARKER),
            (["3", f"https://provider.example/v1?key={SECRET_MARKER}"], SECRET_MARKER),
            (["3", "https://provider.example:bad/v1"], SECRET_MARKER),
            (["3", "https://provider.example/v1", ""], SECRET_MARKER),
            (["2", ""], ""), (["2", ""], "key with spaces"),
            (["2", ""], SECRET_MARKER + "\nINJECTED=yes"), (["2", ""], SECRET_MARKER + "\x00"),
        ]
        for answers, key in cases:
            with self.subTest(answers=answers[:1], key_length=len(key)):
                status, output, opened, _ = self.configure(answers, key=key)
                self.assertEqual(status, 1, output)
                self.assertFalse(self.env_file.exists())
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])

    def test_configure_text_cancel_and_insecure_getpass_leave_existing_settings_untouched(self):
        import getpass

        def insecure_getpass(_prompt):
            warnings.warn(SECRET_MARKER, getpass.GetPassWarning)
            self.fail("An insecure getpass fallback must not continue to echo-enabled input")

        for existing in (False, True):
            if existing:
                self.assertEqual(self.invoke("--init")[0], 0)
            original = self.env_file.read_bytes() if existing else None
            for answers, key, expected in [
                ([EOFError()], SECRET_MARKER, 1), (["2", EOFError()], SECRET_MARKER, 1),
                ([KeyboardInterrupt()], SECRET_MARKER, 130),
                (["2", ""], EOFError(), 1), (["2", ""], KeyboardInterrupt(), 130),
                (["2", ""], getpass.GetPassWarning(SECRET_MARKER), 1),
                (["2", ""], insecure_getpass, 1),
            ]:
                with self.subTest(existing=existing, expected=expected, failure=type(key).__name__):
                    status, output, opened, _ = self.configure(answers, key=key)
                    self.assertEqual(status, expected, output)
                    self.assertEqual(self.env_file.read_bytes() if self.env_file.exists() else None, original)
                    self.assertNotIn(SECRET_MARKER, output)
                    self.assertEqual(opened, [])

    def test_configure_text_does_not_rewrite_an_edited_or_unreadable_existing_managed_block(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        prefix = self.env_file.read_bytes()
        begin, end = launcher.TEXT_CONFIG_BEGIN, launcher.TEXT_CONFIG_END
        for broken in [f"{begin}\n", f"{end}\n{begin}\n", f"{begin}\n{begin}\n{end}\n",
                       f"{begin}\nUNRELATED=do-not-delete\n{end}\n"]:
            original = prefix + broken.encode()
            self.env_file.write_bytes(original)
            status, output, opened, _ = self.configure(["2", ""])
            self.assertEqual(status, 1, output)
            self.assertEqual(self.env_file.read_bytes(), original)
            self.assertNotIn(SECRET_MARKER, output)
            self.assertEqual(opened, [])
        self.env_file.write_bytes(prefix + b"\xff")
        status, output, _, _ = self.configure(["2", ""])
        self.assertEqual(status, 1, output)
        self.assertEqual(self.env_file.read_bytes(), prefix + b"\xff")
        self.assertNotIn(SECRET_MARKER, output)

    def test_configure_text_rejects_compose_errors_and_effective_worker_mismatches_without_publishing(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes()
        valid = self.configured_worker("openai", "https://api.deepseek.com", "deepseek-flash")
        mismatch = self.configured_worker("openai", "https://api.deepseek.com", "overridden-by-shell")
        for payload, succeeds in [(valid, False), (mismatch, True), ({}, True), ([], True),
                                  (SECRET_MARKER, True), (json.dumps(valid) + "\n" + json.dumps(valid), True)]:
            with self.subTest(payload_type=type(payload).__name__, succeeds=succeeds):
                docker = DockerCommands(config_ok=succeeds, config_json=payload)
                status, output, opened, _ = self.configure(["2", ""], docker=docker)
                self.assertEqual(status, 1, output)
                self.assertEqual(self.env_file.read_bytes(), original)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(opened, [])
                self.assertEqual(len(docker.commands), 1)
                self.assertFalse(Path(docker.commands[0][docker.commands[0].index("--env-file") + 1]).exists())

    def test_configure_text_does_not_overwrite_a_concurrent_local_edit(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes()
        changed = original + b"# concurrent editor change\n"

        def render(_args, _options):
            self.env_file.write_bytes(changed)
            return self.configured_worker("openai", "https://api.deepseek.com", "deepseek-flash")

        status, output, _, _ = self.configure(["2", ""], docker=DockerCommands(config_json=render))
        self.assertEqual(status, 1, output)
        self.assertEqual(self.env_file.read_bytes(), changed)
        self.assertNotIn(SECRET_MARKER, output)

    def test_configure_text_atomic_replace_failure_is_redacted_and_preserves_the_original(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes()
        docker = DockerCommands(config_json=self.configured_worker("openai", "https://api.deepseek.com", "deepseek-flash"))
        with patch.object(os, "replace", side_effect=OSError(SECRET_MARKER)):
            status, output, opened, _ = self.configure(["2", ""], docker=docker)
        self.assertEqual(status, 1, output)
        self.assertEqual(self.env_file.read_bytes(), original)
        self.assertNotIn(SECRET_MARKER, output)
        self.assertEqual(opened, [])
        self.assertFalse(Path(docker.commands[0][docker.commands[0].index("--env-file") + 1]).exists())

    def test_setup_validates_then_starts_once_and_opens_the_ready_workbench(self):
        key = SECRET_MARKER + "$"
        routes = {
            "/actuator/health": (200, {"status": "UP"}),
            "/api/executors": (200, {
                "workers": [{"worker_id": "workbench-worker", "status": "ONLINE"}],
                "analysis_readiness": {"text": "CONFIGURED", "asr": "MISSING"},
            }),
        }
        engine_probes = [
            ["compose", "version", "--short"],
            ["context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
            ["info", "--format", "{{.OSType}}"],
        ]

        def hidden_key(_prompt):
            self.assertEqual([args[1:] for args in docker.commands], engine_probes)
            self.assertFalse(self.env_file.exists())
            return key

        def render(args, options):
            candidate = Path(args[args.index("--env-file") + 1])
            self.assertNotEqual(candidate, self.env_file)
            self.assertNotIn(SECRET_MARKER.encode(), self.env_file.read_bytes())
            self.assertIn(f"{SECRET_MARKER}$$".encode(), candidate.read_bytes())
            self.assertTrue(options["capture_output"])
            return self.configured_worker("openai", "https://api.deepseek.com", "deepseek-flash", key)

        with loopback(routes) as (port, requests):
            def open_when_ready(_url):
                self.assertEqual(requests, ["/actuator/health", "/api/executors"])
                return True

            docker = DockerCommands(port=f"127.0.0.1:{port}", config_json=render)
            status, output, opened, prompted = self.configure(["2", ""], key=hidden_key, docker=docker,
                                                              operation="--setup", browser_ok=open_when_ready)

        self.assertEqual(status, 0, output)
        self.assertEqual(prompted, 1)
        self.assertEqual([args[1:] for args in docker.commands[:3]], engine_probes)
        staged, validated, stopped, started, published = docker.commands[3:]
        self.assertEqual(staged[-3:], ["config", "--format", "json"])
        self.assertFalse(Path(staged[staged.index("--env-file") + 1]).exists())
        self.assertEqual(validated[-2:], ["config", "--quiet"])
        self.assertEqual(stopped[-6:], ["--profile", "local-model", "stop", "--timeout", "5", "local-model"])
        self.assertEqual(started[-5:], ["up", "--build", "--wait", "--wait-timeout", "180"])
        self.assertEqual(published[-3:], ["port", "workbench", "8080"])
        for args in (validated, started, published):
            self.assertEqual(args[args.index("--env-file") + 1], str(self.env_file))
        self.assertEqual(requests, ["/actuator/health", "/api/executors"])
        self.assertEqual([call.args for call in opened], [(f"http://127.0.0.1:{port}/",)])
        self.assertIn("Text analysis: CONFIGURED", output)
        self.assertIn("Automatic transcription: MISSING", output)
        self.assertNotIn(SECRET_MARKER, output)
        self.assertNotIn(SECRET_MARKER, repr(docker.commands))
        self.assertIn(b"DASHSCOPE_API_KEY=\n", self.env_file.read_bytes())

    def test_setup_failure_never_starts_the_workbench(self):
        self.assertEqual(self.invoke("--init")[0], 0)
        original = self.env_file.read_bytes()
        overridden = self.configured_worker("openai", "https://api.deepseek.com", "different-model")
        cases = [
            ("remote DOCKER_HOST", {"DOCKER_HOST": "tcp://192.0.2.1:2375"}, DockerCommands(),
             AssertionError("Unexpected prompt"), SECRET_MARKER, 1, 0, 0),
            ("remote context", {}, DockerCommands(context="ssh://remote.invalid"),
             AssertionError("Unexpected prompt"), SECRET_MARKER, 1, 0, 2),
            ("non-Linux engine", {}, DockerCommands(engine="windows"),
             AssertionError("Unexpected prompt"), SECRET_MARKER, 1, 0, 3),
            ("cancel", {}, DockerCommands(), ["2", ""], KeyboardInterrupt(), 130, 1, 3),
            ("bad URL", {}, DockerCommands(), ["3", f"http://provider.invalid/?key={SECRET_MARKER}"],
             SECRET_MARKER, 1, 0, 3),
            ("invalid composed configuration", {}, DockerCommands(config_ok=False),
             ["2", ""], SECRET_MARKER, 1, 1, 4),
            ("effective override", {}, DockerCommands(config_json=overridden),
             ["2", ""], SECRET_MARKER, 1, 1, 4),
        ]
        for name, env, docker, answers, key, expected, key_prompts, command_count in cases:
            with self.subTest(name=name):
                status, output, opened, prompted = self.configure(answers, key=key, docker=docker, env=env,
                                                                  operation="--setup")
                self.assertEqual(status, expected, output)
                self.assertEqual(prompted, key_prompts)
                self.assertEqual(len(docker.commands), command_count)
                self.assertFalse(any("up" in args or "exec" in args for args in docker.commands))
                self.assertEqual(opened, [])
                self.assertEqual(self.env_file.read_bytes(), original)
                self.assertNotIn(SECRET_MARKER, output)
                self.assertEqual(list(self.env_file.parent.glob(".env.workbench-*")), [])

    def test_setup_preserves_saved_configuration_when_browser_cannot_open(self):
        routes = {
            "/actuator/health": (200, {"status": "UP"}),
            "/api/executors": (200, {"workers": [{"worker_id": "workbench-worker", "status": "ONLINE"}]}),
        }
        with loopback(routes) as (port, requests):
            docker = DockerCommands(port=f"127.0.0.1:{port}",
                                    config_json=self.configured_worker("dashscope", "", "qwen-plus"))
            status, output, opened, _ = self.configure(["1", ""], docker=docker, operation="--setup",
                                                       launch_options=("--require-browser",), browser_ok=False)

        self.assertEqual(status, 1, output)
        url = f"http://127.0.0.1:{port}/"
        self.assertEqual([call.args for call in opened], [(url,)])
        self.assertEqual(requests, ["/actuator/health", "/api/executors"])
        self.assertIn(url, output)
        self.assertIn("Open the Workbench URL in your browser.", output)
        self.assertIn(SECRET_MARKER.encode(), self.env_file.read_bytes())
        self.assertNotIn(SECRET_MARKER, output)

    def test_setup_is_mutually_exclusive_with_other_operations(self):
        for operation in ("--init", "--check", "--check-text", "--configure-text"):
            with self.subTest(operation=operation), self.assertRaises(SystemExit) as raised:
                self.invoke("--setup", operation)
            self.assertEqual(raised.exception.code, 2)
        self.assertFalse(self.env_file.exists())

    def test_text_check_requires_existing_settings_without_initializing_or_starting(self):
        status, output, opened = self.invoke("--check-text")
        self.assertEqual(status, 1, output)
        self.assertIn("--init", output)
        self.assertFalse(self.env_file.exists())
        self.assertEqual(opened, [])

    def test_local_start_uses_the_selected_model_without_editing_the_saved_provider(self):
        launcher.initialize(self.env_file)
        original = self.env_file.read_bytes()
        path = self.env_file.with_name("my local model.gguf")
        path.write_bytes(b"GGUFmodel test fixture")
        alias = "livecut-local-" + hashlib.sha256(path.read_bytes()).hexdigest()
        docker = DockerCommands()

        def handle(args, **kwargs):
            if "--profile" in args:
                overlay = Path(args[args.index("--profile") - 1])
                worker = json.loads(overlay.read_text(encoding="utf-8"))["services"]["worker"]
                self.assertEqual(worker["depends_on"], {"local-model": {"condition": "service_healthy", "restart": True}})
            return docker(args, **kwargs)

        with (patch.object(launcher, "readiness", return_value={"text": "CONFIGURED"}),
              patch("getpass.getpass", side_effect=AssertionError("Unexpected key prompt"))):
            status, output, opened = self.invoke("--local-model", str(path), docker=handle, env={
                "COMPOSE_PROFILES": "other-profile", "LIVECUT_TEXT_MODEL": "cloud", "LIVECUT_TEXT_API_KEY": SECRET_MARKER,
                "LIVECUT_TEXT_FALLBACK_MODELS": "cloud-fallback", "LIVECUT_TEXT_FALLBACK_API_KEY": SECRET_MARKER,
            })
        self.assertEqual(status, 0, output)
        self.assertEqual(self.env_file.read_bytes(), original)
        self.assertEqual([call.args for call in opened], [("http://127.0.0.1:18181/",)])
        self.assertNotIn(SECRET_MARKER, output)
        stages = [(args, kw["env"]) for args, kw in zip(docker.commands, docker.options, strict=True) if "--profile" in args]
        self.assertEqual(len(stages), 3)
        for args, env in stages:
            self.assertEqual(args[args.index("--profile") + 1], "local-model")
            for key, expected in {
                "COMPOSE_PROFILES": "", "LIVECUT_LOCAL_MODEL_FILE": str(path.resolve()), "LIVECUT_LOCAL_MODEL_ALIAS": alias,
                "LIVECUT_TEXT_API_STYLE": "local-openai", "LIVECUT_TEXT_BASE_URL": "http://127.0.0.1:11434/v1",
                "LIVECUT_TEXT_MODEL": alias, "LIVECUT_TEXT_API_KEY": "", "LIVECUT_TEXT_FALLBACK_MODELS": "",
                "LIVECUT_TEXT_FALLBACKS_JSON": "[]", "LIVECUT_TEXT_FALLBACK_API_KEY": "",
            }.items():
                self.assertEqual(env[key], expected)
            self.assertNotIn("exec", args)
            self.assertNotIn("stop", args)

    def test_invalid_local_model_cannot_start_docker_or_create_settings(self):
        model = self.env_file.with_name("wrong.gguf")
        model.write_bytes(b"other file")
        shard = self.env_file.with_name("model-00001-of-00002.gguf")
        shard.write_bytes(b"GGUF")
        for path in (model, shard, self.env_file.parent, self.env_file.with_name("missing.gguf")):
            with self.subTest(path=path):
                status, output, opened = self.invoke("--local-model", str(path))
                self.assertEqual(status, 1)
                self.assertIn("single-file .gguf", output)
                self.assertFalse(self.env_file.exists())
                self.assertFalse(opened)

    def test_explicit_local_setup_downloads_verifies_and_remembers_then_reuses_without_network(self):
        launcher.initialize(self.env_file)
        original = self.env_file.read_bytes()
        cache = self.env_file.with_name("新 model cache")
        contents = b"GGUF pinned chat model fixture"
        digest = hashlib.sha256(contents).hexdigest()
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        lock = target.with_suffix(target.suffix + ".lock")
        preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        docker = DockerCommands()
        response = io.BytesIO(contents)
        response.status = 206
        response.headers = {"Content-Range": f"bytes 0-{len(contents) - 1}/{len(contents)}"}
        response.geturl = lambda: launcher.DEFAULT_GGUF_MODEL_URL

        def open_download(request, **kwargs):
            self.assertTrue(any(command[1:2] == ["info"] or command[1:2] == ["version"] for command in docker.commands))
            self.assertFalse(any("up" in command for command in docker.commands))
            self.assertFalse(preference.exists())
            self.assertEqual(request.full_url, launcher.DEFAULT_GGUF_MODEL_URL)
            self.assertEqual(request.get_header("Range"), "bytes=0-")
            self.assertIsNone(request.get_header("Authorization"))
            return response

        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener") as opener,
              patch("builtins.input", side_effect=AssertionError("Unexpected path prompt")),
              patch("getpass.getpass", side_effect=AssertionError("Unexpected key prompt")),
              patch.object(launcher, "readiness", return_value={"text": "CONFIGURED"})):
            opener.return_value.open.side_effect = open_download
            code, output, opened = self.invoke("--setup-local-model", "--gguf-cache", str(cache), docker=docker,
                                               env={"LIVECUT_TEXT_API_KEY": SECRET_MARKER})
            self.assertEqual(code, 0, output)
            self.assertEqual([call.args for call in opened], [("http://127.0.0.1:18181/",)])
            self.assertEqual(json.loads(preference.read_bytes()), str(target.resolve()))
            self.assertEqual(target.read_bytes(), contents)
            self.assertEqual(set(cache.iterdir()), {target, lock})
            self.assertEqual(self.env_file.read_bytes(), original)
            self.assertNotIn(SECRET_MARKER, output)
            opener.return_value.open.assert_called_once()
            opener.side_effect = AssertionError("Unexpected model download")
            if os.name == "posix":
                self.assertEqual(target.stat().st_mode & 0o777, 0o644)
                target.chmod(0o600)  # A valid cache from the previous launcher remains reusable.
            for args in (("--setup-local-model", "--gguf-cache", str(cache), "--no-browser"), ("--no-browser",)):
                with self.subTest(args=args):
                    repeat = DockerCommands()
                    code, output, opened = self.invoke(*args, docker=repeat)
                    self.assertEqual(code, 0, output)
                    self.assertFalse(opened)
                    docker.commands.extend(repeat.commands)
                    docker.options.extend(repeat.options)
            if os.name == "posix":
                self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            opener.return_value.open.assert_called_once()
        local_starts = [options["env"] for command, options in zip(docker.commands, docker.options, strict=True)
                        if "up" in command]
        self.assertEqual(len(local_starts), 3)
        self.assertTrue(all(env["LIVECUT_TEXT_MODEL"] == "livecut-local-" + digest
                            and env["LIVECUT_LOCAL_MODEL_FILE"] == str(target.resolve())
                            and env["LIVECUT_TEXT_API_KEY"] == "" for env in local_starts))
        self.assertFalse(any("exec" in command or "stop" in command for command in docker.commands))

    def test_explicit_local_setup_blocks_bad_artifacts_and_never_clobbers_existing_cache(self):
        cache = self.env_file.with_name("cache")
        cache.mkdir()
        contents = b"GGUF correctly pinned test data"
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        lock = target.with_suffix(target.suffix + ".lock")
        target.write_bytes(b"GGUF pre-existing bytes")
        if os.name == "posix":
            target.chmod(0o600)
        preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        previous = json.dumps(str(self.env_file.with_name("prior.gguf"))).encode()
        preference.write_bytes(previous)
        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents),
                            DEFAULT_GGUF_MODEL_SHA256=hashlib.sha256(contents).hexdigest()),
              patch.object(launcher.urllib.request, "build_opener") as opener,
              patch.object(launcher, "readiness", side_effect=AssertionError("Unexpected startup readiness check"))):
            docker = DockerCommands()
            status, output, opened = self.invoke("--setup-local-model", "--gguf-cache", str(cache), docker=docker)
            self.assertEqual(status, 1, output)
            opener.assert_not_called()
            self.assertEqual(target.read_bytes(), b"GGUF pre-existing bytes")
            if os.name == "posix":
                self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertFalse(any("up" in command for command in docker.commands))
            self.assertEqual(preference.read_bytes(), previous)
            self.assertFalse(self.env_file.exists())
            self.assertFalse(opened)
            target.unlink()
            downloads = {"long": (200, contents + b"x"),
                         "hash mismatch": (200, b"GGUF" + bytes(len(contents) - 4)),
                         "partial response": (206, contents),
                         "interrupted": (200, urllib.error.URLError(SECRET_MARKER))}
            for name, (http_status, payload) in downloads.items():
                with self.subTest(name=name):
                    docker = DockerCommands()
                    if isinstance(payload, Exception):
                        opener.return_value.open.side_effect = payload
                    else:
                        response = io.BytesIO(payload)
                        response.status = http_status
                        response.headers = ({"Content-Range": f"bytes 1-{len(contents) - 1}/{len(contents)}"}
                                            if http_status == 206 else {})
                        response.geturl = lambda: launcher.DEFAULT_GGUF_MODEL_URL
                        opener.return_value.open.return_value = response
                    code, output, opened = self.invoke("--setup-local-model", "--gguf-cache", str(cache), docker=docker)
                    self.assertEqual(code, 1, output)
                    self.assertNotIn(SECRET_MARKER, output)
                    self.assertFalse(any("up" in command for command in docker.commands))
                    self.assertEqual(list(cache.iterdir()), [lock])
                    self.assertEqual(preference.read_bytes(), previous)
                    self.assertFalse(self.env_file.exists())
                    self.assertFalse(opened)

    def test_default_gguf_resumes_at_the_last_saved_byte_after_a_short_read_or_timeout(self):
        contents = b"GGUF pinned model fixture with a known end"
        digest = hashlib.sha256(contents).hexdigest()
        last_byte = len(contents) - 1
        first_end, interrupted_end = 8, 17

        def ranged(start, end, body):
            response = io.BytesIO(body)
            response.status = 206
            response.headers = {"Content-Range": f"bytes {start}-{end}/{len(contents)}"}
            return response

        for failure in ("short-read", "timeout"):
            with self.subTest(failure=failure):
                cache = self.env_file.with_name(failure)
                target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
                part = target.with_suffix(target.suffix + ".part")
                first = ranged(0, first_end - 1, contents[:first_end])
                interrupted_bytes = contents[first_end:interrupted_end]
                interrupted = ranged(first_end, last_byte, interrupted_bytes)
                if failure == "timeout":
                    interrupted.read1 = Mock(side_effect=[interrupted_bytes, TimeoutError(SECRET_MARKER)])
                last = ranged(interrupted_end, last_byte, contents[interrupted_end:])
                with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents),
                                     DEFAULT_GGUF_MODEL_SHA256=digest),
                      patch.object(launcher.urllib.request, "build_opener") as opener):
                    request_open = opener.return_value.open
                    request_open.side_effect = [first, interrupted, last]
                    with self.assertRaises(launcher.LaunchError) as raised:
                        launcher.prepare_default_local_model(cache)
                    self.assertNotIn(SECRET_MARKER, str(raised.exception))
                    self.assertFalse(target.exists())
                    self.assertEqual(part.read_bytes(), contents[:interrupted_end])
                    self.assertEqual(launcher.prepare_default_local_model(cache),
                                     (target.resolve(), "livecut-local-" + digest))
                    self.assertEqual(target.read_bytes(), contents)
                    self.assertFalse(part.exists())
                    result = [call.args[0].get_header("Range") for call in request_open.call_args_list]
                    self.assertEqual(result, ["bytes=0-", f"bytes={first_end}-", f"bytes={interrupted_end}-"])

    def test_default_gguf_rejects_an_unrelated_range_and_restarts_cleanly_if_range_is_ignored(self):
        cache = self.env_file.with_name("cache")
        contents = b"GGUF complete pinned model fixture"
        digest = hashlib.sha256(contents).hexdigest()
        first_end = 11
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        part = target.with_suffix(target.suffix + ".part")

        first = io.BytesIO(contents[:first_end])
        first.status = 200
        first.headers = {}
        wrong_start = io.BytesIO(contents[first_end:])
        wrong_start.status = 206
        wrong_start.headers = {"Content-Range": f"bytes {first_end + 1}-{len(contents) - 1}/{len(contents)}"}
        full = io.BytesIO(contents)
        full.status = 200
        full.headers = {}

        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener") as opener):
            request_open = opener.return_value.open
            request_open.side_effect = [first, wrong_start, full]
            for _ in range(2):
                with self.assertRaises(launcher.LaunchError):
                    launcher.prepare_default_local_model(cache)
                self.assertFalse(target.exists())
                self.assertEqual(part.read_bytes(), contents[:first_end])
            self.assertEqual(launcher.prepare_default_local_model(cache),
                             (target.resolve(), "livecut-local-" + digest))
            self.assertEqual(target.read_bytes(), contents)
            self.assertFalse(part.exists())
            ranges = [call.args[0].get_header("Range") for call in request_open.call_args_list]
            self.assertEqual(ranges, ["bytes=0-", f"bytes={first_end}-", f"bytes={first_end}-"])

    def test_default_gguf_never_publishes_a_completed_resume_with_a_wrong_digest(self):
        cache = self.env_file.with_name("cache")
        cache.mkdir()
        contents = b"GGUF correctly pinned resumable model"
        digest = hashlib.sha256(contents).hexdigest()
        offset = 8
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        part = target.with_suffix(target.suffix + ".part")
        part.write_bytes(contents[:offset])
        response = io.BytesIO(contents[offset:-1] + b"x")
        response.status = 206
        response.headers = {"Content-Range": f"bytes {offset}-{len(contents) - 1}/{len(contents)}"}
        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener") as opener):
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(launcher.LaunchError, "SHA-256"):
                launcher.prepare_default_local_model(cache)
            self.assertEqual(opener.return_value.open.call_args.args[0].get_header("Range"), f"bytes={offset}-")
        self.assertFalse(target.exists())
        self.assertFalse(part.exists())

    def test_default_gguf_does_not_open_a_second_download_for_the_same_cache(self):
        cache = self.env_file.with_name("cache")
        contents = b"GGUF pinned model fixture for competing downloads"
        digest = hashlib.sha256(contents).hexdigest()
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        response = io.BytesIO(contents)
        response.status = 200
        response.headers = {}

        def open_while_other_launcher_is_active(_request, **_kwargs):
            with self.assertRaisesRegex(launcher.LaunchError, "Another launcher is downloading"):
                launcher.prepare_default_local_model(cache)
            return response

        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener") as opener):
            opener.return_value.open.side_effect = open_while_other_launcher_is_active
            self.assertEqual(launcher.prepare_default_local_model(cache), (target.resolve(), "livecut-local-" + digest))
            self.assertEqual(launcher.prepare_default_local_model(cache), (target.resolve(), "livecut-local-" + digest))
            opener.return_value.open.assert_called_once()
        self.assertEqual(target.read_bytes(), contents)

    def test_default_gguf_requires_a_readable_header_even_if_bytes_and_hash_match(self):
        cache = self.env_file.with_name("cache")
        contents = b"wrong header with matching bytes and digest"
        digest = hashlib.sha256(contents).hexdigest()
        response = io.BytesIO(contents)
        response.status = 200
        response.headers = {}
        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener") as opener):
            opener.return_value.open.return_value = response
            with self.assertRaisesRegex(launcher.LaunchError, "not a readable GGUF file"):
                launcher.prepare_default_local_model(cache)
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        self.assertEqual(list(cache.iterdir()), [target.with_suffix(target.suffix + ".lock")])

    def test_explicit_local_setup_checks_engine_first_and_keeps_preferences_if_model_not_ready(self):
        cache = self.env_file.with_name("cache")
        contents = b"GGUF cache fixture"
        digest = hashlib.sha256(contents).hexdigest()
        launcher.initialize(self.env_file)
        original = self.env_file.read_bytes()
        preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        previous = json.dumps(str(self.env_file.with_name("prior.gguf"))).encode()
        preference.write_bytes(previous)
        with (patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest),
              patch.object(launcher.urllib.request, "build_opener", side_effect=AssertionError("Unexpected download")),
              patch.object(launcher, "readiness", return_value={"text": "INVALID"})):
            code, output, opened = self.invoke("--setup-local-model", "--gguf-cache", str(cache),
                                               docker=DockerCommands(engine="windows"))
            self.assertEqual(code, 1, output)
            self.assertFalse(cache.exists())
            self.assertFalse(opened)
            self.assertEqual(preference.read_bytes(), previous)
            cache.mkdir()
            (cache / launcher.DEFAULT_GGUF_MODEL_FILENAME).write_bytes(contents)
            docker = DockerCommands()
            code, output, opened = self.invoke("--setup-local-model", "--gguf-cache", str(cache), docker=docker)
            self.assertEqual(code, 1, output)
            self.assertIn("saved selection was kept", output)
            self.assertFalse(opened)
        self.assertEqual(self.env_file.read_bytes(), original)
        self.assertEqual(preference.read_bytes(), previous)
        self.assertTrue(any("up" in command and "local-model" in command for command in docker.commands))
        self.assertFalse(any("stop" in command or "exec" in command for command in docker.commands))

    def test_gguf_cache_and_setup_options_require_an_explicit_compatible_operation(self):
        cache = self.env_file.with_name("cache")
        for args in (("--gguf-cache", str(cache)), ("--init", "--gguf-cache", str(cache)),
                     ("--setup-local-model", "--setup"), ("--setup-local-model", "--check-text"),
                     ("--setup-local-model", "--select-local-model"),
                     ("--setup-local-model", "--local-model", "other.gguf")):
            with self.subTest(args=args), self.assertRaises(SystemExit) as raised:
                self.invoke(*args)
            self.assertEqual(raised.exception.code, 2)
            self.assertFalse(cache.exists())
            self.assertFalse(self.env_file.exists())

    def test_default_gguf_publication_respects_a_competing_writer(self):
        cache = self.env_file.with_name("cache")
        contents = b"GGUF valid pinned fixture"
        digest = hashlib.sha256(contents).hexdigest()
        target = cache / launcher.DEFAULT_GGUF_MODEL_FILENAME
        lock = target.with_suffix(target.suffix + ".lock")
        for competing_bytes in (contents, b"GGUF invalid sibling"):
            with (self.subTest(competing_bytes=competing_bytes),
                  patch.multiple(launcher, DEFAULT_GGUF_MODEL_BYTES=len(contents), DEFAULT_GGUF_MODEL_SHA256=digest,
                                 DEFAULT_GGUF_CACHE=cache),
                  patch.object(launcher.urllib.request, "build_opener") as opener,
                  patch.object(launcher, "readiness", return_value={"text": "CONFIGURED"}),
                  patch.object(launcher, "publish_default_gguf") as publish):
                response = io.BytesIO(contents)
                response.status = 200
                response.headers = {}
                opener.return_value.open.return_value = response

                def competing_writer(temporary, destination):
                    self.assertEqual(temporary.read_bytes(), contents)
                    self.assertEqual(destination, target.resolve())
                    destination.write_bytes(competing_bytes)
                    raise FileExistsError

                publish.side_effect = competing_writer
                docker = DockerCommands()
                status, output, opened = self.invoke("--setup-local-model", "--no-browser", docker=docker)
                self.assertEqual(status, 0 if competing_bytes == contents else 1, output)
                self.assertFalse(opened)
                self.assertEqual(set(cache.iterdir()), {target, lock})
                self.assertEqual(target.read_bytes(), competing_bytes)
                self.assertEqual(any("up" in command for command in docker.commands), competing_bytes == contents)
            target.unlink(missing_ok=True)

    def test_pinned_gguf_download_redirects_require_https_on_hugging_face_hosts(self):
        request = launcher.urllib.request.Request(launcher.DEFAULT_GGUF_MODEL_URL)
        handler = launcher.GgufDownloadRedirects()
        destination = "https://cas-bridge.xethub.hf.co/model?signature=fixture"
        redirected = handler.redirect_request(request, None, 302, "Found", {}, destination)
        self.assertEqual(redirected.full_url, destination)
        for destination in ("http://cas-bridge.xethub.hf.co/model", "https://hf.co.bad.test/model",
                            "https://hf.co@bad.test/model", "https://user@hf.co/model", "https://hf.co:444/model"):
            with self.subTest(destination=destination), self.assertRaises(launcher.LaunchError):
                handler.redirect_request(request, None, 302, "Found", {}, destination)

    def test_remembered_model_reopens_without_prompt_and_checks_only_the_same_model(self):
        launcher.initialize(self.env_file)
        original = self.env_file.read_bytes()
        model = self.env_file.with_name("模型 & 示例.gguf")
        model.write_bytes(b"GGUFlocal")
        alias = "livecut-local-" + hashlib.sha256(model.read_bytes()).hexdigest()
        preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        with patch.object(launcher, "readiness", return_value={"text": "CONFIGURED"}):
            with patch("builtins.input", return_value=f'"{model}"'):
                status, output, _ = self.invoke("--select-local-model", "--no-browser", docker=DockerCommands())
            self.assertEqual(status, 0, output)
            self.assertEqual(json.loads(preference.read_bytes()), str(model.resolve()))
            docker = DockerCommands()
            with patch("builtins.input", side_effect=AssertionError("Unexpected prompt")):
                status, output, opened = self.invoke(docker=docker)
            self.assertEqual(status, 0, output)
            self.assertEqual([call.args for call in opened], [("http://127.0.0.1:18181/",)])
            _, options = next((cmd, opts) for cmd, opts in zip(docker.commands, docker.options, strict=True) if "up" in cmd)
            self.assertEqual(options["env"]["LIVECUT_TEXT_MODEL"], alias)
            self.assertFalse(any("stop" in cmd for cmd in docker.commands))
            self.assertEqual(self.env_file.read_bytes(), original)
            check = DockerCommands(text_returncode=3, text_result="")
            status, output, _ = self.invoke("--check-text", docker=check)
            self.assertEqual(status, 1, output)
            self.assertEqual(check.commands[-1][-2:], ["http://127.0.0.1:11434/v1", alias])

    def test_unusable_local_selection_keeps_preference_and_never_starts_hosted_implicitly(self):
        model = self.env_file.with_name("model.gguf")
        model.write_bytes(b"GGUFlocal")
        preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        prior = json.dumps(str(self.env_file.with_name("moved.gguf"))).encode()
        preference.write_bytes(prior)
        for args in ((), ("--check-text",)):
            with self.subTest(args=args):
                status, output, opened = self.invoke(*args)
                self.assertEqual(status, 1, output)
                self.assertIn("remembered GGUF could not be read", output)
                self.assertFalse(opened)
        with (patch("builtins.input", return_value=str(model)),
              patch.object(launcher, "readiness", return_value={"text": "INVALID"})):
            status, output, opened = self.invoke("--select-local-model", docker=DockerCommands())
        self.assertEqual(status, 1, output)
        self.assertIn("saved selection was kept", output)
        self.assertEqual(preference.read_bytes(), prior)
        self.assertFalse(opened)
        with patch.object(launcher, "readiness", return_value={"text": "MISSING"}):
            status, output, _ = self.invoke("--use-hosted", "--no-browser", docker=DockerCommands())
        self.assertEqual(status, 0, output)
        self.assertFalse(preference.exists())

    def test_local_text_check_dispatches_only_when_the_running_worker_matches(self):
        launcher.initialize(self.env_file)
        path = self.env_file.with_name("model.gguf")
        path.write_bytes(b"GGUF test")
        alias = "livecut-local-" + hashlib.sha256(path.read_bytes()).hexdigest()
        for matches in (True, False):
            with self.subTest(matches=matches):
                docker = DockerCommands(text_result=json.dumps({"status": "ok", "code": "READY", "attempts": 1, "http_status": 200}),
                                        text_returncode=0 if matches else 3)
                status, output, opened = self.invoke("--local-model", str(path), "--check-text", docker=docker)
                args = docker.commands[-1]
                self.assertEqual(args[-8:-3], ["exec", "-T", "worker", "/app/.venv/bin/python", "-c"])
                self.assertEqual(args[-2:], ["http://127.0.0.1:11434/v1", alias])
                self.assertEqual(status, 0 if matches else 1, output)
                self.assertIn("READY (1 request(s)" if matches else "Start with --local-model first", output)
                self.assertFalse(any("up" in args or "stop" in args for args in docker.commands))
                self.assertFalse(opened)

    def test_default_start_stops_existing_local_model_and_ignores_ambient_profile(self):
        with (patch.object(launcher, "readiness", return_value={"text": "MISSING"}),
              patch.object(launcher, "prepare_default_local_model", side_effect=AssertionError("Unexpected model download"))):
            docker = DockerCommands()
            status, output, opened = self.invoke("--no-browser", docker=docker, env={
                "COMPOSE_PROFILES": "local-model", "LIVECUT_LOCAL_MODEL_FILE": "ignored.gguf",
                "LIVECUT_LOCAL_MODEL_ALIAS": "ignored", "LIVECUT_TEXT_API_STYLE": "openai",
            })
        self.assertEqual(status, 0, output)
        self.assertFalse(opened)
        stopped, startup = docker.commands[-3:-1]
        self.assertEqual(stopped[-6:], ["--profile", "local-model", "stop", "--timeout", "5", "local-model"])
        self.assertNotIn("--profile", startup)
        env = docker.options[-2]["env"]
        self.assertEqual(env["COMPOSE_PROFILES"], "")
        self.assertEqual(env["LIVECUT_LOCAL_MODEL_FILE"], "")
        self.assertEqual(env["LIVECUT_LOCAL_MODEL_ALIAS"], "")
        self.assertEqual(env["LIVECUT_TEXT_API_STYLE"], "openai")

    def test_local_whisper_is_remembered_after_worker_registration_and_can_be_disabled(self):
        launcher.initialize(self.env_file)
        original = self.env_file.read_bytes()
        text = self.env_file.parent.resolve() / "verified text.gguf"
        audio = self.env_file.parent.resolve() / "verified speech.bin"
        speech_preference = self.env_file.with_name(self.env_file.name + ".local-asr.json")
        text_preference = self.env_file.with_name(self.env_file.name + ".local-model.json")
        audio.write_bytes(b"model fixture")
        text.write_bytes(b"GGUF fixture")
        self.addCleanup(lambda: audio.unlink(missing_ok=True))
        docker = DockerCommands()
        overlays = []

        def handle(args, **kwargs):
            if args.count("-f") == 2:
                worker = json.loads(Path(args[args.index("-f", args.index("-f") + 1) + 1]).read_text())["services"]["worker"]
                overlays.append(worker)
                self.assertEqual(kwargs["env"]["LIVECUT_WORKBENCH_BUILD_TARGET"], "workbench-local-asr")
                self.assertEqual(kwargs["env"]["LIVECUT_WORKBENCH_IMAGE_SUFFIX"], "-whisper")
                self.assertEqual(kwargs["env"]["LIVECUT_LOCAL_WHISPER_BIND"], str(audio))
                self.assertEqual(worker["volumes"][0]["read_only"], True)
                self.assertEqual(worker["volumes"][0]["bind"], {"create_host_path": False})
                self.assertEqual(set(worker["environment"]), {"LIVECUT_LOCAL_WHISPER_BIN", "LIVECUT_LOCAL_WHISPER_BIN_SHA256_FILE",
                                                               "LIVECUT_LOCAL_WHISPER_MODEL"})
            return docker(args, **kwargs)

        def asr_helper(_path):
            return {"download_whisper_model": lambda _cache: audio, "verified_cached_model": lambda path: path == audio,
                    "TranscriptionError": ValueError}

        with (patch.object(launcher.runpy, "run_path", side_effect=asr_helper),
              patch.object(launcher, "prepare_default_local_model", return_value=launcher.local_model_settings(text)),
              patch.object(launcher, "readiness", return_value={"text": "CONFIGURED"}),
              patch.object(launcher, "get_snapshot", return_value={"local_whisper_supported": True,
                                                                  "worker_protocol": 32, "worker_available": True})):
            setup, output, _ = self.invoke("--setup-local-model", "--setup-local-asr", "--no-browser", docker=handle)
            self.assertEqual(setup, 0, output)
            self.assertIn("Local Whisper transcription: READY", output)
            self.assertEqual(json.loads(text_preference.read_text()), str(text))
            self.assertEqual(json.loads(speech_preference.read_text()), str(audio))
            self.assertEqual(self.invoke("--no-browser", docker=handle)[0], 0)
            self.assertEqual(len(overlays), 6)
            self.assertEqual(set(overlays[0]), {"depends_on", "environment", "volumes"})
            disabled, output, _ = self.invoke("--disable-local-asr", "--no-browser", docker=docker)
            self.assertEqual(disabled, 0, output)
        self.assertFalse(speech_preference.exists())
        self.assertTrue(text_preference.exists())
        self.assertEqual(self.env_file.read_bytes(), original)
        self.assertTrue(audio.is_file())

    def test_whisper_setup_without_a_compatible_worker_keeps_the_prior_selection(self):
        launcher.initialize(self.env_file)
        prior = self.env_file.with_name(self.env_file.name + ".local-asr.json")
        prior.write_text(json.dumps(str(self.env_file.with_name("prior.bin"))))
        unchanged = prior.read_bytes()
        with (patch.object(launcher, "readiness", return_value={"text": "MISSING"}),
              patch.object(launcher, "prepare_local_asr", return_value=self.env_file.with_name("new.bin")),
              patch.object(launcher, "get_snapshot", return_value={"local_whisper_supported": True,
                                                                  "worker_protocol": 32, "worker_available": False}),
              patch.object(launcher.time, "sleep")):
            code, output, opened = self.invoke("--setup-local-asr", docker=DockerCommands())
        self.assertEqual(code, 1)
        self.assertEqual(prior.read_bytes(), unchanged)
        self.assertIn("did not announce local Whisper", output)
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
        for operation in ("--init", "--check", "--configure-text"):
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
        members = {"Start-Workbench.cmd", "scripts/start-workbench.py", "scripts/transcribe-local.py",
                   "infra/compose.workbench.yml", "infra/.env.workbench.example",
                   "infra/docker-local-asr.Dockerfile", "infra/docker-local-asr.Dockerfile.dockerignore", "infra/build-whisper.sh"}
        archive = os.environ.get("LIVECUT_TEST_WORKBENCH_ARCHIVE")
        if archive:
            members.add("docker-demo.compose.json")
            with ZipFile(archive) as bundle:
                if Path(archive).name == "livecut-workbench-fast.zip":
                    members.add("infra/prebuilt/livecut-workbench.jar")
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

    def test_terminal_operations_pass_only_their_constant_argument_without_pausing(self):
        for option, forwarded in (("--check-text", ["--check-text"]), ("--init", ["--init"]),
                                  ("--check", ["--check"]), ("--diagnose", ["--diagnose"]),
                                  ("--configure-text", ["--configure-text"]),
                                  ("--setup", ["--setup", "--require-browser"]),
                                  ("--select-local-model", ["--select-local-model", "--require-browser"]),
                                  ("--setup-local-model", ["--setup-local-model", "--require-browser"]),
                                  ("--setup-local-asr", ["--setup-local-asr", "--require-browser"]),
                                  ("--setup-local", ["--setup-local-model", "--setup-local-asr", "--require-browser"]),
                                  ("--disable-local-asr", ["--disable-local-asr", "--require-browser"]),
                                  ("--use-hosted", ["--use-hosted", "--require-browser"]),
                                  ("--demo", ["--demo", "--require-browser"]), ("--stop-demo", ["--stop-demo"])):
            for argument in (f" {option}", f' "{option}"'):
                for expected in (0, 1, 2, 23):
                    with self.subTest(argument=argument, expected=expected):
                        process = self.launch(status=expected, arg=argument)
                        self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
                        self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                                             {"args": forwarded, "auto_install": "false"})
                        self.assertEqual(process.stdout, b"")
                        self.assertEqual(process.stderr, b"")

    def test_terminal_operation_dependency_failures_also_do_not_pause(self):
        for option in ("--check-text", "--init", "--configure-text", "--setup", "--check", "--diagnose"):
            process = self.launch(path="", arg=f" {option}")
            self.assertEqual(process.returncode, 1)
            self.assertIn(b"Python 3.11 or newer", process.stderr)
            self.assertEqual(process.stdout, b"")
        (self.root / "infra/compose.workbench.yml").unlink()
        for option in ("--check-text", "--init", "--configure-text", "--setup", "--check", "--diagnose"):
            process = self.launch(arg=f" {option}")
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
            for argument in ("", " --check-text", " --init", " --configure-text", " --setup", " --check", " --diagnose"):
                with self.subTest(default=default, expected=expected, argument=argument):
                    process = self.launch(path=str(directory), status=expected, arg=argument,
                                          extra_env=environment | {"PY_PYTHON3": default, "PY_PYTHON": default})
                    self.assertEqual(process.returncode, expected, process.stdout + process.stderr)
                    forwarded = argument.split() or ["--require-browser"]
                    if argument == " --setup":
                        forwarded.append("--require-browser")
                    self.assertEqual(json.loads(self.record.read_text(encoding="utf-8")),
                                     {"args": forwarded, "auto_install": "false"})
                    if argument:
                        self.assertEqual(process.stdout, b"")
                        self.assertEqual(process.stderr, b"")

    def test_arguments_do_not_start_the_workbench(self):
        for argument in (" --CHECK-TEXT", " --check-text extra", " --check-text --check-text",
                         " --check-text --no-browser", ' --check-text ""', ' ""', ' "--check-text --no-browser"',
                         ' --check-text "extra & echo CLI_MUST_NOT_RUN"', " --INIT", " --CONFIGURE-TEXT",
                         " --init extra", " --configure-text extra", " --configure-text --check-text",
                         " --init --configure-text", ' --init ""', ' --configure-text ""',
                         ' --configure-text "extra & echo CLI_MUST_NOT_RUN"', " --SETUP", " --setup extra",
                         " --setup --no-browser", " --setup --init", " --configure-text --setup", ' --setup ""',
                         ' --setup "extra & echo CLI_MUST_NOT_RUN"', " --CHECK", " --check extra", ' --check ""',
                         " --DIAGNOSE", " --diagnose extra", " --diagnose --setup", " --check --diagnose",
                         ' --diagnose ""', ' --diagnose "extra & echo CLI_MUST_NOT_RUN"',
                         " --setup-local-model --gguf-cache arbitrary", " --setup-local-model --check-text",
                         ' --setup-local-model "extra & echo CLI_MUST_NOT_RUN"',
                         " --demo extra", " --demo --stop-demo", " --stop-demo --setup"):
            with self.subTest(argument=argument):
                process = self.launch(arg=argument)
                self.assertEqual(process.returncode, 2, process.stdout + process.stderr)
                self.assertIn(b"for command-line options", process.stderr)
                self.assertNotIn(b"CLI_MUST_NOT_RUN", process.stdout)
                self.assertEqual(process.stdout, b"")
                self.assertFalse(self.record.exists())


if __name__ == "__main__":
    unittest.main()
