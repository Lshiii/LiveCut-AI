"""Launch an isolated, credential-free LiveCut workbench with synthetic footage."""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import tempfile
import threading
import time
import webbrowser
from contextlib import contextmanager, nullcontext
from pathlib import Path, PureWindowsPath
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

import httpx
from livecut import text_resilience
from livecut.model_budget import transport_factory
from livecut.worker import AnalysisStageExecutor, StageWorker
from livecut.worker_client import WorkerClient

MYSQL_IMAGE = "mysql:8.4.13@sha256:76f0358884cb92d9a086d24e5671c38048d3fef40f2588703d73eb55392d6b69"
COMPOSE_READY = Path("/tmp/livecut-demo-ready")
PLANNER = "demo-planner"
REVIEWER = "demo-reviewer"
INSTRUCTION = "分别剪出缓存失效原因、缓存复用条件，跳过关注引导。"
LINES = [
    "先说缓存为什么失效。改了提示词前缀，同一段历史消息就不能沿用原有缓存。",
    "喜欢这个视频记得关注点赞。接下来讲怎么复用缓存。",
    "固定提示词前缀，然后把新消息追加到历史末尾。",
    "复用还有一个前提，模型版本和缓存策略也必须一致。",
    "我们比较的是同样的请求路径，接下来进入下一节。",
]


def isolated_environment():
    # Avoid loading any user project settings or provider credentials.
    return {name: value for name, value in os.environ.items() if not name.startswith(
        ("LIVECUT_", "DASHSCOPE_", "SPRING_", "SERVER_", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS")
    )}


def probe(command, hint, env):
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace",
                              timeout=10, check=True, env=env)
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError(hint) from None


def resolve_windows_java(command, env):
    launcher = shutil.which(command, path=env.get("PATH"))
    oracle_shim = ("common files", "oracle", "java", "javapath", "java.exe")
    if not launcher or PureWindowsPath(launcher.casefold()).parts[-5:] != oracle_shim:
        return command

    # The Oracle PATH shim spawns a separate JVM that outlives a terminated shim.
    hint = "Oracle Java's PATH launcher did not report a usable runtime. Pass --java with the direct path to JDK bin/java.exe."
    settings = probe([launcher, "-XshowSettings:properties", "-version"], hint, env)
    match = re.search(r"(?m)^[ \t]*java\.home[ \t]*=[ \t]*(.+)$", settings.stdout + "\n" + settings.stderr)
    if match is None:
        raise RuntimeError(hint)
    home = Path(match[1].strip())
    java = home / "bin" / "java.exe"
    if not home.is_absolute() or not java.is_file():
        raise RuntimeError(hint)
    return str(java)


def check_requirements(args, env):
    jar_hint = "Supply the livecut-workbench.jar created by scripts/package-workbench.ps1."
    try:
        with ZipFile(args.jar) as bundle:
            bundle.getinfo("BOOT-INF/classes/io/livecut/LivecutBackendApplication.class")
            bundle.getinfo("BOOT-INF/classes/static/index.html")
    except (OSError, BadZipFile, KeyError):
        raise RuntimeError(f"Invalid workbench package at {args.jar}. {jar_hint}") from None

    java_hint = "Install Java 21 or later and set PATH, or pass --java with the path to java."
    if os.name == "nt":
        args.java = resolve_windows_java(args.java, env)
    java = probe([args.java, "-version"], java_hint, env)
    version = re.search(r'\bversion "(?:1\.)?(\d+)', java.stdout + java.stderr)
    if not version or int(version[1]) < 21:
        raise RuntimeError(java_hint)
    ffmpeg_hint = "Install FFmpeg and set PATH, or pass --ffmpeg with the path to ffmpeg."
    encoders = probe([args.ffmpeg, "-hide_banner", "-encoders"], ffmpeg_hint, env).stdout
    available = set(re.findall(r"(?m)^\s*[VA]\S{5}\s+(\S+)\s+", encoders))
    missing = {"libx264", "aac"} - available
    if missing:
        raise RuntimeError(f"FFmpeg is missing {', '.join(sorted(missing))}. Install a build with both libx264 and AAC.")
    ffprobe_hint = "Install ffprobe from FFmpeg and set PATH, or pass --ffprobe with the path to ffprobe."
    probe([args.ffprobe, "-version"], ffprobe_hint, env)
    if args.mysql_bin:
        mysql = args.mysql_bin
        admin = mysql.with_name("mysqladmin" + mysql.suffix)
        mysql_hint = "Pass --mysql-bin with the path to MySQL 8 mysqld and its matching mysqladmin."
        version = probe([str(mysql), "--no-defaults", "--version"], mysql_hint, env).stdout
        if not re.search(r"\bVer\s+8\.\d+\b", version):
            raise RuntimeError(mysql_hint)
        probe([str(admin), "--no-defaults", "--version"], mysql_hint, env)
    elif not args.compose:
        docker_hint = "Start Docker with Linux containers, or pass --mysql-bin with the path to MySQL 8 mysqld."
        engine = probe(["docker", "info", "--format", "{{.OSType}}"], docker_hint, env).stdout
        if engine.strip() != "linux":
            raise RuntimeError(docker_hint)


