"""Only negotiated transcript leases enable their frozen duration-planning features."""
import hashlib
import threading

import httpx
import pytest
from livecut.clip_rough_cut_protocol import ROUGH_CUT_PROTOCOLS, rough_cut_options
from livecut.worker import AnalysisStageExecutor, Lease, LeaseGuard, StageContext
from test_worker import claim


@pytest.mark.parametrize("protocol", [18, 19, 31, 32, 33, 35, 36, 38, 41])
def test_transcript_planning_rejects_non_transcript_protocols(protocol):
    assert protocol not in ROUGH_CUT_PROTOCOLS
    with pytest.raises(ValueError, match="Unknown transcript rough-cut protocol"):
        rough_cut_options(protocol)


@pytest.mark.parametrize("protocol", [10, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 34, 37, 39, 40])
def test_executor_enables_exclusion_preservation_only_for_its_frozen_protocol(tmp_path, monkeypatch, protocol):
    source = tmp_path / "videos/video.mp4"
    source.parent.mkdir()
    source.write_bytes(b"source")
    transcript = tmp_path / "transcript.json"
    transcript.write_text("[]", encoding="utf-8")
    media = tmp_path / "media.json"
    media.write_text('{"duration_ms":20000}', encoding="utf-8")
    directory = tmp_path / "attempt"
    directory.mkdir()
    config = {"output_policy": "whole_video_rough_cut_v1", "max_text_calls": 2, "topic_hints": [],
              "request_id": "cut-1", "instruction": "Keep the explanation and omit the promotion.",
              "source_job_id": "job-1", "source_transcript_key": "transcript.json",
              "source_transcript_hash": hashlib.sha256(transcript.read_bytes()).hexdigest(),
              "duration_ms": 20000, "text_model_id": "text"}
    lease = Lease.parse(claim(stage_type="SEGMENT", required_worker_protocol=protocol,
                             source_hash=hashlib.sha256(source.read_bytes()).hexdigest(),
                             config={"clip_request": config}))
    context = StageContext(lease, tmp_path, directory, LeaseGuard(lease, threading.Event()))
    monkeypatch.setattr(context, "predecessor", lambda stage, _kind: {"ASR": transcript, "MEDIA": media}[stage])
    monkeypatch.delenv("LIVECUT_INTENT_EMBEDDING_DIR", raising=False)
    monkeypatch.delenv("LIVECUT_TEXT_API_STYLE", raising=False)
    received = []
    flags = {"stitch_chapter_context": 20, "extend_chapter_context": 21, "plan_duration_together": 22,
             "offer_shared_duration_ranges": 23, "select_duration_option": 24,
             "focus_duration_repair": 25, "offer_opening_context": 26, "preserve_duration_exclusions": 27,
             "parse_compound_duration": 28, "join_touching_parts": 29, "trim_duration_source": 30,
             "preserve_rough_cut_coverage": 34, "indexed_rough_cut": 37, "editorial_rough_cut": 39,
             "pair_demonstration": 40}

    def plan(_transcript, _duration, _brief, output_dir, **options):
        assert _transcript == [] and _duration == 20000
        assert options["max_calls"] == 2 and options["output_policy"] == "whole_video_rough_cut_v1"
        assert "visual_duration_phrases" not in options
        for name, minimum in flags.items():
            if protocol >= minimum:
                assert options[name] is True
            else:
                assert name not in options
        received.append(options)
        for filename in ("clip-plan.json", "retrieval-index.json", "retrieval-trace.json"):
            (output_dir / filename).write_text("{}", encoding="utf-8")
        return {}

    monkeypatch.setattr("livecut.intent.build_clip_plan", plan)
    executor = AnalysisStageExecutor(transport_factory=lambda *_: httpx.MockTransport(
        lambda _request: pytest.fail("Protocol plumbing must not contact a provider")))
    result = executor(context)
    assert result["stage_type"] == "SEGMENT" and len(received) == 1
