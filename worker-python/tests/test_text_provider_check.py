import json

import httpx
import pytest
from livecut.cli import main
from livecut.text_provider_check import check_text_provider


@pytest.fixture(autouse=True)
def configured(monkeypatch):
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "openai")
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "https://provider.invalid/v1")
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "fixture-text-key")
    monkeypatch.setenv("LIVECUT_TEXT_MODEL", "fixture-model")
    monkeypatch.setenv("DASHSCOPE_API_KEY", "fixture-asr-key")
    monkeypatch.setenv("LIVECUT_TEXT_MAX_ATTEMPTS", "3")
    monkeypatch.setenv("LIVECUT_TEXT_FALLBACKS_JSON", '[{"unused":true}]')


def response(content='{"ok": true}', *, native=False):
    body = {"choices": [{"message": {"content": content}}]}
    return httpx.Response(200, json={"output": body} if native else body)


@pytest.mark.parametrize(("style", "base", "path", "key"), [
    ("openai", "https://provider.invalid/v1", "/v1/chat/completions", "fixture-text-key"),
    ("dashscope", "https://provider.invalid/api/v1", "/api/v1/services/aigc/text-generation/generation",
     "fixture-asr-key"),
    ("local-openai", "http://127.0.0.1:19413/v1", "/v1/chat/completions", None),
])
def test_uses_the_primary_worker_wire_format_once(monkeypatch, style, base, path, key):
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", style)
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", base)
    if style == "dashscope":
        monkeypatch.delenv("LIVECUT_TEXT_API_KEY")
    hits = []

    def serve(request):
        hits.append(request)
        assert request.method == "POST" and request.url.path == path
        assert request.headers.get("Authorization") == (f"Bearer {key}" if key else None)
        assert "cookie" not in request.headers
        assert request.extensions["livecut_deadline_at"] > 0
        body = json.loads(request.content)
        assert body["model"] == "fixture-model"
        params = body.get("parameters", body)
        assert params["max_tokens"] == 32 and params["response_format"] == {"type": "json_object"}
        messages = body["input"]["messages"] if style == "dashscope" else body["messages"]
        assert messages[-1]["content"] == 'Return this JSON object: {"ok": true}.'
        return response(native=style == "dashscope")

    result = check_text_provider(transport=httpx.MockTransport(serve))
    assert result == {"status": "ok", "code": "READY", "attempts": 1, "http_status": 200}
    assert len(hits) == 1


@pytest.mark.parametrize(("env", "value", "code"), [
    ("LIVECUT_TEXT_API_KEY", "", "MISSING_CONFIG"),
    ("LIVECUT_TEXT_API_KEY", "not a token", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_BASE_URL", "", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_BASE_URL", "https://provider.invalid:abc/v1", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "bad model id", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", " ", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "model\n", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "-model", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "model/name", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "模型", "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MODEL", "m" * 129, "INVALID_CONFIG"),
    ("LIVECUT_TEXT_MAX_ATTEMPTS", "many", "INVALID_CONFIG"),
])
def test_invalid_configuration_does_not_contact_provider(monkeypatch, env, value, code):
    monkeypatch.setenv(env, value)

    def unexpected(_request):
        pytest.fail("Configuration errors must be reported before dispatch")

    result = check_text_provider(transport=httpx.MockTransport(unexpected))
    assert result == {"status": "error", "code": code, "attempts": 0}


@pytest.mark.parametrize(("configured_model", "expected_model"), [
    (None, "qwen-plus"), ("a", "a"), ("model.v1:stable_0-1", "model.v1:stable_0-1"),
    ("m" * 128, "m" * 128),
])
def test_shared_default_model_selection_preserves_the_exact_primary_wire(monkeypatch, configured_model, expected_model):
    if configured_model is None:
        monkeypatch.delenv("LIVECUT_TEXT_MODEL", raising=False)
    else:
        monkeypatch.setenv("LIVECUT_TEXT_MODEL", configured_model)
    hits = []

    def serve(request):
        hits.append(request)
        assert json.loads(request.content)["model"] == expected_model
        return response()

    assert check_text_provider(transport=httpx.MockTransport(serve)) == {
        "status": "ok", "code": "READY", "attempts": 1, "http_status": 200,
    }
    assert len(hits) == 1


@pytest.mark.parametrize(("status", "code"), [
    (307, "REQUEST_REJECTED"), (400, "REQUEST_REJECTED"), (401, "AUTH_REJECTED"),
    (403, "AUTH_REJECTED"), (404, "NOT_FOUND"), (429, "RATE_LIMITED"), (503, "SERVICE_ERROR"),
])
def test_failure_has_safe_code_and_never_retries_or_redirects(status, code):
    hits = []

    def serve(request):
        hits.append(request.url)
        return httpx.Response(status, headers={"Location": "https://redirect.invalid"},
                              json={"error": "fixture-text-key reflected by provider"})

    result = check_text_provider(transport=httpx.MockTransport(serve))
    assert result == {"status": "error", "code": code, "attempts": 1, "http_status": status}
    assert len(hits) == 1


@pytest.mark.parametrize(("status", "raw", "code"), [
    (401, {"code": "InvalidApiKey"}, "AUTH_REJECTED"),
    (200, {"code": "InvalidApiKey"}, "AUTH_REJECTED"),
    (429, {"error": {"type": "insufficient_quota"}}, "QUOTA_EXHAUSTED"),
    (408, {}, "TIMEOUT"),
])
def test_classifies_provider_envelopes_and_quota_like_the_worker(status, raw, code):
    result = check_text_provider(transport=httpx.MockTransport(lambda _: httpx.Response(status, json=raw)))
    assert result == {"status": "error", "code": code, "attempts": 1, "http_status": status}


@pytest.mark.parametrize("content", ['{"ok":1}', '{"ok":false}', 'plain text', '{"ok":true,"extra":0}'])
def test_http_success_alone_does_not_pass(content):
    result = check_text_provider(transport=httpx.MockTransport(lambda _: response(content)))
    assert result == {"status": "error", "code": "INVALID_RESPONSE", "attempts": 1, "http_status": 200}


@pytest.mark.parametrize(("exception", "code"), [
    (httpx.ReadTimeout, "TIMEOUT"), (httpx.ConnectError, "TRANSPORT_ERROR"),
])
def test_transport_failures_have_no_raw_output(exception, code):
    def fail(request):
        raise exception("fixture-text-key from transport error", request=request)

    assert check_text_provider(transport=httpx.MockTransport(fail)) == {
        "status": "error", "code": code, "attempts": 1,
    }


def test_check_text_command_reports_only_sanitized_result(monkeypatch, capsys):
    monkeypatch.delenv("LIVECUT_TEXT_API_KEY")
    assert main(["check-text"]) == 2
    stdout, stderr = capsys.readouterr()
    assert json.loads(stdout) == {"status": "error", "code": "MISSING_CONFIG", "attempts": 0}
    assert not stderr
