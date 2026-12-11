"""Small authenticated client for Java's fenced, idempotent stage protocol."""

from __future__ import annotations

import math
import re
import threading
import time
from contextlib import contextmanager
from datetime import datetime
from typing import Callable
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from .analysis_readiness import ANALYSIS_READINESS_KEYS, ANALYSIS_READINESS_STATES
from .asr_chunk_protocol import CHUNKED_ASR_PROTOCOL
from .clip_rough_cut_protocol import (
    MAX_WORKER_PROTOCOL,
    ROUGH_CUT_BRIDGE_PROTOCOL,
    ROUGH_CUT_CONTEXT_PROTOCOL,
    ROUGH_CUT_CONTIGUOUS_PROTOCOL,
    ROUGH_CUT_DURATION_PHRASES_PROTOCOL,
    ROUGH_CUT_DURATION_PROTOCOL,
    ROUGH_CUT_EXCLUSIONS_PROTOCOL,
    ROUGH_CUT_OPENING_PROTOCOL,
    ROUGH_CUT_OPTIONS_PROTOCOL,
    ROUGH_CUT_PROTOCOL,
    ROUGH_CUT_REPAIR_PROTOCOL,
    ROUGH_CUT_SHARED_PROTOCOL,
    ROUGH_CUT_SOURCE_TRIM_PROTOCOL,
)
from .clip_vision_provider import (
    VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL,
    VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL,
    VISUAL_ROUGH_CUT_FOCUS_PROTOCOL,
    VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL,
    VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL,
    VISUAL_ROUGH_CUT_PROTOCOL,
    VISUAL_ROUGH_CUT_SCREEN_PROTOCOL,
    configured_clip_vision,
)
from .local_whisper_protocol import LOCAL_WHISPER_CHECKPOINT_PROTOCOL, LOCAL_WHISPER_PROTOCOL
from .srt_transcript import SILENT_SRT_PROTOCOL, UPLOADED_SRT_PROTOCOL
from .text_resilience import DeadlineHTTPTransport, TextRecoveryError


class WorkerClientError(Exception):
    """Sanitized error; response bodies and authentication headers stay private."""

    def __init__(self, code: str, *, retryable: bool = False, status_code: int | None = None) -> None:
        super().__init__(code)
        self.code, self.retryable = code, retryable
        self.status_code = status_code


