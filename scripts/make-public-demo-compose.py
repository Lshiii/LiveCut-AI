"""Render the standalone Compose file for the public synthetic demo."""

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = "https://github.com/Lshiii/LiveCut-AI.git"
PROJECT = "livecut-demo-remote"


def render() -> str:
    revision = (ROOT / "infra/demo-launch.revision").read_text(encoding="ascii").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("infra/demo-launch.revision must contain one full Git commit SHA")

    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("COMPOSE_")}
    env["COMPOSE_DISABLE_ENV_FILE"] = "1"
    result = subprocess.run(
        ["docker", "compose", "-f", "infra/compose.demo.yml",
         "config", "--no-interpolate", "--no-path-resolution", "--format", "json"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", check=True, timeout=30,
    )
    compose = json.loads(result.stdout)
    demo = compose["services"]["demo"]
    build = demo["build"]
    if build != {"context": "..", "dockerfile": "infra/docker-demo.Dockerfile"} or demo.get("pull_policy") != "never":
        raise ValueError("The demo build context or image policy has changed")

    compose["name"] = PROJECT
    demo["image"] = f"livecut-ai-demo:source-{revision}"
    build["context"] = f"{ORIGIN}#{revision}"
    build["target"] = "demo"
    build["labels"] = {"org.opencontainers.image.revision": revision}
    for network in compose["networks"].values():
        # Let Compose scope the networks to the standalone project name.
        network.pop("name", None)
    return json.dumps(compose, sort_keys=True, indent=2) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Path to the new Compose JSON file")
    args = parser.parse_args()
    try:
        content = render()
        with args.output.open("x", encoding="utf-8", newline="\n") as target:
            target.write(content)
    except FileExistsError:
        parser.error(f"Output already exists: {args.output}")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        parser.error("Docker Compose could not render infra/compose.demo.yml")
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
