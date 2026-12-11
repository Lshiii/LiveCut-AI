"""Exercise a packaged Workbench with local GGUF and optionally Whisper on a spoken CS50 excerpt."""

import argparse
import array
import hashlib
import json
import os
import re
import runpy
import shutil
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
SPEECH_BRIEF = ("Make one beginner-friendly clip, no longer than 38 seconds. Keep the explanation of the HTML input "
                "name attribute: when a form is submitted, the web application uses the name to tell which input "
                "field corresponds to each value. Keep the example of naming the full-name field. Leave out the "
                "placeholder explanation and the separate explanation of the Submit button.")
SPEECH_SOURCE = {"course": "https://cs50.harvard.edu/web/weeks/0/", "license": "https://cs50.harvard.edu/web/license/",
                 "speaker": "Brian Yu", "original_sha256": "d3b800666a68563c4918373671642acbf6cd213c8bf0afcba672df4bfbb0e542",
                 "original_range_ms": [1855850, 1929320]}
SPEECH_WINDOWS = {"field_value_mapping": (25650, 42320), "full_name_example": (42320, 52400),
                  "placeholder": (0, 18060), "submit_button": (55850, 73470)}
SPEECH_REQUIRED_MS = {"field_value_mapping": 15003, "full_name_example": 7560}
SPEECH_MODEL_SHA256 = "60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe"
DEFAULT_QWEN_BYTES = 2_497_280_736
DEFAULT_QWEN_SHA256 = "2fde00ce69dd4899c70d020845e2638353015bba0fdf161b3eb965f2bca4464e"


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def media_info(command, source: Path) -> dict:
    return json.loads(command(["ffprobe", "-v", "error", "-show_entries",
                               "format=duration:stream=codec_type,codec_name,start_time,duration",
                               "-of", "json", str(source)], capture=True))


def decoded_audio_peak(command, film: Path, output: Path) -> float:
    pcm = output / "speech-export.pcm"
    command(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(film),
             "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", str(pcm)], timeout=60)
    samples = array.array("h")
    samples.frombytes(pcm.read_bytes())
    if sys.byteorder == "big":
        samples.byteswap()
    peak = max((abs(value) for value in samples), default=0) / 32768
    assert peak >= 0.01, "The exported audio track must contain audible samples"
    return peak


def speech_input(command, source: Path) -> dict:
    probe = media_info(command, source)
    assert 0 < source.stat().st_size <= 12 * 1024 * 1024, "Use the short CS50 acceptance excerpt"
    assert sorted((row["codec_type"], row["codec_name"]) for row in probe["streams"]) == [
        ("audio", "aac"), ("video", "h264")], "The speech fixture must contain just video and audio, with no subtitles"
    assert all(abs(float(row["start_time"])) <= 0.000001 for row in probe["streams"]), probe
    audio, = [row for row in probe["streams"] if row["codec_type"] == "audio"]
    assert abs(float(audio["duration"]) - 73.470) <= 0.100, probe
    duration_ms = round(float(probe["format"]["duration"]) * 1000)
    assert abs(duration_ms - 73470) <= 100, probe

    return {**SPEECH_SOURCE, "input_sha256": sha256_file(source), "input_duration_ms": duration_ms,
            "input_streams": probe["streams"], "host_whisper_available": shutil.which("whisper-cli") is not None}


