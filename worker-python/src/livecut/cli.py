"""Explicit, machine-readable commands for pipeline development."""

import argparse
import json
import math
import os
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from .agent_evidence_evaluation import EvidenceEvaluationError
from .agent_evidence_evaluation_runner import (
    evaluate_agent_evidence_files,
    evidence_reference_template,
    write_agent_evidence_reference,
)
from .asr import ASRError, transcribe_file
from .assistant_cut import add_commands as add_assistant_commands
from .contracts import ContractValidationError, validate_analysis_result
from .evaluation import EvaluationError
from .evaluation_inputs import EvaluationInputError, load_json, validate_annotation
from .evaluation_runner import annotation_template, audit_files, evaluate_files
from .evidence_audit import audit_timestamps
from .inputs import DatasetValidationError, validate_dataset_manifest
from .kafka_wakeup import KafkaWakeup, KafkaWakeupError
from .local_speech import add_command as add_captions
from .media import MediaError, export_clip, extract_audio, probe_media
from .model_budget import ModelBudgetError
from .ocr import observe_video_ocr, ocr_model_id
from .ocr_cache import cached_observe_video_ocr
from .pipeline import PipelineError, analyze_video
from .rough_cut_cli import add_command as add_rough_cut
from .sample_edit import add_command as add_demo
from .segmentation import SegmentationError, discover_products
from .topic_contracts import validate_topic_result
from .vision import VisionError, _write_json, observe_video
from .worker import WorkerError
from .worker_client import WorkerClientError


