"""Lifecycle smoke for the real-video Compose runtime using synthetic local media."""

import argparse
import hashlib
import json
import re
import subprocess
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

APP_PORT = 8080
STORAGE = PurePosixPath("/app/data/storage")
WORKER_ID = "workbench-worker"
FIXTURE_NAME = "synthetic-silent-compose-smoke.mp4"
BUDGET = {"max_asr_submissions": 0, "asr_calls_reserved": 0, "max_text_calls": 0, "text_calls_reserved": 0}
SUBTITLES = "1\r\n00:00:00,250 --> 00:00:01,750\r\nKeep this evidence.\r\n\r\n2\r\n00:00:02,000 --> 00:00:03,500\r\n保留这一句。\r\n"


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


def command(args, *, capture=True, timeout=60):
    return subprocess.run(args, check=True, stdout=subprocess.PIPE if capture else None, timeout=timeout).stdout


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


def check_startup(api):
    def registered():
        snapshot = api("/api/executors")
        worker = next((row for row in snapshot["workers"] if row["worker_id"] == WORKER_ID), None)
        if worker and worker["status"] == "ONLINE" and {"MEDIA", "ASR", "SEGMENT"}.issubset(worker["stage_types"]):
            return snapshot["analysis_readiness"]

    readiness = wait_for(registered, "the analysis Worker to register and publish readiness")
    assert readiness["asr"] == "MISSING" and readiness["text"] == "CONFIGURED", readiness
    return readiness


def service_topology(compose, port):
    services = ("mysql", "workbench", "worker", "source-import")
    ids = {service: compose("ps", "-q", service).decode().strip() for service in services}
    assert all(ids.values()), "Every default service must be running"
    inspection = dict(zip(services, json.loads(command(["docker", "inspect", *ids.values()])), strict=True))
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
        assert bool(environment.get("LIVECUT_TEXT_API_KEY")) == (service == "worker"), service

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
    parser.add_argument("--compose-file", default="infra/compose.workbench.yml")
    parser.add_argument("--env-file", required=True)
    parser.add_argument("--project", default="livecut-workbench-ci")
    parser.add_argument("--port", type=int, default=18181)
    args = parser.parse_args()
    compose_args = ["docker", "compose", "--env-file", args.env_file, "-f", args.compose_file, "-p", args.project]

    def compose(*arguments, capture=True, timeout=60):
        return command([*compose_args, *arguments], capture=capture, timeout=timeout)

    request, api = api_client(args.port)
    compose("up", "--build", "--wait", "--wait-timeout", "150", capture=False, timeout=650)
    check_packaged_ui(request, api)
    readiness = check_startup(api)
    old_ids, volumes = service_topology(compose, args.port)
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
    new_ids, restored_volumes = service_topology(compose, args.port)
    assert restored_volumes == volumes and all(new_ids[name] != old_ids[name] for name in old_ids)
    assert check_startup(api) == readiness
    check_packaged_ui(request, api)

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
                      "source_import": "idle", "startup_readiness": readiness,
                      "reservations": BUDGET, "persistent_volume_count": len(volumes),
                      "verified_video_sha256": sha256(full), "containers_recreated": True}))


if __name__ == "__main__":
    main()
