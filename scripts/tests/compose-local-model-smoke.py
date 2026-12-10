"""Exercise a published-shape Workbench ZIP with a real local GGUF and an isolated Docker project."""

import argparse
import hashlib
import json
import os
import runpy
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "frontend/preview/public/sample"
BRIEF = ("Make one clip under 20 seconds explaining when a stale cache value is safe to reuse "
         "and what to do if its schema version changed. Keep the complete explanation.")


def run(model: Path, output: Path, directory: Path):
    api_client = runpy.run_path(str(ROOT / "scripts/tests/compose-workbench-smoke.py"))["api_client"]
    wait_for = runpy.run_path(str(ROOT / "scripts/tests/compose-workbench-smoke.py"))["wait_for"]
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    archive = directory / "workbench.zip"
    subprocess.run([sys.executable, str(ROOT / "scripts/make-public-workbench.py"), "--output", str(archive),
                    "--revision", revision], cwd=ROOT, timeout=60, check=True)
    bundle = directory / "workbench"
    with ZipFile(archive) as contents:
        contents.extractall(bundle)
    file = bundle / ".env.workbench"
    launch = [sys.executable, str(bundle / "scripts/start-workbench.py"), "--env-file", str(file)]
    compose = ["docker", "compose", "--env-file", str(file), "-f", str(bundle / "infra/compose.workbench.yml")]
    with model.open("rb") as stream:
        model_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    alias = "livecut-local-" + model_hash
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("LIVECUT_", "DASHSCOPE_", "COMPOSE_", "OSS_"))}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    project = "livecut-local-ci-" + uuid4().hex[:12]
    environment.update(COMPOSE_PROJECT_NAME=project, LIVECUT_WORKBENCH_PORT=str(port))
    request, api = api_client(port)

    def command(args, *, timeout=180, capture=False, stdin=None):
        return subprocess.run(args, cwd=bundle, env=environment, check=True, text=True,
                              stdout=subprocess.PIPE if capture else None, timeout=timeout, input=stdin).stdout

    def expect(path, success, failed, *, seconds=300):
        previous = None

        def status():
            nonlocal previous
            snapshot = api(path)
            stage = snapshot.get("stage") or next((item for item in snapshot.get("stages", [])
                                                    if item["status"] in {"RUNNING", "FAILED", "RETRY_WAIT"}), {})
            summary = {"status": snapshot["status"], "stage_error": stage.get("error_code"), "budget": snapshot.get("budget")}
            if summary != previous:
                print(path, json.dumps(summary), flush=True)
                previous = summary
            assert snapshot["status"] not in failed, (path, summary, stage.get("diagnostic"), stage.get("text_progress"))
            return snapshot if snapshot["status"] == success else None

        return wait_for(status, success, seconds=seconds)

    def write(path, document, *, method="POST"):
        body, _ = request(path, method=method, data=json.dumps(document).encode("utf-8"),
                          headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid4())})
        return json.loads(body)

    command([*launch, "--init"])
    initial_settings = file.read_bytes()
    preference = file.with_name(file.name + ".local-model.json")
    model_flags = ["--local-model", str(model)]
    try:
        command([*launch, "--select-local-model", "--no-browser"], timeout=660, stdin=f'"{model}"\n')
        assert file.read_bytes() == initial_settings, "Local launch changed saved settings"
        assert json.loads(preference.read_bytes()) == str(model)
        checked = command([*launch, "--check-text"], capture=True)
        assert "Text check: READY (1 request(s); HTTP 200)." in checked, checked
        print(checked.splitlines()[0], flush=True)

        source = SAMPLE / "lesson.mp4"
        boundary = uuid4().hex
        header = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"lesson.mp4\"\r\n"
                  "Content-Type: video/mp4\r\n\r\n").encode()
        media = source.read_bytes()
        uploaded, _ = request("/api/videos", method="POST", data=header + media + f"\r\n--{boundary}--\r\n".encode(),
                              headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, status=201)
        video = json.loads(uploaded)
        assert video["content_hash"] == hashlib.sha256(media).hexdigest()
        job = api("/api/jobs", body={"video_id": video["id"], "config": {"analysis_mode": "topics", "visual_provider": "none",
                                                                       "max_text_calls": 2},
                                    "subtitle_srt": (SAMPLE / "lesson.srt").read_text(encoding="utf-8")}, key=str(uuid4()))
        job_url = "/api/jobs/" + job["id"]
        analysis = expect(job_url, "REVIEW_READY", {"FAILED", "CANCELLED"}, seconds=320)
        assert analysis["config"]["text_model"] == alias and analysis["budget"]["asr_calls_reserved"] == 0
        assert 0 < analysis["budget"]["text_calls_reserved"] <= 2
        submitted = write(job_url + "/clip-requests", {"instruction": BRIEF, "output_policy": "whole_video_rough_cut_v1",
                                                        "max_text_calls": 4})
        cut_url = "/api/clip-requests/" + submitted["id"]
        cut = expect(cut_url, "PLAN_READY", {"FAILED", "CANCELLED"}, seconds=420)
        selected, = cut["plan"]["outputs"]
        parts = selected["parts"]
        assert selected["status"] == "FOUND", selected
        assert any(part["start_ms"] <= 13500 < 18500 <= part["end_ms"] for part in parts), parts
        assert any(part["start_ms"] <= 18500 < 25000 <= part["end_ms"] for part in parts), parts
        duration = sum(part["end_ms"] - part["start_ms"] for part in parts)
        assert 0 < duration <= 20000 and 0 < cut["budget"]["text_calls_reserved"] <= 4

        saved = write(cut_url + "/plan", {"base_revision": cut["revision"], "outputs": [{**selected, "enabled": True}]}, method="PUT")
        identity = {"revision": saved["revision"], "plan_hash": saved["plan_hash"]}
        write(cut_url + "/confirm", identity)
        batch = write(cut_url + "/exports", {**identity, "profile": "h264-aac-v1"})
        exported = expect("/api/exports/" + batch["id"], "SUCCEEDED", {"FAILED", "CANCELLED", "PARTIAL_FAILED"}, seconds=100)
        clip, = exported["clips"]
        film = output / "sample-local-model.mp4"
        film.write_bytes(request(clip["download_url"])[0])
        command(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(film), "-f", "null", "-"], timeout=60)
        probe = json.loads(command(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name",
                                    "-of", "json", str(film)], capture=True))
        assert {stream["codec_name"] for stream in probe["streams"]} == {"h264"}
        assert abs(float(probe["format"]["duration"]) * 1000 - duration) <= 80

        command([*compose, "--profile", "local-model", "stop", "worker", "local-model"])
        command([*launch, "--no-browser"], timeout=360)
        active = command([*compose, "--profile", "local-model", "ps", "--status", "running", "--services"], capture=True)
        assert {"local-model", "worker"} <= set(active.splitlines())
        assert api(job_url)["status"] == "REVIEW_READY"
        checked = command([*launch, "--check-text"], capture=True)
        assert "Text check: READY (1 request(s); HTTP 200)." in checked, checked

        command([*launch, "--use-hosted", "--no-browser"], timeout=360)
        active = command([*compose, "--profile", "local-model", "ps", "--status", "running", "--services"], capture=True)
        assert "local-model" not in active.splitlines()
        assert not preference.exists()
        assert api(job_url)["status"] == "REVIEW_READY" and file.read_bytes() == initial_settings
        previous = subprocess.run([*launch, *model_flags, "--check-text"], cwd=bundle, env=environment,
                                  capture_output=True, text=True, timeout=90)
        assert previous.returncode == 1 and "Start with --local-model first" in previous.stderr
        report = {"revision": revision, "model_sha256": model_hash, "check_requests": 2,
                  "analysis_budget": analysis["budget"], "rough_cut_budget": cut["budget"], "parts": parts,
                  "export_ms": duration, "decoded_mp4": True, "settings_unchanged": True,
                  "remembered_model_restarted": True, "model_stopped_after_switching_to_hosted": True}
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False), flush=True)
    finally:
        if not (output / "report.json").exists():
            # The run uses the public sample, an isolated volume and no provider credentials.
            inspect = ("import json,pathlib\n"
                       "for path in pathlib.Path('/app/data/storage/jobs').glob('*/stages/*/attempts/*/*/intent/state.json'):\n"
                       "    state=json.loads(path.read_text())\n"
                       "    for row in state.get('calls', []):\n"
                       "        data={key: row.get(key) for key in ('window_index','attempt','validation_rule','usage')}\n"
                       "        response=path.parent/row.get('response_file','missing')\n"
                       "        if response.is_file():\n"
                       "            choices=json.loads(response.read_text()).get('choices') or [{}]\n"
                       "            data['finish_reason']=choices[0].get('finish_reason')\n"
                       "        print(json.dumps(data))\n")
            subprocess.run([*compose, "exec", "-T", "worker", "python", "-c", inspect], cwd=bundle, env=environment,
                           check=False, timeout=30)
            command([*compose, "--profile", "local-model", "logs", "--tail", "100", "worker", "local-model"], timeout=30)
        command([*compose, "--profile", "local-model", "down", "--volumes"], timeout=90)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="livecut-local-compose-qa-") as work:
        run(args.model.resolve(strict=True), args.output_dir.resolve(), Path(work))