def published_whisper(command, compose, analysis: dict, output: Path) -> tuple[list, dict]:
    stage, = [stage for stage in analysis["stages"] if stage["stage_type"] == "ASR"]
    assert stage["status"] == "SUCCEEDED" and re.fullmatch(r"[a-f0-9]{64}", stage["manifest_hash"])
    encoded = command([*compose, "exec", "-T", "worker", "/app/.venv/bin/python", "-c", """
import hashlib, json, os, pathlib, sys
root = pathlib.Path('/app/data/storage')
job, stage, expected = sys.argv[1:]
assert len(job) == len(stage) == 36
manifests = (root / "jobs" / job / "stages" / stage / "attempts").rglob("manifest.json")
for path in manifests:
    if hashlib.sha256(path.read_bytes()).hexdigest() == expected:
        manifest = json.loads(path.read_bytes())
        break
else:
    raise AssertionError("No Worker ASR result with the committed manifest hash")
items = {}
for item in manifest["artifacts"]:
    target = (root / item["key"]).resolve(strict=True)
    assert target.is_relative_to(root / "jobs" / job)
    raw = target.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == item["sha256"]
    items[item["kind"]] = (item["sha256"], json.loads(raw))
runtime = items["asr_runtime"][1]
model = pathlib.Path(os.environ["LIVECUT_LOCAL_WHISPER_MODEL"])
with model.open("rb") as model_stream:
    assert hashlib.file_digest(model_stream, "sha256").hexdigest() == runtime["model_sha256"]
binary = pathlib.Path(os.environ["LIVECUT_LOCAL_WHISPER_BIN"])
with binary.open("rb") as binary_stream:
    assert hashlib.file_digest(binary_stream, "sha256").hexdigest() == runtime["binary_sha256"]
assert runtime["transcript_sha256"] == items["transcript"][0]
print(json.dumps({"runtime": runtime, "transcript": items["transcript"][1]}))
""", analysis["id"], stage["id"], stage["manifest_hash"]], timeout=60, capture=True)
    evidence = json.loads(encoded)
    runtime, rows = evidence["runtime"], evidence["transcript"]
    assert runtime["backend"] == "whisper.cpp" and runtime["model_sha256"] == SPEECH_MODEL_SHA256
    assert len(rows) >= 3
    (output / "speech-runtime.json").write_text(json.dumps(runtime, indent=2) + "\n", encoding="utf-8")
    return rows, runtime


def upload_video(request, source: Path, name: str) -> dict:
    boundary = uuid4().hex
    header = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
              "Content-Type: video/mp4\r\n\r\n").encode()
    media = source.read_bytes()
    uploaded, _ = request("/api/videos", method="POST", data=header + media + f"\r\n--{boundary}--\r\n".encode(),
                          headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, status=201)
    video = json.loads(uploaded)
    assert video["content_hash"] == hashlib.sha256(media).hexdigest()
    return video


def whisper_checkpoint(command, compose, job_id, stage_id):
    for identifier in (job_id, stage_id):
        assert re.fullmatch(r"[a-f0-9-]{36}", identifier)
    sql = (f"SELECT required_worker_protocol, attempt, checkpoint_key, checkpoint_hash FROM job_stage WHERE id='{stage_id}';"
           f"SELECT COUNT(*) FROM model_call WHERE job_id='{job_id}' AND kind='ASR';")
    raw = command([*compose, "exec", "-T", "mysql", "sh", "-ec",
                   'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u "$MYSQL_USER" --batch --skip-column-names "$MYSQL_DATABASE"',
                   ], stdin=sql, timeout=30, capture=True)
    status, calls = raw.strip().splitlines()
    protocol, attempt, key, digest = status.split("\t")
    assert protocol == "33" and calls == "0", (protocol, calls)
    assert re.fullmatch(r"[a-f0-9]{64}", digest)
    read = command([*compose, "exec", "-T", "workbench", "python", "-c", """
import hashlib, json, pathlib, sys
root = pathlib.Path('/app/data/storage')
key, digest, job, stage, attempt = sys.argv[1:]
scope = root / "jobs" / job / "stages" / stage / "attempts"
path = (root / key).resolve(strict=True)
assert path.is_relative_to(scope)
raw = path.read_bytes()
assert hashlib.sha256(raw).hexdigest() == digest
checkpoint = json.loads(raw)
rows = []
for item in checkpoint['completed']:
    part = (root / item['key']).resolve(strict=True)
    assert part.is_relative_to(scope)
    data = part.read_bytes()
    assert hashlib.sha256(data).hexdigest() == item['sha256']
    rows.extend(json.loads(data))
current_parts = sorted(str(item.relative_to(scope)) for item in (scope / attempt).glob('*/asr-local/c*/completed-*.json'))
print(json.dumps({'completed': checkpoint['completed'], 'rows': rows, 'current_parts': current_parts}))
""", key, digest, job_id, stage_id, attempt], timeout=30, capture=True)
    return {**json.loads(read), "attempt": int(attempt)}


