"""Verify the optional Compose OCR runtime using its actual image and synthetic text."""

import argparse
import base64
import json
import os
import re
import runpy
import socket
import subprocess
import tempfile
import tomllib
from importlib.metadata import distribution
from pathlib import Path
from unittest.mock import patch

LABEL = "CACHE 42"


def verify_locked_runtime():
    from livecut.ocr_cache import default_runtime_identity

    with Path("uv.lock").open("rb") as handle:
        locked = {pkg["name"]: pkg["version"] for pkg in tomllib.load(handle)["package"]
                  if pkg["name"] in {"rapidocr", "onnxruntime"}}
    runtime = default_runtime_identity()
    assert runtime["kind"] == "rapidocr-onnxruntime-default"
    assert locked.keys() == {"rapidocr", "onnxruntime"} and runtime["packages"] == locked
    wheel = distribution("rapidocr")
    records = {str(entry).replace("\\", "/"): entry for entry in wheel.files}
    for asset in runtime["assets"]:
        record = records["rapidocr/" + asset["path"]]
        digest = base64.urlsafe_b64encode(bytes.fromhex(asset["sha256"])).decode("ascii").rstrip("=")
        assert record.size == asset["size_bytes"] and record.hash.mode == "sha256" and record.hash.value == digest
    assert sum(asset["path"].endswith(".onnx") for asset in runtime["assets"]) == 3
    notices = f"rapidocr-{wheel.version}.dist-info/licenses"
    assert all(wheel.locate_file(records[f"{notices}/{name}"]).is_file() for name in ("LICENSE", "MODEL_LICENSES.md"))
    return runtime["packages"]


def self_check():
    import requests
    from livecut.ocr_cache import cached_observe_video_ocr
    from PIL import Image, ImageDraw, ImageFont

    versions = verify_locked_runtime()
    with tempfile.TemporaryDirectory(prefix="livecut-ocr-smoke-") as directory:
        root = Path(directory)
        png, source = root / "label.png", root / "label.mp4"
        canvas = Image.new("RGB", (640, 240), "white")
        draw = ImageDraw.Draw(canvas)
        draw.text((28, 65), LABEL, fill="black", font=ImageFont.load_default(size=48))
        canvas.save(png)
        subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error",
                        "-loop", "1", "-framerate", "24", "-i", str(png), "-t", "1", "-an",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(source)], check=True, timeout=30)

        first_dir, second_dir = root / "first", root / "second"
        settings = {"cache_root": root / "cache", "duration_ms": 1000, "max_frames": 1,
                    "sampling_policy": "uniform"}
        forbidden = AssertionError("The prepared runtime must use local model files")
        with (patch.object(requests.sessions.Session, "request", side_effect=forbidden),
              patch.object(socket, "create_connection", side_effect=forbidden)):
            first = cached_observe_video_ocr(source, first_dir, **settings)
            assert first.provenance["cache_hit"] is False
            observation, = first.observations
            assert observation["visibility"] == "clear" and observation["observed_text"] == LABEL
            assert observation["timestamp_ms"] == 0
            with patch("livecut.ocr_cache.observe_video_ocr", side_effect=AssertionError("Cache hit ran OCR")):
                second = cached_observe_video_ocr(source, second_dir, **settings)

        assert second.provenance == (first.provenance | {"cache_hit": True})
        assert second.observations == first.observations
        for suffix in ("ocr-state.json", "frames/ocr_000001.jpg"):
            assert (first_dir / suffix).read_bytes() == (second_dir / suffix).read_bytes()

    print(json.dumps({"recognized": LABEL, "runtime": versions, "cache_hit_on_second_attempt": True}), flush=True)


def compose_smoke(env_file, project, port):
    script = Path(__file__).resolve()
    root = script.parents[2]
    helpers = runpy.run_path(str(script.with_name("compose-workbench-smoke.py")))
    environment = {key: value for key, value in os.environ.items()
                   if not key.upper().startswith(("LIVECUT_", "DASHSCOPE_"))}
    environment.update(COMPOSE_PROJECT_NAME=project, LIVECUT_WORKBENCH_PORT=str(port), LIVECUT_WORKBENCH_OCR="1")
    compose = ["docker", "compose", "--env-file", str(env_file), "-f", str(root / "infra/compose.workbench.yml"), "-p", project]
    command = helpers["command"]
    model = json.loads(command([*compose, "config", "--format", "json"], env=environment))
    assert str(model["services"]["workbench"]["build"]["args"]["LIVECUT_WORKBENCH_OCR"]) == "1"
    helpers["launcher"](env_file, environment, port)
    api = helpers["api_client"](port)[1]
    readiness = helpers["check_startup"](api, ocr="CONFIGURED")
    assert not api("/api/jobs")["items"] and not api("/api/videos")["items"]

    worker = command([*compose, "ps", "-q", "worker"], env=environment).decode().strip()
    assert re.fullmatch(r"(?:[a-f0-9]{12}|[a-f0-9]{64})", worker), "Expected exactly one Compose Worker container"
    image = command(["docker", "inspect", "--type=container", "--format", "{{.Image}}", worker],
                    env=environment).decode().strip()
    assert re.fullmatch(r"sha256:[a-f0-9]{64}", image), "Expected the immutable ID of the running Worker image"
    subprocess.run(["docker", "run", "--rm", "-i", "--network=none", "--read-only", "--tmpfs", "/tmp:mode=1777",
                    "--user", "10001:10001", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
                    "--workdir", "/app", "--entrypoint", "/app/.venv/bin/python", image, "-B", "-", "--self-check"],
                   input=script.read_bytes(), env=environment, check=True, timeout=180)
    assert not api("/api/jobs")["items"] and not api("/api/videos")["items"]
    print(json.dumps({"analysis_readiness": readiness, "worker_image": image, "isolated_ocr_network": "none"}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--self-check", action="store_true", help="Run only the synthetic OCR and cache check in this runtime.")
    mode.add_argument("--env-file", type=Path, help="Disposable local Compose configuration for the full image check.")
    parser.add_argument("--project", default="livecut-workbench-ocr-ci")
    parser.add_argument("--port", type=int, default=18182)
    arguments = parser.parse_args()
    if arguments.self_check:
        self_check()
    else:
        compose_smoke(arguments.env_file.resolve(strict=True), arguments.project, arguments.port)


if __name__ == "__main__":
    main()
