"""Two-hour synthetic evidence replay through the production clip planner."""

import json

import httpx
import pytest
from livecut.intent import build_clip_plan, validate_clip_plan
from test_intent import raw

INSTRUCTION = "剪出玉米油到手价39元的讲解，保留哪种规格、新客和领券条件，跳过点赞。"
DURATION_MS = 7_200_000
PRICE = "u685"
REQUIRED = {"u683", "u684", PRICE}
DISTRACTOR = "u120"
PROMOTION = "u686"


def long_transcript():
    special = {
        120: "刚刚讲花生油的例子，新客领券后到手价39元，和玉米油没有关系。",
        683: "现在说玉米油，只限两瓶各一升的组合规格。",
        684: "要新客先领券，再把这个组合加进购物车。",
        685: "满足上面两个条件，玉米油到手价39元。",
        686: "给直播间点个赞再走。",
    }
    return [
        {
            "utterance_id": f"u{i}",
            "start_ms": i * 10_000,
            "end_ms": (i + 1) * 10_000,
            "text": special.get(i, "今天接着讲厨房收纳和餐具清洁。"),
            "source_chunk_id": "synthetic-audio",
        }
        for i in range(720)
    ]


def covered_ids(output, utterances):
    return {
        row["utterance_id"]
        for row in utterances
        for part in output["parts"]
        if part["start_ms"] <= row["start_ms"] and row["end_ms"] <= part["end_ms"]
    }


@pytest.mark.parametrize(
    ("first_id", "last_id", "witness", "expected"),
    [
        (PRICE, PRICE, "u684", "NEEDS_REVIEW"),
        (DISTRACTOR, DISTRACTOR, DISTRACTOR, "NEEDS_REVIEW"),
        ("u683", PRICE, PRICE, "FOUND"),
    ],
    ids=["missing-eligibility", "wrong-product", "all-required-spans"],
)
def test_two_hour_clip_review_compared_with_planner_alone(tmp_path, first_id, last_id, witness, expected):
    transcript = long_transcript()
    demand = {
        "goals": [{"goal_id": "price", "description": "玉米油到手价和新客领券规格条件",
                   "queries": ["玉米油到手价39元", "新客领券规格"]}],
        "constraints": {"keep_explanation_complete": True, "exclude": ["引导点赞"]},
    }
    proposal = {"outputs": [{
        "goal_id": "price",
        "title": "玉米油到手价",
        "status": "FOUND",
        "reason": "原句提到了到手价。",
        "parts": [{"start_utterance_id": first_id, "end_utterance_id": last_id}],
        "excluded": [],
        "evidence_utterance_ids": [last_id],
    }]}

    def run(mode):
        calls = []

        def handle(request):
            body = json.loads(request.content)
            calls.append(body["model"])
            if body["model"] == "synthetic-planner-a":
                messages = body["input"]["messages"]
                payload = json.loads(messages[-1]["content"])
                if len(calls) == 1:
                    assert payload["user_instruction"] == INSTRUCTION
                    return httpx.Response(200, json=raw(demand))
                visible = payload["retrieval"]["price"]["utterances"]
                assert {first_id, last_id} <= {row["utterance_id"] for row in visible}
                return httpx.Response(200, json=raw(proposal))
            assert request.url.host == "judge.example"
            payload = json.loads(body["messages"][-1]["content"])
            assert payload["instruction"] == INSTRUCTION
            candidate, = payload["outputs"]
            selected = {row["utterance_id"] for row in candidate["selected_utterances"]}
            surroundings = {row["utterance_id"] for row in candidate["surrounding_utterances"]}
            independent = {row["utterance_id"] for row in payload["independent_utterances"]}
            assert witness in selected | surroundings | independent
            assert {PRICE, DISTRACTOR} <= selected | surroundings | independent
            assert len(selected | surroundings | independent) < len(transcript)
            verdict = "SUPPORTED" if REQUIRED <= selected and not {DISTRACTOR, PROMOTION} & selected else "DISPUTED"
            return httpx.Response(200, json={"choices": [{
                "finish_reason": "stop",
                "message": {"content": json.dumps({"verdicts": [{
                    "output_id": candidate["output_id"],
                    "status": verdict,
                    "reason": "原句涵盖用户要求。" if verdict == "SUPPORTED" else "保留的片段没有覆盖玉米油价格的适用条件。",
                    "evidence_utterance_ids": [witness],
                }]}, ensure_ascii=False)},
            }]})

        review = {
            "review_model": "synthetic-judge-b",
            "review_endpoint": "https://judge.example/v1/chat/completions",
            "review_key": "synthetic-judge-key",
        } if mode == "review" else {}
        with httpx.Client(transport=httpx.MockTransport(handle)) as client:
            config = dict(
                utterances=transcript, duration_ms=DURATION_MS, instruction=INSTRUCTION,
                output_dir=tmp_path / mode, request_id="request-1", job_id="job-1", video_id="video-1",
                source_hash="a" * 64, transcript_hash="b" * 64, model="synthetic-planner-a",
                api_key="synthetic-planner-key", base_url="https://dashscope.aliyuncs.com",
                client=client, **review,
            )
            result = build_clip_plan(**config)
            assert build_clip_plan(**config) == result
        validate_clip_plan(result, transcript)
        return result["outputs"][0], calls

    baseline, baseline_calls = run("baseline")
    reviewed, review_calls = run("review")

    assert baseline["status"] == "FOUND"
    assert (REQUIRED <= covered_ids(baseline, transcript)) == (expected == "FOUND")
    assert reviewed["status"] == expected and reviewed["enabled"] is False
    assert reviewed["parts"] == baseline["parts"]
    assert baseline_calls == ["synthetic-planner-a"] * 2
    assert review_calls == [*baseline_calls, "synthetic-judge-b"]
