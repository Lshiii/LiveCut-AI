"""Check that an on-demand comparison can change an evidence-bound draft."""

import hashlib
from copy import deepcopy

import httpx
import pytest
from livecut.intent import (
    VISUAL_ROUGH_CUT_POLICY,
    _visual_comparison_request,
    _visual_source_window,
    build_clip_plan,
    validate_clip_plan,
)
from livecut.rough_cut_visual import build_visual_comparison_tool
from livecut.segmentation import SegmentationError
from test_agent_visual import real_source  # noqa: F401
from test_intent import arguments, output, raw
from test_rough_cut_visual import phase_request

ROWS = [
    {"utterance_id": "u1", "start_ms": 0, "end_ms": 4000, "text": "Look here at the browser.",
     "source_chunk_id": "audio"},
    {"utterance_id": "u2", "start_ms": 10000, "end_ms": 14000, "text": "Look again at the browser.",
     "source_chunk_id": "audio"},
    {"utterance_id": "u3", "start_ms": 15000, "end_ms": 19000, "text": "Look at the browser again.",
     "source_chunk_id": "audio"},
]
QUESTION = "Is the browser background blue?"


@pytest.mark.parametrize("comparison_status,selected,start", [
    ("SUPPORTED", "ALTERNATIVE", 10000),
    ("INSUFFICIENT", "PRIMARY", 0),
])
def test_comparison_prefers_supported_alternative_and_preserves_evidence(
        tmp_path, request, comparison_status, selected, start):
    source = request.getfixturevalue("real_source")
    text_calls, visual_calls = [], []

    def planner(request):
        text_calls.append(phase_request(request))
        if len(text_calls) == 1:
            return httpx.Response(200, json=raw({"goals": [
                {"goal_id": "demo", "description": "Blue browser", "queries": ["browser"]}],
                "constraints": {"keep_explanation_complete": True, "exclude": []}}))
        candidates = {row["start_ms"]: row["candidate_id"] for row in text_calls[-1]["visual_candidates"]}
        assert candidates.keys() == {0, 10000}
        assert text_calls[-1]["visual_candidates"][0]["comparison_partner_ids"] == [candidates[10000]]
        assert text_calls[-1]["visual_source_window"] == {"start_ms": 0, "end_ms": 16000}
        return httpx.Response(200, json=raw({
            "outputs": [output("demo", [("u1", "u1")], ["u1"])],
            "visual_check": {"goal_id": "demo", "candidate_id": candidates[0], "compare_candidate_id": candidates[10000],
                             "question": QUESTION},
        }))

    def vision(request):
        visual_calls.append(request)
        return httpx.Response(200, json=raw({
            "primary": {"status": "MISMATCH", "summary": "Red background", "frame_ids": ["f0001"]},
            "alternate": {"status": comparison_status, "summary": "Browser candidate", "frame_ids": ["f0003"]},
        })["output"])

    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    with httpx.Client(transport=httpx.MockTransport(planner)) as text_client, \
            httpx.Client(transport=httpx.MockTransport(vision)) as vision_client:
        tool = build_visual_comparison_tool(source=source, output_dir=tmp_path, source_hash=digest, duration_ms=20000,
            client=vision_client, model="fixture-vision", api_key="synthetic", base_url="https://vision.example/v1",
            scout=lambda *_: None)
        options = arguments(tmp_path, utterances=deepcopy(ROWS), duration_ms=20_000, source_hash=digest,
            instruction="Keep the demo with a blue browser background, within 5 seconds.\n"
                        "Visual check range: 00:00:00 to 00:00:16", max_calls=3,
            client=text_client, output_policy=VISUAL_ROUGH_CUT_POLICY, visual_guidance_version=4,
            visual_comparison_tool=tool, visual_tool=lambda *_: pytest.fail("Comparison replaces single-candidate inspection"))
        plan = build_clip_plan(**options)
        assert build_clip_plan(**options) == plan
    assert len(text_calls) == 2 and len(visual_calls) == 1
    review = plan["provenance"]["visual_review"]
    comparison = plan["provenance"]["visual_comparison"]
    assert comparison["selected"] == selected and comparison[selected.lower()] == review
    assert plan["outputs"][0]["parts"][0]["start_ms"] == start
    assert plan["outputs"][0]["status"] == "NEEDS_REVIEW"
    assert [item["frame_id"] for group in ("primary", "alternative") for item in comparison[group]["frames"]] == [
        "f0001", "f0002", "f0003", "f0004"]
    comparison["selected"] = "ALTERNATIVE" if selected == "PRIMARY" else "PRIMARY"
    with pytest.raises(SegmentationError, match="ROUGH_CUT_VISUAL_COMPARISON_SELECTION"):
        validate_clip_plan(plan, ROWS)


@pytest.mark.parametrize("alternative", ["primary", "overlap", "unknown", "foreign", 1])
def test_comparison_only_accepts_disjoint_known_candidates_for_same_goal(alternative):
    candidates = {
        "primary": {"goal_id": "demo", "start_ms": 0, "end_ms": 4000},
        "overlap": {"goal_id": "demo", "start_ms": 3000, "end_ms": 8000},
        "foreign": {"goal_id": "other", "start_ms": 9000, "end_ms": 10000},
    }
    action = {"goal_id": "demo", "candidate_id": "primary", "compare_candidate_id": alternative, "question": QUESTION}
    primary, second = _visual_comparison_request(action, candidates)
    assert primary == (candidates["primary"], QUESTION) and second is None


def test_only_a_labeled_visual_range_sets_a_hard_source_window():
    assert _visual_source_window("画面核验范围：01:29:35.125 到 01:30:00") == (5375125, 5400000)
    assert _visual_source_window("跳过 01:29:35 到 01:30:00 的内容") is None