class WorkerClient:
    def __init__(
        self, base_url: str, worker_key: str, *, timeout_seconds: float = 10,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment
                or (parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"})
                or not worker_key or "\n" in worker_key or "\r" in worker_key):
            raise WorkerClientError("INVALID_WORKER_CONFIGURATION")
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._request_state = threading.local()
        self._client = httpx.Client(
            headers={"X-Worker-Key": worker_key}, timeout=timeout_seconds,
            transport=transport if transport is not None else DeadlineHTTPTransport(trust_env=False),
            follow_redirects=False, trust_env=False,
        )

    def close(self) -> None:
        self._client.close()

    @contextmanager
    def request_scope(self, *, deadline_at: float | Callable[[], float | None] | None = None,
                      request_guard: Callable[[], None] | None = None):
        """Thread-local control-plane bounds; heartbeat threads receive their own scope."""
        if deadline_at is not None and not callable(deadline_at) and (
                type(deadline_at) not in (int, float) or not math.isfinite(deadline_at)):
            raise WorkerClientError("INVALID_WORKER_CONFIGURATION")
        previous = getattr(self._request_state, "policy", None)
        self._request_state.policy = (deadline_at, request_guard)
        try:
            yield
        finally:
            self._request_state.policy = previous

    def _request(self, method: str, path: str, *, request_ceiling: float | None = None,
                 **kwargs: object) -> dict:
        started = time.monotonic()
        ceiling = self._timeout_seconds if request_ceiling is None else request_ceiling
        timeout = kwargs.get("timeout", ceiling)
        if type(timeout) not in (int, float) or not math.isfinite(timeout) or timeout <= 0:
            raise WorkerClientError("INVALID_WORKER_CONFIGURATION")
        extensions = dict(kwargs.pop("extensions", {}) or {})
        deadlines = [started + min(timeout, ceiling)]
        guards = []
        policy = getattr(self._request_state, "policy", None)
        if policy is not None:
            scoped = policy[0]() if callable(policy[0]) else policy[0]
            if scoped is not None:
                if type(scoped) not in (int, float) or not math.isfinite(scoped):
                    raise WorkerClientError("INVALID_WORKER_CONFIGURATION")
                deadlines.append(scoped)
            if policy[1] is not None:
                guards.append(policy[1])
        if "livecut_deadline_at" in extensions:
            deadlines.append(extensions["livecut_deadline_at"])
        if extensions.get("livecut_guard") is not None:
            guards.append(extensions["livecut_guard"])
        deadline = min(deadlines)
        remaining = deadline - started
        # The httpcore connection-pool wait uses HTTPX's timeout extension,
        # not the bounded socket backend, so clamp that wait as well.
        kwargs["timeout"] = max(0.0, min(timeout, ceiling, remaining))

        def guard() -> None:
            for check in guards:
                check()
            if time.monotonic() >= deadline:
                raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True)

        extensions.update(livecut_deadline_at=deadline, livecut_guard=guard)
        kwargs["extensions"] = extensions
        response = None
        try:
            try:
                guard()
                response = self._client.request(method, self._base_url + path, **kwargs)
                guard()
            except httpx.RequestError:
                raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True) from None
            except TextRecoveryError as error:
                if error.code in {"TEXT_ATTEMPT_TIMEOUT", "TEXT_RETRY_DEADLINE_EXCEEDED"}:
                    raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True) from None
                raise WorkerClientError("INVALID_JAVA_RESPONSE", retryable=True) from None
            if not 200 <= response.status_code < 300:
                code = {401: "WORKER_UNAUTHORIZED", 403: "WORKER_FORBIDDEN"}.get(
                    response.status_code, "JAVA_HTTP_ERROR")
                try:
                    error = response.json()
                    candidate = error.get("error_code", error.get("code"))
                    if (response.status_code not in {401, 403}
                            and isinstance(candidate, str)
                            and re.fullmatch(r"[A-Z][A-Z0-9_]{0,79}", candidate)
                            and (candidate not in {"STALE_ATTEMPT", "LEASE_EXPIRED"}
                                 or response.status_code == 409)):
                        code = candidate
                except (ValueError, AttributeError):
                    pass
                raise WorkerClientError(code, retryable=response.status_code == 429
                                        or response.status_code >= 500, status_code=response.status_code)
            try:
                value = response.json()
            except ValueError:
                raise WorkerClientError("INVALID_JAVA_RESPONSE", retryable=True) from None
            if not isinstance(value, dict):
                raise WorkerClientError("INVALID_JAVA_RESPONSE", retryable=True)
            guard()
            return value
        finally:
            if response is not None:
                response.close()

    @staticmethod
    def _job_id(value: str) -> str:
        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError):
            raise WorkerClientError("INVALID_JOB_ID") from None

    def job(self, job_id: str) -> dict:
        expected = self._job_id(job_id)
        snapshot = self._request("GET", "/api/jobs/" + expected)
        if snapshot.get("id") != expected:
            raise WorkerClientError("INVALID_JAVA_RESPONSE")
        return snapshot

    @contextmanager
    def source_bytes(self, video_id: str, *, guard: Callable[[], None]):
        """Stream the registered original through Java without OSS credentials."""
        path = "/api/videos/" + self._job_id(video_id) + "/content"
        try:
            guard()
            # No JSON deadline extension: it would buffer this large response.
            # Each socket wait is still bounded and the caller checks its lease
            # before every write and before publishing the verified cache file.
            with self._client.stream("GET", self._base_url + path,
                                     headers={"Accept-Encoding": "identity"}) as response:
                guard()
                if response.status_code != 200:
                    missing = response.status_code == 404
                    raise WorkerClientError("MISSING_ARTIFACT" if missing else "SOURCE_DOWNLOAD_FAILED",
                                            retryable=response.status_code in {408, 429}
                                            or response.status_code >= 500)
                length = response.headers.get("content-length", "")
                if (not re.fullmatch(r"[1-9][0-9]{0,11}", length) or int(length) > 8 * 1024**3
                        or response.headers.get("content-type", "").lower() != "video/mp4"
                        or response.headers.get("content-encoding", "identity").lower() != "identity"):
                    raise WorkerClientError("INVALID_SOURCE_DOWNLOAD")
                yield int(length), response.iter_raw()
        except httpx.RequestError:
            raise WorkerClientError("SOURCE_DOWNLOAD_FAILED", retryable=True) from None

    def ready(self, *, stage_type: str | None = None, limit: int = 10,
              job_id: str | None = None, worker_id: str | None = None, session_id: str | None = None) -> dict:
        params: dict[str, str | int] = {"limit": limit}
        if stage_type is not None:
            params["stage_type"] = stage_type
        if job_id is not None:
            params["job_id"] = self._job_id(job_id)
        if (worker_id is None) != (session_id is None):
            raise WorkerClientError("INVALID_WORKER_SESSION")
        if worker_id is not None:
            params.update(worker_id=self._worker_identity(worker_id), session_id=self._session_id(session_id))
        return self._request("GET", "/internal/stages/ready", params=params)

    def worker_protocol_versions(self) -> tuple[int, ...]:
        try:
            capability = self._request("GET", "/api/agent-capabilities/speech-lookup")
        except WorkerClientError as error:
            if error.status_code == 404:
                return (1,)
            raise
        if (set(capability) != {"speech_lookup_supported", "worker_protocol"}
                or capability["speech_lookup_supported"] is not True
                or type(capability["worker_protocol"]) is not int or capability["worker_protocol"] != 2):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        versions = (1, 2, 3) if self.cached_answer_replay_supported() else (1, 2)
        if self.screen_search_supported():
            versions = (*versions, 4)
        if self._context_capability("/api/clip-capabilities/anchor-context", "anchor_context_supported", 5):
            versions = (*versions, 5)
        if self._context_capability("/api/agent-capabilities/text-coverage", "text_coverage_supported", 6):
            versions = (*versions, 6)
        if self._context_capability("/api/clip-capabilities/single-montage", "single_montage_supported", 7):
            versions = (*versions, 7)
        if self._context_capability("/api/clip-capabilities/paper-cut-suggestions", "paper_cut_supported", 8):
            versions = (*versions, 8)
        from .clip_independent_review import REVIEW_PROTOCOL, configured_reviewer

        if configured_reviewer() and self.independent_clip_review_supported():
            versions = (*versions, REVIEW_PROTOCOL)
        if self._context_capability("/api/clip-capabilities/whole-video-rough-cut",
                                    "whole_video_rough_cut_supported", ROUGH_CUT_PROTOCOL):
            versions = (*versions, ROUGH_CUT_PROTOCOL)
        if configured_clip_vision():
            checks = (
                (VISUAL_ROUGH_CUT_PROTOCOL, self.visual_rough_cut_supported),
                (VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL, self.visual_rough_cut_guidance_supported),
                (VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL, self.visual_rough_cut_comparison_supported),
                (VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL, self.visual_rough_cut_evidence_supported),
                (VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL, self.visual_rough_cut_long_cue_supported),
                (VISUAL_ROUGH_CUT_FOCUS_PROTOCOL, self.visual_rough_cut_focus_supported),
                (VISUAL_ROUGH_CUT_SCREEN_PROTOCOL, self.visual_rough_cut_screen_supported),
            )
            for protocol, supported in checks:
                if not supported():
                    break
                versions = (*versions, protocol)
        if ROUGH_CUT_PROTOCOL in versions and self._context_capability(
                "/api/clip-capabilities/whole-video-rough-cut-context",
                "whole_video_rough_cut_context_supported", ROUGH_CUT_CONTEXT_PROTOCOL):
            versions = (*versions, ROUGH_CUT_CONTEXT_PROTOCOL)
            if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-bridge",
                                        "whole_video_rough_cut_bridge_supported", ROUGH_CUT_BRIDGE_PROTOCOL):
                versions = (*versions, ROUGH_CUT_BRIDGE_PROTOCOL)
                if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-duration",
                                            "whole_video_rough_cut_duration_supported", ROUGH_CUT_DURATION_PROTOCOL):
                    versions = (*versions, ROUGH_CUT_DURATION_PROTOCOL)
                    if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-shared",
                                                "whole_video_rough_cut_shared_supported", ROUGH_CUT_SHARED_PROTOCOL):
                        versions = (*versions, ROUGH_CUT_SHARED_PROTOCOL)
                        if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-options",
                                                    "whole_video_rough_cut_options_supported", ROUGH_CUT_OPTIONS_PROTOCOL):
                            versions = (*versions, ROUGH_CUT_OPTIONS_PROTOCOL)
                            if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-repair",
                                                        "whole_video_rough_cut_repair_supported", ROUGH_CUT_REPAIR_PROTOCOL):
                                versions = (*versions, ROUGH_CUT_REPAIR_PROTOCOL)
                                if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-opening",
                                                            "whole_video_rough_cut_opening_supported", ROUGH_CUT_OPENING_PROTOCOL):
                                    versions = (*versions, ROUGH_CUT_OPENING_PROTOCOL)
                                    if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-exclusions",
                                                                "whole_video_rough_cut_exclusions_supported", ROUGH_CUT_EXCLUSIONS_PROTOCOL):
                                        versions = (*versions, ROUGH_CUT_EXCLUSIONS_PROTOCOL)
                                        if self._context_capability("/api/clip-capabilities/whole-video-rough-cut-duration-phrases",
                                                                    "whole_video_rough_cut_duration_phrases_supported", ROUGH_CUT_DURATION_PHRASES_PROTOCOL):
                                            versions = (*versions, ROUGH_CUT_DURATION_PHRASES_PROTOCOL)
        if ROUGH_CUT_DURATION_PHRASES_PROTOCOL in versions and self._context_capability(
                "/api/clip-capabilities/whole-video-rough-cut-contiguous",
                "whole_video_rough_cut_contiguous_supported", ROUGH_CUT_CONTIGUOUS_PROTOCOL):
            versions = (*versions, ROUGH_CUT_CONTIGUOUS_PROTOCOL)
        if ROUGH_CUT_CONTIGUOUS_PROTOCOL in versions and self._context_capability(
                "/api/clip-capabilities/whole-video-rough-cut-source-trim",
                "whole_video_rough_cut_source_trim_supported", ROUGH_CUT_SOURCE_TRIM_PROTOCOL):
            versions = (*versions, ROUGH_CUT_SOURCE_TRIM_PROTOCOL)
        return versions

    def visual_rough_cut_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut",
                                                 "visual_rough_cut_supported", VISUAL_ROUGH_CUT_PROTOCOL)

    def visual_rough_cut_guidance_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-guidance",
                                                 "visual_rough_cut_guidance_supported", VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL)

    def visual_rough_cut_comparison_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-comparison",
                                                 "visual_rough_cut_comparison_supported", VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL)

    def visual_rough_cut_evidence_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-evidence",
                                                 "visual_rough_cut_evidence_supported", VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL)

    def visual_rough_cut_long_cue_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-long-cue",
                                                 "visual_rough_cut_long_cue_supported", VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL)

    def visual_rough_cut_focus_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-focus",
                                                 "visual_rough_cut_focus_supported", VISUAL_ROUGH_CUT_FOCUS_PROTOCOL)

    def visual_rough_cut_screen_supported(self) -> bool:
        return self._visual_rough_cut_capability("/api/clip-capabilities/visual-rough-cut-screen",
                                                 "visual_rough_cut_screen_supported", VISUAL_ROUGH_CUT_SCREEN_PROTOCOL)

    def _visual_rough_cut_capability(self, path: str, field: str, expected_protocol: int) -> bool:
        try:
            capability = self._request("GET", path)
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        supported = capability.get(field)
        protocol = capability.get("worker_protocol")
        if (set(capability) != {field, "worker_protocol"} or type(supported) is not bool
                or type(protocol) is not int or protocol != expected_protocol):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        return supported

    def srt_transcript_supported(self) -> bool:
        return self._context_capability("/api/job-capabilities/srt-transcript", "srt_transcript_supported", UPLOADED_SRT_PROTOCOL)

    def silent_srt_transcript_supported(self) -> bool:
        return self._context_capability("/api/job-capabilities/silent-srt-transcript", "silent_srt_transcript_supported", SILENT_SRT_PROTOCOL)

    def chunked_asr_supported(self) -> bool:
        return self._context_capability("/api/job-capabilities/chunked-asr", "chunked_asr_supported", CHUNKED_ASR_PROTOCOL)

    def local_whisper_supported(self) -> bool:
        try:
            capability = self._request("GET", "/api/job-capabilities/local-whisper")
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        if (set(capability) != {"local_whisper_supported", "worker_protocol", "worker_available"}
                or type(capability["local_whisper_supported"]) is not bool
                or type(capability["worker_available"]) is not bool
                or type(capability["worker_protocol"]) is not int
                or capability["worker_protocol"] != LOCAL_WHISPER_PROTOCOL):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        # Registration establishes availability; an initially empty registry must not prevent it.
        return capability["local_whisper_supported"]

    def local_whisper_checkpoint_supported(self) -> bool:
        return self._context_capability("/api/job-capabilities/local-whisper-checkpoint",
                                        "local_whisper_checkpoint_supported", LOCAL_WHISPER_CHECKPOINT_PROTOCOL)

    def independent_clip_review_supported(self) -> bool:
        try:
            capability = self._request("GET", "/api/clip-capabilities/independent-review")
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        if (set(capability) != {"independent_review_supported", "worker_protocol"}
                or type(capability["independent_review_supported"]) is not bool
                or type(capability["worker_protocol"]) is not int or capability["worker_protocol"] != 9):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        return capability["independent_review_supported"]

    def _context_capability(self, path: str, field: str, protocol: int) -> bool:
        try:
            capability = self._request("GET", path)
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        if (set(capability) != {field, "worker_protocol"} or capability[field] is not True
                or type(capability["worker_protocol"]) is not int or capability["worker_protocol"] != protocol):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        return True

    def screen_search_supported(self) -> bool:
        try:
            capability = self._request("GET", "/api/agent-capabilities/screen-search")
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        if (set(capability) != {"screen_search_supported", "worker_protocol"}
                or capability["screen_search_supported"] is not True
                or type(capability["worker_protocol"]) is not int or capability["worker_protocol"] != 4):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        return True

    def cached_answer_replay_supported(self) -> bool:
        try:
            capability = self._request("GET", "/api/agent-capabilities/cached-answer-replay")
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        if (set(capability) != {"cached_answer_replay_supported", "worker_protocol"}
                or capability["cached_answer_replay_supported"] is not True
                or type(capability["worker_protocol"]) is not int or capability["worker_protocol"] != 3):
            raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
        return True

    def claim(self, stage_id: str, worker_id: str, claim_request_id: str,
              *, job_id: str | None = None, session_id: str | None = None) -> dict:
        payload = {
            "stage_id": stage_id, "worker_id": worker_id, "claim_request_id": claim_request_id,
        }
        if job_id is not None:
            payload["job_id"] = self._job_id(job_id)
        if session_id is not None:
            payload["session_id"] = self._session_id(session_id)
        return self._request("POST", "/internal/stages/claim", json=payload)

    @staticmethod
    def _session_id(value: str) -> str:
        try:
            return str(UUID(value))
        except (ValueError, TypeError, AttributeError):
            raise WorkerClientError("INVALID_WORKER_SESSION") from None

    @staticmethod
    def _worker_identity(worker_id: str) -> str:
        if not isinstance(worker_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", worker_id):
            raise WorkerClientError("INVALID_WORKER_CONFIGURATION")
        return worker_id

    def _worker_receipt(self, path: str, payload: dict, outcome: str,
                        *, timeout_seconds: float | None = None,
                        extensions: dict | None = None) -> dict:
        options = {} if timeout_seconds is None else {"timeout": min(self._timeout_seconds, timeout_seconds)}
        if extensions is not None:
            options["extensions"] = extensions
        response = self._request("POST", path, json=payload, **options)
        ttl = response.get("heartbeat_timeout_seconds")
        try:
            seen = datetime.fromisoformat(response["last_seen_at"].replace("Z", "+00:00"))
            valid_seen = seen.tzinfo is not None
        except (KeyError, AttributeError, TypeError, ValueError):
            valid_seen = False
        if (response.get("outcome") != outcome
                or response.get("worker_id") != payload["worker_id"]
                or response.get("session_id") != payload["session_id"]
                or type(ttl) is not int or not 1 <= ttl <= 3600 or not valid_seen):
            raise WorkerClientError("INVALID_WORKER_RESPONSE")
        return response

    def analysis_readiness_supported(self) -> bool:
        try:
            response = self._request("GET", "/internal/workers/analysis-readiness-capability",
                                     timeout=min(1.0, self._timeout_seconds))
        except WorkerClientError as error:
            if error.status_code == 404:
                return False
            raise
        return set(response) == {"analysis_readiness_supported"} and response["analysis_readiness_supported"] is True

    def register_worker(self, worker_id: str, session_id: str, stage_types: list[str],
                        *, target_job_id: str | None = None,
                        supported_protocol_versions: list[int] | None = None,
                        analysis_readiness: dict[str, str] | None = None,
                        timeout_seconds: float | None = None,
                        request_guard: Callable[[], None] | None = None) -> dict:
        if (timeout_seconds is not None
                and (type(timeout_seconds) not in (int, float)
                     or not 0 < timeout_seconds <= 3600)):
            raise WorkerClientError("INVALID_WORKER_REGISTRATION_TIMEOUT")
        allowed = {"MEDIA", "ASR", "SEGMENT", "CAPTION_PROOFREAD", "ANCHOR_CLIP", "AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE", "TIMELINE", "EXPORT_CLIP", "VISUAL_ROUGH_CUT"}
        if (not isinstance(stage_types, list) or not stage_types
                or any(not isinstance(value, str) or value not in allowed for value in stage_types)
                or len(set(stage_types)) != len(stage_types)):
            raise WorkerClientError("INVALID_WORKER_CAPABILITIES")
        payload = {"worker_id": self._worker_identity(worker_id),
                   "session_id": self._session_id(session_id), "stage_types": stage_types, "slots": 1}
        if supported_protocol_versions is not None:
            if (not isinstance(supported_protocol_versions, list) or not supported_protocol_versions
                    or any(type(v) is not int or not 1 <= v <= MAX_WORKER_PROTOCOL for v in supported_protocol_versions)
                    or len(set(supported_protocol_versions)) != len(supported_protocol_versions)):
                raise WorkerClientError("INVALID_WORKER_PROTOCOL_VERSIONS")
            payload["supported_protocol_versions"] = sorted(supported_protocol_versions)
        if target_job_id is not None:
            payload["target_job_id"] = self._job_id(target_job_id)
        if analysis_readiness is not None:
            if (not isinstance(analysis_readiness, dict) or analysis_readiness.keys() != ANALYSIS_READINESS_KEYS
                    or any(not isinstance(state, str) or state not in ANALYSIS_READINESS_STATES
                           for state in analysis_readiness.values())):
                raise WorkerClientError("INVALID_ANALYSIS_READINESS")
            payload["analysis_readiness"] = dict(analysis_readiness)
        timeout = self._timeout_seconds if timeout_seconds is None else min(
            self._timeout_seconds, timeout_seconds)
        extensions = {"livecut_deadline_at": time.monotonic() + timeout}
        if request_guard is not None:
            extensions["livecut_guard"] = request_guard
        return self._worker_receipt("/internal/workers/register", payload, "REGISTERED",
                                    timeout_seconds=timeout_seconds, extensions=extensions)

    def heartbeat_worker(self, worker_id: str, session_id: str,
                         *, timeout_seconds: float | None = None) -> dict:
        if timeout_seconds is not None and (not isinstance(timeout_seconds, (int, float)) or timeout_seconds <= 0):
            raise WorkerClientError("INVALID_WORKER_HEARTBEAT_INTERVAL")
        return self._worker_receipt("/internal/workers/heartbeat", {
            "worker_id": self._worker_identity(worker_id), "session_id": self._session_id(session_id),
        }, "ACCEPTED", timeout_seconds=timeout_seconds)

    def unregister_worker(self, worker_id: str, session_id: str) -> dict:
        return self._worker_receipt("/internal/workers/unregister", {
            "worker_id": self._worker_identity(worker_id), "session_id": self._session_id(session_id),
        }, "UNREGISTERED")

    def callback(self, action: str, stage_id: str, payload: dict) -> dict:
        if action not in {"heartbeat", "checkpoint", "complete", "fail", "text-progress", "render-progress",
                          "topic-window-progress"}:
            raise WorkerClientError("INVALID_CALLBACK")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", stage_id):
            raise WorkerClientError("INVALID_STAGE_ID")
        return self._request("POST", f"/internal/stages/{stage_id}/{action}", json=payload)

    def prepare_export(self, stage_id: str, payload: dict) -> dict:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", stage_id):
            raise WorkerClientError("INVALID_STAGE_ID")
        # Only this operation waits for a Java-to-OSS file transfer; the
        # scoped worker/lease guards still apply throughout the request.
        result = self._request("POST", f"/internal/stages/{stage_id}/prepare-export",
                               request_ceiling=180.0, json=payload)
        if result.get("outcome") not in {"ACCEPTED", "ALREADY_APPLIED"}:
            raise WorkerClientError("INVALID_JAVA_RESPONSE", retryable=True)
        return result

    def reserve_call(self, payload: dict) -> dict:
        return self._request("POST", "/internal/model-calls/reserve", json=payload)

    def lookup_call(self, payload: dict) -> dict:
        return self._request("POST", "/internal/model-calls/lookup", json=payload)

    def lookup_asr_call(self, payload: dict) -> dict:
        return self._request("POST", "/internal/model-calls/asr-lookup", json=payload)

    def caption_proofread_turn(self, turn_id: str) -> dict:
        return self._request("GET", "/api/caption-proofread-turns/" + self._job_id(turn_id))

    def agent_turn(self, turn_id: str) -> dict:
        return self._request("GET", "/api/agent-turns/" + self._job_id(turn_id))

    def update_call(self, request_id: str, payload: dict) -> dict:
        if not re.fullmatch(r"[a-f0-9]{64}", request_id):
            raise WorkerClientError("INVALID_MODEL_REQUEST_ID")
        return self._request("POST", f"/internal/model-calls/{request_id}/update", json=payload)