def wait_for(check, *, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.25)
    raise RuntimeError("Timed out waiting for the isolated demo service")


@contextmanager
def process(command, log, **kwargs):
    # Route Ctrl+C to the launcher. The launcher shuts each owned service down.
    group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    with log.open("wb") as stream:
        child = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, **group, **kwargs)
        try:
            yield child
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()


def available_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


@contextmanager
def demo_database(work, mysql_bin):
    if mysql_bin:
        # MySQL on Windows needs a data path it can open with native file APIs.
        with tempfile.TemporaryDirectory(prefix="livecut-demo-mysql-") as scratch:
            datadir = Path(scratch) / "mysql"
            init = Path(scratch) / "setup.sql"
            password = secrets.token_hex(24)
            init.write_text(
                "CREATE DATABASE livecut_demo CHARACTER SET utf8mb4;\n"
                f"ALTER USER 'root'@'localhost' IDENTIFIED BY '{password}';\n"
                f"CREATE USER 'livecut'@'localhost' IDENTIFIED BY '{password}';\n"
                "GRANT ALL ON livecut_demo.* TO 'livecut'@'localhost';\n",
                encoding="ascii",
            )
            common = [str(mysql_bin), "--no-defaults", f"--datadir={datadir}"]
            subprocess.run([*common, "--initialize-insecure", f"--log-error={work/'mysql-init.log'}"],
                           check=True, timeout=60)
            port = available_port()
            with process([*common, "--console", "--bind-address=127.0.0.1", f"--port={port}",
                          "--mysqlx=OFF", f"--init-file={init}"], work / "mysql.log") as child:
                def native_ready():
                    if child.poll() is not None:
                        raise RuntimeError(f"MySQL exited. See {work/'mysql.log'}")
                    with socket.socket() as connection:
                        return connection.connect_ex(("127.0.0.1", port)) == 0
                wait_for(native_ready)
                try:
                    yield port, password
                finally:
                    if child.poll() is None:
                        shutdown = subprocess.run(
                            [str(mysql_bin.with_name("mysqladmin" + mysql_bin.suffix)), "--no-defaults",
                             "--protocol=TCP", "--host=127.0.0.1", f"--port={port}", "--user=root", "shutdown"],
                            env={**os.environ, "MYSQL_PWD": password}, check=False, timeout=15,
                        )
                        if shutdown.returncode == 0:
                            child.wait(timeout=15)
        return

    name = f"livecut-demo-{uuid4().hex[:10]}"
    password, root_password = secrets.token_hex(24), secrets.token_hex(24)
    env = {**os.environ, "MYSQL_ROOT_PASSWORD": root_password, "MYSQL_PASSWORD": password}
    subprocess.run(["docker", "run", "-d", "--rm", "--name", name, "-p", "127.0.0.1::3306",
                    "-e", "MYSQL_ROOT_PASSWORD", "-e", "MYSQL_PASSWORD", "-e", "MYSQL_USER=livecut",
                    "-e", "MYSQL_DATABASE=livecut_demo", MYSQL_IMAGE],
                   env=env, check=True, timeout=180, stdout=subprocess.DEVNULL)
    try:
        output = subprocess.check_output(["docker", "port", name, "3306/tcp"], text=True, timeout=15)
        port = int(output.strip().rsplit(":", 1)[1])

        def docker_ready():
            result = subprocess.run(
                ["docker", "exec", "-e", "MYSQL_PWD", name, "mysql", "--protocol=TCP", "--host=127.0.0.1",
                 "--user=livecut", "livecut_demo", "-e", "SELECT 1"],
                check=False, timeout=10, capture_output=True, env={**env, "MYSQL_PWD": password},
            )
            # MySQL's final server is bound only after its temporary initializer has stopped.
            return result.returncode == 0
        wait_for(docker_ready, seconds=120)
        yield port, password
    finally:
        subprocess.run(["docker", "stop", "-t", "8", name], check=False, timeout=20,
                       stdout=subprocess.DEVNULL)


