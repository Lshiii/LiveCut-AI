"""Local configuration hints for fresh video analysis, without provider requests."""

import os
import re
from importlib.util import find_spec

ANALYSIS_READINESS_KEYS = frozenset({"asr", "text", "ocr"})
ANALYSIS_READINESS_STATES = frozenset({"CONFIGURED", "MISSING", "INVALID", "UNKNOWN"})


def _key_state(key: str) -> str:
    if not key.strip():
        return "MISSING"
    return "CONFIGURED" if re.fullmatch(r"[!-~]+", key) else "INVALID"


def _asr_state() -> str:
    from .asr import ASRError, _base_url

    try:
        _base_url(None)
    except ASRError:
        return "INVALID"
    return _key_state(os.environ.get("DASHSCOPE_API_KEY", ""))


def _text_state() -> str:
    from .segmentation import DEFAULT_BASE_URL, _endpoint, _text_api_key
    from .text_resilience import TextRecoveryError, TextRetryPolicy

    try:
        endpoint = _endpoint(os.environ.get("LIVECUT_TEXT_BASE_URL") or DEFAULT_BASE_URL)
        TextRetryPolicy.from_env()
    except (TextRecoveryError, ValueError):
        return "INVALID"
    return _key_state(_text_api_key(None, endpoint))


def _ocr_state() -> str:
    try:
        installed = all(find_spec(package) is not None for package in ("rapidocr", "onnxruntime"))
    except (ImportError, OSError, ValueError):
        return "UNKNOWN"
    return "CONFIGURED" if installed else "MISSING"


def local_analysis_readiness() -> dict[str, str]:
    # A claim can carry additional model/fallback settings. These hints only
    # describe the worker's primary local configuration and OCR dependencies.
    return {"asr": _asr_state(), "text": _text_state(), "ocr": _ocr_state()}
