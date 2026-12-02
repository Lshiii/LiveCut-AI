"""Explicit single-request check of the configured primary text provider."""

import json
import os
import time

import httpx

from .analysis_readiness import _key_state
from .segmentation import (
    _configured_text_endpoint,
    _provider_request_body,
    _response_choices,
    _text_api_key,
)
from .text_resilience import (
    _MODEL,
    DeadlineHTTPTransport,
    TextRecoveryError,
    TextRetryPolicy,
    _provider_failure,
)

_TIMEOUT_SECONDS = 20
_MESSAGES = [
    {"role": "system", "content": "Return only the requested JSON object."},
    {"role": "user", "content": 'Return this JSON object: {"ok": true}.'},
]
_PROVIDER_CODES = {
    "PROVIDER_QUOTA_EXHAUSTED": "QUOTA_EXHAUSTED",
    "PROVIDER_UNAUTHORIZED": "AUTH_REJECTED",
    "PROVIDER_RATE_LIMITED": "RATE_LIMITED",
    "PROVIDER_TIMEOUT": "TIMEOUT",
    "PROVIDER_UNAVAILABLE": "SERVICE_ERROR",
    "PROVIDER_RESPONSE_INVALID": "INVALID_RESPONSE",
    "PROVIDER_REQUEST_INVALID": "REQUEST_REJECTED",
}


def _result(code: str, attempts: int, http_status: int | None = None) -> dict:
    result = {"status": "ok" if code == "READY" else "error", "code": code, "attempts": attempts}
    if http_status is not None:
        result["http_status"] = http_status
    return result


def _response_result(response: httpx.Response) -> dict:
    status = response.status_code
    try:
        raw = response.json()
    except (ValueError, RecursionError):
        raw = None
    failure = _provider_failure(status, raw, partial=False)
    if failure is not None:
        code = _PROVIDER_CODES[failure[0]]
        if status == 404 and code == "REQUEST_REJECTED":
            code = "NOT_FOUND"
        return _result(code, 1, status)
    try:
        content = _response_choices(raw)[0]["message"]["content"]
        value = json.loads(content)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError):
        return _result("INVALID_RESPONSE", 1, status)
    valid = isinstance(value, dict) and value.keys() == {"ok"} and value["ok"] is True
    return _result("READY" if valid else "INVALID_RESPONSE", 1, status)


def check_text_provider(*, transport: httpx.BaseTransport | None = None) -> dict:
    """Return fixed codes and counts without exposing credentials or provider text."""
    try:
        endpoint = _configured_text_endpoint()
        TextRetryPolicy.from_env()
        model = os.environ.get("LIVECUT_TEXT_MODEL", "qwen-plus")
        if not _MODEL.fullmatch(model):
            return _result("INVALID_CONFIG", 0)
        key = _text_api_key(None, endpoint)
        if key is not None:
            state = _key_state(key)
            if state != "CONFIGURED":
                return _result("MISSING_CONFIG" if state == "MISSING" else "INVALID_CONFIG", 0)
        body = _provider_request_body(endpoint, model, _MESSAGES)
        options = body.get("parameters", body)
        options["max_tokens"] = 32
        request = httpx.Request("POST", endpoint, json=body,
                                headers={"Authorization": f"Bearer {key}"} if key is not None else None)
    except (ValueError, httpx.InvalidURL, TextRecoveryError):
        return _result("INVALID_CONFIG", 0)

    try:
        with httpx.Client(transport=transport if transport is not None else DeadlineHTTPTransport(),
                          timeout=_TIMEOUT_SECONDS, follow_redirects=False, trust_env=False) as client:
            request.extensions["livecut_deadline_at"] = time.monotonic() + _TIMEOUT_SECONDS
            response = client.send(request, auth=None, follow_redirects=False)
    except httpx.TimeoutException:
        return _result("TIMEOUT", 1)
    except (httpx.DecodingError, TextRecoveryError):
        return _result("INVALID_RESPONSE", 1)
    except (httpx.RequestError, OSError):
        return _result("TRANSPORT_ERROR", 1)
    return _response_result(response)
