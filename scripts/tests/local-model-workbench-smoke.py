"""Exercise an already booted, empty native workbench through its real budgeted Worker.

Requires an isolated Java/MySQL instance and a loopback local-openai model, plus a
shared absolute storage root. Starts no services. Uploaded SRT avoids ASR requests.
Only bounded proof metadata and the verified MP4 are written to the output folder;
private model responses and Worker credentials stay in the disposable storage.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from livecut.media import probe_media
from livecut.model_budget import transport_factory
from livecut.segmentation import LOCAL_TEXT_STYLE, _configured_text_endpoint
from livecut.text_resilience import TextRetryPolicy
from livecut.worker import AnalysisStageExecutor, StageWorker
from livecut.worker_client import WorkerClient

ROOT = Path(__file__).resolve().parents[2]
ANALYSIS_CALLS = 6
ROUGH_CUT_CALLS = 12
POLICY = "whole_video_rough_cut_v1"
OVERRIDES = ("LIVECUT_TEXT_MAX_ATTEMPTS", "LIVECUT_TEXT_ATTEMPT_TIMEOUT_SECONDS",
             "LIVECUT_TEXT_TOTAL_TIMEOUT_SECONDS", "LIVECUT_TEXT_RETRY_BACKOFF_SECONDS")


class SmokeError(Exception):
    pass


def require(condition, code):
    if not condition:
        raise SmokeError(code)


def digest(path):
    with Path(path).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def save(output, proof):
    (output / "proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")


def fixture():
    spec = importlib.util.spec_from_file_location("local_text_fixture", ROOT / "scripts/tests/local-text-model-smoke.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def clock(milliseconds):
    seconds, ms = divmod(milliseconds, 1000)
    minutes, second = divmod(seconds, 60)
    hour, minute = divmod(minutes, 60)
    return f"{hour:02d}:{minute:02d}:{second:02d},{ms:03d}"


def authored_srt(cues):
    return "\n\n".join(f"{number}\n{clock(start)} --> {clock(end)}\n{text}"
                       for number, (_, start, end, text) in enumerate(cues, 1)) + "\n"


def origin(value):
    parsed = urlsplit(value)
    require(parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost"}
            and not parsed.username and not parsed.password and parsed.path in {"", "/"}
            and not parsed.query and not parsed.fragment, "LOOPBACK_ORIGIN_REQUIRED")
    return value.rstrip("/")


class Api:
    def __init__(self, base):
        self.client = httpx.Client(base_url=base, timeout=30, trust_env=False, follow_redirects=False)

    def call(self, path, *, body=None, method="GET", key=None, files=None):
        require(path.startswith("/api/") and not urlsplit(path).netloc, "INVALID_PUBLIC_PATH")
        headers = {"Idempotency-Key": key} if key else {}
        response = self.client.request(method, path, json=body, headers=headers, files=files)
        try:
            require(response.status_code in {200, 201}, f"PUBLIC_HTTP_{response.status_code}")
            return response.json()
        finally:
            response.close()


def observe_stage(context, operation, elapsed, completed):
    """Project private checkpoints without paths, request bodies, responses or credentials."""
    directory = context.directory
    logical = []
    checkpoint = "intent" if operation == "rough_cut" else "topics"
    state_path = directory / checkpoint / "state.json"
    if state_path.is_file():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        for call in state["calls"]:
            window, attempt = call["window_index"], call["attempt"]
            require(type(window) is int and window >= 0 and type(attempt) is int and attempt in {0, 1},
                    "INVALID_CHECKPOINT_CALL")
            phase = "topic_window" if operation == "topic_analysis" else {0: "goals", 1: "plan"}.get(window)
            require(phase is not None, "UNEXPECTED_MODEL_PHASE")
            feedback = call.get("validation_feedback")
            rule = call.get("validation_rule", feedback.get("rule") if isinstance(feedback, dict) else None)
            require(rule is None or isinstance(rule, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", rule),
                    "INVALID_VALIDATION_RULE")
            usage = call.get("usage", {})
            tokens = {name: usage.get(name) for name in ("prompt_tokens", "completion_tokens")}
            require(all(value is None or type(value) is int and 0 <= value <= 2**53 - 1
                        for value in tokens.values()), "INVALID_USAGE")
            logical.append({"phase": phase, "window_index": window, "format_attempt": attempt,
                            "http_status": call.get("http_status"), "validation_rule": rule, **tokens,
                            "validated": False if rule or call.get("validation_error") else True if completed else None})
    trace_path = directory / "text-execution-trace.json"
    physical = []
    if trace_path.is_file():
        trace = json.loads(trace_path.read_text(encoding="utf-8"))
        groups = list(dict.fromkeys(row["logical_hash"] for row in trace["calls"]))
        phases = dict(zip(groups, (call["phase"] for call in logical), strict=True)) if len(groups) == len(logical) else {}
        for call in trace["calls"]:
            require(call["provider"] == "primary", "UNEXPECTED_FALLBACK_PROVIDER")
            require(re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", call["state"]), "INVALID_TRACE_STATE")
            row = {key: call[key] for key in ("state", "attempt_number", "max_attempts", "timeout_seconds",
                                            "elapsed_seconds", "retry_in_seconds")}
            require(all(type(value) is int and 0 <= value <= 1800 for value in row.values() if not isinstance(value, str)),
                    "INVALID_TRACE_VALUE")
            row["phase"] = phases.get(call["logical_hash"], "unmapped")
            if "error_code" in call:
                require(re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", call["error_code"]), "INVALID_TRACE_ERROR")
                row["error_code"] = call["error_code"]
            physical.append(row)
    return {"stage_id": context.lease.stage_id, "stage_type": context.lease.stage_type,
            "required_worker_protocol": context.lease.required_worker_protocol,
            "attempt": context.lease.attempt, "operation": operation, "executor_completed": completed,
            "wall_seconds": round(elapsed, 6), "logical_calls": logical, "text_events": physical}


def run(args, proof):
    sample = fixture()
    source = ROOT / sample.SOURCE
    subtitles = source.with_suffix(".srt")
    subtitle_srt = subtitles.read_text(encoding="utf-8")
    require(subtitle_srt == authored_srt(sample.CUES), "PUBLISHED_SUBTITLES_CHANGED")
    require(digest(source) == sample.SOURCE_SHA256, "SOURCE_HASH_CHANGED")
    media = probe_media(source)
    require(media.duration_ms == sample.SOURCE_DURATION_MS and media.audio_codec is None, "SOURCE_MEDIA_CHANGED")
    require(os.environ.get("LIVECUT_TEXT_API_STYLE") == LOCAL_TEXT_STYLE, "LOCAL_TEXT_STYLE_REQUIRED")
    _configured_text_endpoint()  # Production loopback/auth validation, without making a request.
    require(not any(name in os.environ for name in OVERRIDES), "DEFAULT_TEXT_RETRY_POLICY_REQUIRED")
    policy = TextRetryPolicy.from_env(local_defaults=True)
    require(policy.attempt_timeout_seconds == 300, "DEFAULT_LOCAL_TIMEOUT_MUST_BE_300")
    key = os.environ.get("LIVECUT_WORKER_API_KEY", "")
    require(bool(key), "WORKER_API_KEY_REQUIRED")
    storage = args.storage_root.resolve()
    require(storage.is_dir() and not args.output_dir.resolve().is_relative_to(storage), "ISOLATED_SHARED_STORAGE_REQUIRED")
    base = origin(args.base_url)
    api = Api(base)
    internal = WorkerClient(base, key)
    stop = threading.Event()
    timer = threading.Timer(args.deadline_seconds, stop.set)
    timer.daemon = True
    timer.start()
    started = time.monotonic()
    proof.update(source={"sha256": sample.SOURCE_SHA256, "duration_ms": media.duration_ms,
                         "subtitle_sha256": digest(subtitles)},
                 retry_policy=asdict(policy), stages=[], budgets={})
    try:
        require(internal.analysis_readiness_supported(), "AUTHENTICATED_CURRENT_WORKER_API_REQUIRED")
        require(not api.call("/api/jobs?limit=1")["items"] and not api.call("/api/videos?limit=1")["items"],
                "EMPTY_ISOLATED_DATABASE_REQUIRED")
        require(api.call("/api/clip-capabilities/whole-video-rough-cut")["worker_protocol"] == 10,
                "ROUGH_CUT_PROTOCOL_REQUIRED")
        with source.open("rb") as film:
            video = api.call("/api/videos", method="POST", files={"file": ("local-model-synthetic-lesson.mp4", film, "video/mp4")})
        require(video["content_hash"] == sample.SOURCE_SHA256, "UPLOADED_SOURCE_CHANGED")
        require(digest(storage / "videos" / (video["id"] + ".mp4")) == sample.SOURCE_SHA256, "SHARED_STORAGE_MISMATCH")
        job = api.call("/api/jobs", method="POST", key=str(uuid4()), body={"video_id": video["id"],
                       "subtitle_srt": subtitle_srt, "config": {
                           "analysis_mode": "topics", "visual_provider": "none", "max_text_calls": ANALYSIS_CALLS}})
        job_id = str(UUID(job["id"]))
        proof.update(video_id=video["id"], job_id=job_id)
        require(job["budget"]["max_asr_submissions"] == 0, "SUBTITLE_JOB_MUST_NOT_RESERVE_ASR")
        require(job["config"]["text_model"] == os.environ.get("LIVECUT_TEXT_MODEL"), "JAVA_WORKER_MODEL_MISMATCH")
        expected_protocols = {"MEDIA": 13, "ASR": 12}
        # Only the standard executor is called; this wrapper observes after it returns or fails.
        executor = AnalysisStageExecutor(transport_factory=transport_factory(internal),
                                        ffmpeg_path=args.ffmpeg, ffprobe_path=args.ffprobe)

        def execute(context):
            operation = ("rough_cut" if "clip_request" in context.lease.config else "topic_analysis") \
                if context.lease.stage_type == "SEGMENT" else context.lease.stage_type.lower()
            begin, completed = time.monotonic(), False
            try:
                result = executor(context)
                completed = True
                return result
            finally:
                proof["stages"].append(observe_stage(context, operation, time.monotonic() - begin, completed))
                save(args.output_dir, proof)

        with tempfile.TemporaryDirectory(prefix="livecut-native-model-journal-") as journal:
            worker = StageWorker(internal, storage, Path(journal), "native-smoke-" + uuid4().hex,
                                 execute, target_job_id=job_id, stop=stop, registration_wait_seconds=0,
                                 heartbeat_seconds=5, worker_heartbeat_seconds=5)

            def drive(path, terminal, stage_type):
                while not stop.is_set():
                    snapshot = api.call(path)
                    if "budget" in snapshot:
                        proof["budgets"]["rough_cut"] = snapshot["budget"]
                    proof.setdefault("statuses", {})[stage_type] = snapshot["status"]
                    if snapshot["status"] == terminal:
                        return snapshot
                    require(snapshot["status"] not in {"FAILED", "CANCELLED", "PARTIAL_FAILED"}, "NATIVE_STAGE_FAILED")
                    worker.run_once(stage_type=stage_type)
                    time.sleep(0.1)
                raise SmokeError("NATIVE_SMOKE_DEADLINE_EXCEEDED")

            for stage_type in ("MEDIA", "ASR", "SEGMENT", "TIMELINE"):
                while True:
                    current = internal.job(job_id)
                    proof["budgets"]["analysis"] = current["budget"]
                    proof.setdefault("statuses", {})["analysis"] = current["status"]
                    stage = next(s for s in current["stages"] if s["stage_type"] == stage_type)
                    if stage["status"] == "SUCCEEDED":
                        break
                    require(not stop.is_set() and current["status"] not in {"FAILED", "CANCELLED"}, "ANALYSIS_STAGE_FAILED")
                    require(stage["status"] in {"READY", "RUNNING"}, "ANALYSIS_STAGE_NOT_READY")
                    worker.run_once(stage_type=stage_type)
                if stage_type in expected_protocols:
                    observed = next(row for row in proof["stages"] if row["stage_id"] == stage["id"])
                    require(observed["required_worker_protocol"] == expected_protocols[stage_type], "SUBTITLE_PROTOCOL_CHANGED")
            job = internal.job(job_id)
            require(job["status"] == "REVIEW_READY", "ANALYSIS_NOT_READY")
            proof["budgets"]["analysis"] = job["budget"]
            require(job["budget"]["asr_calls_reserved"] == 0 and 1 <= job["budget"]["text_calls_reserved"] <= ANALYSIS_CALLS,
                    "INVALID_ANALYSIS_BUDGET")
            rough = api.call(f"/api/jobs/{job_id}/clip-requests", method="POST", key=str(uuid4()), body={
                "instruction": sample.INSTRUCTION, "max_text_calls": ROUGH_CUT_CALLS, "output_policy": POLICY})
            request_id = str(UUID(rough["id"]))
            proof["clip_request_id"] = request_id
            path = f"/api/clip-requests/{request_id}"
            rough = drive(path, "PLAN_READY", "SEGMENT")
            proof["budgets"]["rough_cut"] = rough["budget"]
            require(rough["source"]["video_sha256"] == sample.SOURCE_SHA256 and rough["output_policy"] == POLICY,
                    "ROUGH_CUT_SOURCE_CHANGED")
            rows = rough["utterances"]
            require(len(rows) == len(sample.CUES) and all(
                (row["start_ms"], row["end_ms"], row["text"]) == (start, end, text)
                for row, (_, start, end, text) in zip(rows, sample.CUES, strict=True)), "AUTHORED_CUES_CHANGED")
            candidate, = rough["plan"]["outputs"]
            parts = candidate["parts"]
            selected = sum(part["end_ms"] - part["start_ms"] for part in parts)
            retained = [row["utterance_id"] for row in rows if any(
                part["start_ms"] <= row["start_ms"] and row["end_ms"] <= part["end_ms"] for part in parts)]
            required = [row["utterance_id"] for row in rows[-2:]]
            proof["quality_gate"] = {"passed": candidate["status"] == "FOUND" and 0 < selected <= sample.MAX_CLIP_DURATION_MS
                                     and set(required).issubset(retained), "status": candidate["status"],
                                     "selected_duration_ms": selected, "duration_limit_ms": sample.MAX_CLIP_DURATION_MS,
                                     "required_cue_ids": required,
                                     "retained_cue_ids": retained,
                                     "parts": [{name: part[name] for name in sample.PART_FIELDS} for part in parts]}
            save(args.output_dir, proof)
            require(proof["quality_gate"]["passed"], "NATIVE_ROUGH_CUT_QUALITY_GATE_FAILED")
            require(2 <= rough["budget"]["text_calls_reserved"] <= ROUGH_CUT_CALLS, "INVALID_ROUGH_CUT_BUDGET")
            candidate["enabled"] = True
            saved = api.call(path + "/plan", method="PUT", body={"base_revision": rough["revision"], "outputs": [candidate]})
            require(saved["plan"]["outputs"][0]["parts"] == parts, "SAVED_PARTS_CHANGED")
            identity = {"revision": saved["revision"], "plan_hash": saved["plan_hash"]}
            confirmed = api.call(path + "/confirm", method="POST", body=identity)
            require(saved["revision"] in confirmed["confirmed_revisions"], "CONFIRMATION_MISSING")
            exported = api.call(path + "/exports", method="POST", body={**identity, "profile": "h264-aac-v1"})
            export_id = str(UUID(exported["id"]))
            proof["export_id"] = export_id
            exported = drive("/api/exports/" + export_id, "SUCCEEDED", "EXPORT_CLIP")
            inventory = api.call(f"/api/exports/{export_id}/manifest")
            require(inventory["source_video_sha256"] == sample.SOURCE_SHA256 and len(inventory["clips"]) == 1,
                    "EXPORT_SOURCE_CHANGED")
            entry, = inventory["clips"]
            url = entry["file"]["download_url"]
            parsed = urlsplit(url)
            require(not parsed.scheme and not parsed.netloc and parsed.path.startswith(f"/api/exports/{export_id}/clips/"),
                    "INVALID_DOWNLOAD_PATH")
            response = api.client.get(url)
            require(response.status_code == 200, "EXPORT_DOWNLOAD_FAILED")
            movie = args.output_dir / "schema-reuse.mp4"
            movie.write_bytes(response.content)
            response.close()
            require(movie.stat().st_size == entry["file"]["size_bytes"] and digest(movie) == entry["file"]["sha256"],
                    "DOWNLOADED_EXPORT_HASH_MISMATCH")
            result = probe_media(movie, ffprobe_path=args.ffprobe)
            require(result.video_codec == "h264" and result.audio_codec is None and abs(result.duration_ms - selected) <= 100,
                    "EXPORTED_MEDIA_CHANGED")
            subprocess.run([args.ffmpeg, "-v", "error", "-xerror", "-nostdin", "-i", str(movie),
                            "-map", "0:v:0", "-f", "null", "-"], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
            proof["mp4"] = {"file": movie.name, "sha256": digest(movie), "size_bytes": movie.stat().st_size,
                            "duration_ms": result.duration_ms, "video_codec": result.video_codec,
                            "audio_codec": result.audio_codec, "full_decode": "passed"}
            for operation, budget in (("topic_analysis", job["budget"]), ("rough_cut", rough["budget"])):
                events = [event for row in proof["stages"] if row["operation"] == operation for event in row["text_events"]]
                requests = [event for event in events if event["state"] == "REQUESTING"]
                require(requests and all(event["timeout_seconds"] == 300 for event in requests), "PRODUCTION_TIMEOUT_NOT_OBSERVED")
                require(len(requests) == budget["text_calls_reserved"], "NATIVE_REQUEST_BUDGET_MISMATCH")
            require(all(row["attempt"] == 1 and row["executor_completed"] for row in proof["stages"]),
                    "UNEXPECTED_STAGE_REEXECUTION")
            proof.update(passed=True, wall_seconds=round(time.monotonic() - started, 6), asr_requests=0, visual_requests=0)
            save(args.output_dir, proof)
    finally:
        timer.cancel()
        stop.set()
        # On a native failure retain the real Java budget/status, without retrying a model task.
        if "job_id" in proof:
            try:
                latest = internal.job(proof["job_id"])
                proof["budgets"]["analysis"] = latest["budget"]
                proof.setdefault("statuses", {})["analysis"] = latest["status"]
                if "clip_request_id" in proof:
                    latest = api.call("/api/clip-requests/" + proof["clip_request_id"])
                    proof["budgets"]["rough_cut"] = latest["budget"]
                    proof["statuses"]["rough_cut"] = latest["status"]
                save(args.output_dir, proof)
            except Exception:
                pass
        internal.close()
        api.client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--storage-root", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--source-revision")
    parser.add_argument("--deadline-seconds", type=int, default=1200)
    parser.add_argument("--ffmpeg", default=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"))
    parser.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    args = parser.parse_args()
    require(60 <= args.deadline_seconds <= 1800, "INVALID_SMOKE_DEADLINE")
    require(args.source_revision is None or re.fullmatch(r"[0-9a-f]{40}", args.source_revision), "INVALID_SOURCE_REVISION")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    require(not any(args.output_dir.iterdir()), "EMPTY_PROOF_DIRECTORY_REQUIRED")
    proof = {"mode": "native_java_stage_worker_local_model", "source_revision": args.source_revision, "passed": False}
    try:
        run(args, proof)
    except Exception as error:
        code = str(error) if isinstance(error, SmokeError) else getattr(error, "code", "NATIVE_SMOKE_FAILED")
        proof["failure"] = {"code": code if isinstance(code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", code)
                            else "NATIVE_SMOKE_FAILED", "exception_type": type(error).__name__}
        save(args.output_dir, proof)
        print(json.dumps({"passed": False, **proof["failure"]}), flush=True)
        raise SystemExit(1) from None
    print(json.dumps({"passed": True, "job_id": proof["job_id"], "clip_request_id": proof["clip_request_id"],
                      "planned_duration_ms": proof["quality_gate"]["selected_duration_ms"],
                      "actual_duration_ms": proof["mp4"]["duration_ms"]}), flush=True)


if __name__ == "__main__":
    main()
