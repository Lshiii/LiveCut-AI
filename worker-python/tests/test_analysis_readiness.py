import json
from threading import Event
from uuid import uuid4

import httpx
import pytest
from livecut.analysis_readiness import local_analysis_readiness
from livecut.worker import StageWorker
from livecut.worker_client import WorkerClient, WorkerClientError

_CAPABILITY = "/internal/workers/analysis-readiness-capability"
_CHUNKED_ASR_CAPABILITY = "/api/job-capabilities/chunked-asr"
_TRANSCRIPT_CAPABILITIES = {
    "/api/job-capabilities/srt-transcript",
    _CHUNKED_ASR_CAPABILITY,
    "/api/job-capabilities/silent-srt-transcript",
}
_STATUS = {"asr": "MISSING", "text": "CONFIGURED", "ocr": "UNKNOWN"}


def test_local_hints_follow_actual_provider_configuration(monkeypatch):
    for setting in ("DASHSCOPE_API_KEY", "LIVECUT_ASR_BASE_URL", "DASHSCOPE_HTTP_BASE_URL", "DASHSCOPE_BASE_URL",
                    "LIVECUT_TEXT_API_KEY", "LIVECUT_TEXT_API_STYLE", "LIVECUT_TEXT_BASE_URL", "LIVECUT_TEXT_MODEL",
                    "LIVECUT_TEXT_MAX_ATTEMPTS", "LIVECUT_TEXT_ATTEMPT_TIMEOUT_SECONDS",
                    "LIVECUT_TEXT_TOTAL_TIMEOUT_SECONDS", "LIVECUT_TEXT_RETRY_BACKOFF_SECONDS"):
        monkeypatch.delenv(setting, raising=False)
    monkeypatch.setattr("livecut.analysis_readiness.find_spec", lambda package: None)
    assert local_analysis_readiness() == {"asr": "MISSING", "text": "MISSING", "ocr": "MISSING"}

    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-dashscope-key")
    monkeypatch.setattr("livecut.analysis_readiness.find_spec", lambda package: object())
    assert local_analysis_readiness() == {"asr": "CONFIGURED", "text": "CONFIGURED", "ocr": "CONFIGURED"}

    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "openai")
    assert local_analysis_readiness()["text"] == "INVALID"
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "https://text.invalid/v1")
    assert local_analysis_readiness()["text"] == "MISSING"
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "synthetic-compatible-key")
    assert local_analysis_readiness()["text"] == "CONFIGURED"

    monkeypatch.setenv("LIVECUT_ASR_BASE_URL", "http://speech.invalid")
    monkeypatch.setenv("LIVECUT_TEXT_MAX_ATTEMPTS", "unparseable")
    assert local_analysis_readiness() == {"asr": "INVALID", "text": "INVALID", "ocr": "CONFIGURED"}


def test_local_openai_readiness_requires_the_exact_url_but_no_provider_key(monkeypatch):
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "local-openai")
    monkeypatch.delenv("LIVECUT_TEXT_BASE_URL", raising=False)
    monkeypatch.delenv("LIVECUT_TEXT_API_KEY", raising=False)
    monkeypatch.setenv("DASHSCOPE_BASE_URL", "http://127.0.0.1:11434/v1")
    assert local_analysis_readiness()["text"] == "INVALID"
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "http://127.0.0.1:80/v1")
    assert local_analysis_readiness()["text"] == "CONFIGURED"
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "http://localhost:11434/v1")
    assert local_analysis_readiness()["text"] == "INVALID"


@pytest.mark.parametrize(("style", "base"), [
    ("dashscope", "https://text.invalid/api/v1"),
    ("openai", "https://text.invalid/v1"),
    ("local-openai", "http://127.0.0.1:19413/v1"),
])
@pytest.mark.parametrize(("model", "expected"), [
    (None, "CONFIGURED"), ("qwen-plus", "CONFIGURED"), ("a", "CONFIGURED"),
    ("model.v1:stable_0-1", "CONFIGURED"), ("m" * 128, "CONFIGURED"),
    ("", "INVALID"), (" ", "INVALID"), ("bad model", "INVALID"), ("model\n", "INVALID"),
    ("-model", "INVALID"), ("model/name", "INVALID"), ("模型", "INVALID"), ("m" * 129, "INVALID"),
])
def test_default_model_id_is_checked_without_changing_dependency_or_provider_semantics(monkeypatch, style, base, model, expected):
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", style)
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", base)
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "fixture-text-key")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-asr-key")
    for setting in ("LIVECUT_ASR_BASE_URL", "DASHSCOPE_HTTP_BASE_URL", "DASHSCOPE_BASE_URL",
                    "LIVECUT_TEXT_MAX_ATTEMPTS", "LIVECUT_TEXT_ATTEMPT_TIMEOUT_SECONDS",
                    "LIVECUT_TEXT_TOTAL_TIMEOUT_SECONDS", "LIVECUT_TEXT_RETRY_BACKOFF_SECONDS"):
        monkeypatch.delenv(setting, raising=False)
    if model is None:
        monkeypatch.delenv("LIVECUT_TEXT_MODEL", raising=False)
    else:
        monkeypatch.setenv("LIVECUT_TEXT_MODEL", model)
    monkeypatch.setattr("livecut.analysis_readiness.find_spec", lambda package: object())
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **k: pytest.fail("Readiness must not contact a provider"))
    assert local_analysis_readiness() == {"asr": "CONFIGURED", "text": expected, "ocr": "CONFIGURED"}


