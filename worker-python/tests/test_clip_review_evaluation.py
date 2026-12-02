import hashlib
import json
from pathlib import Path

import pytest
from livecut.agent_evidence_evaluation_runner import _document
from livecut.clip_review_evaluation import (
    ClipEvaluationError,
    _plan_hash,
    compare_clip_reviews,
    evaluate_clip_request,
    main,
)

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures/clip-review-evaluation"


def _fixtures():
    reference, _ = _document(FIXTURES / "reference.json")
    rows, transcript_hash = _document(FIXTURES / "transcript.json", allow_list=True)
    single, _ = _document(FIXTURES / "single.json")
    reviewed, _ = _document(FIXTURES / "reviewed.json")
    return reference, rows, transcript_hash, single, reviewed


def test_revision_hash_matches_jackson_unicode_control_escaping():
    jackson = br'{"word":"control\u000B\u000Eliteral\\u000c"}'
    assert _plan_hash({"word": "control\x0b\x0eliteral" + r"\u000c"}) == hashlib.sha256(jackson).hexdigest()


def test_status_gate_is_distinct_from_clip_content():
    report = compare_clip_reviews(*_fixtures(), fixture=True)
    before, after = report["single_model"], report["double_model"]
    assert before["status_counts"]["FOUND"] == 1
    assert after["status_counts"]["NEEDS_REVIEW"] == 1
    for arm in (before, after):
        goal = arm["goals"]["price"]["annotation_match"]
        assert goal["missing_required_group_ids"] == ["eligibility"]
        assert goal["excluded_utterance_ids_in_clip"] == ["u3"]
        assert goal["requirements"][1] == {"id": "coupon", "retained": ["u2"], "cited": ["u2"]}
    assert report["delta"] == {
        "text_calls_reserved": 1, "needs_review": 1, "gaps_in_found": -1,
        "missing_required_groups": 0, "excluded_utterances_in_clip": 0,
    }


def test_single_snapshot_reports_the_same_source_bound_gaps_as_the_comparison():
    reference, rows, digest, single, reviewed = _fixtures()
    report = evaluate_clip_request(reference, rows, digest, single, fixture=True)
    paired = compare_clip_reviews(reference, rows, digest, single, reviewed, fixture=True)
    assert report["data_kind"] == "clip_plan_evaluation"
    assert report["single_model"] == paired["single_model"]
    assert report["max_duration_ms"] is None
    single["revision"] = 1
    with pytest.raises(ClipEvaluationError, match="INVALID_CLIP_EVALUATION_SNAPSHOT"):
        evaluate_clip_request(reference, rows, digest, single, fixture=True)


def test_cli_scores_a_single_plan_without_a_reviewed_snapshot(capsys):
    arguments = ["--reference", str(FIXTURES / "reference.json"),
                 "--transcript", str(FIXTURES / "transcript.json"),
                 "--single", str(FIXTURES / "single.json"), "--fixture"]
    assert main(arguments) == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report["input_file_sha256"]) == {"reference", "transcript", "single"}
    assert report["single_model"]["annotation_counts"]["missing_required_groups"] == 1


def test_all_cues_in_any_source_alternative_are_required():
    reference, rows, digest, single, _ = _fixtures()
    group = {"id": "eligibility", "acceptable_utterance_sets": [["u0", "u2"], ["u1", "u2"]]}
    reference["goals"]["price"]["required"] = [group]
    report = evaluate_clip_request(reference, rows, digest, single, fixture=True)
    assert report["single_model"]["goals"]["price"]["annotation_match"]["missing_required_group_ids"] == ["eligibility"]

    part = single["plan"]["outputs"][0]["parts"][0]
    part.update(start_utterance_id="u1", start_ms=3000, end_utterance_id="u2", end_ms=9000)
    single["plan_hash"] = _plan_hash(single["plan"])
    report = evaluate_clip_request(reference, rows, digest, single, fixture=True)
    match = report["single_model"]["goals"]["price"]["annotation_match"]
    assert match["requirements"] == [{"id": "eligibility", "retained": ["u1", "u2"], "cited": []}]

    group["acceptable_utterance_sets"].append(["u2", "u1"])
    with pytest.raises(ClipEvaluationError, match="INVALID_CLIP_EVALUATION_REQUIREMENT"):
        evaluate_clip_request(reference, rows, digest, single, fixture=True)


def test_unannotated_goals_and_empty_reference_are_not_perfect_scores():
    reference, *arms = _fixtures()
    reference["goals"] = {}
    report = compare_clip_reviews(reference, *arms, fixture=True)
    assert report["single_model"]["goals"]["price"]["annotation_match"] is None
    assert report["single_model"]["annotation_counts"]["scored_goals"] == 0
    assert report["double_model"]["annotation_counts"]["gaps_in_found"] is None
    assert report["delta"]["missing_required_groups"] is None