def run_whisper_recovery(source: Path, output: Path, directory: Path) -> None:
    smoke = runpy.run_path(str(ROOT / "scripts/tests/compose-workbench-smoke.py"))
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    archive = directory / "workbench.zip"
    subprocess.run([sys.executable, str(ROOT / "scripts/make-public-workbench.py"), "--output", str(archive),
                    "--revision", revision], cwd=ROOT, timeout=60, check=True)
    bundle = directory / "workbench"
    with ZipFile(archive) as contents:
        contents.extractall(bundle)
    settings = bundle / ".env.workbench"
    launch = [sys.executable, str(bundle / "scripts/start-workbench.py"), "--env-file", str(settings), "--no-browser"]
    compose = ["docker", "compose", "--env-file", str(settings), "-f", str(bundle / "infra/compose.workbench.yml")]
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("LIVECUT_", "DASHSCOPE_", "COMPOSE_", "OSS_"))}
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    environment.update(COMPOSE_PROJECT_NAME="livecut-whisper-recovery-" + uuid4().hex[:10],
                       LIVECUT_WORKBENCH_PORT=str(port), LIVECUT_JOB_LEASE_SECONDS="40")
    request, api = smoke["api_client"](port)

    def command(args, *, timeout=120, capture=False, stdin=None):
        return subprocess.run(args, cwd=bundle, env=environment, check=True, text=True,
                              stdout=subprocess.PIPE if capture else None, timeout=timeout, input=stdin).stdout

    # Two copies of the real speech, with the second starting exactly at the
    # 15-minute boundary. Silence pads the first window without another source.
    longer = directory / "two-chunks.mp4"
    command(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-i", str(source), "-i", str(source),
             "-filter_complex", "[0:a]apad=whole_dur=900[a0];[a0][1:a]concat=n=2:v=0:a=1[a];"
             "[0:v]tpad=stop_mode=clone:stop_duration=900,fps=fps=1:start_time=0[v]",
             "-map", "[v]", "-map", "[a]", "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
             "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "64k", "-movflags", "+faststart", str(longer)])
    duration = media_info(command, longer)
    assert 970 <= float(duration["format"]["duration"]) <= 975
    assert all(abs(float(row["start_time"])) < 0.001 for row in duration["streams"])
    try:
        command([*launch, "--setup-local-asr", "--whisper-cache", str(directory / "whisper")], timeout=1800)
        video = upload_video(request, longer, "cs50-two-whisper-chunks.mp4")
        job = api("/api/jobs", body={"video_id": video["id"], "config": {"analysis_mode": "topics", "visual_provider": "none",
                  "max_text_calls": 0, "asr_strategy": "local_whisper_v1", "max_asr_submissions": 0}}, key=str(uuid4()))
        job_url = "/api/jobs/" + job["id"]

        def stage():
            snapshot = api(job_url)
            current, = [item for item in snapshot["stages"] if item["stage_type"] == "ASR"]
            assert current["status"] not in {"FAILED", "CANCELLED"}, current
            return current

        def first_chunk():
            current = stage()
            return current if current.get("asr_chunk_progress") == {"completed_chunks": 1, "total_chunks": 2} else None

        first = smoke["wait_for"](first_chunk, "first committed 15-minute Whisper chunk", seconds=1800)
        assert first["status"] == "RUNNING" and first["attempt"] == 1, first
        # Mark the target worker stopped in this disposable project only. Its
        # original callback can no longer commit when the lease expires.
        worker, = command([*compose, "ps", "-q", "worker"], capture=True).split()
        assert re.fullmatch(r"[a-f0-9]{12,64}", worker)
        command(["docker", "update", "--restart=no", worker])
        command(["docker", "kill", "--signal", "KILL", worker])
        retained = whisper_checkpoint(command, compose, job["id"], first["id"])
        assert len(retained["completed"]) == 1 and retained["rows"]
        assert all(row["end_ms"] <= 900000 for row in retained["rows"])

        def requeued():
            current = stage()
            assert current.get("asr_chunk_progress") == {"completed_chunks": 1, "total_chunks": 2}, current
            return current if current["status"] == "READY" else None

        smoke["wait_for"](requeued, "expired Whisper lease returned to READY", seconds=90)
        command(["docker", "start", worker])
        def succeeded():
            current = stage()
            return current if current["status"] == "SUCCEEDED" else None

        final_status = smoke["wait_for"](succeeded, "restarted Whisper transcript", seconds=600)
        assert final_status["attempt"] == 2
        final = whisper_checkpoint(command, compose, job["id"], first["id"])
        assert final["completed"][:1] == retained["completed"]
        assert len(final["completed"]) == 2 and len(final["current_parts"]) == 1 and "/c002/" in final["current_parts"][0]
        snapshot = api(job_url)
        rows, runtime = published_whisper(command, compose, snapshot, output)
        assert rows == final["rows"] and rows[:len(retained["rows"])] == retained["rows"]
        assert any(row["start_ms"] >= 900000 for row in rows[len(retained["rows"]):])
        assert snapshot["budget"]["asr_calls_reserved"] == snapshot["budget"]["text_calls_reserved"] == 0
        report = {"revision": revision, "source_duration_ms": round(float(duration["format"]["duration"]) * 1000),
                  "video_sha256": video["content_hash"], "asr_attempts": final_status["attempt"], "first_chunk_rows": len(retained["rows"]),
                  "transcript_rows": len(rows), "chunks_reused": 1, "chunks_new": 1, "cloud_asr_calls": 0,
                  "text_requests": 0, "transcript_sha256": runtime["transcript_sha256"], "passed": True}
        (output / "whisper-recovery.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report), flush=True)
    finally:
        if not (output / "whisper-recovery.json").exists():
            command([*compose, "logs", "--tail", "100", "worker", "workbench"], timeout=30)
        command([*compose, "down", "--volumes"], timeout=90)


def speech_candidate(cut: dict, rows: list[dict], provenance: dict, output: Path) -> dict:
    cues = [(row["start_ms"], row["end_ms"], row["text"]) for row in rows]
    observed = [(row["start_ms"], row["end_ms"], row["text"]) for row in cut["utterances"]]
    assert observed == cues, "Workbench rough cut must see the committed transcript generated by the Worker"
    assert provenance["input_sha256"] == cut["source"]["video_sha256"]
    selected, = cut["plan"]["outputs"]
    parts = selected["parts"]
    by_id = {row["utterance_id"]: index for index, row in enumerate(cut["utterances"])}
    assert list(by_id) == [row["utterance_id"] for row in rows]
    assert list(by_id) == [f"whisper_u{index:06}" for index in range(1, len(cues) + 1)]
    kept_rows = []
    previous = -1
    for part in parts:
        left, right = by_id[part["start_utterance_id"]], by_id[part["end_utterance_id"]]
        assert previous < left <= right and part["start_ms"] == cues[left][0] and part["end_ms"] == cues[right][1], part
        kept_rows.extend(cut["utterances"][left:right + 1])
        previous = right

    def overlap(window):
        start, end = window
        return sum(max(0, min(end, p["end_ms"]) - max(start, p["start_ms"])) for p in parts)

    coverage = {label: overlap(window) for label, window in SPEECH_WINDOWS.items()}
    # Small subtitle boundary drift is tolerable, provided the core of neither omitted explanation is present.
    omitted_core = {"placeholder": overlap((0, 16060)), "submit_button": overlap((57850, 73470))}
    retained = " ".join(row["text"] for row in kept_rows)
    words = " ".join(re.findall(r"[a-z]+", retained.lower()))
    content = {"field_value_mapping": ("input field" in words and "value" in words and "correspond" in words),
               "full_name_example": "full name" in words,
               "no_exclusion_terms": "placeholder" not in words and "submit button" not in words}
    result = {"source": provenance, "brief": SPEECH_BRIEF, "candidate_status": selected["status"],
              "candidate_reason": selected["reason"], "parts": parts, "retained_cues": kept_rows,
              "transcript_sha256": cut["source"]["transcript_hash"],
              "reference_windows_ms": SPEECH_WINDOWS, "reference_overlap_ms": coverage,
              "excluded_core_overlap_ms": omitted_core, "transcript_text_checks": content}
    (output / "speech-candidate.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    assert selected["status"] == "FOUND" and parts, "Speech candidate is not ready for confirmation"
    assert all(coverage[term] >= minimum for term, minimum in SPEECH_REQUIRED_MS.items()), coverage
    assert not any(omitted_core.values()), omitted_core
    assert all(content.values()), content
    return result


def run(model: Path | None, output: Path, directory: Path, *, speech_source: Path | None = None):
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
            summary = {"status": snapshot["status"], "stage": stage.get("stage_type"), "stage_error": stage.get("error_code"),
                       "budget": snapshot.get("budget")}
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

    speech = speech_source is not None
    if speech:
        source = speech_source
        speech_provenance = speech_input(command, source)
        speech_flags = ["--setup-local-asr", "--whisper-cache", str(directory / "downloaded-whisper-model")]
    else:
        source = SAMPLE / "lesson.mp4"
        subtitles = (SAMPLE / "lesson.srt").read_text(encoding="utf-8")
        speech_flags = []
    command([*launch, "--init"])
    initial_settings = file.read_bytes()
    preference = file.with_name(file.name + ".local-model.json")
    model_acquisition = "explicit_gguf"
    try:
        if model is None:
            cache = directory / "downloaded-qwen-model"
            assert not cache.exists()
            assert (bundle / "scripts/start-workbench.py").read_bytes() == (ROOT / "scripts/start-workbench.py").read_bytes()
            command([*launch, "--setup-local-model", "--gguf-cache", str(cache), *speech_flags, "--no-browser"], timeout=2700)
            model, = cache.glob("*.gguf")
            assert not model.is_symlink() and model.resolve(strict=True).parent == cache.resolve(strict=True)
            assert model.stat().st_size == DEFAULT_QWEN_BYTES
            model_acquisition = "packaged_setup_local_model_fresh_cache"
        else:
            command([*launch, "--select-local-model", *speech_flags, "--no-browser"], timeout=1000, stdin=f'"{model}"\n')
        model_hash = sha256_file(model)
        if model_acquisition == "packaged_setup_local_model_fresh_cache":
            assert model_hash == DEFAULT_QWEN_SHA256
        alias = "livecut-local-" + model_hash
        model_flags = ["--local-model", str(model)]
        assert file.read_bytes() == initial_settings, "Local launch changed saved settings"
        assert json.loads(preference.read_bytes()) == str(model)
        checked = command([*launch, "--check-text"], capture=True)
        assert "Text check: READY (1 request(s); HTTP 200)." in checked, checked
        print(checked.splitlines()[0], flush=True)

        if speech:
            assert api("/api/job-capabilities/local-whisper") == {
                "local_whisper_supported": True, "worker_protocol": 32, "worker_available": True,
            }
            local_only = ("import os; "
                          "assert os.getenv('LIVECUT_TEXT_API_STYLE') == 'local-openai'; "
                          "assert os.getenv('LIVECUT_TEXT_BASE_URL') == 'http://127.0.0.1:11434/v1'; "
                          "assert os.getenv('LIVECUT_TEXT_FALLBACKS_JSON') == '[]'; "
                          "assert not any(os.getenv(key) for key in ('LIVECUT_TEXT_API_KEY', 'DASHSCOPE_API_KEY', "
                          "'LIVECUT_TEXT_FALLBACK_API_KEY', 'LIVECUT_AGENT_VISUAL_API_KEY', 'LIVECUT_CLIP_REVIEW_API_KEY'))")
            command([*compose, "exec", "-T", "worker", "/app/.venv/bin/python", "-c", local_only], timeout=20)
        upload_name = "cs50-form-name.mp4" if speech else "lesson.mp4"
        video = upload_video(request, source, upload_name)
        source_config = {"video_id": video["id"], "config": {"analysis_mode": "topics", "visual_provider": "none",
                                                              "max_text_calls": 2}}
        if speech:
            source_config["config"].update(asr_strategy="local_whisper_v1", max_asr_submissions=0)
        else:
            source_config["subtitle_srt"] = subtitles
        submission = str(uuid4())
        brief = SPEECH_BRIEF if speech else BRIEF
        job = api("/api/jobs/with-rough-cut", body={**source_config,
                  "rough_cut": {"instruction": brief, "max_text_calls": 4}}, key=submission)
        job_url = "/api/jobs/" + job["id"]
        reservation_url = f"/api/jobs/submissions/{submission}/rough-cut"
        original = api(reservation_url)["request"]
        assert original["instruction"] == brief and original["max_text_calls"] == 4
        assert original["job_id"] == job["id"] and original["video_id"] == video["id"]
        assert original["video_sha256"] == video["content_hash"] and original["generation"] == job["generation"]
        assert api(f"/api/jobs/submissions/{submission}")["id"] == job["id"]

        # Inclusive speech runs cover Whisper plus two permitted chapter calls on
        # a CPU runner. The Worker still enforces its independent call/deadline limits.
        if speech:
            def transcribed():
                current = api(job_url)
                stage, = [row for row in current["stages"] if row["stage_type"] == "ASR"]
                assert current["status"] not in {"FAILED", "CANCELLED"}, stage
                return current if stage["status"] == "SUCCEEDED" else None
            transcribed_job = wait_for(transcribed, "local Whisper transcript", seconds=420)
            generated_cues, runtime = published_whisper(command, compose, transcribed_job, output)
            speech_provenance.update(generated_subtitles=len(generated_cues), asr_runtime=runtime)
            print(f"Published {len(generated_cues)} timestamped local Whisper cues.", flush=True)
        analysis = expect(job_url, "REVIEW_READY", {"FAILED", "CANCELLED"}, seconds=660 if speech else 320)
        assert analysis["config"]["text_model"] == alias and analysis["budget"]["asr_calls_reserved"] == 0
        assert 0 < analysis["budget"]["text_calls_reserved"] <= 2
        if speech:
            assert analysis["config"]["asr_strategy"] == "local_whisper_v1" and analysis["config"]["asr_model"] == "whisper.cpp"
            assert "subtitle_sha256" not in analysis["config"]
            assert analysis["budget"]["max_asr_submissions"] == 0
            assert all(row["status"] == "SUCCEEDED" for row in analysis["stages"])
            asr_stage, = [stage for stage in analysis["stages"] if stage["stage_type"] == "ASR"]
            sql = (f"SELECT required_worker_protocol FROM job_stage WHERE id='{asr_stage['id']}';"
                   f"SELECT COUNT(*) FROM model_call WHERE job_id='{analysis['id']}' AND kind='ASR';")
            for identifier in (asr_stage["id"], analysis["id"]):
                assert re.fullmatch(r"[a-f0-9-]{36}", identifier)
            ledger = command([*compose, "exec", "-T", "mysql", "sh", "-ec",
                              'MYSQL_PWD="$MYSQL_PASSWORD" mysql -u "$MYSQL_USER" --batch --skip-column-names "$MYSQL_DATABASE"',
                             ], stdin=sql, timeout=30, capture=True)
            assert ledger.split() == ["33", "0"], ledger
        def dispatched():
            reservation = api(reservation_url)["request"]
            assert reservation["id"] == original["id"] and reservation["status"] in {"WAITING", "SUBMITTED"}, reservation
            return reservation if reservation["status"] == "SUBMITTED" else None

        submitted = wait_for(dispatched, "automatically submitted rough cut", seconds=90)
        cut_url = "/api/clip-requests/" + submitted["clip_request_id"]
        cut = expect(cut_url, "PLAN_READY", {"FAILED", "CANCELLED"}, seconds=900 if speech else 420)
        assert cut["output_policy"] == "whole_video_rough_cut_v1"
        selected, = cut["plan"]["outputs"]
        parts = selected["parts"]
        if speech:
            assert cut["plan"]["provenance"]["text_model_id"] == alias
            speech_proof = speech_candidate(cut, generated_cues, speech_provenance, output)
        else:
            assert selected["status"] == "FOUND", selected
            assert any(part["start_ms"] <= 13500 < 18500 <= part["end_ms"] for part in parts), parts
            assert any(part["start_ms"] <= 18500 < 25000 <= part["end_ms"] for part in parts), parts
        duration = sum(part["end_ms"] - part["start_ms"] for part in parts)
        assert 0 < duration <= (38000 if speech else 20000) and 0 < cut["budget"]["text_calls_reserved"] <= 4

        saved = write(cut_url + "/plan", {"base_revision": cut["revision"], "outputs": [{**selected, "enabled": True}]}, method="PUT")
        identity = {"revision": saved["revision"], "plan_hash": saved["plan_hash"]}
        confirmed = write(cut_url + "/confirm", identity)
        assert identity["revision"] in confirmed["confirmed_revisions"]
        batch = write(cut_url + "/exports", {**identity, "profile": "h264-aac-v1"})
        exported = expect("/api/exports/" + batch["id"], "SUCCEEDED", {"FAILED", "CANCELLED", "PARTIAL_FAILED"}, seconds=100)
        clip, = exported["clips"]
        film = output / ("speech-local-model.mp4" if speech else "sample-local-model.mp4")
        film.write_bytes(request(clip["download_url"])[0])
        command(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-i", str(film), "-f", "null", "-"], timeout=60)
        probe = media_info(command, film)
        expected_streams = [("audio", "aac"), ("video", "h264")] if speech else [("video", "h264")]
        assert sorted((stream["codec_type"], stream["codec_name"]) for stream in probe["streams"]) == expected_streams
        actual_ms = round(float(probe["format"]["duration"]) * 1000)
        tolerance_ms = 80 * len(parts) if speech else 80
        assert abs(actual_ms - duration) <= tolerance_ms, (actual_ms, duration, tolerance_ms)
        if speech:
            assert clip["parts"] == [{"start_ms": p["start_ms"], "end_ms": p["end_ms"]} for p in parts]
            assert exported["approved_revision"] == identity["revision"] and exported["clip_request_id"] == cut["id"]
            audio_peak = decoded_audio_peak(command, film, output)

        command([*compose, "--profile", "local-model", "stop", "worker", "local-model"])
        command([*launch, "--no-browser"], timeout=360)
        active = command([*compose, "--profile", "local-model", "ps", "--status", "running", "--services"], capture=True)
        assert {"local-model", "worker"} <= set(active.splitlines())
        assert api(job_url)["status"] == "REVIEW_READY"
        checked = command([*launch, "--check-text"], capture=True)
        assert "Text check: READY (1 request(s); HTTP 200)." in checked, checked

        command([*launch, "--use-hosted", *(["--disable-local-asr"] if speech else []), "--no-browser"], timeout=360)
        active = command([*compose, "--profile", "local-model", "ps", "--status", "running", "--services"], capture=True)
        assert "local-model" not in active.splitlines()
        assert not preference.exists()
        assert api(job_url)["status"] == "REVIEW_READY" and file.read_bytes() == initial_settings
        if speech:
            assert api("/api/job-capabilities/local-whisper")["worker_available"] is False
        previous = subprocess.run([*launch, *model_flags, "--check-text"], cwd=bundle, env=environment,
                                  capture_output=True, text=True, timeout=90)
        assert previous.returncode == 1 and "Start with --local-model first" in previous.stderr
        report = {"revision": revision, "model_sha256": model_hash, "model_acquisition": model_acquisition, "check_requests": 2,
                  "analysis_budget": analysis["budget"], "rough_cut_budget": cut["budget"], "parts": parts,
                  "rough_cut_scheduled_with_analysis": True,
                  "export_ms": duration, "decoded_mp4": True, "settings_unchanged": True,
                  "remembered_model_restarted": True, "model_stopped_after_switching_to_hosted": True}
        if speech:
            report.update(speech=speech_proof, actual_export_ms=actual_ms, export_streams=probe["streams"],
                          export_sha256=sha256_file(film), export_audio_peak=audio_peak,
                          cloud_asr_calls=0, hosted_text_configured=False)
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
    models = parser.add_mutually_exclusive_group(required=True)
    models.add_argument("--model", type=Path)
    models.add_argument("--download-default-model", action="store_true", help="Run the packaged setup from an empty model cache")
    models.add_argument("--whisper-recovery-source", type=Path, help="Use local Whisper only and interrupt after its first saved chunk")
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--speech-source", type=Path, help="CS50 HTML form excerpt with audio and no subtitle track")
    args = parser.parse_args()
    if args.whisper_recovery_source and args.speech_source:
        parser.error("--whisper-recovery-source and --speech-source are separate scenarios")
    speech_source = args.speech_source.resolve(strict=True) if args.speech_source else None
    args.output_dir.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="livecut-local-compose-qa-") as work:
        if args.whisper_recovery_source:
            run_whisper_recovery(args.whisper_recovery_source.resolve(strict=True), args.output_dir.resolve(), Path(work))
        else:
            run(args.model.resolve(strict=True) if args.model else None, args.output_dir.resolve(), Path(work), speech_source=speech_source)
