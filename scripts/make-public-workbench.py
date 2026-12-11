"""Package a pinned Workbench build, optionally with its prebuilt application JAR."""

import argparse
import hashlib
import json
import os
import re
import runpy
import stat
import subprocess
import zipfile
from pathlib import Path
from typing import BinaryIO

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/Lshiii/LiveCut-AI.git"
COMPOSE_PATH = "infra/compose.workbench.yml"
DEMO_COMPOSE_PATH = "docker-demo.compose.json"
COPIED_PATHS = (
    "Start-Workbench.cmd", "scripts/start-workbench.py", "scripts/transcribe-local.py", "infra/.env.workbench.example",
    "infra/docker-local-asr.Dockerfile", "infra/docker-local-asr.Dockerfile.dockerignore",
    "infra/build-whisper.sh",
)
APP_SERVICES = ("workbench", "worker", "source-import")
IMAGE_SUFFIX = "${LIVECUT_WORKBENCH_IMAGE_SUFFIX:-}"
BUILD_TARGET = "${LIVECUT_WORKBENCH_BUILD_TARGET:-workbench}"
JAR_PATH = "infra/prebuilt/livecut-workbench.jar"
MAX_JAR_BYTES = 96 * 1024 * 1024
STATIC_ROOT = "BOOT-INF/classes/static/"


