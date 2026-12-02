"""Package the existing Workbench launcher with a pinned public source build."""

import argparse
import json
import os
import re
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/Lshiii/LiveCut-AI.git"
COMPOSE_PATH = "infra/compose.workbench.yml"
COPIED_PATHS = ("Start-Workbench.cmd", "scripts/start-workbench.py", "infra/.env.workbench.example")


def render(revision: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("--revision must be one full lowercase Git commit SHA")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("COMPOSE_")}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    result = subprocess.run(
        ["docker", "compose", "-f", COMPOSE_PATH, "config", "--no-interpolate",
         "--no-path-resolution", "--format", "json"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", check=True, timeout=30,
    )
    compose = json.loads(result.stdout)
    services = compose["services"]
    if compose["name"] != "livecut-workbench" or set(services) != {"mysql", "workbench", "worker", "source-import"}:
        raise ValueError("The canonical Workbench project or services have changed")
    build = services["workbench"]["build"]
    if (build.get("context") != ".." or build.get("dockerfile") != "infra/docker-demo.Dockerfile"
            or build.get("target") != "workbench"
            or any(services[name].get("image") != "livecut-ai-workbench:local"
                   or services[name].get("pull_policy") != "never"
                   for name in ("workbench", "worker", "source-import"))):
        raise ValueError("The canonical Workbench build or image policy has changed")

    build["context"] = f"{ORIGIN}#{revision}"
    build.setdefault("labels", {})["org.opencontainers.image.revision"] = revision
    for name in ("workbench", "worker", "source-import"):
        services[name]["image"] = f"livecut-ai-workbench:source-{revision}"
    for kind in ("networks", "volumes"):
        for key, resource in compose[kind].items():
            # Recompute only Compose's implicit names when the caller overrides
            # the project, exactly as the source file does. Keep explicit names.
            if resource.get("name") == f"{compose['name']}_{key}":
                resource.pop("name")
    # Anchors are fully expanded by Compose; do not ship unused :local aliases.
    compose = {key: value for key, value in compose.items() if not key.startswith("x-")}
    return json.dumps(compose, sort_keys=True, indent=2) + "\n"


def package(output: Path, revision: str) -> None:
    entries = {path: (ROOT / path).read_bytes() for path in COPIED_PATHS}
    entries[COMPOSE_PATH] = render(revision).encode("utf-8")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in sorted(entries.items()):
            entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, content, compresslevel=9)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Path to the new livecut-workbench.zip")
    parser.add_argument("--revision", required=True, help="Full public source commit SHA")
    args = parser.parse_args()
    try:
        package(args.output, args.revision)
    except FileExistsError:
        parser.error(f"Output already exists: {args.output}")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        parser.error("Docker Compose could not render the canonical Workbench configuration")
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