def _read_json(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("JSON document must be an object")
    return value


def _emit(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, default=str))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="livecut", description="LiveCut AI local video editing and pipeline tools")
    sub = parser.add_subparsers(dest="command", required=True)
    add_demo(sub)
    add_rough_cut(sub)
    add_captions(sub)
    add_assistant_commands(sub)
    render = sub.add_parser("render-draft", help="Render a local editor draft to MP4 and SRT without a model")
    render.add_argument("video", type=Path, help="Original H.264 MP4, optionally with AAC audio")
    render.add_argument("draft", type=Path, help="Downloaded livecut-browser-draft.json (v1 or v2)")
    render.add_argument("--out", type=Path, default=Path("livecut-render"),
                        help="New directory for cut.mp4 and optional cut.srt (default: livecut-render)")
    render.add_argument("--check", action="store_true", help="Verify source and edit offline, without writing files")
    validate = sub.add_parser("validate-result", help="Validate automatic prediction and references")
    validate.add_argument("path", type=Path)
    validate.add_argument("--schema", type=Path)
    dataset = sub.add_parser("validate-dataset", help="Check source tracking and split leakage")
    dataset.add_argument("path", type=Path)
    dataset.add_argument("--metadata-only", action="store_true", help="Do not check local video files")
    annotation = sub.add_parser("init-annotation", help="Create a source-bound, explicitly unlabeled reference template")
    annotation.add_argument("source", type=Path)
    annotation.add_argument("--video-id", required=True)
    annotation.add_argument("--original-video-id", required=True)
    annotation.add_argument("--split", choices=("dev", "test"), default="dev")
    annotation.add_argument("--output", type=Path, required=True)
    annotation.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    annotation_check = sub.add_parser("validate-annotation", help="Validate reference metadata without inventing missing labels")
    annotation_check.add_argument("path", type=Path)
    annotation_check.add_argument("--require-annotated", action="store_true")
    evaluation = sub.add_parser("evaluate-localization", help="Offline class-agnostic localization against separately annotated intervals")
    evaluation.add_argument("prediction", type=Path)
    evaluation.add_argument("annotation", type=Path)
    evaluation.add_argument("--iou-threshold", action="append", dest="thresholds")
    audit = sub.add_parser("audit-localization", help="Inspect a bound machine result without computing quality scores")
    audit.add_argument("prediction", type=Path)
    for command in (evaluation, audit):
        command.add_argument("--source", type=Path)
        command.add_argument("--prediction-manifest", type=Path)
        command.add_argument("--fixture", action="store_true", help="Synthetic inputs only; no real quality conclusion")
        command.add_argument("--output-dir", type=Path, required=True)
        command.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    agent_reference = sub.add_parser("init-agent-evidence-reference", help="Prepare an unlabeled, source-bound question evidence reference offline")
    agent_reference.add_argument("source", type=Path)
    agent_reference.add_argument("transcript", type=Path)
    agent_reference.add_argument("--video-id", required=True)
    agent_reference.add_argument("--question", required=True)
    agent_reference.add_argument("--output", type=Path, required=True)
    agent_reference.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    agent_evaluation = sub.add_parser("evaluate-agent-evidence", help="Compare required evidence with validated tool traces and citations offline; no semantic score")
    agent_evaluation.add_argument("answer", type=Path)
    agent_evaluation.add_argument("reference", type=Path)
    agent_evaluation.add_argument("--transcript", type=Path, required=True)
    agent_evaluation.add_argument("--source", type=Path)
    agent_evaluation.add_argument("--answer-manifest", type=Path)
    agent_evaluation.add_argument("--storage-root", type=Path)
    agent_evaluation.add_argument("--fixture", action="store_true", help="Synthetic metadata only; incompatible with real-source parameters")
    agent_evaluation.add_argument("--output-dir", type=Path, required=True)
    agent_evaluation.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    sub.add_parser("doctor", help="Report tools and credential presence, never secret values")
    sub.add_parser("check-text", help="Send one small request to check the configured primary text model")
    worker = sub.add_parser("worker", help="Execute leased Java stages with durable model budgets")
    worker.add_argument("--java-url", default=os.environ.get("LIVECUT_JAVA_URL", "http://127.0.0.1:8080"))
    worker.add_argument("--worker-id", default=os.environ.get("LIVECUT_WORKER_ID", "worker-local"))
    worker.add_argument("--storage-root", type=Path, required=True)
    worker.add_argument("--journal-dir", type=Path, required=True)
    worker.add_argument("--once", action="store_true", help="Handle one stage or pending callback")
    worker.add_argument("--job-id", help="Only claim this analysis job, including fenced export stages")
    worker.add_argument("--reuse-asr-job", help="Explicitly reuse a verified successful ASR from this job")
    worker.add_argument("--cached-answer-replay-only", action="store_true",
                        help="Only claim protocol-3 cached answers; never configure a model transport")
    worker.add_argument("--stage-type", choices=("MEDIA", "ASR", "SEGMENT", "CAPTION_PROOFREAD", "ANCHOR_CLIP", "AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE", "TIMELINE", "EXPORT_CLIP", "VISUAL_ROUGH_CUT"),
                        help="Only claim this stage type; useful for a media-only smoke check")
    worker.add_argument("--poll-seconds", type=float, default=3)
    worker.add_argument("--dispatch-mode", choices=("poll", "kafka"),
                        default=os.environ.get("LIVECUT_DISPATCH_MODE", "poll"))
    worker.add_argument("--kafka-bootstrap-servers",
                        default=os.environ.get("LIVECUT_KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:19092"))
    worker.add_argument("--kafka-topic", default=os.environ.get("LIVECUT_KAFKA_TOPIC", "livecut.stage-wakeup.v1"))
    worker.add_argument("--reconcile-seconds", default=os.environ.get("LIVECUT_KAFKA_RECONCILE_SECONDS", "60"),
                        help="Kafka mode only: low-frequency ready safety sweep, 10..3600 seconds")
    worker.add_argument("--registration-wait-seconds", default=45, metavar="SECONDS",
                        help="Wait up to 0..3600 seconds for an existing worker session; 0 fails immediately")
    worker.add_argument("--reconnect-wait-seconds", default=180, metavar="SECONDS",
                        help="Bound continuous-run Java recovery to 0..3600 seconds; 0 disables recovery")
    worker.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    worker.add_argument("--ffmpeg", default=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"))
    asr = sub.add_parser("transcribe", help="Run or resume real file ASR; never silently mock")
    asr.add_argument("source", type=Path, help="16kHz mono PCM WAV")
    asr.add_argument("--output-dir", type=Path, required=True)
    asr.add_argument("--model", default=os.environ.get("LIVECUT_ASR_MODEL", "paraformer-v2"))
    asr.add_argument("--base-url")
    asr.add_argument("--timeout", type=float, default=600)
    discover = sub.add_parser("discover", help="Discover products from ASR, without a catalog")
    discover.add_argument("transcript", type=Path)
    discover.add_argument("--duration-ms", type=int, required=True)
    discover.add_argument("--output-dir", type=Path, required=True)
    discover.add_argument("--model", default=os.environ.get("LIVECUT_TEXT_MODEL", "qwen-plus"))
    discover.add_argument("--base-url")
    discover.add_argument("--grouping", choices=("category", "observable_variant"), default="category")
    discover.add_argument("--max-calls", type=int, default=8)
    ocr = sub.add_parser("ocr", help="Prepare or reuse local OCR evidence without ASR or model API calls")
    ocr.add_argument("source", type=Path)
    ocr.add_argument("--output-dir", type=Path, required=True)
    ocr.add_argument("--cache-root", type=Path, required=True)
    ocr.add_argument("--interval-ms", type=int, default=45000)
    ocr.add_argument("--max-frames", type=int, default=16)
    ocr.add_argument("--ocr-sampling", choices=("uniform", "prefix"), default="uniform",
                     help="Whole-video sampling by default; prefix preserves the legacy baseline")
    ocr.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    ocr.add_argument("--ffmpeg", default=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"))
    analyze = sub.add_parser("analyze", help="Video-only real analysis and DRAFT preview clips")
    analyze.add_argument("source", type=Path)
    analyze.add_argument("--output-dir", type=Path, required=True)
    analyze.add_argument("--product", help="Optional discovered product name/alias filter")
    analyze.add_argument("--visual-provider", choices=("ocr", "api", "none"), default="ocr")
    analyze.add_argument("--vision-model", default=os.environ.get("LIVECUT_VISION_MODEL", "qwen3-vl-plus"))
    analyze.add_argument("--asr-model", default=os.environ.get("LIVECUT_ASR_MODEL", "paraformer-v2"))
    analyze.add_argument("--text-model", default=os.environ.get("LIVECUT_TEXT_MODEL", "qwen-plus"))
    analyze.add_argument("--asr-base-url")
    analyze.add_argument("--text-base-url")
    analyze.add_argument("--vision-base-url")
    analyze.add_argument("--asr-cache-dir", type=Path)
    analyze.add_argument("--ocr-cache-root", type=Path,
                         help="Share verified local OCR evidence between separate analysis directories")
    analyze.add_argument("--max-calls", type=int, default=8)
    analyze.add_argument("--max-preview-clips", type=int, default=6)
    analyze.add_argument("--interval-ms", type=int, default=45000)
    analyze.add_argument("--max-frames", type=int, default=16)
    analyze.add_argument("--ocr-sampling", choices=("uniform", "prefix"),
                         help="Local OCR defaults to whole-video sampling; API vision remains prefix-only")
    analyze.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
    analyze.add_argument("--ffmpeg", default=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"))
    for name, description in (("probe", "Inspect supported MP4 media"),
                              ("extract-audio", "Extract 16kHz mono PCM audio"),
                              ("clip", "Transcode a millisecond interval accurately")):
        media = sub.add_parser(name, help=description)
        media.add_argument("source", type=Path)
        media.add_argument("--ffprobe", default=os.environ.get("LIVECUT_FFPROBE_PATH", "ffprobe"))
        media.add_argument("--ffmpeg", default=os.environ.get("LIVECUT_FFMPEG_PATH", "ffmpeg"))
        media.add_argument("--timeout", type=float, default=30 if name == "probe" else 300)
        if name != "probe":
            media.add_argument("--output", type=Path, required=True)
        if name == "clip":
            media.add_argument("--start-ms", type=int, required=True)
            media.add_argument("--end-ms", type=int, required=True)
    args = parser.parse_args(argv)
    if args.command == "demo":
        from .sample_edit import command as demo

        result = demo(args)
        _emit(result)
        return 2 if result["status"] == "error" else 0
    if args.command == "captions":
        from .local_speech import command as captions

        result = captions(args)
        _emit(result)
        return 2 if result["status"] == "error" else 0
    if args.command in {"inspect", "assemble"}:
        from .assistant_cut import command as assistant_cut

        result = assistant_cut(args)
        _emit(result)
        return 2 if result["status"] == "error" else 0
    if args.command == "render-draft":
        from .render_draft import command as render_draft

        result = render_draft(args)
        _emit(result)
        return 2 if result["status"] == "error" else 0
    if args.command == "rough-cut":
        from .rough_cut_cli import command as rough_cut

        result = rough_cut(args)
        _emit(result)
        return 2 if result["status"] == "error" else 1 if result["status"] == "no_selection" else 0
    if args.command == "check-text":
        from .text_provider_check import check_text_provider

        result = check_text_provider()
        _emit(result)
        return 0 if result["status"] == "ok" else 2
    try:
        if args.command == "worker":
            from .analysis_readiness import local_analysis_readiness
            from .model_budget import transport_factory
            from .worker import AnalysisStageExecutor, StageWorker
            from .worker_client import WorkerClient

            try:
                registration_wait_seconds = float(args.registration_wait_seconds)
            except (TypeError, ValueError):
                raise WorkerError("INVALID_REGISTRATION_WAIT_CONFIGURATION") from None
            if not math.isfinite(registration_wait_seconds) or not 0 <= registration_wait_seconds <= 3600:
                raise WorkerError("INVALID_REGISTRATION_WAIT_CONFIGURATION")
            try:
                reconnect_wait_seconds = float(args.reconnect_wait_seconds)
            except (TypeError, ValueError):
                raise WorkerError("INVALID_RECONNECT_WAIT_CONFIGURATION") from None
            if not math.isfinite(reconnect_wait_seconds) or not 0 <= reconnect_wait_seconds <= 3600:
                raise WorkerError("INVALID_RECONNECT_WAIT_CONFIGURATION")
            if args.dispatch_mode not in {"poll", "kafka"}:
                raise KafkaWakeupError("INVALID_DISPATCH_MODE")
            wakeup = None
            if args.dispatch_mode == "kafka":
                if args.once:
                    raise KafkaWakeupError("KAFKA_REQUIRES_CONTINUOUS_WORKER")
                try:
                    reconcile_seconds = float(args.reconcile_seconds)
                except (TypeError, ValueError):
                    raise WorkerError("INVALID_RECONCILE_INTERVAL") from None
                if not math.isfinite(reconcile_seconds) or not 10 <= reconcile_seconds <= 3600:
                    raise WorkerError("INVALID_RECONCILE_INTERVAL")
                wakeup = KafkaWakeup(args.kafka_bootstrap_servers, args.worker_id, topic=args.kafka_topic,
                                    reconnect_wait_seconds=reconnect_wait_seconds, observer=_emit)
            if args.reuse_asr_job and (not args.once or args.stage_type != "ASR" or not args.job_id):
                raise WorkerError("INVALID_ASR_REUSE_CONFIGURATION")
            if args.cached_answer_replay_only and (args.reuse_asr_job or args.stage_type not in {None, "AGENT_EVIDENCE"}):
                raise WorkerError("INVALID_CACHED_REPLAY_CONFIGURATION")
            worker_key = os.environ.get("LIVECUT_WORKER_API_KEY") or os.environ.get("LIVECUT_WORKER_KEY", "")
            client = WorkerClient(args.java_url, worker_key)
            runner = None
            try:
                source = client.job(args.reuse_asr_job) if args.reuse_asr_job else None
                executor = AnalysisStageExecutor(transport_factory=None if args.cached_answer_replay_only else transport_factory(client),
                                                 ffmpeg_path=args.ffmpeg, ffprobe_path=args.ffprobe,
                                                 asr_reuse_source=source)
                target = {"target_job_id": args.job_id} if args.job_id is not None else {}
                if args.cached_answer_replay_only:
                    target["cached_answer_replay_only"] = True
                elif args.job_id is None and args.stage_type in {None, "ASR", "SEGMENT"}:
                    target["analysis_readiness"] = local_analysis_readiness()
                runner = StageWorker(client, args.storage_root, args.journal_dir, args.worker_id, executor,
                                     registration_wait_seconds=registration_wait_seconds,
                                     reconnect_wait_seconds=reconnect_wait_seconds,
                                     lifecycle_observer=_emit, **target)
                if args.once:
                    status = runner.run_once(stage_type=args.stage_type)
                    _emit({"status": status, "worker_id": args.worker_id})
                    return 1 if status == "failed" else 0
                else:
                    if wakeup is None:
                        runner.run(poll_seconds=args.poll_seconds, stage_type=args.stage_type)
                    else:
                        runner.run(poll_seconds=args.poll_seconds, stage_type=args.stage_type,
                                   wakeup=wakeup, reconcile_seconds=reconcile_seconds)
            except KeyboardInterrupt:
                if runner is not None:
                    runner.stop.set()
                _emit({"status": "stopped", "worker_id": args.worker_id})
            finally:
                client.close()
        elif args.command == "validate-result":
            data = _read_json(args.path)
            if data.get("analysis_mode") == "topics":
                if args.schema is not None:
                    raise ValueError("Topic results use the fixed topic-analysis-result contract")
                validate_topic_result(data)
            else:
                validate_analysis_result(data, schema_path=args.schema)
            _emit({"status": "valid", "schema_version": data["schema_version"],
                   "data_kind": data["data_kind"], "segments": len(data["segments"])})
        elif args.command == "init-annotation":
            document = annotation_template(args.source, video_id=args.video_id,
                                           original_video_id=args.original_video_id, split=args.split,
                                           ffprobe_path=args.ffprobe)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as output:
                output.write(json.dumps(document, ensure_ascii=False, indent=2) + "\n")
            _emit({"status": "created", "annotation_status": "not_annotated", "scorable": False})
        elif args.command == "validate-annotation":
            document = load_json(args.path)
            validate_annotation(document, require_annotated=args.require_annotated)
            _emit({"status": "valid", "annotation_status": document["annotation_status"],
                   "scorable": document["annotation_status"] != "not_annotated"})
        elif args.command == "init-agent-evidence-reference":
            document = evidence_reference_template(args.source, args.transcript, video_id=args.video_id,
                                                   question=args.question, ffprobe_path=args.ffprobe)
            write_agent_evidence_reference(args.output, document)
            _emit({"status": "created", "annotation_status": "not_annotated", "scorable": False})
        elif args.command == "evaluate-agent-evidence":
            report = evaluate_agent_evidence_files(args.answer, args.reference, transcript_path=args.transcript,
                source=args.source, answer_manifest=args.answer_manifest, storage_root=args.storage_root,
                fixture=args.fixture, output_dir=args.output_dir, ffprobe_path=args.ffprobe)
            _emit(report)
        elif args.command in {"evaluate-localization", "audit-localization"}:
            common = {"output_dir": args.output_dir, "source": args.source,
                      "prediction_manifest": args.prediction_manifest, "fixture": args.fixture,
                      "ffprobe_path": args.ffprobe}
            report = (evaluate_files(args.prediction, args.annotation,
                                     thresholds=args.thresholds or ("0.3", "0.5", "0.7"), **common)
                      if args.command == "evaluate-localization" else audit_files(args.prediction, **common))
            _emit({"status": "ok", "report_kind": report["report_kind"], "data_scope": report["data_scope"],
                   "report_path": str(args.output_dir / "report.json"),
                   "html_path": str(args.output_dir / "index.html")})
        elif args.command == "validate-dataset":
            data = _read_json(args.path)
            validate_dataset_manifest(data, base_dir=args.path.resolve().parent,
                                      check_files=not args.metadata_only)
            _emit({"status": "valid", "videos": len(data["videos"]),
                   "file_existence_checked": not args.metadata_only})
        elif args.command == "ocr":
            info = probe_media(args.source, ffprobe_path=args.ffprobe)
            cached = cached_observe_video_ocr(
                args.source, args.output_dir, cache_root=args.cache_root, duration_ms=info.duration_ms,
                ffmpeg_path=args.ffmpeg, interval_ms=args.interval_ms, max_frames=args.max_frames,
                sampling_policy=args.ocr_sampling,
            )
            _write_json(args.output_dir / "cache-provenance.json", cached.provenance)
            _emit({"status": "ok", "frames": len(cached.observations), "cache": cached.provenance,
                   "sampling_audit": audit_timestamps(info.duration_ms,
                       [item["timestamp_ms"] for item in cached.observations])})
        elif args.command == "analyze":
            observations = None
            observer_id = "unspecified-observer"
            if args.visual_provider == "api" and args.ocr_sampling == "uniform":
                raise VisionError("INVALID_CONFIGURATION", "Whole-video sampling is local OCR only")
            if args.visual_provider != "none":
                info = probe_media(args.source, ffprobe_path=args.ffprobe)
                visual_dir = args.output_dir.with_name(args.output_dir.name + "-" + args.visual_provider)
                sampling = {"duration_ms": info.duration_ms, "ffmpeg_path": args.ffmpeg,
                            "interval_ms": args.interval_ms, "max_frames": args.max_frames}
                if args.visual_provider == "ocr":
                    sampling["sampling_policy"] = args.ocr_sampling or "uniform"
                    observer_id = ocr_model_id()
                    if args.ocr_cache_root is not None:
                        cached = cached_observe_video_ocr(
                            args.source, visual_dir, cache_root=args.ocr_cache_root, **sampling,
                        )
                        observations = cached.observations
                        _write_json(visual_dir / "cache-provenance.json", cached.provenance)
                    else:
                        observations = observe_video_ocr(args.source, visual_dir, **sampling)
                else:
                    observer_id = args.vision_model
                    observations = observe_video(args.source, visual_dir, **sampling,
                                                 model=args.vision_model, base_url=args.vision_base_url)
                observations = [dict(item, object_key=str((visual_dir / item["object_key"]).resolve()))
                                for item in observations]
            report = analyze_video(
                args.source, args.output_dir, ffmpeg_path=args.ffmpeg, ffprobe_path=args.ffprobe,
                asr_base_url=args.asr_base_url, text_base_url=args.text_base_url,
                asr_model=args.asr_model, text_model=args.text_model, product_query=args.product,
                max_model_calls=args.max_calls, max_preview_clips=args.max_preview_clips,
                visual_observations=observations, visual_model_id=observer_id,
                asr_output_dir=args.asr_cache_dir,
            )
            _emit(report)
            return 0 if report["status"] in {"ok", "no_match", "no_identified_segments", "preview_disabled"} else 1
        elif args.command == "discover":
            utterances = json.loads(args.transcript.read_text(encoding="utf-8-sig"))
            result = discover_products(utterances, args.duration_ms, args.output_dir,
                                       model=args.model, base_url=args.base_url,
                                       grouping=args.grouping, max_calls=args.max_calls)
            _emit({"status": "ok", "products": [p["name"] for p in result["products"]],
                   "segments": len(result["segments"]), "review_status": "DRAFT"})
        elif args.command == "transcribe":
            utterances = transcribe_file(args.source, args.output_dir, model=args.model,
                                        base_url=args.base_url, timeout_seconds=args.timeout)
            _emit({"status": "ok", "utterances": len(utterances),
                   "transcript_path": str(args.output_dir / "transcript.json")})
        elif args.command == "probe":
            info = probe_media(args.source, ffprobe_path=args.ffprobe, timeout_seconds=args.timeout)
            _emit({"status": "ok", "media": asdict(info)})
        elif args.command == "extract-audio":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            output = extract_audio(args.source, args.output, ffmpeg_path=args.ffmpeg,
                                   ffprobe_path=args.ffprobe, timeout_seconds=args.timeout)
            _emit({"status": "ok", "audio_path": str(output)})
        elif args.command == "clip":
            args.output.parent.mkdir(parents=True, exist_ok=True)
            info = export_clip(args.source, args.output, args.start_ms, args.end_ms,
                               ffmpeg_path=args.ffmpeg, ffprobe_path=args.ffprobe,
                               timeout_seconds=args.timeout)
            _emit({"status": "ok", "media": asdict(info)})
        else:
            tools = {}
            for tool in ("ffmpeg", "ffprobe"):
                configured = os.environ.get(f"LIVECUT_{tool.upper()}_PATH", tool)
                tools[tool] = shutil.which(configured)
            _emit({"python": sys.version.split()[0], "tools": tools,
                   "dashscope_key_configured": bool(os.environ.get("DASHSCOPE_API_KEY")),
                   "credentials_verified": False})
        return 0
    except (MediaError, ASRError, SegmentationError, PipelineError, VisionError,
            WorkerError, WorkerClientError, KafkaWakeupError, ModelBudgetError, EvaluationError, EvaluationInputError, EvidenceEvaluationError) as exc:
        _emit({"status": "error", "error_code": exc.code, "message": str(exc)})
        return 2
    except (ContractValidationError, DatasetValidationError, ValueError, OSError) as exc:
        _emit({"status": "error", "error_type": type(exc).__name__, "message": str(exc)})
        return 2
