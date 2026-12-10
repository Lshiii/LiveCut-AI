"""Verify the packaged local subtitle helper with real Whisper and Workbench ingestion."""

import argparse
import contextlib
import hashlib
import io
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


def check_resume(args, directory, bundle, helper):
    # Two short chunks for CI. The public command keeps its 15-minute default.
    length = 14
    video = directory / "Repeated public speech.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=0x142733:s=320x180:r=24:d=28",
                    "-i", str(args.audio), "-af",
                    "aresample=16000,adelay=2250:all=1,apad,atrim=duration=14,aloop=loop=1:size=224000",
                    "-t", "28", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
                    "-movflags", "+faststart", str(video)], check=True, timeout=75)
    srt = args.output_dir / "resumed.srt"
    settings = argparse.Namespace(video=video, output=srt, model=args.model, whisper=str(args.whisper),
                                  ffmpeg="ffmpeg", ffprobe="ffprobe", language="en", resume=True)
    implementation = runpy.run_path(str(helper))
    transcribe = implementation["transcribe"]
    runtime = transcribe.__globals__
    assert runtime["CHUNK_SECONDS"] == 900
    runtime["CHUNK_SECONDS"] = length
    run_tool = runtime["run_tool"]
    real_calls = 0
    seen = 0

    def interrupt_second(arguments, **kwargs):
        nonlocal seen, real_calls
        if Path(arguments[0]) == args.whisper.resolve():
            seen += 1
            if seen == 2:
                raise implementation["TranscriptionError"]("Injected interruption before local inference.")
            real_calls += 1
        return run_tool(arguments, **kwargs)

    runtime["run_tool"] = interrupt_second
    try:
        transcribe(settings)
    except implementation["TranscriptionError"] as error:
        assert "Chunk 2/2:" in str(error) and "Rerun the same command" in str(error), error
    else:
        raise AssertionError("Expected the second chunk to be interrupted")
    checkpoint = srt.with_name(srt.name + ".livecut-chunks")
    assert seen == 2 and real_calls == 1
    assert (checkpoint / "chunk-01.srt").stat().st_size > 0
    assert not (checkpoint / "chunk-02.srt").exists() and not srt.exists()
    stdout = io.StringIO()
    with contextlib.redirect_stdout(stdout):
        transcribe(settings)
    print(stdout.getvalue(), end="")
    assert "Chunk 1/2: reused." in stdout.getvalue() and real_calls == 2
    assert not checkpoint.exists()
    output = srt.read_bytes()
    subtitles = implementation["subtitle_cues"](output, 2 * length * 1000)
    assert any(first < length * 1000 for first, _, _ in subtitles)
    assert any(first >= length * 1000 and "country" in text.lower() for first, _, text in subtitles)
    assert all("your country" in " ".join(text.lower() for left, _, text in subtitles if lo <= left < hi)
               for lo, hi in ((0, 14000), (14000, 28000)))
    return video, srt, {"fixture_chunk_seconds": length, "production_chunk_seconds": 900, "generated_chunks": 2,
                        "reused_after_interruption": 1, "real_local_calls": real_calls}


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

    # First verify the original one-pass CLI on a clip with 2.25 seconds of leading silence.
    # This keeps the source compatible with the Workbench media profile while exercising cue timing.
    video = directory / "Public speech sample.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i", "color=c=0x142733:s=320x180:r=24:d=14",
                    "-i", str(args.audio), "-af", "adelay=2250:all=1,apad", "-t", "14", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(video)], check=True, timeout=75)
    srt = args.output_dir / "sample.srt"
    subprocess.run([sys.executable, str(helper), str(video), "--model", str(args.model), "--whisper", str(args.whisper),
                    "--language", "en", "--output", str(srt)], cwd=bundle, timeout=240, check=True)
    assert all(phrase in srt.read_text(encoding="utf-8").lower().replace("\n", " ")
               for phrase in ("your country", "for you", "for your country"))
    video, srt, resumed = check_resume(args, directory, bundle, helper)
    original = srt.read_bytes()
    implementation = runpy.run_path(str(helper))
    checked, cue_count = implementation["checked_srt"](original, 28000)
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
        assert 0 <= first_cue <= 4500 and 24000 <= cues[-1]["end_ms"] <= 28000, cues
        report = {"revision": revision, "asr_runtime": "whisper.cpp v1.8.7", "source_duration_ms": 28000,
                  "first_cue_ms": first_cue, "cue_count": cue_count, "srt_sha256": hashlib.sha256(original).hexdigest(),
                  "workbench_import": "SUCCEEDED", "cloud_asr_calls": 0, "text_calls": 0, "resume": resumed}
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