def generate_video(path, ffmpeg):
    colors = ["0x70E3CD", "0xF0BF7D", "0x63A6F9", "0x9D90EC", "0x6AD3B0"]
    filters = []
    for i, color in enumerate(colors):
        active = f"enable='gte(t,{5*i})*lt(t,{5*i+5})'"
        for y, width in [(58, 405), (143, 85 + i * 75), (222, 535)]:
            filters.append(f"drawbox=x=53:y={y}:w={width}:h=18:color={color}:t=fill:{active}")
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
                    "-f", "lavfi", "-i", "color=c=0x181D29:s=640x360:r=24:d=25",
                    "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=25",
                    "-vf", ",".join(filters), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(path)],
                   check=True, timeout=45)


def synthetic_asr(context):
    context.guard.check()
    transcript = [{"utterance_id": f"u{i+1}", "start_ms": 5000*i, "end_ms": 5000*i+4500,
                   "text": line, "source_chunk_id": "demo"} for i, line in enumerate(LINES)]
    path = context.directory / "transcript.json"
    path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")
    lease = context.lease
    return {"schema_version": 1, "job_id": lease.job_id, "video_id": lease.video_id,
            "analysis_generation": lease.generation, "stage_id": lease.stage_id,
            "stage_type": lease.stage_type, "attempt": lease.attempt, "run_token": lease.run_token,
            "input_sha256": lease.source_hash, "data_kind": "model_result", "review_status": "DRAFT",
            "artifacts": [context.artifact("transcript", path)]}


def candidate(goal, title, last, reason):
    first = "u1" if goal == "cause" else "u3"
    return {"goal_id": goal, "title": title, "status": "FOUND", "reason": reason,
            "parts": [{"start_utterance_id": first, "end_utterance_id": last}],
            "excluded": [], "evidence_utterance_ids": [first]}


def fixture_transport(request):
    # This transport has no network client. It only accepts the bundled scenario.
    if request.url.host not in {"planner.invalid", "reviewer.invalid"}:
        raise ValueError("Unexpected demo provider host")
    body = json.loads(request.content)
    messages = body["messages"]
    payload = json.loads(messages[1]["content"])
    system = messages[0]["content"]
    if body["model"] == PLANNER and "核心转写" in system:
        result = {"topics": [
            {"start_utterance_id": "u1", "title": "缓存失效与复用", "summary": "提示词前缀影响缓存，复用还依赖模型版本和缓存策略。",
             "keywords": ["缓存", "提示词前缀", "复用"], "continues_previous": False},
        ]}
    elif body["model"] == PLANNER and payload.get("user_instruction") == INSTRUCTION:
        result = {"goals": [
            {"goal_id": "cause", "description": "缓存失效原因", "queries": ["缓存失效 提示词前缀"]},
            {"goal_id": "reuse", "description": "缓存复用条件", "queries": ["缓存复用 条件 前提"]},
        ], "constraints": {"keep_explanation_complete": True, "exclude": ["关注引导"]}}
    elif body["model"] == PLANNER and payload.get("instruction") == INSTRUCTION:
        result = {"outputs": [
            candidate("cause", "改了前缀为什么会失效", "u1", "第一句解释了失效原因。"),
            candidate("reuse", "缓存复用条件", "u3", "选中了固定前缀和追加消息的做法。"),
        ]}
    elif body["model"] == REVIEWER and payload.get("instruction") == INSTRUCTION:
        result = {"verdicts": [
            {"output_id": "output-001", "status": "SUPPORTED", "reason": "第一句直接解释了缓存失效。",
             "evidence_utterance_ids": ["u1"]},
            {"output_id": "output-002", "status": "DISPUTED", "reason": "候选漏掉了模型版本和缓存策略相同的前提。",
             "evidence_utterance_ids": ["u4"]},
        ]}
    else:
        raise ValueError("Unexpected prompt for the offline demo")
    return httpx.Response(200, json={"choices": [
        {"finish_reason": "stop", "message": {"content": json.dumps(result, ensure_ascii=False)}}
    ]})


