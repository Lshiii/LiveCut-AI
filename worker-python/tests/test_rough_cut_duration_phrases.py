from copy import deepcopy

import pytest
from livecut.intent import (
    ROUGH_CUT_DURATION_VERSION,
    ROUGH_CUT_POLICY,
    ROUGH_CUT_VERSION,
    validate_clip_plan,
)
from livecut.segmentation import SegmentationError
from test_intent import output, run
from test_rough_cut import phase_payload
from test_rough_cut_duration_exclusions import FLAGS


def source():
    return [{"utterance_id": f"u{i}", "start_ms": (i - 1) * 30_000, "end_ms": i * 30_000,
             "source_chunk_id": "audio", "text": f"缓存清理流程的步骤 {i}。"} for i in range(1, 5)]


def settings(brief, *, compound=True):
    return {"utterances": source(), "duration_ms": 120_000, "instruction": brief,
            "output_policy": ROUGH_CUT_POLICY, "max_calls": 2, **FLAGS,
            "parse_compound_duration": compound}


def demand():
    return {"goals": [{"goal_id": "explain", "description": "缓存清理流程", "queries": ["缓存清理"]}],
            "constraints": {"keep_explanation_complete": True, "exclude": []}}


def selection(last):
    return output("explain", [("u1", f"u{last}")], ["u1"], title="缓存清理流程")


@pytest.mark.parametrize("brief", [
    "讲清缓存清理流程，成片一分半以内。",
    "用1分30秒以内讲清缓存清理流程。",
    "讲清缓存清理流程。成片一分半以内，每段不超过30秒。",
    "Keep the explanation under 1 minute 30 seconds.",
])
def test_complete_phrase_limits_the_candidate_and_replay(tmp_path, brief):
    result, calls = run(tmp_path, [demand(), {"outputs": [selection(4)], "shorter_outputs": [selection(3)]}],
                        again=True, **settings(brief))

    assert len(calls) == 2
    assert phase_payload(calls[0])["explicit_max_duration_ms"] == 90_000
    assert phase_payload(calls[1])["duration_budget"]["maximum_ms"] == 90_000
    assert result["constraints"]["max_duration_ms"] == 90_000
    assert result["provenance"]["prompt_version"] == ROUGH_CUT_DURATION_VERSION
    assert result["outputs"][0]["parts"][0]["end_ms"] == 90_000
    validate_clip_plan(result, source())

    wrong_limit = deepcopy(result)
    wrong_limit["constraints"]["max_duration_ms"] = 30_000
    with pytest.raises(SegmentationError, match="ROUGH_CUT_DURATION_FROM_BRIEF"):
        validate_clip_plan(wrong_limit, source())


def test_legacy_limit_and_checkpoint_are_still_valid(tmp_path):
    brief = "讲清缓存清理流程，成片1分30秒以内。"
    old, calls = run(tmp_path, [demand(), {"outputs": [selection(1)]}], again=True,
                     **settings(brief, compound=False))

    assert len(calls) == 2 and phase_payload(calls[0])["explicit_max_duration_ms"] == 30_000
    assert old["constraints"]["max_duration_ms"] == 30_000
    assert old["provenance"]["prompt_version"] == ROUGH_CUT_VERSION
    validate_clip_plan(old, source())
    with pytest.raises(SegmentationError, match="different inputs"):
        run(tmp_path, [], **settings(brief))


def test_soft_length_does_not_create_a_hard_constraint(tmp_path):
    result, calls = run(tmp_path, [demand(), {"outputs": [selection(4)]}],
                        **settings("剪一分半左右，保留缓存清理流程。"))

    assert len(calls) == 2 and phase_payload(calls[0])["explicit_max_duration_ms"] is None
    assert "duration_budget" not in phase_payload(calls[1])
    assert "max_duration_ms" not in result["constraints"]
    assert result["provenance"]["prompt_version"] == ROUGH_CUT_DURATION_VERSION
    validate_clip_plan(result, source())