def test_retention_and_citation_are_different():
    reference, rows, digest, single, reviewed = _fixtures()
    output = single["plan"]["outputs"][0]
    output["parts"][0].update(start_utterance_id="u0", start_ms=0, end_utterance_id="u2", end_ms=9000)
    single["plan_hash"] = _plan_hash(single["plan"])
    report = compare_clip_reviews(reference, rows, digest, single, reviewed, fixture=True)
    match = report["single_model"]["goals"]["price"]["annotation_match"]
    assert match["missing_required_group_ids"] == []
    assert match["uncited_required_group_ids"] == ["eligibility"]
    assert match["violates_annotations"] is False


@pytest.mark.parametrize(("drift", "error"), [
    ("revised", "INVALID_CLIP_EVALUATION_SNAPSHOT"),
    ("snapshot_source", "CLIP_EVALUATION_SOURCE_MISMATCH"),
    ("snapshot_intent", "CLIP_EVALUATION_SOURCE_MISMATCH"),
    ("plan_intent", "INVALID_CLIP_EVALUATION_PLAN"),
    ("plan_bytes", "CLIP_EVALUATION_PLAN_HASH_MISMATCH"),
    ("transcript_bytes", "CLIP_EVALUATION_TRANSCRIPT_HASH_MISMATCH"),
    ("same_engine_different_index", "CLIP_EVALUATION_ARMS_NOT_COMPARABLE"),
    ("goal_constraint", "CLIP_EVALUATION_ARMS_NOT_COMPARABLE"),
    ("unknown_label", "INVALID_CLIP_EVALUATION_REQUIREMENT"),
    ("different_cap", "CLIP_EVALUATION_ARMS_NOT_COMPARABLE"),
])
def test_rejects_mismatched_versions_and_sources(drift, error):
    reference, rows, digest, single, reviewed = _fixtures()
    if drift == "revised":
        reviewed["revision"] = 1
    elif drift == "snapshot_source":
        reviewed["source"]["video_sha256"] = "b" * 64
    elif drift == "snapshot_intent":
        reviewed["instruction"] += "另一项需求"
    elif drift == "plan_intent":
        reviewed["plan"]["instruction"] += "另一项需求"
    elif drift == "plan_bytes":
        reviewed["plan"]["outputs"][0]["title"] = "改过的标题"
    elif drift == "transcript_bytes":
        digest = "b" * 64
    elif drift == "same_engine_different_index":
        reviewed["plan"]["provenance"]["index_hash"] = "c" * 64
        reviewed["plan_hash"] = _plan_hash(reviewed["plan"])
    elif drift == "goal_constraint":
        reviewed["plan"]["constraints"]["keep_explanation_complete"] = False
        reviewed["plan_hash"] = _plan_hash(reviewed["plan"])
    elif drift == "different_cap":
        reviewed["budget"]["max_text_calls"] = 4
    else:
        reference["goals"]["price"]["required"][0]["acceptable_utterance_ids"] = ["ghost"]
    with pytest.raises(ClipEvaluationError, match=error):
        compare_clip_reviews(reference, rows, digest, single, reviewed, fixture=True)


def test_actual_file_mode_checks_video_hash_and_does_not_certify_provider_usage():
    reference, *arms = _fixtures()
    reference["provenance"] = {"label_source": "human", "split": "test", "independently_reviewed": True}
    with pytest.raises(ClipEvaluationError, match="CLIP_EVALUATION_VIDEO_HASH_MISMATCH"):
        compare_clip_reviews(reference, *arms, fixture=False, video_hash="b" * 64)
    report = compare_clip_reviews(reference, *arms, fixture=False, video_hash="a" * 64)
    assert report["run_kind"] == "local_snapshot_comparison"
    assert report["reference_provenance"]["independently_reviewed"] is True
    assert report["double_model"]["budget"]["text_calls_reserved"] == 3


def test_cli_requires_fixture_flag_and_cannot_overwrite(tmp_path, capsys):
    output = tmp_path / "comparison.json"
    arguments = ["--reference", str(FIXTURES / "reference.json"),
                 "--transcript", str(FIXTURES / "transcript.json"),
                 "--single", str(FIXTURES / "single.json"),
                 "--reviewed", str(FIXTURES / "reviewed.json"), "--output", str(output)]
    assert main(arguments) == 1 and not output.exists()
    assert "INVALID_CLIP_EVALUATION_PROVENANCE" in capsys.readouterr().err
    assert main(arguments + ["--fixture"]) == 0
    assert json.loads(output.read_text(encoding="utf-8"))["run_kind"] == "controlled_fixture"
    output.write_text("keep", encoding="utf-8")
    assert main(arguments + ["--fixture"]) == 1
    assert output.read_text(encoding="utf-8") == "keep"