def seed(api, work, client, args):
    source = work / "synthetic-cache-lesson.mp4"
    generate_video(source, args.ffmpeg)
    with source.open("rb") as video:
        asset = api.post("/api/videos", files={"file": ("演示素材-缓存课程.mp4", video, "video/mp4")})
        asset.raise_for_status()
    job = api.post("/api/jobs", json={"video_id": asset.json()["id"], "config": {
        "analysis_mode": "topics", "visual_provider": "none", "max_asr_submissions": 0,
        "max_text_calls": 1, "text_model": PLANNER
    }}, headers={"Idempotency-Key": uuid4().hex}).raise_for_status().json()
    job_id = job["id"]
    executor = AnalysisStageExecutor(transport_factory=transport_factory(client),
                                     ffmpeg_path=args.ffmpeg, ffprobe_path=args.ffprobe)

    def execute(context):
        return synthetic_asr(context) if context.lease.stage_type == "ASR" else executor(context)

    worker = StageWorker(client, work / "storage", work / "journal", "demo-seeder", execute,
                         target_job_id=job_id)
    for stage in ("MEDIA", "ASR", "SEGMENT", "TIMELINE"):
        if worker.run_once(stage_type=stage) != "completed":
            raise RuntimeError(f"The demo could not publish {stage}")
    request = api.post(f"/api/jobs/{job_id}/clip-requests", json={
        "instruction": INSTRUCTION, "max_text_calls": 3, "review_mode": "independent_v1"
    }, headers={"Idempotency-Key": uuid4().hex}).raise_for_status().json()
    if worker.run_once(stage_type="SEGMENT") != "completed":
        raise RuntimeError("The demo could not publish the dual-model clip request")
    plan = api.get(f"/api/clip-requests/{request['id']}").raise_for_status().json()
    if (plan["budget"]["text_calls_reserved"] != 3
            or [item["status"] for item in plan["plan"]["outputs"]] != ["FOUND", "NEEDS_REVIEW"]):
        raise RuntimeError("The demo plan does not contain the expected reviewed candidates")
    return job_id, plan, executor


def smoke_export(api, work, worker, plan, args):
    path = f"/api/clip-requests/{plan['id']}"
    outputs = [dict(output) for output in plan["plan"]["outputs"]]
    outputs[0]["enabled"] = True
    saved = api.put(path+"/plan", json={"base_revision": plan["revision"], "outputs": outputs}
                    ).raise_for_status().json()
    identity = {"revision": saved["revision"], "plan_hash": saved["plan_hash"]}
    api.post(path+"/confirm", json=identity).raise_for_status()
    batch = api.post(path+"/exports", json={**identity, "profile": "mp4-h264-aac-v1"}
                     ).raise_for_status().json()
    if worker.run_once(stage_type="EXPORT_CLIP") != "completed":
        raise RuntimeError("The demo export did not complete")
    batch = api.get(f"/api/exports/{batch['id']}").raise_for_status().json()
    clip = batch["clips"][0]
    if clip["status"] != "SUCCEEDED":
        raise RuntimeError("The demo did not publish the confirmed MP4")
    output = work / "export.mp4"
    output.write_bytes(api.get(clip["download_url"]).raise_for_status().content)
    subprocess.run([args.ffmpeg, "-v", "error", "-xerror", "-i", str(output), "-f", "null", "-"],
                   check=True, timeout=30)
    media = json.loads(subprocess.check_output([args.ffprobe, "-v", "error",
        "-show_entries", "format=duration:stream=codec_name", "-of", "json", str(output)], timeout=20))
    duration = float(media["format"]["duration"])
    expected = sum(p["end_ms"] - p["start_ms"] for p in outputs[0]["parts"]) / 1000
    if {s["codec_name"] for s in media["streams"]} != {"h264", "aac"} or abs(duration-expected) > 0.08:
        raise RuntimeError("The demo clip does not match the confirmed interval or encoding profile")
    return {"confirmed_revision": saved["revision"], "export_status": clip["status"],
            "expected_seconds": expected, "actual_seconds": duration, "export_bytes": output.stat().st_size}


