"""Exercise the real local text model on the repository's synthetic video lesson."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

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


def run(output: Path) -> dict:
    model = os.environ.get("LIVECUT_TEXT_MODEL")
    if os.environ.get("LIVECUT_TEXT_API_STYLE") != LOCAL_TEXT_STYLE or not model:
        raise ValueError("Set the explicit local-openai style, base URL and text model")
    endpoint = _configured_text_endpoint()
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError("The proof output directory must be empty")

    source = ROOT / SOURCE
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
        common = {"model": model, "base_url": endpoint, "job_id": "demo-job", "video_id": "demo-lesson"}
        analysis = discover_topics(utterances, SOURCE_DURATION_MS, work, **common,
                                   asr_model_id="authored-demo-cues", max_calls=TOPIC_MAX_CALLS)
        hints = [{key: segment[key] for key in TOPIC_HINT_FIELDS} for segment in analysis["segments"]]
        if not hints:
            raise ValueError("Topic analysis returned no validated sections")
        topic_calls = count_model_calls(work / "topics" / "state.json", 1, TOPIC_MAX_CALLS)
        print(f"Topic analysis validated {len(hints)} sections in {topic_calls} model requests", flush=True)
        plan = build_clip_plan(
            utterances, SOURCE_DURATION_MS, INSTRUCTION, work, **common,
            request_id="demo-rough-cut", source_hash=SOURCE_SHA256, transcript_hash=transcript_sha256,
            output_policy=ROUGH_CUT_POLICY, topic_hints=hints, max_calls=PLAN_MAX_CALLS,
        )
        plan_calls = count_model_calls(work / "intent" / "state.json", 2, PLAN_MAX_CALLS)
        candidate, = plan["outputs"]
        parts = [{key: part[key] for key in PART_FIELDS} for part in candidate["parts"]]
        duration = sum(part["end_ms"] - part["start_ms"] for part in parts)
        retained = [
            cue for cue, start, end, _ in CUES
            if any(part["start_ms"] <= start and end <= part["end_ms"] for part in parts)
        ]
        if (candidate["status"] != "FOUND" or not set(REQUIRED_CUES).issubset(retained)
                or not 0 < duration <= MAX_CLIP_DURATION_MS):
            raise ValueError(
                f"Expected both schema cues in a candidate under 20 seconds, got {candidate['status']} "
                f"with {duration} ms and retained cue IDs {retained}"
            )

        clip = export_composed_clip(source, work / "schema-reuse.mp4",
                                    [{k: p[k] for k in ("start_ms", "end_ms")} for p in parts])
        if clip.video_codec != "h264" or clip.audio_codec is not None or not 0 < clip.duration_ms <= MAX_CLIP_DURATION_MS:
            raise ValueError("The export did not produce the expected short, silent H.264 MP4")
        subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-nostdin", "-i", str(clip.path),
             "-map", "0:v:0", "-f", "null", "-"],
            check=True, stdout=subprocess.DEVNULL, timeout=60,
        )
        proof = {
            "mode": "real_loopback_text_model",
            "model": model,
            "source": {"file": SOURCE.as_posix(), "sha256": SOURCE_SHA256, "duration_ms": SOURCE_DURATION_MS},
            "transcript": {"origin": "authored_demo_english_cues", "count": len(CUES), "sha256": transcript_sha256},
            "model_requests": {"topic_analysis": topic_calls, "rough_cut": plan_calls,
                               "total": topic_calls + plan_calls, "asr": 0, "visual": 0},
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
    args = parser.parse_args()
    try:
        proof = run(args.output_dir)
    except (SegmentationError, MediaError) as error:
        parser.exit(1, f"Local model smoke failed ({error.code}): {error}\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Local model smoke failed: {error}\n")
    print(json.dumps(proof, indent=2))


if __name__ == "__main__":
    main()