def render(revision: str, jar_digest: str | None = None) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("--revision must be one full lowercase Git commit SHA")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("COMPOSE_")}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    result = subprocess.run(
        ["docker", "compose", "--profile", "local-model", "-f", COMPOSE_PATH, "config", "--no-interpolate",
         "--no-path-resolution", "--format", "json"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", check=True, timeout=30,
    )
    compose = json.loads(result.stdout)
    services = compose["services"]
    if (compose["name"] != "livecut-workbench" or set(services) != {*APP_SERVICES, "mysql", "local-model"}
            or services["local-model"].get("profiles") != ["local-model"]):
        raise ValueError("The canonical Workbench project or services have changed")
    # Modern Compose serializes this default, which Compose 2.17 does not accept.
    for service in services.values():
        for dependency in service.get("depends_on", {}).values():
            if dependency.get("required") is True:
                dependency.pop("required")
    build = services["workbench"]["build"]
    if (build.get("context") != ".." or build.get("dockerfile") != "infra/docker-demo.Dockerfile"
            or build.get("target") != BUILD_TARGET
            or any(services[name].get("image") != f"livecut-ai-workbench:local{IMAGE_SUFFIX}"
                   or services[name].get("pull_policy") != "never"
                   for name in APP_SERVICES)):
        raise ValueError("The canonical Workbench build or image policy has changed")

    build["context"] = f"{ORIGIN}#{revision}"
    build.setdefault("labels", {})["org.opencontainers.image.revision"] = revision
    image_kind = "source"
    if jar_digest is not None:
        image_kind = "packaged"
        build["additional_contexts"] = {"workbench-prebuilt": "./prebuilt"}
        build.setdefault("args", {})["LIVECUT_WORKBENCH_ARTIFACT_SHA256"] = jar_digest
        build["labels"]["io.livecut.workbench.artifact.sha256"] = jar_digest
    for name in APP_SERVICES:
        services[name]["image"] = f"livecut-ai-workbench:{image_kind}-{revision}{IMAGE_SUFFIX}"
    for kind in ("networks", "volumes"):
        for key, resource in compose[kind].items():
            # Recompute only Compose's implicit names when the caller overrides
            # the project, exactly as the source file does. Keep explicit names.
            if resource.get("name") == f"{compose['name']}_{key}":
                resource.pop("name")
    # Anchors are fully expanded by Compose; do not ship unused :local aliases.
    compose = {key: value for key, value in compose.items() if not key.startswith("x-")}
    return json.dumps(compose, sort_keys=True, indent=2) + "\n"


def validate_jar(jar: BinaryIO) -> None:
    details = os.fstat(jar.fileno())
    if not stat.S_ISREG(details.st_mode) or not 0 < details.st_size <= MAX_JAR_BYTES:
        raise ValueError("The prebuilt Workbench JAR must be non-empty and no larger than 96 MiB")
    try:
        with zipfile.ZipFile(jar) as archive:
            names = archive.namelist()
            required = {
                "META-INF/MANIFEST.MF", "org/springframework/boot/loader/launch/JarLauncher.class",
                "BOOT-INF/classes/io/livecut/LivecutBackendApplication.class", STATIC_ROOT + "index.html",
            }
            if (len(set(names)) != len(names) or not required <= set(names)
                    or any(not 0 < archive.getinfo(name).file_size <= MAX_JAR_BYTES for name in required)
                    or not any(name.startswith("BOOT-INF/lib/spring-boot-") and name.endswith(".jar") for name in names)
                    or not any(re.fullmatch(STATIC_ROOT + r"assets/lesson-[\w-]+\.mp4", name)
                               and archive.getinfo(name).file_size > 0 for name in names)):
                raise ValueError("The supplied JAR does not contain the packaged Workbench and its sample")
            manifest = archive.getinfo("META-INF/MANIFEST.MF")
            if manifest.file_size > 16 * 1024:
                raise ValueError("The supplied JAR has an invalid Workbench manifest")
            lines = archive.read(manifest).splitlines()
            if (b"Main-Class: org.springframework.boot.loader.launch.JarLauncher" not in lines
                    or b"Start-Class: io.livecut.LivecutBackendApplication" not in lines):
                raise ValueError("The supplied JAR has an invalid Workbench manifest")
    except zipfile.BadZipFile as error:
        raise ValueError("The supplied prebuilt Workbench JAR is not a valid archive") from error


def package_entry(name: str, compression: int = zipfile.ZIP_DEFLATED) -> zipfile.ZipInfo:
    entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    entry.compress_type = compression
    return entry


def write_package(output: Path, revision: str, jar: BinaryIO | None = None) -> None:
    digest = None
    if jar is not None:
        validate_jar(jar)
        jar.seek(0)
        digest = hashlib.file_digest(jar, "sha256").hexdigest()
        jar.seek(0)
    entries = {path: (ROOT / path).read_bytes() for path in COPIED_PATHS}
    entries[COMPOSE_PATH] = render(revision, digest).encode("utf-8")
    render_demo = runpy.run_path(str(ROOT / "scripts/make-public-demo-compose.py"))["render"]
    entries[DEMO_COMPOSE_PATH] = render_demo().encode("utf-8")
    target = output.open("xb")
    try:
        with target, zipfile.ZipFile(target, "w") as archive:
            if jar is not None:
                embedded = hashlib.sha256()
                copied = 0
                with archive.open(package_entry(JAR_PATH, zipfile.ZIP_STORED), "w") as member:
                    while chunk := jar.read(1024 * 1024):
                        copied += len(chunk)
                        if copied > MAX_JAR_BYTES:
                            raise ValueError("The prebuilt Workbench JAR changed while packaging")
                        embedded.update(chunk)
                        member.write(chunk)
                if embedded.hexdigest() != digest:
                    raise ValueError("The prebuilt Workbench JAR changed while packaging")
            for name, content in sorted(entries.items()):
                archive.writestr(package_entry(name), content, compresslevel=9)
    except BaseException:
        output.unlink(missing_ok=True)
        raise


def package(output: Path, revision: str, jar_path: Path | None = None) -> None:
    if jar_path is None:
        write_package(output, revision)
    else:
        with jar_path.open("rb") as jar:
            write_package(output, revision, jar)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Path to the new Workbench ZIP")
    parser.add_argument("--revision", required=True, help="Full public source commit SHA")
    parser.add_argument("--jar", type=Path, help="Prebuilt Spring Boot Workbench JAR from the same revision")
    args = parser.parse_args()
    try:
        package(args.output, args.revision, args.jar)
    except FileExistsError:
        parser.error(f"Output already exists: {args.output}")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        parser.error("Docker Compose could not render the Workbench or demo configuration")
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
