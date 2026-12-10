"""Lifecycle smoke for the real-video Compose runtime using synthetic local media."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from functools import partial
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

ROOT = Path(__file__).resolve().parents[2]
APP_PORT = 8080
STORAGE = PurePosixPath("/app/data/storage")
WORKER_ID = "workbench-worker"
FIXTURE_NAME = "synthetic-silent-compose-smoke.mp4"
BUDGET = {"max_asr_submissions": 0, "asr_calls_reserved": 0, "max_text_calls": 0, "text_calls_reserved": 0}
SUBTITLES = "1\r\n00:00:00,250 --> 00:00:01,750\r\nKeep this evidence.\r\n\r\n2\r\n00:00:02,000 --> 00:00:03,500\r\n保留这一句。\r\n"
SETUP_KEY = "livecut-ci-placeholder-never-dispatched"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def wait_for(action, label, seconds=55):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = action()
            if result:
                return result
        except URLError:
            pass
        time.sleep(1)
    raise AssertionError(f"Timed out waiting for {label}")


def api_client(port):
    opener = build_opener(ProxyHandler({}))
    base = f"http://127.0.0.1:{port}"

    def request(path, *, method="GET", data=None, headers=None, status=200):
        assert path.startswith("/") and not path.startswith("//"), "Expected a same-origin API path"
        try:
            with opener.open(Request(base + path, data=data, method=method, headers=headers or {}), timeout=15) as response:
                assert response.status == status, (path, response.status)
                return response.read(), response.headers
        except HTTPError as error:
            raise AssertionError(f"{method} {path} returned HTTP {error.code}") from error

    def json_request(path, *, body=None, key=None):
        if body is None:
            return json.loads(request(path)[0])
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        return json.loads(request(path, method="POST", data=json.dumps(body).encode(), headers=headers, status=201)[0])

    return request, json_request


def command(args, *, capture=True, timeout=60, env=None):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE if capture else None, timeout=timeout, env=env).stdout


def cold_configuration(configured):
    """Only the copied disposable CI configuration loses optional model credentials."""
    lines = []
    for line in configured.decode("utf-8").splitlines():
        key = line.partition("=")[0].strip()
        provider = key.startswith(("LIVECUT_TEXT_", "LIVECUT_AGENT_VISUAL_", "LIVECUT_CLIP_REVIEW_"))
        if key == "DASHSCOPE_API_KEY" or provider and key.endswith("_API_KEY"):
            line = key + "="
        elif key == "LIVECUT_TEXT_FALLBACKS_JSON":
            line = key + "=[]"
        lines.append(line)
    return ("\n".join(lines) + "\n").encode("utf-8")


def launcher(config, environment, port, *, check=False, setup=False, text="CONFIGURED",
             launcher_path=ROOT / "scripts" / "start-workbench.py", prebuilt=False):
    args = [sys.executable, str(launcher_path),
            "--env-file", str(config.resolve()), "--check" if check else "--no-browser"]
    if setup:
        # Supply synthetic answers in the child only. The real launcher still runs Compose
        # validation, persists settings, starts the stack, and verifies loopback readiness.
        answers = (
            "import builtins, getpass, runpy, sys\n"
            "answers = iter(('3', 'https://planner.invalid/v1', 'qwen-plus'))\n"
            "builtins.input = lambda prompt: next(answers)\n"
            f"getpass.getpass = lambda prompt: {SETUP_KEY!r}\n"
            "sys.argv = sys.argv[1:]\n"
            "runpy.run_path(sys.argv[0], run_name='__main__')\n"
        )
        args[1:1] = ["-c", answers]
        args.append("--setup")
    result = subprocess.run(args, env=environment, timeout=90 if check else 650,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT if setup or prebuilt and not check else None)
    lines = result.stdout.decode("utf-8", errors="replace").splitlines()
    if result.returncode:
        print("\n".join(lines), file=sys.stderr)
        result.check_returncode()
    if prebuilt and not check:
        assert not any(re.search(r"\[(?:frontend|java-build) [0-9/]+\]", line) for line in lines), (
            "The fast archive fell through to the Java or frontend build"
        )
    if check:
        assert "Workbench configuration is valid." in " ".join(lines), "Launcher --check did not verify the configuration"
        assert not any(line.startswith("Workbench:") for line in lines), "Read-only check must not report starting a workbench"
    else:
        summary = [f"Workbench: http://127.0.0.1:{port}/", f"Text analysis: {text}", "Automatic transcription: MISSING"]
        assert all(line in lines for line in summary), "Launcher did not report the expected verified URL and readiness"
        if setup:
            saved = f"Text provider saved in {config.resolve()}."
            assert saved in lines and lines.index(saved) < lines.index(summary[0])
            assert not any(line.startswith("Text check:") for line in lines)
        print("\n".join(summary), flush=True)
    return lines


def fixture_video():
    with tempfile.TemporaryDirectory(prefix="livecut-compose-fixture-") as directory:
        film = Path(directory) / FIXTURE_NAME
        command(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                 "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24:duration=4",
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart", str(film)])
        return film.read_bytes()


def upload(request, film):
    boundary = uuid4().hex
    prefix = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{FIXTURE_NAME}\"\r\n"
              "Content-Type: video/mp4\r\n\r\n").encode()
    data = prefix + film + f"\r\n--{boundary}--\r\n".encode()
    response = json.loads(request("/api/videos", method="POST", data=data, status=201,
                                  headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})[0])
    identifier = str(UUID(response["id"]))
    assert response["original_filename"] == FIXTURE_NAME
    assert response["content_hash"] == sha256(film)
    assert response["size_bytes"] == len(film)
    assert response["content_url"] == f"/api/videos/{identifier}/content"
    return response


def check_packaged_ui(request, health):
    assert health("/actuator/health")["status"] == "UP"
    page, headers = request("/")
    assert headers.get_content_type() == "text/html"
    scripts = re.findall(rb'<script\b(?=[^>]*\btype="module")[^>]*\bsrc="(/assets/[\w.-]+\.js)"', page)
    assert scripts, "Packaged workbench must serve a built JavaScript entry"
    javascript, headers = request(scripts[0].decode())
    assert javascript and "javascript" in headers.get_content_type(), "Packaged entry asset is empty or misrouted"


def check_startup(api, *, text="CONFIGURED", ocr="MISSING"):
    def registered():
        snapshot = api("/api/executors")
        worker = next((row for row in snapshot.get("workers", []) if row["worker_id"] == WORKER_ID), None)
        readiness = snapshot.get("analysis_readiness") or {}
        if (worker and worker["status"] == "ONLINE" and {"MEDIA", "ASR", "SEGMENT"}.issubset(worker["stage_types"])
                and readiness.get("asr") == "MISSING" and readiness.get("text") == text):
            return readiness

    readiness = wait_for(registered, "the analysis Worker to register and publish readiness")
    assert readiness["asr"] == "MISSING" and readiness["text"] == text, readiness
    assert readiness["ocr"] == ocr, readiness
    return readiness


def service_topology(compose, port, *, text_configured=True, source_revision=None, jar_sha256=None):
    app_services = ("workbench", "worker", "source-import")
    services = ("mysql", *app_services)
    ids = {service: compose("ps", "-q", service).decode().strip() for service in services}
    assert all(ids.values()), "Every default service must be running"
    inspection = dict(zip(services, json.loads(command(["docker", "inspect", *ids.values()])), strict=True))
    if source_revision is not None:
        images = {service: inspection[service]["Image"] for service in app_services}
        assert len(set(images.values())) == 1, f"Bundled services must share a single running image: {images}"
        image = images["workbench"]
        labels = json.loads(command(["docker", "image", "inspect", "--format", "{{json .Config.Labels}}", image])) or {}
        revision = labels.get("org.opencontainers.image.revision")
        assert revision == source_revision, f"Image {image} reported revision {revision!r}, expected {source_revision}"
        if jar_sha256 is not None:
            assert labels.get("io.livecut.workbench.artifact.sha256") == jar_sha256
            digest = compose("exec", "-T", "workbench", "sha256sum", "/app/livecut-workbench.jar").split()[0].decode("ascii")
            assert digest == jar_sha256, "The running JAR differs from the downloaded JAR"
    for service, metadata in inspection.items():
        bindings = metadata["HostConfig"]["PortBindings"]
        if service == "workbench":
            assert bindings == {f"{APP_PORT}/tcp": [{"HostIp": "127.0.0.1", "HostPort": str(port)}]}, bindings
        else:
            assert not bindings, f"{service} must have no host bindings"

    app_container = inspection["workbench"]["Id"]
    for service in ("worker", "source-import"):
        mode, _, target = inspection[service]["HostConfig"]["NetworkMode"].partition(":")
        assert mode == "container" and target, (service, mode)
        namespace = command(["docker", "inspect", "--format", "{{.Id}}", target]).decode().strip()
        assert namespace == app_container, service
    for service in services:
        environment = dict(item.split("=", 1) for item in inspection[service]["Config"]["Env"])
        assert not environment.get("DASHSCOPE_API_KEY"), service
        assert bool(environment.get("LIVECUT_TEXT_API_KEY")) == (service == "worker" and text_configured), service

    def named_volume(service, destination):
        mounts = [m for m in inspection[service]["Mounts"] if m["Destination"] == destination]
        assert len(mounts) == 1 and mounts[0]["Type"] == "volume", (service, destination)
        return mounts[0]["Name"]

    database = named_volume("mysql", "/var/lib/mysql")
    shared = named_volume("workbench", "/app/data")
    for service in ("worker", "source-import"):
        assert named_volume(service, "/app/data") == shared
    assert database != shared
    return ids, (database, shared)


def check_idle_source_import(compose, api):
    assert not api("/api/source-imports")["items"], "The test must never queue a link download"
    result = compose("exec", "-T", "source-import", "/app/.venv/bin/python", "-m", "livecut.source_import",
                     "--java-url", f"http://127.0.0.1:{APP_PORT}", "--worker-id", "ci-source-import",
                     "--storage-root", str(STORAGE), "--journal-dir", "/app/data/journals/ci-source-import",
                     "--once")
    assert json.loads(result) == {"status": "idle"}, "Source import must reach the empty Java queue"


def prepare_silent_stages(compose, api, asset, job):
    job_id = str(UUID(job["id"]))
    assert job["video_id"] == asset["id"]
    assert job["config"]["transcript_source"] == "uploaded_srt_v1"
    assert job["config"]["subtitle_sha256"] == sha256(SUBTITLES.encode("utf-8"))
    assert job["config"]["asr_model"] == "uploaded-srt-v1"
    assert "Keep this evidence." not in json.dumps(job)
    # Use the production Worker and stop before the first text stage.
    for stage in ("MEDIA", "ASR"):
        compose("run", "--rm", "--no-deps", "worker", "/app/.venv/bin/python", "-m", "livecut", "worker",
                "--dispatch-mode", "poll", "--java-url", f"http://127.0.0.1:{APP_PORT}", "--worker-id", "ci-media",
                "--storage-root", str(STORAGE), "--journal-dir", "/app/data/journals/ci-media",
                "--stage-type", stage, "--job-id", job_id, "--once", capture=False, timeout=120)

    computed = api("/api/jobs/" + job_id)
    stages = {stage["stage_type"]: stage for stage in computed["stages"]}
    media = stages["MEDIA"]
    imported = stages["ASR"]
    assert all(item["status"] == "SUCCEEDED" and item["attempt"] == 1 for item in (media, imported))
    assert all(stage["attempt"] == 0 for name, stage in stages.items() if name not in {"MEDIA", "ASR"})
    assert computed["budget"] == job["budget"]

    def read_artifact(key):
        path = PurePosixPath(key)
        assert not path.is_absolute() and ".." not in path.parts and path.parts[0] == "jobs"
        return compose("exec", "-T", "workbench", "cat", str(STORAGE / path))

    def stage_artifacts(stage):
        assert stage["manifest_key"] is None, "Public snapshots hide private storage keys"
        stage_id = str(UUID(stage["id"]))
        attempt = STORAGE / "jobs" / job_id / "stages" / stage_id / "attempts" / str(stage["attempt"])
        manifest_path, = compose("exec", "-T", "workbench", "find", str(attempt),
                                 "-type", "f", "-name", "manifest.json").decode().splitlines()
        manifest_bytes = read_artifact(PurePosixPath(manifest_path).relative_to(STORAGE))
        assert sha256(manifest_bytes) == stage["manifest_hash"]
        manifest = json.loads(manifest_bytes)
        assert manifest["stage_type"] == stage["stage_type"] and manifest["input_sha256"] == asset["content_hash"]
        return {item["kind"]: item for item in manifest["artifacts"]}

    artifacts = stage_artifacts(media)
    assert "audio" not in artifacts
    meta_bytes = read_artifact(artifacts["media_info"]["key"])
    assert sha256(meta_bytes) == artifacts["media_info"]["sha256"]
    metadata = json.loads(meta_bytes)
    assert metadata["audio_codec"] is None
    assert (metadata["width"], metadata["height"]) == (160, 90)
    assert 3900 <= metadata["duration_ms"] <= 4100, metadata["duration_ms"]
    artifact = stage_artifacts(imported)["transcript"]
    transcript = read_artifact(artifact["key"])
    assert sha256(transcript) == artifact["sha256"]
    assert [(row["start_ms"], row["end_ms"], row["text"]) for row in json.loads(transcript)] == [
        (250, 1750, "Keep this evidence."), (2000, 3500, "保留这一句。"),
    ]
    if job.get("resumed_from_job_id"):
        provenance = json.loads(read_artifact(artifacts["cache_provenance"]["key"]))
        assert provenance["provider_submissions"] == 0 and provenance["audio_sha256"] is None
    return imported["manifest_hash"], artifact["sha256"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compose-file", type=Path,
                        help="Must be the standard workbench Compose file used by the launcher.")
    parser.add_argument("--bundle-root", type=Path, help="Absolute path to an extracted standalone workbench bundle.")
    parser.add_argument("--source-revision", help="Full Git SHA expected on the bundle's running image.")
    parser.add_argument("--jar-sha256", help="Expected bundled JAR digest for the fast archive.")
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--project", default="livecut-workbench-ci")
    parser.add_argument("--port", type=int, default=18181)
    args = parser.parse_args()
    if (args.bundle_root is None) != (args.source_revision is None):
        parser.error("--bundle-root and --source-revision must be supplied together.")
    if args.jar_sha256 is not None and (args.bundle_root is None or not re.fullmatch(r"[0-9a-f]{64}", args.jar_sha256)):
        parser.error("--jar-sha256 requires the bundle root and a lowercase SHA-256 digest.")
    root = ROOT
    if args.bundle_root is not None:
        if not args.bundle_root.is_absolute() or not args.bundle_root.is_dir():
            parser.error("--bundle-root must be an existing absolute directory.")
        if not re.fullmatch(r"[0-9a-f]{40}", args.source_revision):
            parser.error("--source-revision must be a full lowercase Git SHA.")
        root = args.bundle_root.resolve()
    compose_file = root / "infra" / "compose.workbench.yml"
    launcher_path = root / "scripts" / "start-workbench.py"
    if args.bundle_root is not None:
        for required in (compose_file, launcher_path, root / "infra" / ".env.workbench.example"):
            if not required.is_file():
                parser.error(f"The workbench bundle is missing {required.relative_to(root)}.")
    requested_compose = args.compose_file
    if requested_compose is None and args.bundle_root is None:
        requested_compose = Path("infra/compose.workbench.yml")
    if requested_compose is not None and requested_compose.resolve() != compose_file:
        parser.error("Launcher smoke requires infra/compose.workbench.yml.")
    env_file = Path(args.env_file).resolve()
    original_configuration = env_file.read_bytes()
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("LIVECUT_", "DASHSCOPE_"))}
    environment.update(COMPOSE_PROJECT_NAME=args.project, LIVECUT_WORKBENCH_PORT=str(args.port))
    compose_args = ["docker", "compose", "--env-file", str(env_file), "-f", str(compose_file), "-p", args.project]

    def compose(*arguments, capture=True, timeout=60):
        return command([*compose_args, *arguments], capture=capture, timeout=timeout, env=environment)

    launch = partial(launcher, environment=environment, port=args.port, launcher_path=launcher_path, prebuilt=args.jar_sha256 is not None)
    inspect_services = partial(service_topology, compose, args.port, source_revision=args.source_revision, jar_sha256=args.jar_sha256)
    request, api = api_client(args.port)
    with tempfile.TemporaryDirectory(prefix="livecut-cold-workbench-") as directory:
        cold_file = Path(directory) / "cold.env"
        cold_contents = cold_configuration(original_configuration)
        before_check = compose("ps", "--all", "-q")
        diagnostic = [sys.executable, str(launcher_path), "--env-file", str(cold_file), "--diagnose"]
        for result, settings in (("SETTINGS_MISSING", "MISSING"), ("READY", "VALID")):
            report = json.loads(command(diagnostic, timeout=60, env=environment))
            assert report["schema"] == 1 and report["platform"] == "linux" and report["docker_engine"] == "LINUX"
            assert report["workbench_revision"] == args.source_revision
            assert report["result"] == result and report["settings"] == settings
            assert re.fullmatch(r"\d+\.\d+\.\d+", report["compose_version"])
            assert compose("ps", "--all", "-q") == before_check, "Launcher --diagnose changed the disposable containers"
            if settings == "MISSING":
                assert not cold_file.exists(), "Launcher --diagnose created a settings file"
                cold_file.write_bytes(cold_contents)
        assert cold_file.read_bytes() == cold_contents, "Launcher --diagnose changed the settings file"
        launch(cold_file, check=True)
        assert compose("ps", "--all", "-q") == before_check, "Launcher --check changed the disposable containers"
        launch(cold_file, text="MISSING")
        cold_readiness = check_startup(api, text="MISSING")
        before_text_check = compose("ps", "--all", "-q")
        probe = subprocess.run([
            sys.executable, str(launcher_path), "--env-file", str(cold_file), "--check-text",
        ], env=environment, capture_output=True, timeout=90)
        assert probe.returncode == 1 and b"Text check: MISSING_CONFIG (0 request(s))." in probe.stdout, (
            "The packaged launcher must report missing credentials before contacting any provider"
        )
        assert compose("ps", "--all", "-q") == before_text_check, "Launcher --check-text changed the disposable containers"
        check_packaged_ui(request, api)
        assert api("/api/uploads/capabilities") == {"max_video_bytes": 2 * 1024 ** 3}
        cold_ids, cold_volumes = inspect_services(text_configured=False)
        cold_image = command(["docker", "inspect", "--format", "{{.Image}}", cold_ids["worker"]]).strip()
        assert not api("/api/videos")["items"] and not api("/api/jobs")["items"], "Cold startup must not seed synthetic jobs"
        assert env_file.read_bytes() == original_configuration, "Launcher changed the supplied configured env file"
        # Configure and apply settings to this same stack without replacing its local credentials.
        cold_contents = cold_file.read_bytes()
        launch(cold_file, setup=True)
        assert cold_file.read_bytes().startswith(cold_contents), "Setup changed the prior credential or settings lines"
        check_packaged_ui(request, api)
        readiness = check_startup(api)
        old_ids, volumes = inspect_services()
        assert command(["docker", "inspect", "--format", "{{.Image}}", old_ids["worker"]]).strip() == cold_image
        assert cold_volumes == volumes and cold_ids["worker"] != old_ids["worker"]
        configured_check = launch(cold_file, check=True)
        assert not any(line.startswith("Text analysis:") for line in configured_check), "--check must not start provider probes"
        assert compose("ps", "--all", "-q") and inspect_services()[0] == old_ids
    assert not api("/api/videos")["items"] and not api("/api/jobs")["items"], "Expected clean isolated CI volumes"
    check_idle_source_import(compose, api)

    film = fixture_video()
    asset = upload(request, film)
    compose("stop", "worker", capture=False)
    key = str(uuid4())
    job = api("/api/jobs", body={"video_id": asset["id"], "config": {
        "analysis_mode": "topics", "visual_provider": "none", "max_text_calls": 0,
    }, "subtitle_srt": SUBTITLES}, key=key)
    job_id = job["id"]
    assert job["budget"] == BUDGET and api("/api/jobs/submissions/" + key)["id"] == job_id
    imported_manifest, transcript_hash = prepare_silent_stages(compose, api, asset, job)
    cancelled = json.loads(request(f"/api/jobs/{job_id}/cancel", method="POST")[0])
    assert cancelled["status"] == "CANCELLED" and cancelled["budget"] == BUDGET

    resumed = api(f"/api/jobs/{job_id}/resume-from-asr", body={"max_text_calls": 1}, key=str(uuid4()))
    assert resumed["resumed_from_job_id"] == job_id and resumed["budget"] == (BUDGET | {"max_text_calls": 1})
    resumed_manifest, copied_hash = prepare_silent_stages(compose, api, asset, resumed)
    assert copied_hash == transcript_hash
    request(f"/api/jobs/{resumed['id']}/cancel", method="POST")

    # Recreate containers without removing the volumes that hold the user data.
    compose("down", capture=False, timeout=90)
    preserved = json.loads(command(["docker", "volume", "inspect", *volumes]))
    assert {item["Name"] for item in preserved} == set(volumes)
    compose("up", "--no-build", "--wait", "--wait-timeout", "150", capture=False, timeout=180)
    new_ids, restored_volumes = inspect_services()
    assert restored_volumes == volumes and all(new_ids[name] != old_ids[name] for name in old_ids)
    assert check_startup(api) == readiness
    check_packaged_ui(request, api)
    assert api("/api/uploads/capabilities") == {"max_video_bytes": 2 * 1024 ** 3}

    videos = api("/api/videos")["items"]
    assert len(videos) == 1 and videos[0]["id"] == asset["id"]
    assert videos[0]["content_hash"] == asset["content_hash"]
    restored = api("/api/jobs/" + job_id)
    recovered_transcript = next(stage for stage in restored["stages"] if stage["stage_type"] == "ASR")
    assert restored["video_id"] == asset["id"] and restored["status"] == "CANCELLED"
    assert restored["budget"] == BUDGET and recovered_transcript["manifest_hash"] == imported_manifest
    recovered_copy = api("/api/jobs/" + resumed["id"])
    assert recovered_copy["status"] == "CANCELLED" and recovered_copy["budget"] == resumed["budget"]
    assert next(stage for stage in recovered_copy["stages"] if stage["stage_type"] == "ASR")["manifest_hash"] == resumed_manifest
    full, _ = request(asset["content_url"])
    prefix, headers = request(asset["content_url"], headers={"Range": "bytes=0-63"}, status=206)
    assert full == film and prefix == film[:64]
    assert headers["Content-Range"] == f"bytes 0-63/{len(film)}"
    print(json.dumps({"silent_srt_import": "SUCCEEDED", "silent_resume": "SUCCEEDED",
                      "source_import": "idle", "cold_startup_readiness": cold_readiness, "startup_readiness": readiness,
                      "launcher_check": "READ_ONLY", "launcher_diagnose": "READ_ONLY", "launcher_setup": "CONFIGURED",
                      "cold_then_configured_image_unchanged": True,
                      "reservations": BUDGET, "persistent_volume_count": len(volumes),
                      "verified_video_sha256": sha256(full), "containers_recreated": True}))
    assert env_file.read_bytes() == original_configuration, "Smoke must leave the supplied env file unchanged"


if __name__ == "__main__":
    main()
