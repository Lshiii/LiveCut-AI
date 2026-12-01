import runpy
import shutil
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts/demo-workbench.py"


@pytest.fixture
def invoke_check(monkeypatch, tmp_path):
    jar = tmp_path / "workbench.jar"
    with ZipFile(jar, "w") as package:
        package.writestr("BOOT-INF/classes/io/livecut/LivecutBackendApplication.class", b"class")
        package.writestr("BOOT-INF/classes/static/index.html", b"<html>")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--jar", str(jar), "--check"])
    monkeypatch.setenv("JAVA_TOOL_OPTIONS", "not-for-the-demo")
    monkeypatch.setattr(shutil, "which", lambda command, **kwargs: command)
    responses = {
        ("java", "-version"): ("", 'openjdk version "21.0.9"'),
        ("ffmpeg", "-hide_banner", "-encoders"): (" V....D libx264 H.264\n A....D aac AAC", ""),
        ("ffprobe", "-version"): ("ffprobe version 8", ""),
        ("docker", "info", "--format", "{{.OSType}}"): ("linux\n", "daemon warning"),
    }
    calls = []

    def run(command, *, capture_output, text, errors, timeout, check, env):
        calls.append(tuple(command))
        assert "JAVA_TOOL_OPTIONS" not in env
        stdout, stderr = responses[tuple(command)]
        return subprocess.CompletedProcess(command, 0, stdout, stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return responses, calls


def test_preflight_checks_tools_without_starting_services(invoke_check, capsys):
    responses, calls = invoke_check
    runpy.run_path(str(SCRIPT), run_name="__main__")
    assert calls == list(responses)
    assert not Path("data").exists()
    assert "Demo requirements met" in capsys.readouterr().out


def test_oracle_shim_resolves_direct_runtime_and_keeps_explicit_java(tmp_path, monkeypatch):
    resolve_windows_java = runpy.run_path(str(SCRIPT))["resolve_windows_java"]
    shim = r"C:\Program Files\Common Files\Oracle\Java\javapath\java.exe"
    java = tmp_path / "JDK 21" / "bin" / "java.exe"
    java.parent.mkdir(parents=True)
    java.touch()
    monkeypatch.setattr(shutil, "which", lambda command, **kwargs: shim if command == "java" else command)
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", f"    java.home = {java.parent.parent}\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert resolve_windows_java("java", {}) == str(java)
    assert resolve_windows_java(str(java), {}) == str(java)
    assert calls == [[shim, "-XshowSettings:properties", "-version"]]


def test_oracle_shim_requires_a_usable_runtime(tmp_path, monkeypatch):
    resolve_windows_java = runpy.run_path(str(SCRIPT))["resolve_windows_java"]
    shim = r"C:\Program Files\Common Files\Oracle\Java\javapath\java.exe"
    monkeypatch.setattr(shutil, "which", lambda command, **kwargs: shim)
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: subprocess.CompletedProcess(
        command, 0, "", f"    java.home = {tmp_path / 'absent'}\n"
    ))
    with pytest.raises(RuntimeError, match="direct path to JDK"):
        resolve_windows_java("java", {})


def test_preflight_explains_codec_before_running_docker(invoke_check, capsys):
    responses, calls = invoke_check
    responses["ffmpeg", "-hide_banner", "-encoders"] = (" A....D aac AAC", "")
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "FFmpeg is missing libx264" in capsys.readouterr().err
    assert not any(command[0] == "docker" for command in calls)


@pytest.mark.parametrize(
    ("in_container", "host_port", "message"),
    [
        (True, "18180", None),
        (True, "65536", "must be a valid TCP port number"),
        (False, "18180", "Start the Compose demo with docker compose"),
    ],
)
def test_compose_preflight_uses_container_configuration(
    invoke_check, monkeypatch, capsys, in_container, host_port, message
):
    _, calls = invoke_check
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--compose"])
    monkeypatch.setenv("LIVECUT_DEMO_DB_PASSWORD", "local-fixture-password")
    monkeypatch.setenv("LIVECUT_DEMO_HOST_PORT", host_port)
    original_is_file = Path.is_file

    def is_file(path):
        return in_container if path == Path("/.dockerenv") else original_is_file(path)

    monkeypatch.setattr(Path, "is_file", is_file)
    if message is None:
        runpy.run_path(str(SCRIPT), run_name="__main__")
        assert [command[0] for command in calls] == ["java", "ffmpeg", "ffprobe"]
        assert "Demo requirements met" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit) as raised:
            runpy.run_path(str(SCRIPT), run_name="__main__")
        assert raised.value.code == 1
        assert message in capsys.readouterr().err
        assert not calls
    assert not Path("data").exists()
