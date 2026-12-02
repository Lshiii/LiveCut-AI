"""Evaluate initial clip proposals against explicit ASR reference labels offline."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
from collections import Counter
from pathlib import Path

from .agent_evidence_evaluation_runner import _document, _identity, _no_links
from .clip_independent_review import REVIEW_MODE
from .intent import validate_clip_plan
from .segmentation import SegmentationError, _inputs
from .worker import sha256

HASH = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
CONTROL_ESCAPE = re.compile(r"(?<!\\)((?:\\\\)*)\\u00([0-9a-f]{2})")
SOURCE_FIELDS = {"video_id", "job_id", "video_sha256", "transcript_hash", "duration_ms"}
COMPARABLE_PROVENANCE = ("text_model_id", "prompt_version", "retrieval_mode", "index_hash")
STATES = ("FOUND", "NEEDS_REVIEW", "NOT_FOUND")
METRICS = (
    "retention_or_exclusion_gaps", "gaps_in_found", "excluded_utterances_in_clip",
    "required_groups", "missing_required_groups", "uncited_required_groups",
)


class ClipEvaluationError(ValueError):
    """A fixed code suitable for the CLI without echoing input text or paths."""


def _require(condition: bool, code: str) -> None:
    if not condition:
        raise ClipEvaluationError(code)


def _is_id(value) -> bool:
    return isinstance(value, str) and bool(ID.fullmatch(value))


def _ids(value: object, known: set[str], *, required: bool = False) -> bool:
    return (
        isinstance(value, list)
        and int(required) <= len(value) <= 200
        and all(_is_id(item) and item in known for item in value)
        and len(set(value)) == len(value)
    )


def _required_cue_sets(group: dict) -> list[list[str]]:
    if "acceptable_utterance_ids" in group:
        return [[uid] for uid in group["acceptable_utterance_ids"]]
    return group["acceptable_utterance_sets"]


def _validate_reference(reference: dict, rows: list[dict], *, fixture: bool) -> dict:
    _require(
        set(reference) == {"schema_version", "data_kind", "source", "instruction", "provenance", "goals"}
        and reference["schema_version"] == "1.0"
        and reference["data_kind"] == "clip_review_reference"
        and isinstance(reference["instruction"], str)
        and 1 <= len(reference["instruction"].strip()) <= 2000,
        "INVALID_CLIP_EVALUATION_REFERENCE",
    )
    source, provenance, goals = reference["source"], reference["provenance"], reference["goals"]
    _require(
        isinstance(source, dict)
        and set(source) == SOURCE_FIELDS
        and all(_is_id(source[k]) for k in ("video_id", "job_id"))
        and all(isinstance(source[k], str) and HASH.fullmatch(source[k])
                for k in ("video_sha256", "transcript_hash"))
        and type(source["duration_ms"]) is int
        and source["duration_ms"] > 0,
        "INVALID_CLIP_EVALUATION_SOURCE",
    )
    _require(
        isinstance(provenance, dict)
        and set(provenance) == {"label_source", "split", "independently_reviewed"}
        and isinstance(provenance["label_source"], str)
        and isinstance(provenance["split"], str)
        and type(provenance["independently_reviewed"]) is bool,
        "INVALID_CLIP_EVALUATION_PROVENANCE",
    )
    label, split = provenance["label_source"], provenance["split"]
    reviewed = provenance["independently_reviewed"]
    _require(
        (label == "synthetic" and fixture and split == "dev" and not reviewed)
        or (label in {"human", "agent_assisted"} and split == "dev" and not reviewed)
        or (label == "human" and split == "test" and reviewed and not fixture),
        "INVALID_CLIP_EVALUATION_PROVENANCE",
    )
    _require(isinstance(goals, dict) and len(goals) <= 6, "INVALID_CLIP_EVALUATION_GOALS")
    known = {row["utterance_id"] for row in rows}
    for goal_id, goal in goals.items():
        _require(
            _is_id(goal_id) and isinstance(goal, dict) and set(goal) == {"required", "excluded_utterance_ids"}
            and isinstance(goal["required"], list) and len(goal["required"]) <= 50
            and _ids(goal["excluded_utterance_ids"], known),
            "INVALID_CLIP_EVALUATION_GOAL",
        )
        forbidden = set(goal["excluded_utterance_ids"])
        seen = set()
        for group in goal["required"]:
            _require(
                isinstance(group, dict) and set(group) in
                ({"id", "acceptable_utterance_ids"}, {"id", "acceptable_utterance_sets"})
                and _is_id(group["id"]) and group["id"] not in seen,
                "INVALID_CLIP_EVALUATION_REQUIREMENT",
            )
            if "acceptable_utterance_ids" in group:
                _require(_ids(group["acceptable_utterance_ids"], known, required=True),
                         "INVALID_CLIP_EVALUATION_REQUIREMENT")
            else:
                alternatives = group["acceptable_utterance_sets"]
                _require(isinstance(alternatives, list) and 1 <= len(alternatives) <= 8
                         and all(_ids(choice, known, required=True) for choice in alternatives)
                         and len({frozenset(choice) for choice in alternatives}) == len(alternatives),
                         "INVALID_CLIP_EVALUATION_REQUIREMENT")
            _require(all(forbidden.isdisjoint(choice) for choice in _required_cue_sets(group)),
                     "INVALID_CLIP_EVALUATION_REQUIREMENT")
            seen.add(group["id"])
    return source


def _plan_hash(plan: dict) -> str:
    """Match the Jackson revision digest, including escaped control characters."""
    canonical = json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    canonical = CONTROL_ESCAPE.sub(lambda match: match[1] + "\\u00" + match[2].upper(), canonical)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _video_hash(path: Path) -> str:
    resolved = _no_links(path)
    before = resolved.stat()
    _require(stat.S_ISREG(before.st_mode) and before.st_size > 0, "INVALID_CLIP_EVALUATION_VIDEO")
    digest = sha256(resolved)
    _require(_identity(_no_links(path).stat()) == _identity(before), "CLIP_EVALUATION_VIDEO_CHANGED")
    return digest


def _proposal(snapshot, source, instruction, rows, *, reviewed):
    code = "INVALID_CLIP_EVALUATION_SNAPSHOT"
    stage = snapshot.get("stage")
    budget = snapshot.get("budget")
    _require(
        snapshot.get("status") == "PLAN_READY"
        and type(snapshot.get("revision")) is int and snapshot["revision"] == 0
        and snapshot.get("source_answer") is None and snapshot.get("manual_review") is None
        and snapshot.get("review_mode") == (REVIEW_MODE if reviewed else None)
        and isinstance(stage, dict) and stage.get("stage_type") == "SEGMENT"
        and stage.get("status") == "SUCCEEDED" and type(stage.get("attempt")) is int
        and stage["attempt"] > 0
        and isinstance(budget, dict) and set(budget) == {"max_text_calls", "text_calls_reserved"}
        and all(type(value) is int for value in budget.values())
        and 0 <= budget["text_calls_reserved"] <= budget["max_text_calls"] <= 24
        and budget["max_text_calls"] >= (3 if reviewed else 1)
        and _is_id(snapshot.get("id")),
        code,
    )
    public_source = {key: source[key] for key in ("video_sha256", "transcript_hash", "duration_ms")}
    copied_rows = snapshot.get("utterances")
    _require(
        snapshot.get("source") == public_source
        and type(snapshot["source"]["duration_ms"]) is int
        and snapshot.get("job_id") == source["job_id"] and snapshot.get("video_id") == source["video_id"]
        and snapshot.get("instruction") == instruction and copied_rows == rows
        and all(type(row[key]) is int for row in copied_rows for key in ("start_ms", "end_ms")),
        "CLIP_EVALUATION_SOURCE_MISMATCH",
    )
    expected = {
        "request_id": snapshot["id"], "job_id": source["job_id"], "video_id": source["video_id"],
        "source_hash": source["video_sha256"], "transcript_hash": source["transcript_hash"],
        "duration_ms": source["duration_ms"], "instruction": instruction,
    }
    plan = snapshot.get("plan")
    try:
        validate_clip_plan(plan, rows, expected=expected)
    except SegmentationError:
        raise ClipEvaluationError("INVALID_CLIP_EVALUATION_PLAN") from None
    _require(snapshot.get("plan_hash") == _plan_hash(plan), "CLIP_EVALUATION_PLAN_HASH_MISMATCH")
    _require(("independent_review" in plan["provenance"]) == reviewed, code)
    return plan


def _matches(labels, kept, evidence) -> dict | None:
    if labels is None:
        return None
    requirements = []
    for group in labels["required"]:
        candidates = [set(choice) for choice in _required_cue_sets(group)]
        requirements.append({
            "id": group["id"],
            "retained": sorted({uid for choice in candidates if choice <= kept for uid in choice}),
            "cited": sorted({uid for choice in candidates if choice <= evidence for uid in choice}),
        })
    excluded = labels["excluded_utterance_ids"]
    excluded_hits = [uid for uid in excluded if uid in kept]
    has_labels = bool(requirements or excluded)
    return {
        "requirements": requirements,
        "missing_required_group_ids": [group["id"] for group in requirements if not group["retained"]],
        "uncited_required_group_ids": [group["id"] for group in requirements if not group["cited"]],
        "excluded_reference_count": len(excluded),
        "excluded_utterance_ids_in_clip": excluded_hits,
        "violates_annotations": bool(excluded_hits or any(not group["retained"] for group in requirements))
        if has_labels else None,
    }


def _summarize(snapshot, plan, annotations, rows) -> dict:
    positions = {row["utterance_id"]: index for index, row in enumerate(rows)}
    review = plan["provenance"].get("independent_review")
    verdicts = {verdict["output_id"]: verdict["status"] for verdict in review["verdicts"]} if review else {}
    counts = Counter()
    goals = {}
    for output in plan["outputs"]:
        goal_id, status = output["goal_id"], output["status"]
        kept = {
            rows[position]["utterance_id"]
            for part in output["parts"]
            for position in range(positions[part["start_utterance_id"]], positions[part["end_utterance_id"]] + 1)
        }
        match = _matches(annotations.get(goal_id), kept, set(output["evidence_utterance_ids"]))
        counts[status] += 1
        if match is not None and match["violates_annotations"] is not None:
            counts["scored_goals"] += 1
            counts["retention_or_exclusion_gaps"] += match["violates_annotations"]
            counts["gaps_in_found"] += match["violates_annotations"] and status == "FOUND"
            counts["required_groups"] += len(match["requirements"])
            counts["missing_required_groups"] += len(match["missing_required_group_ids"])
            counts["uncited_required_groups"] += len(match["uncited_required_group_ids"])
            counts["excluded_utterances_in_clip"] += len(match["excluded_utterance_ids_in_clip"])
        goals[goal_id] = {
            "status": status, "verdict": verdicts.get(output["output_id"]),
            "duration_ms": sum(part["end_ms"] - part["start_ms"] for part in output["parts"]),
            "kept_utterance_count": len(kept), "annotation_match": match,
        }
    return {
        "request_id": snapshot["id"], "plan_hash": snapshot["plan_hash"],
        "stage_status": snapshot["stage"]["status"], "stage_attempt": snapshot["stage"]["attempt"],
        "budget": snapshot["budget"], "review_model_id": review["model_id"] if review else None,
        "status_counts": {state: counts[state] for state in STATES},
        "annotation_counts": {
            "scored_goals": counts["scored_goals"],
            **{field: counts[field] if counts["scored_goals"] else None for field in METRICS},
        },
        "goals": goals,
    }


def _validated_source(reference, rows, transcript_hash, *, fixture, video_hash):
    _require(isinstance(rows, list) and all(isinstance(row, dict) and _is_id(row.get("utterance_id"))
             for row in rows), "INVALID_CLIP_EVALUATION_TRANSCRIPT")
    source = _validate_reference(reference, rows, fixture=fixture)
    _require(source["transcript_hash"] == transcript_hash, "CLIP_EVALUATION_TRANSCRIPT_HASH_MISMATCH")
    _require(
        (video_hash is None and fixture) or video_hash == source["video_sha256"],
        "CLIP_EVALUATION_VIDEO_HASH_MISMATCH",
    )
    try:
        return source, _inputs(rows, source["duration_ms"])
    except SegmentationError:
        raise ClipEvaluationError("INVALID_CLIP_EVALUATION_TRANSCRIPT") from None


def evaluate_clip_request(reference, rows, transcript_hash, snapshot, *, fixture, video_hash=None):
    """Score an original single-model proposal without requiring a second planning run."""
    source, rows = _validated_source(reference, rows, transcript_hash, fixture=fixture, video_hash=video_hash)
    plan = _proposal(snapshot, source, reference["instruction"], rows, reviewed=False)
    goals = reference["goals"]
    _require(goals.keys() <= {goal["goal_id"] for goal in plan["goals"]}, "CLIP_EVALUATION_UNKNOWN_GOAL")
    return {
        "schema_version": "1.0", "data_kind": "clip_plan_evaluation",
        "run_kind": "controlled_fixture" if fixture else "local_snapshot_evaluation",
        "video_bytes_verified": video_hash is not None, "source": source,
        "reference_provenance": reference["provenance"], "transcript_utterance_count": len(rows),
        "planning_provenance": {key: plan["provenance"][key] for key in COMPARABLE_PROVENANCE},
        "max_duration_ms": plan["constraints"].get("max_duration_ms"),
        "single_model": _summarize(snapshot, plan, goals, rows),
    }


def compare_clip_reviews(reference, rows, transcript_hash, single, reviewed, *, fixture, video_hash=None):
    """Validate and compare same-source plans without opening database or model connections."""
    source, rows = _validated_source(reference, rows, transcript_hash, fixture=fixture, video_hash=video_hash)
    instruction = reference["instruction"]
    old_plan = _proposal(single, source, instruction, rows, reviewed=False)
    new_plan = _proposal(reviewed, source, instruction, rows, reviewed=True)
    old_goals = {goal["goal_id"]: goal["description"] for goal in old_plan["goals"]}
    new_goals = {goal["goal_id"]: goal["description"] for goal in new_plan["goals"]}
    _require(
        single["id"] != reviewed["id"]
        and single["budget"]["max_text_calls"] == reviewed["budget"]["max_text_calls"]
        and all(old_plan["provenance"][key] == new_plan["provenance"][key]
                for key in COMPARABLE_PROVENANCE)
        and old_goals == new_goals and old_plan["constraints"] == new_plan["constraints"],
        "CLIP_EVALUATION_ARMS_NOT_COMPARABLE",
    )
    goals = reference["goals"]
    _require(
        goals.keys() <= old_goals.keys(),
        "CLIP_EVALUATION_UNKNOWN_GOAL",
    )
    before = _summarize(single, old_plan, goals, rows)
    after = _summarize(reviewed, new_plan, goals, rows)
    return {
        "schema_version": "1.0", "data_kind": "clip_review_comparison",
        "run_kind": "controlled_fixture" if fixture else "local_snapshot_comparison",
        "video_bytes_verified": video_hash is not None, "source": source,
        "reference_provenance": reference["provenance"], "transcript_utterance_count": len(rows),
        "shared_planning_provenance": {key: old_plan["provenance"][key] for key in COMPARABLE_PROVENANCE},
        "single_model": before, "double_model": after,
        "delta": {
            "text_calls_reserved": after["budget"]["text_calls_reserved"] - before["budget"]["text_calls_reserved"],
            "needs_review": after["status_counts"]["NEEDS_REVIEW"] - before["status_counts"]["NEEDS_REVIEW"],
            **{
                key: after["annotation_counts"][key] - before["annotation_counts"][key]
                if before["annotation_counts"][key] is not None else None
                for key in ("missing_required_groups", "excluded_utterances_in_clip", "gaps_in_found")
            },
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--transcript", required=True, type=Path)
    parser.add_argument("--single", required=True, type=Path)
    parser.add_argument("--reviewed", type=Path, help="Optional independently reviewed snapshot to compare")
    parser.add_argument("--video", type=Path)
    parser.add_argument("--fixture", action="store_true", help="Declare controlled snapshots or synthetic labels")
    parser.add_argument("--output", type=Path, help="New JSON file. Defaults to stdout.")
    args = parser.parse_args(argv)
    try:
        reference, reference_hash = _document(args.reference)
        rows, transcript_hash = _document(args.transcript, allow_list=True)
        single, single_hash = _document(args.single)
        video_hash = _video_hash(args.video) if args.video else None
        fingerprints = {"reference": reference_hash, "transcript": transcript_hash, "single": single_hash}
        if args.reviewed is None:
            report = evaluate_clip_request(reference, rows, transcript_hash, single,
                                           fixture=args.fixture, video_hash=video_hash)
        else:
            reviewed, fingerprints["reviewed"] = _document(args.reviewed)
            report = compare_clip_reviews(reference, rows, transcript_hash, single, reviewed,
                                          fixture=args.fixture, video_hash=video_hash)
        report["input_file_sha256"] = fingerprints
        rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8", newline="\n") as out:
                out.write(rendered)
        else:
            print(rendered, end="")
        return 0
    except ClipEvaluationError as error:
        print(error, file=sys.stderr)
    except (OSError, ValueError, RuntimeError):
        print("INVALID_CLIP_EVALUATION_FILE", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
