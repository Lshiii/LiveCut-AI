"""A separate, one-attempt image route must not become a text fallback."""
import threading

import httpx
import pytest
from livecut.clip_vision_provider import VISUAL_ROUGH_CUT_POLICY, VISUAL_ROUGH_CUT_STAGE
from livecut.model_budget import BudgetTransport, ModelBudgetError
from livecut.worker import Lease, LeaseGuard, StageContext, WorkerError
from livecut.worker_client import WorkerClient
from test_model_budget import BudgetClient
from test_worker import claim

VISION_URL = "https://vision.example/v1/chat/completions"
MODEL = "shared-model"
CLIP = {"output_policy": VISUAL_ROUGH_CUT_POLICY, "visual_model_id": MODEL, "max_text_calls": 3, "topic_hints": []}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_MODEL", MODEL)
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-vision")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://vision.example/v1")


@pytest.mark.parametrize("stage,protocol,budget,valid", [
    (VISUAL_ROUGH_CUT_STAGE, 11, 3, True),
    ("SEGMENT", 11, 3, False),
    (VISUAL_ROUGH_CUT_STAGE, 10, 3, False),
    (VISUAL_ROUGH_CUT_STAGE, 11, 2, False),
])
def test_visual_policy_is_bound_to_stage_protocol_and_minimum_budget(stage, protocol, budget, valid):
    wire = claim(stage_type=stage, required_worker_protocol=protocol, config={"clip_request": CLIP | {"max_text_calls": budget}})
    if valid:
        assert Lease.parse(wire).stage_type == VISUAL_ROUGH_CUT_STAGE
    else:
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(wire)


@pytest.mark.parametrize("server_ready", [True, False])
def test_visual_capability_is_negotiated_independently(configured, server_ready):
    def route(request):
        if request.url.path.endswith("speech-lookup"):
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2})
        if request.url.path.endswith("visual-rough-cut"):
            return httpx.Response(200, json={"visual_rough_cut_supported": server_ready, "worker_protocol": 11})
        return httpx.Response(404)
    api = WorkerClient("http://localhost", "test-key", transport=httpx.MockTransport(route))
    try:
        assert api.worker_protocol_versions() == ((1, 2, 11) if server_ready else (1, 2))
    finally:
        api.close()


def _context(tmp_path):
    lease = Lease.parse(claim(stage_type=VISUAL_ROUGH_CUT_STAGE, required_worker_protocol=11, config={"clip_request": CLIP}))
    return StageContext(lease, tmp_path, tmp_path / "attempt", LeaseGuard(lease, threading.Event()))


def _pictures(count=2):
    content = [{"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,example{i}"}} for i in range(count)]
    return {"model": MODEL, "messages": [{"role": "user", "content": content}]}


def test_image_role_freezes_endpoint_model_count_and_operation_identity(tmp_path, configured):
    events = []
    ledger = BudgetClient(events)

    def provider(_):
        events.append("provider")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop"}]})

    headers = {"Authorization": "Bearer synthetic-vision"}
    with httpx.Client(transport=BudgetTransport(ledger, _context(tmp_path), clip_vision=True,
                                               inner=httpx.MockTransport(provider))) as client:
        for url, body in ((VISION_URL, _pictures(5)), (VISION_URL, _pictures(1)), ("https://other.example/v1/chat/completions", _pictures())):
            with pytest.raises(ModelBudgetError, match="INVALID_CLIP_VISION_REQUEST"):
                client.post(url, headers=headers, json=body)
        assert not events
        for _ in range(2):
            assert client.post(VISION_URL, headers=headers, json=_pictures()).status_code == 200
    assert events == ["reserve", "DISPATCHING", "provider", "SUCCEEDED", "reserve"]
    assert all(row["kind"] == "TEXT" and row["operation_key"] == "clip-vision-" + row["input_hash"]
               for row in ledger.reservations)


def test_text_role_blocks_pictures_even_when_model_ids_match(tmp_path, configured):
    events = []
    ledger = BudgetClient(events)
    with httpx.Client(transport=BudgetTransport(ledger, _context(tmp_path),
                                               inner=httpx.MockTransport(lambda _: httpx.Response(200, json={"choices": []})))) as client:
        with pytest.raises(ModelBudgetError, match="MODEL_OPERATION_NOT_ALLOWED"):
            client.post(VISION_URL, json=_pictures())
        assert not events
        client.post(VISION_URL, json={"model": MODEL, "messages": [{"role": "user", "content": "plain prompt"}]})
    assert ledger.reservations[0]["operation_key"].startswith("text-")