def compose_startup_hint(log, status):
    # The Compose log directory is temporary. Summarize known errors without forwarding log contents.
    text = log.read_text(encoding="utf-8", errors="replace").lower()
    if status == -signal.SIGKILL or "outofmemoryerror" in text or "could not reserve enough space" in text:
        return "Check the memory available to Docker, then retry."
    if any(reason in text for reason in ("communications link failure", "access denied for user", "flywayexception")):
        return "Check the temporary database with docker compose -f infra/compose.demo.yml logs mysql."
    return "Check container status with docker compose -f infra/compose.demo.yml ps -a."


def run(args, runtime, *, compose_password=None, host_port=None):
    work = Path("data/demo").resolve() / uuid4().hex[:12]
    work.mkdir(parents=True)
    key = secrets.token_hex(24)
    os.environ.clear()
    os.environ.update(runtime)
    local = {"LIVECUT_TEXT_MODEL": PLANNER, "LIVECUT_TEXT_API_KEY": "offline-demo",
             "LIVECUT_TEXT_BASE_URL": "https://planner.invalid/v1", "LIVECUT_TEXT_API_STYLE": "openai",
             "LIVECUT_CLIP_REVIEW_MODEL": REVIEWER, "LIVECUT_CLIP_REVIEW_API_KEY": "offline-demo-review",
             "LIVECUT_CLIP_REVIEW_BASE_URL": "https://reviewer.invalid/v1",
             "LIVECUT_CLIP_REVIEW_API_STYLE": "openai", "LIVECUT_WORKER_API_KEY": key}
    os.environ.update(local)
    text_resilience.DeadlineHTTPTransport = lambda: httpx.MockTransport(fixture_transport)
    print(f"Isolated synthetic demo. Artifacts: {work}", flush=True)
    if args.compose:
        print("Using the isolated Compose MySQL service…", flush=True)
        database = nullcontext((3306, compose_password))
        db_host, user = "mysql", "livecut_demo"
        address, listen_port = "0.0.0.0", 8080
    else:
        print("Starting temporary MySQL…", flush=True)
        database = demo_database(work, args.mysql_bin)
        db_host, user = "127.0.0.1", "livecut"
        address, listen_port = "127.0.0.1", 0
    with database as (port, password):
        env = {**runtime, **local, "LIVECUT_DB_USER": user, "LIVECUT_DB_PASSWORD": password,
               "LIVECUT_DB_URL": f"jdbc:mysql://{db_host}:{port}/livecut_demo?useSSL=false&allowPublicKeyRetrieval=true",
               "LIVECUT_STORAGE_ROOT": str(work / "storage"), "LIVECUT_DISPATCH_MODE": "poll",
               "LIVECUT_WORKBENCH_DEMO": "true"}
        log = work / "java.log"
        print("Starting workbench…", flush=True)
        with process([args.java, "-jar", str(args.jar), f"--server.address={address}", f"--server.port={listen_port}",
                      "--spring.config.location=optional:classpath:/"], log, env=env) as java:
            def url_ready():
                status = java.poll()
                if status is not None:
                    hint = compose_startup_hint(log, status) if args.compose else f"See {log}."
                    raise RuntimeError(f"Workbench exited during startup (status {status}). {hint}")
                match = re.search(r"Tomcat started on port (\d+)", log.read_text(encoding="utf-8", errors="replace"))
                return f"http://127.0.0.1:{match[1]}" if match else None
            base = wait_for(url_ready)
            with httpx.Client(base_url=base, trust_env=False, timeout=20) as api:
                def health_ready():
                    url_ready()
                    try:
                        return api.get("/actuator/health").status_code == 200
                    except httpx.TransportError:
                        return False
                wait_for(health_ready)
                if "script" not in api.get("/").raise_for_status().text:
                    raise RuntimeError("Supply a packaged workbench JAR")
                worker_client = WorkerClient(base, key, transport=httpx.HTTPTransport(trust_env=False))
                try:
                    print("Preparing the synthetic lesson and reviewed clip candidates…", flush=True)
                    job, plan, executor = seed(api, work, worker_client, args)
                    stop = threading.Event()
                    worker = StageWorker(worker_client, work/"storage", work/"export-journal", "demo-exporter",
                                         executor, target_job_id=job, stop=stop)
                    if args.smoke:
                        report = {"synthetic": True, "review_budget": plan["budget"],
                                  "initial_candidate_status": [item["status"] for item in plan["plan"]["outputs"]],
                                  **smoke_export(api, work, worker, plan, args)}
                        (work/"report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
                        print(json.dumps(report), flush=True)
                    else:
                        path = "/?job=" + job
                        if args.compose:
                            pending = COMPOSE_READY.with_suffix(".pending")
                            pending.write_text(path + "\n", encoding="ascii")
                            pending.replace(COMPOSE_READY)
                            url = f"http://127.0.0.1:{host_port}{path}"
                            print(f"Open the demo: {url}\nPress Ctrl+C to stop the demo.", flush=True)
                        else:
                            url = base + path
                            print(f"{url}\nPress Ctrl+C to stop the demo.", flush=True)
                            if not args.no_browser:
                                webbrowser.open(url)
                        worker.run(poll_seconds=1, stage_type="EXPORT_CLIP")
                finally:
                    worker_client.close()


def stop_compose(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, required=True, help="Path to a packaged livecut-workbench.jar")
    parser.add_argument("--java", default="java")
    parser.add_argument("--ffmpeg", default="ffmpeg")
    parser.add_argument("--ffprobe", default="ffprobe")
    db_mode = parser.add_mutually_exclusive_group()
    db_mode.add_argument("--mysql-bin", type=Path,
                         help="Use an installed mysqld executable instead of Docker")
    db_mode.add_argument("--compose", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--no-browser", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true", help="Run and verify an MP4 export, then exit")
    mode.add_argument("--check", action="store_true", help="Check the package and tools without starting any services")
    args = parser.parse_args()
    ready_marker = None
    try:
        args.jar = args.jar.expanduser().resolve()
        if args.mysql_bin:
            args.mysql_bin = args.mysql_bin.expanduser().resolve()
        compose_password = host_port = None
        if args.compose:
            if not Path("/.dockerenv").is_file():
                raise RuntimeError("Start the Compose demo with docker compose -f infra/compose.demo.yml up --build.")
            compose_password = os.environ.get("LIVECUT_DEMO_DB_PASSWORD")
            if not compose_password:
                raise RuntimeError("The Compose demo requires LIVECUT_DEMO_DB_PASSWORD.")
            host_port = os.environ.get("LIVECUT_DEMO_HOST_PORT", "18180")
            if not re.fullmatch(r"[0-9]{1,5}", host_port) or not 1 <= int(host_port) <= 65535:
                raise RuntimeError("LIVECUT_DEMO_HOST_PORT must be a valid TCP port number.")
            host_port = int(host_port)
            if not args.check:
                if not args.smoke:
                    COMPOSE_READY.unlink(missing_ok=True)
                    ready_marker = COMPOSE_READY
                signal.signal(signal.SIGTERM, stop_compose)
        runtime = isolated_environment()
        check_requirements(args, runtime)
        if args.check:
            print("Demo requirements met. Remove --check to start the isolated workbench.")
        else:
            run(args, runtime, compose_password=compose_password, host_port=host_port)
    except (OSError, RuntimeError, subprocess.SubprocessError, httpx.HTTPError) as error:
        parser.exit(1, f"Demo failed: {error}\n")
    except KeyboardInterrupt:
        pass
    finally:
        if ready_marker is not None:
            ready_marker.unlink(missing_ok=True)
