"""Test publication package structure without a Docker daemon."""

import hashlib
import json
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = runpy.run_path(ROOT / "scripts/make-public-workbench.py")["package"]
REVISION = "a" * 40
JAR_PATH = "infra/prebuilt/livecut-workbench.jar"
COMPOSE_PATH = "infra/compose.workbench.yml"
DEMO_PATH = "docker-demo.compose.json"
SERVICES = ("workbench", "worker", "source-import")
SUFFIX = "${LIVECUT_WORKBENCH_IMAGE_SUFFIX:-}"
TARGET = "${LIVECUT_WORKBENCH_BUILD_TARGET:-workbench}"
LOCAL_MODEL = {
    "profiles": ["local-model"],
    "image": "ghcr.io/ggml-org/llama.cpp:server-b13151@sha256:a43fd2e2f8bb0caf7cf5ba80cbd017e4ba350ee72cfa91dcde8777b6950b444b",
    "network_mode": "service:workbench",
    "command": ["--alias", "${LIVECUT_LOCAL_MODEL_ALIAS:-livecut-local-gguf}"],
    "volumes": [{"type": "bind", "source": "${LIVECUT_LOCAL_MODEL_FILE:-./.missing-local-model.gguf}",
                 "target": "/models/livecut.gguf", "read_only": True, "bind": {"create_host_path": False}}],
}


def canonical_compose():
    services = {name: {"image": f"livecut-ai-workbench:local{SUFFIX}", "pull_policy": "never"} for name in SERVICES}
    services["workbench"]["build"] = {
        "context": "..", "dockerfile": "infra/docker-demo.Dockerfile", "target": TARGET,
        "args": {"LIVECUT_WORKBENCH_OCR": "${LIVECUT_WORKBENCH_OCR:-0}"},
    }
    services["mysql"] = {"image": "mysql:example"}
    services["workbench"]["depends_on"] = {
        "mysql": {"condition": "service_healthy", "restart": True, "required": True},
    }
    services["local-model"] = LOCAL_MODEL
    return {"name": "livecut-workbench", "services": services,
            "networks": {"database": {"name": "livecut-workbench_database"}},
            "volumes": {"workbench-data": {"name": "livecut-workbench_workbench-data"}}}


def canonical_demo():
    return {
        "name": "livecut-demo",
        "services": {
            "demo": {"image": "livecut-ai-demo:local", "pull_policy": "never",
                     "build": {"context": "..", "dockerfile": "infra/docker-demo.Dockerfile"}},
            "mysql": {"image": "mysql:example"},
        },
        "networks": {"default": {"name": "livecut-demo_default"}},
    }


class PublicWorkbenchPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.jar = self.root / "workbench.jar"
        self.output = self.root / "workbench.zip"
        with ZipFile(self.jar, "w") as jar:
            jar.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n"
                         "Main-Class: org.springframework.boot.loader.launch.JarLauncher\n"
                         "Start-Class: io.livecut.LivecutBackendApplication\n")
            for name in (
                "org/springframework/boot/loader/launch/JarLauncher.class",
                "BOOT-INF/classes/io/livecut/LivecutBackendApplication.class", "BOOT-INF/lib/spring-boot-4.jar",
                "BOOT-INF/classes/static/index.html", "BOOT-INF/classes/static/assets/lesson-sample01.mp4",
            ):
                jar.writestr(name, b"fixture")
        self.compose = canonical_compose()

        def render(arguments, **kwargs):
            config = canonical_demo() if "infra/compose.demo.yml" in arguments else self.compose
            return subprocess.CompletedProcess(arguments, 0, stdout=json.dumps(config), stderr="")

        docker = patch("subprocess.run", side_effect=render)
        self.addCleanup(docker.stop)
        self.docker = docker.start()

    def test_packaged_and_source_downloads_share_unchanged_entries(self):
        fallback = self.root / "source.zip"
        PACKAGE(self.output, REVISION, self.jar)
        PACKAGE(fallback, REVISION)
        commands = [call.args[0] for call in self.docker.call_args_list]
        self.assertEqual(len(commands), 4)
        for workbench, demo in zip(commands[::2], commands[1::2], strict=True):
            self.assertEqual(workbench[2:6], ["--profile", "local-model", "-f", COMPOSE_PATH])
            self.assertEqual(demo[2:4], ["-f", "infra/compose.demo.yml"])
        digest = hashlib.sha256(self.jar.read_bytes()).hexdigest()
        with ZipFile(self.output) as packaged, ZipFile(fallback) as source:
            self.assertEqual(set(packaged.namelist()) - set(source.namelist()), {JAR_PATH})
            self.assertEqual(set(source.namelist()), {
                COMPOSE_PATH, DEMO_PATH, "Start-Workbench.cmd", "scripts/start-workbench.py",
                "scripts/transcribe-local.py", "infra/.env.workbench.example",
                "infra/docker-local-asr.Dockerfile", "infra/docker-local-asr.Dockerfile.dockerignore", "infra/build-whisper.sh",
            })
            for member in ("scripts/transcribe-local.py", "infra/docker-local-asr.Dockerfile",
                           "infra/docker-local-asr.Dockerfile.dockerignore", "infra/build-whisper.sh"):
                self.assertEqual(source.read(member), (ROOT / member).read_bytes())
            self.assertEqual(packaged.read(JAR_PATH), self.jar.read_bytes())
            self.assertEqual(packaged.getinfo(JAR_PATH).compress_type, ZIP_STORED)
            for name in source.namelist():
                if name != COMPOSE_PATH:
                    self.assertEqual(packaged.read(name), source.read(name))
            render_demo = runpy.run_path(ROOT / "scripts/make-public-demo-compose.py")["render"]
            self.assertEqual(source.read(DEMO_PATH), render_demo().encode())
            demo = json.loads(source.read(DEMO_PATH))
            demo_revision = (ROOT / "infra/demo-launch.revision").read_text(encoding="ascii").strip()
            self.assertEqual(demo["name"], "livecut-demo-remote")
            self.assertEqual(demo["services"]["demo"]["build"]["context"],
                             f"https://github.com/Lshiii/LiveCut-AI.git#{demo_revision}")
            fast_config = json.loads(packaged.read(COMPOSE_PATH))
            source_config = json.loads(source.read(COMPOSE_PATH))
            self.assertEqual(fast_config["volumes"], source_config["volumes"])
            self.assertEqual(fast_config["services"]["local-model"], LOCAL_MODEL)
            self.assertEqual(source_config["services"]["local-model"], LOCAL_MODEL)
            for config in (fast_config, source_config):
                self.assertEqual(config["services"]["workbench"]["depends_on"]["mysql"],
                                 {"condition": "service_healthy", "restart": True})
            for name in SERVICES:
                self.assertEqual(source_config["services"][name]["image"], f"livecut-ai-workbench:source-{REVISION}{SUFFIX}")
                self.assertEqual(fast_config["services"][name]["image"], f"livecut-ai-workbench:packaged-{REVISION}{SUFFIX}")
                self.assertEqual(fast_config["services"][name]["pull_policy"], "never")
            fast_build = fast_config["services"]["workbench"]["build"]
            source_build = source_config["services"]["workbench"]["build"]
            self.assertEqual(fast_build["context"], f"https://github.com/Lshiii/LiveCut-AI.git#{REVISION}")
            self.assertEqual(fast_build["context"], source_build["context"])
            self.assertEqual(fast_build["target"], TARGET)
            self.assertNotIn("additional_contexts", source_build)
            self.assertEqual(fast_build["additional_contexts"], {"workbench-prebuilt": "./prebuilt"})
            self.assertEqual(fast_build["args"], {**source_build["args"], "LIVECUT_WORKBENCH_ARTIFACT_SHA256": digest})
            self.assertEqual(fast_build["labels"], {"org.opencontainers.image.revision": REVISION,
                                                    "io.livecut.workbench.artifact.sha256": digest})

    def test_wrong_and_oversize_artifacts_are_rejected_before_creating_the_zip(self):
        with ZipFile(self.jar, "w") as jar:
            jar.writestr("BOOT-INF/classes/static/index.html", "<html></html>")
        with self.assertRaisesRegex(ValueError, "packaged Workbench"):
            PACKAGE(self.output, REVISION, self.jar)
        self.assertFalse(self.output.exists())
        with self.jar.open("wb") as oversized:
            oversized.truncate(96 * 1024 * 1024 + 1)
        with self.assertRaisesRegex(ValueError, "96 MiB"):
            PACKAGE(self.output, REVISION, self.jar)
        self.assertFalse(self.output.exists())
        self.docker.assert_not_called()

    def test_local_model_must_remain_opt_in(self):
        self.compose["services"]["local-model"] = {**LOCAL_MODEL, "profiles": []}
        with self.assertRaisesRegex(ValueError, "services have changed"):
            PACKAGE(self.output, REVISION)
        self.assertFalse(self.output.exists())

    def test_existing_output_is_not_overwritten(self):
        self.output.write_bytes(b"existing package")
        with self.assertRaises(FileExistsError):
            PACKAGE(self.output, REVISION, self.jar)
        self.assertEqual(self.output.read_bytes(), b"existing package")


if __name__ == "__main__":
    unittest.main()
