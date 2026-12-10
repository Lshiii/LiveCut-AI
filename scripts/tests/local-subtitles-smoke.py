"""Verify the packaged local subtitle helper with real Whisper and Workbench ingestion."""

import argparse
import hashlib
import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
STORAGE = PurePosixPath("/app/data/storage")


def run(args, directory):
    api_client = runpy.run_path(str(ROOT / "scripts/tests/compose-workbench-smoke.py"))["api_client"]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    archive = directory / "workbench.zip"
    subprocess.run([sys.executable, str(ROOT / "scripts/make-public-workbench.py"), "--output", str(archive),
                    "--revision", revision], cwd=ROOT, timeout=75, check=True)
    bundle = directory / "workbench"
    with ZipFile(archive) as contents:
        contents.extractall(bundle)
    helper = bundle / "scripts/transcribe-local.py"
    assert helper.read_bytes() == (ROOT / "scripts/transcribe-local.py").read_bytes()

    # The imported clip has a zero-based audio stream with 2.25 seconds of leading silence.
    # This keeps the source compatible with the Workbench media profile while exercising cue timing.
    video = directory / "Public speech sample.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=0x142733:s=320x180:r=24:d=14",
                    "-i", str(args.audio), "-af", "adelay=2250:all=1,apad", "-t", "14", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(video)], check=True, timeout=75)
    srt = args.output_dir / "sample.srt"
    subprocess.run([sys.executable, str(helper), str(video), "--model", str(args.model), "--whisper", str(args.whisper),
                    "--language", "en", "--output", str(srt)], cwd=bundle, timeout=240, check=True)
    original = srt.read_bytes()
    assert all(phrase in srt.read_text(encoding="utf-8").lower().replace("\n", " ")
               for phrase in ("your country", "for you", "for your country"))
    implementation = runpy.run_path(str(helper))
    checked, cue_count = implementation["checked_srt"](original, 14000)
    assert checked == original and cue_count >= 1
    first_clock = original.decode().splitlines()[1]
    first_cue = implementation["timestamp_ms"](implementation["TIMING_LINE"].fullmatch(first_clock).groups()[:4])

    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("LIVECUT_", "DASHSCOPE_", "COMPOSE_", "OSS_"))}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment.update(COMPOSE_PROJECT_NAME="livecut-whisper-ci-" + uuid4().hex[:12], LIVECUT_WORKBENCH_PORT=str(port))
    env_file = bundle / ".env.workbench"
    compose = ["docker", "compose", "--env-file", str(env_file), "-f", str(bundle / "infra/compose.workbench.yml")]

    def command(*parts, timeout=95, capture=False):
        return subprocess.run(parts, cwd=bundle, env=environment, check=True,
                              stdout=subprocess.PIPE if capture else None, timeout=timeout).stdout

    request, api = api_client(port)
    command(sys.executable, str(bundle / "scripts/start-workbench.py"), "--init")
    try:
        command(*compose, "up", "--build", "--wait", "--wait-timeout", "150", "workbench", timeout=540)
        data = video.read_bytes()
        content_hash = hashlib.sha256(data).hexdigest()
        boundary = uuid4().hex
        header = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech-sample.mp4\"\r\n"
                  "Content-Type: video/mp4\r\n\r\n").encode()
        imported, _ = request("/api/videos", method="POST", status=201,
                              headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
                              data=header + data + f"\r\n--{boundary}--\r\n".encode())
        asset = json.loads(imported)
        assert asset["content_hash"] == content_hash
        job = api("/api/jobs", body={"video_id": asset["id"], "subtitle_srt": original.decode(),
                                    "config": {"analysis_mode": "topics", "visual_provider": "none", "max_text_calls": 0}},
                  key=str(uuid4()))
        assert job["config"]["transcript_source"] == "uploaded_srt_v1"
        assert job["config"]["subtitle_sha256"] == hashlib.sha256(original).hexdigest()
        for stage_type in ("MEDIA", "ASR"):
            command(*compose, "run", "--rm", "--no-deps", "worker", "/app/.venv/bin/python", "-m", "livecut", "worker",
                    "--dispatch-mode", "poll", "--java-url", "http://127.0.0.1:8080", "--worker-id", "subtitle-smoke",
                    "--storage-root", str(STORAGE), "--journal-dir", "/app/data/journals/subtitle-smoke",
                    "--stage-type", stage_type, "--job-id", job["id"], "--once", timeout=100)
        job = api("/api/jobs/" + job["id"])
        stages = {stage["stage_type"]: stage for stage in job["stages"]}
        assert stages["MEDIA"]["status"] == stages["ASR"]["status"] == "SUCCEEDED", stages
        assert job["budget"]["asr_calls_reserved"] == job["budget"]["text_calls_reserved"] == 0
        stage = stages["ASR"]
        base = STORAGE / "jobs" / job["id"] / "stages" / stage["id"] / "attempts" / str(stage["attempt"])
        manifest, = command(*compose, "exec", "-T", "workbench", "find", str(base), "-name", "manifest.json",
                            capture=True).decode().splitlines()
        manifest_bytes = command(*compose, "exec", "-T", "workbench", "cat", manifest, capture=True)
        assert hashlib.sha256(manifest_bytes).hexdigest() == stage["manifest_hash"]
        transcript, = [record for record in json.loads(manifest_bytes)["artifacts"] if record["kind"] == "transcript"]
        transcript_bytes = command(*compose, "exec", "-T", "workbench", "cat", str(STORAGE / transcript["key"]), capture=True)
        cues = json.loads(transcript_bytes)
        assert hashlib.sha256(transcript_bytes).hexdigest() == transcript["sha256"]
        assert len(cues) == cue_count and cues[0]["start_ms"] == first_cue
        assert 0 <= first_cue <= 4500 and 10000 <= cues[-1]["end_ms"] <= 14000, cues
        report = {"revision": revision, "asr_runtime": "whisper.cpp v1.8.7", "source_duration_ms": 14000,
                  "first_cue_ms": first_cue, "cue_count": cue_count, "srt_sha256": hashlib.sha256(original).hexdigest(),
                  "workbench_import": "SUCCEEDED", "cloud_asr_calls": 0, "text_calls": 0}
        (args.output_dir / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report), flush=True)
    finally:
        command(*compose, "down", "--volumes")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("--audio", "--model", "--whisper", "--output-dir"):
        parser.add_argument(option, required=True, type=lambda value: Path(value).resolve())
    arguments = parser.parse_args()
    arguments.output_dir.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="livecut-subtitle-smoke-") as work:
        run(arguments, Path(work))
