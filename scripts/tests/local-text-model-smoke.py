"""Exercise the real local text model on the repository's synthetic video lesson."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx
from livecut.intent import ROUGH_CUT_POLICY, build_clip_plan
from livecut.media import MediaError, export_composed_clip, probe_media
from livecut.segmentation import LOCAL_TEXT_STYLE, SegmentationError, _configured_text_endpoint
from livecut.topics import discover_topics

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path("frontend/preview/public/sample/lesson.mp4")
SOURCE_SHA256 = "1ae04ea82aed61bbc344195ba2264869ef17c0113ffaeb6d393df08235e5282e"
SOURCE_DURATION_MS = 25_000
MAX_CLIP_DURATION_MS = 20_000
TOPIC_MAX_CALLS = 2
PLAN_MAX_CALLS = 4
INSTRUCTION = (
    "Make one clip under 20 seconds explaining when a stale cache value is safe to reuse "
    "and what to do if its schema version changed. Keep the complete explanation."
)
REQUIRED_CUES = ("same-schema", "new-schema")
TOPIC_HINT_FIELDS = (
    "segment_id", "title", "summary", "start_ms", "end_ms", "start_utterance_id", "end_utterance_id",
)
PART_FIELDS = ("start_utterance_id", "end_utterance_id", "start_ms", "end_ms")

# English cues in frontend/preview/demoFixture.ts for the exact MP4 above.
CUES = (
    ("cache-hit", 0, 4_500, "A fresh cache hit returns immediately."),
    ("stale-while-refresh", 4_500, 9_000, "A stale hit can return while the cache refreshes."),
    ("background", 9_000, 13_500, "A background refresh avoids blocking the request."),
    ("same-schema", 13_500, 18_500, "Only reuse a stale value if its schema version still matches."),
    ("new-schema", 18_500, 25_000, "If the version changed, fetch a fresh value before replying."),
)


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def count_model_calls(state: Path, minimum: int, maximum: int) -> int:
    calls = json.loads(state.read_text(encoding="utf-8"))["calls"]
    if not minimum <= len(calls) <= maximum or any(
            call["status"] != "received" or call["http_status"] != 200 or call["provider_failed"]
            for call in calls):
        raise ValueError("The stage did not complete within its configured local request budget")
    return len(calls)


def measured_client(observations: list[dict]) -> httpx.Client:
    started: dict[int, float] = {}

    def before(request: httpx.Request) -> None:
        started[id(request)] = time.perf_counter()

    def after(response: httpx.Response) -> None:
        response.read()
        observations.append({"http_status": response.status_code,
                             "wall_seconds": round(time.perf_counter() - started.pop(id(response.request)), 6)})

    return httpx.Client(timeout=300, trust_env=False, follow_redirects=False,
                        event_hooks={"request": [before], "response": [after]})


def call_telemetry(stage: str, state: Path, observations: list[dict]) -> list[dict]:
    calls = json.loads(state.read_text(encoding="utf-8"))["calls"]
    if len(calls) != len(observations):
        raise ValueError("Measured HTTP requests do not match the fresh stage ledger")
    result = []
    for call, observed in zip(calls, observations, strict=True):
        window, attempt = call["window_index"], call["attempt"]
        if (type(window) is not int or window < 0 or type(attempt) is not int or attempt not in {0, 1}
                or call["http_status"] != observed["http_status"]):
            raise ValueError("Measured request identity does not match the stage ledger")
        usage = call.get("usage", {})
        if not isinstance(usage, dict):
            raise ValueError("Local model usage must be an object")
        tokens = {name: usage.get(name) for name in ("prompt_tokens", "completion_tokens")}
        if any(value is not None and (type(value) is not int or not 0 <= value <= 2**53 - 1)
               for value in tokens.values()):
            raise ValueError("Local model token counts must be bounded nonnegative integers")
        feedback = call.get("validation_feedback")
        rule = call.get("validation_rule", feedback.get("rule") if isinstance(feedback, dict) else None)
        if rule is not None and (not isinstance(rule, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", rule)):
            raise ValueError("The smoke ledger contains an unsafe validation rule")
        phase = "topic_window" if stage == "topic_analysis" else {0: "goals", 1: "plan"}.get(window, "unknown")
        result.append({"stage": stage, "phase": phase, "window_index": window, "attempt": attempt,
                       **observed, **tokens, "validation_rule": rule,
                       "validated": rule is None and not bool(call.get("validation_error"))})
    return result


def token_totals(calls: list[dict]) -> dict:
    return {name: sum(call[name] for call in calls) if all(call[name] is not None for call in calls) else None
            for name in ("prompt_tokens", "completion_tokens")}


def run(output: Path, *, source_revision: str | None = None, experimental_rough_cut: bool = False,
        rough_cut_profile: str | None = None) -> dict:
    if source_revision is not None and not re.fullmatch(r"[0-9a-f]{40}", source_revision):
        raise ValueError("--source-revision must be a full lowercase Git commit SHA")
    if experimental_rough_cut and rough_cut_profile is not None:
        raise ValueError("Select either the compatibility flag or an explicit rough-cut profile")
    profile = rough_cut_profile or ("compact-v2" if experimental_rough_cut else "legacy")
    if profile not in {"legacy", "compact-v2", "focused-v3"}:
        raise ValueError("Invalid rough-cut smoke profile")
    model = os.environ.get("LIVECUT_TEXT_MODEL")
    if os.environ.get("LIVECUT_TEXT_API_STYLE") != LOCAL_TEXT_STYLE or not model:
        raise ValueError("Set the explicit local-openai style, base URL and text model")
    endpoint = _configured_text_endpoint()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("The proof output directory must be empty")

    source = Path(os.environ.get("LIVECUT_SMOKE_SOURCE_ROOT", str(ROOT))) / SOURCE
    if sha256(source) != SOURCE_SHA256:
        raise ValueError("The source MP4 no longer matches the synthetic lesson")
    media = probe_media(source)
    if media.duration_ms != SOURCE_DURATION_MS or media.audio_codec is not None:
        raise ValueError("Expected the original silent 25-second lesson")
    utterances = [
        {"utterance_id": cue, "start_ms": start, "end_ms": end, "text": text,
         "source_chunk_id": "demo-en"}
        for cue, start, end, text in CUES
    ]
    transcript_sha256 = hashlib.sha256(
        json.dumps(utterances, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    with tempfile.TemporaryDirectory(prefix="livecut-local-model-") as temp:
        work = Path(temp)
        pipeline_started = time.perf_counter()
        common = {"model": model, "base_url": endpoint, "job_id": "demo-job", "video_id": "demo-lesson"}
        observed = []
        started = time.perf_counter()
        print("Starting topic analysis", flush=True)
        with measured_client(observed) as client:
            analysis = discover_topics(utterances, SOURCE_DURATION_MS, work, **common,
                                       asr_model_id="authored-demo-cues", max_calls=TOPIC_MAX_CALLS, client=client)
        topic_seconds = round(time.perf_counter() - started, 6)
        hints = [{key: segment[key] for key in TOPIC_HINT_FIELDS} for segment in analysis["segments"]]
        if not hints:
            raise ValueError("Topic analysis returned no validated sections")
        topic_calls = count_model_calls(work / "topics" / "state.json", 1, TOPIC_MAX_CALLS)
        topic_metrics = call_telemetry("topic_analysis", work / "topics" / "state.json", observed)
        print(f"Topic analysis validated {len(hints)} sections in {topic_calls} model requests", flush=True)
        observed = []
        started = time.perf_counter()
        # Omit the option for legacy so the pinned baseline keeps its exact default behavior.
        rough_cut_options = {} if profile == "legacy" else {"local_prompt_profile": profile}
        if profile == "focused-v3":
            # This authored fixture declares no excluded content; do not infer that list from model output.
            rough_cut_options["declared_exclusions"] = ()
        print(f"Starting rough cut ({profile})", flush=True)
        with measured_client(observed) as client:
            plan = build_clip_plan(
                utterances, SOURCE_DURATION_MS, INSTRUCTION, work, **common,
                request_id="demo-rough-cut", source_hash=SOURCE_SHA256, transcript_hash=transcript_sha256,
                output_policy=ROUGH_CUT_POLICY, topic_hints=hints, max_calls=PLAN_MAX_CALLS, client=client,
                **rough_cut_options,
            )
        plan_seconds = round(time.perf_counter() - started, 6)
        plan_calls = count_model_calls(work / "intent" / "state.json", 2, PLAN_MAX_CALLS)
        plan_metrics = call_telemetry("rough_cut", work / "intent" / "state.json", observed)
        candidate, = plan["outputs"]
        parts = [{key: part[key] for key in PART_FIELDS} for part in candidate["parts"]]
        duration = sum(part["end_ms"] - part["start_ms"] for part in parts)
        retained = [
            cue for cue, start, end, _ in CUES
            if any(part["start_ms"] <= start and end <= part["end_ms"] for part in parts)
        ]
        schema = None
        if profile == "focused-v3":
            phase_input = json.loads((work / "intent" / "phase-1-input.json").read_text(encoding="utf-8"))
            schema = phase_input.get("response_schema")
        schema_used = isinstance(schema, dict) and schema.get("type") == "object"
        schema_hash = (hashlib.sha256(json.dumps(schema, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                       if schema_used else None)
        schema_gate = profile != "focused-v3" or schema_used
        content_gate = (candidate["status"] == "FOUND" and set(REQUIRED_CUES).issubset(retained)
                        and 0 < duration <= MAX_CLIP_DURATION_MS)
        component_labels = [label for line in candidate["reason"].splitlines()
                            for label in ("已定位", "待核对", "未找到") if line.startswith(label + "「")]
        quality = {"passed": schema_gate and content_gate, "source_revision": source_revision,
                   "rough_cut_prompt": profile, "plan_response_schema_used": schema_used,
                   "declared_exclusions_configured": "declared_exclusions" in rough_cut_options,
                   "plan_response_schema_sha256": schema_hash, "status": candidate["status"],
                   "selected_duration_ms": duration, "retained_cue_ids": retained,
                   "component_labels": component_labels, "calls": topic_metrics + plan_metrics}
        # Retain bounded diagnostics even if this arm fails, without publishing prompts or model output.
        (output / "quality-gate.json").write_text(json.dumps(quality, indent=2) + "\n", encoding="utf-8")
        if not schema_gate:
            raise ValueError("The focused-v3 fixture did not apply the plan response schema")
        if not content_gate:
            print(json.dumps(quality, ensure_ascii=False), flush=True)
            raise ValueError(
                f"Expected both schema cues in a candidate under 20 seconds, got {candidate['status']} "
                f"with {duration} ms and retained cue IDs {retained}"
            )

        started = time.perf_counter()
        clip = export_composed_clip(source, work / "schema-reuse.mp4",
                                    [{k: p[k] for k in ("start_ms", "end_ms")} for p in parts])
        if clip.video_codec != "h264" or clip.audio_codec is not None or not 0 < clip.duration_ms <= MAX_CLIP_DURATION_MS:
            raise ValueError("The export did not produce the expected short, silent H.264 MP4")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(clip.path),
             "-map", "0:v:0", "-f", "null", "-"],
            check=True, stdout=subprocess.DEVNULL, timeout=60,
        )
        export_seconds = round(time.perf_counter() - started, 6)
        proof = {
            "mode": "real_loopback_text_model",
            "model": model,
            "source": {"file": SOURCE.as_posix(), "sha256": SOURCE_SHA256, "duration_ms": SOURCE_DURATION_MS},
            "transcript": {"origin": "authored_demo_english_cues", "count": len(CUES), "sha256": transcript_sha256},
            "model_requests": {"topic_analysis": topic_calls, "rough_cut": plan_calls,
                               "total": topic_calls + plan_calls, "asr": 0, "visual": 0},
            "benchmark": {"source_revision": source_revision,
                          "rough_cut_prompt": profile,
                          "declared_exclusions_configured": "declared_exclusions" in rough_cut_options,
                          "plan_response_schema_used": schema_used,
                          "plan_response_schema_sha256": schema_hash,
                          "wall_seconds": {"topic_analysis": topic_seconds, "rough_cut": plan_seconds,
                                           "export_and_decode": export_seconds,
                                           "pipeline": round(time.perf_counter() - pipeline_started, 6)},
                          "calls": topic_metrics + plan_metrics,
                          "tokens": {"topic_analysis": token_totals(topic_metrics),
                                     "rough_cut": token_totals(plan_metrics),
                                     "total": token_totals(topic_metrics + plan_metrics)}},
            "topic_sections": [{key: hint[key] for key in TOPIC_HINT_FIELDS if key not in {"title", "summary"}}
                               for hint in hints],
            "rough_cut": {"policy": ROUGH_CUT_POLICY, "status": candidate["status"],
                          "duration_limit_ms": MAX_CLIP_DURATION_MS, "selected_duration_ms": duration,
                          "required_cue_ids": list(REQUIRED_CUES), "retained_cue_ids": retained,
                          "evidence_utterance_ids": candidate["evidence_utterance_ids"], "parts": parts},
            "mp4": {"file": clip.path.name, "sha256": sha256(clip.path), "duration_ms": clip.duration_ms,
                    "video_codec": clip.video_codec, "audio_codec": clip.audio_codec, "full_decode": "passed"},
        }
        shutil.copyfile(clip.path, output / clip.path.name)
        (output / "proof.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
        return proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True, help="Empty directory for the MP4 and proof JSON")
    parser.add_argument("--source-revision", help="Optional full source SHA labeling the imported implementation")
    profiles = parser.add_mutually_exclusive_group()
    profiles.add_argument("--experimental-rough-cut", action="store_true",
                          help="Compatibility alias for --rough-cut-profile compact-v2")
    profiles.add_argument("--rough-cut-profile", choices=("legacy", "compact-v2", "focused-v3"),
                          help="Explicit local rough-cut comparison profile; default remains legacy")
    args = parser.parse_args()
    try:
        proof = run(args.output_dir, source_revision=args.source_revision, experimental_rough_cut=args.experimental_rough_cut,
                    rough_cut_profile=args.rough_cut_profile)
    except SegmentationError as error:
        details = {key: error.diagnostic[key] for key in ("window_index", "window_count", "format_repair")
                   if key in error.diagnostic}
        if error.__cause__ is not None:
            details["cause"] = type(error.__cause__).__name__
        print(json.dumps(details), flush=True)
        parser.exit(1, f"Local model smoke failed ({error.code}): {error}\n")
    except MediaError as error:
        parser.exit(1, f"Local model smoke failed ({error.code}): {error}\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Local model smoke failed: {error}\n")
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
