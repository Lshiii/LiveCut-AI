import runpy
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


def test_preflight_explains_codec_before_running_docker(invoke_check, capsys):
    responses, calls = invoke_check
    responses["ffmpeg", "-hide_banner", "-encoders"] = (" A....D aac AAC", "")
    with pytest.raises(SystemExit) as raised:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert raised.value.code == 1
    assert "FFmpeg is missing libx264" in capsys.readouterr().err
    assert not any(command[0] == "docker" for command in calls)