@pytest.mark.parametrize(("status", "body", "advertised"), [
    (200, {"analysis_readiness_supported": True}, True),
    (200, {"analysis_readiness_supported": 1}, False),
    (200, {"analysis_readiness_supported": True, "unexpected": True}, False),
    (404, {}, False),
    (503, {}, False),
])
def test_worker_advertises_only_after_exact_capability(tmp_path, status, body, advertised):
    registrations = []

    def route(request):
        assert request.headers["X-Worker-Key"] == "fixture-key"
        if request.url.path in _TRANSCRIPT_CAPABILITIES:
            assert request.method == "GET"
            return httpx.Response(404)
        if request.url.path == _CAPABILITY:
            assert request.method == "GET"
            return httpx.Response(status, json=body)
        if request.url.path == "/internal/stages/ready":
            return httpx.Response(200, json={"items": []})
        payload = json.loads(request.content)
        if request.url.path == "/internal/workers/register":
            registrations.append(payload)
            outcome = "REGISTERED"
        else:
            assert request.url.path == "/internal/workers/unregister"
            outcome = "UNREGISTERED"
        return httpx.Response(200, json={"outcome": outcome, "worker_id": payload["worker_id"],
            "session_id": payload["session_id"], "heartbeat_timeout_seconds": 35,
            "last_seen_at": "2026-11-11T00:00:00Z"})

    client = WorkerClient("http://localhost", "fixture-key", transport=httpx.MockTransport(route))
    worker = StageWorker(client, tmp_path, tmp_path / "journal", "test-worker", lambda ctx: {},
                         analysis_readiness=_STATUS)
    try:
        assert worker.run_once(stage_type="ASR") == "idle"
    finally:
        client.close()
    assert len(registrations) == 1
    assert registrations[0]["stage_types"] == ["ASR"]
    assert registrations[0].get("analysis_readiness") == (_STATUS if advertised else None)


@pytest.mark.parametrize(("status", "body", "protocols"), [
    (200, {"chunked_asr_supported": True, "worker_protocol": 31}, [1, 31]),
    (404, {}, [1]),
    (200, {"chunked_asr_supported": True, "worker_protocol": 30}, None),
    (200, {"chunked_asr_supported": 1, "worker_protocol": 31}, None),
])
def test_worker_registers_chunked_asr_only_after_exact_http_capability(tmp_path, status, body, protocols):
    calls = []
    registrations = []

    def route(request):
        path = request.url.path
        calls.append(path)
        if path == _CHUNKED_ASR_CAPABILITY:
            assert request.method == "GET"
            return httpx.Response(status, json=body)
        if path in _TRANSCRIPT_CAPABILITIES:
            return httpx.Response(404)
        if path == "/internal/stages/ready":
            return httpx.Response(200, json={"items": []})
        payload = json.loads(request.content)
        if path == "/internal/workers/register":
            registrations.append(payload)
            outcome = "REGISTERED"
        else:
            assert path == "/internal/workers/unregister"
            outcome = "UNREGISTERED"
        return httpx.Response(200, json={"outcome": outcome, "worker_id": payload["worker_id"],
            "session_id": payload["session_id"], "heartbeat_timeout_seconds": 35,
            "last_seen_at": "2026-11-11T00:00:00Z"})

    client = WorkerClient("http://localhost", "fixture-key", transport=httpx.MockTransport(route))
    worker = StageWorker(client, tmp_path, tmp_path / "journal", "test-worker", lambda ctx: {})
    try:
        if protocols is None:
            with pytest.raises(WorkerClientError, match="^INVALID_WORKER_PROTOCOL_CAPABILITY$"):
                worker.run_once(stage_type="ASR")
            assert not registrations
            assert "/internal/stages/ready" not in calls
        else:
            assert worker.run_once(stage_type="ASR") == "idle"
            assert len(registrations) == 1
            assert registrations[0]["stage_types"] == ["ASR"]
            assert registrations[0].get("supported_protocol_versions", [1]) == protocols
    finally:
        client.close()
    assert calls.count(_CHUNKED_ASR_CAPABILITY) == 1


def test_manifest_validation_prevents_raw_config_in_registration():
    def unexpected(_request):
        pytest.fail("Invalid readiness should never be sent")

    client = WorkerClient("http://localhost", "fixture-key", transport=httpx.MockTransport(unexpected))
    try:
        with pytest.raises(WorkerClientError, match="^INVALID_ANALYSIS_READINESS$"):
            client.register_worker("test-worker", str(uuid4()), ["ASR"],
                                   analysis_readiness={**_STATUS, "asr": "synthetic-local-secret"})
    finally:
        client.close()


def test_stop_during_optional_probe_does_not_register(tmp_path):
    stop = Event()

    def route(request):
        if request.url.path in _TRANSCRIPT_CAPABILITIES:
            assert request.method == "GET"
            return httpx.Response(404)
        assert request.url.path == _CAPABILITY
        stop.set()
        return httpx.Response(200, json={"analysis_readiness_supported": True})

    client = WorkerClient("http://localhost", "fixture-key", transport=httpx.MockTransport(route))
    worker = StageWorker(client, tmp_path, tmp_path / "journal", "test-worker", lambda ctx: {},
                         stop=stop, analysis_readiness=_STATUS)
    try:
        assert worker.run_once(stage_type="ASR") == "stopped"
    finally:
        client.close()
