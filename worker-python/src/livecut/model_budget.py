"""Fence provider requests behind Java's persistent invocation reservation.

ASR and text clients inject this transport, and every HTTP request passes the
lease guard. A reserved call is marked DISPATCHING
before network I/O so an uncertain outcome cannot silently spend twice.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import TYPE_CHECKING
from urllib.parse import unquote

import httpx

from .asr import (
    ASR_SUBMISSION_REJECTION_STATUS,
    ASR_SUBMIT_PATH,
    _file_task_status,
    _task_id,
    file_asr_parameters,
)
from .asr_chunk_protocol import CHUNKED_ASR_PROTOCOL, CHUNKED_ASR_STRATEGY
from .clip_vision_provider import (
    VISUAL_ROUGH_CUT_PROTOCOLS,
    VISUAL_ROUGH_CUT_STAGE,
    configured_clip_vision,
)
from .text_circuit import LOOKUP_FOUND, ROUTED_IDENTITY, WIRE_DISPATCHED, WIRE_RESPONSE_READ
from .worker_client import WorkerClient, WorkerClientError

if TYPE_CHECKING:
    from .worker import StageContext


class ModelBudgetError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = False


class BudgetTransport(httpx.BaseTransport):
    def __init__(self, client: WorkerClient, context: StageContext, *,
                 inner: httpx.BaseTransport | None = None, clip_vision: bool = False) -> None:
        from .worker import _native_path

        self.client, self.context = client, context
        self.clip_vision = clip_vision
        if inner is None:
            from .text_resilience import DeadlineHTTPTransport

            inner = DeadlineHTTPTransport()
        self.inner = inner
        self._caption_reserved: int | None = None
        self._visual_reserved: int | None = None
        self._coverage_reserved: int | None = None
        self._asr_calls: dict[str, str] = {}
        self._settled_asr_calls: set[tuple[str, str]] = set()
        self._recovery_path = context.directory / "model-call-recovery.json"
        if _native_path(self._recovery_path).exists():
            try:
                recovery = json.loads(_native_path(self._recovery_path).read_text(encoding="utf-8"))
                if not isinstance(recovery, dict) or any(
                    not isinstance(key, str) or not isinstance(value, str)
                    for key, value in recovery.items()
                ):
                    raise ValueError
                self._asr_calls = recovery
            except (OSError, ValueError):
                raise ModelBudgetError("INVALID_MODEL_RECOVERY_STATE") from None

    def close(self) -> None:
        self.inner.close()

    def coverage_text_budget(self) -> int | None:
        """Read only the protocol-6 text owner; unavailable never opens new work."""
        lease = self.context.lease
        config, maximum = lease.config.get("agent_turn", {}), lease.config.get("max_text_calls")
        self.context.guard.check()
        try:
            if (lease.stage_type != "SEGMENT" or lease.required_worker_protocol != 6
                    or not isinstance(config, dict) or config.get("qa_policy") != "coverage_v1"
                    or config.get("visual_mode", "none") != "none" or config.get("kind", "VIDEO") != "VIDEO"
                    or type(maximum) is not int or not 1 <= maximum <= 24):
                return None
            try:
                turn = self.client.agent_turn(config.get("turn_id"))
            except WorkerClientError:
                return None
            if not isinstance(turn, dict) or not isinstance(turn.get("stage"), dict) or not isinstance(turn.get("budget"), dict):
                return None
            stage, budget = turn["stage"], turn["budget"]
            if (turn.get("id") != config.get("turn_id") or turn.get("session_id") != config.get("session_id")
                    or turn.get("job_id") != lease.job_id or turn.get("qa_policy") != "coverage_v1"
                    or turn.get("visual_mode", "none") != "none" or stage.get("id") != lease.stage_id
                    or stage.get("stage_type") != "SEGMENT"):
                return None
            if (turn.get("status") != "RUNNING" or stage.get("status") != "RUNNING"
                    or type(stage.get("attempt")) is not int or stage["attempt"] != lease.attempt):
                self.context.guard.lose()
                self.context.guard.check()
            reserved = budget.get("text_calls_reserved")
            if (type(budget.get("max_text_calls")) is not int or budget["max_text_calls"] != maximum
                    or type(reserved) is not int or not 0 <= reserved <= maximum
                    or self._coverage_reserved is not None and reserved < self._coverage_reserved):
                return None
            self._coverage_reserved = reserved
            return maximum - reserved
        finally:
            self.context.guard.check()

    def caption_text_budget(self) -> int | None:
        """Read the exact caption owner; an unavailable snapshot never opens tools."""
        lease = self.context.lease
        config = lease.config.get("agent_turn", {})
        maximum = lease.config.get("max_text_calls")
        self.context.guard.check()
        try:
            if (lease.stage_type != "CAPTION_PROOFREAD" or not isinstance(config, dict)
                    or config.get("kind") != "CAPTION" or type(maximum) is not int
                    or not 1 <= maximum <= 24):
                return None
            try:
                turn = self.client.caption_proofread_turn(config.get("turn_id"))
            except WorkerClientError:
                return None
            if not isinstance(turn, dict):
                return None
            stage, budget = turn.get("stage"), turn.get("budget")
            if (turn.get("id") != config.get("turn_id")
                    or turn.get("session_id") != config.get("session_id")
                    or turn.get("job_id") != lease.job_id or not isinstance(stage, dict)
                    or stage.get("id") != lease.stage_id
                    or stage.get("stage_type") != "CAPTION_PROOFREAD"):
                return None
            if (not isinstance(turn.get("status"), str) or not isinstance(stage.get("status"), str)
                    or type(stage.get("attempt")) is not int):
                return None
            if (turn["status"] != "RUNNING" or stage["status"] != "RUNNING"
                    or stage["attempt"] != lease.attempt):
                self.context.guard.lose()
                self.context.guard.check()
            if (not isinstance(budget, dict)
                    or type(budget.get("max_text_calls")) is not int
                    or budget["max_text_calls"] != maximum
                    or type(budget.get("text_calls_reserved")) is not int
                    or not 0 <= budget["text_calls_reserved"] <= maximum
                    or self._caption_reserved is not None
                    and budget["text_calls_reserved"] < self._caption_reserved):
                return None
            self._caption_reserved = budget["text_calls_reserved"]
            return maximum - self._caption_reserved
        finally:
            self.context.guard.check()

    def visual_text_budget(self) -> int | None:
        lease = self.context.lease
        config, maximum = lease.config.get("agent_turn", {}), lease.config.get("max_text_calls")
        self.context.guard.check()
        try:
            if (lease.stage_type not in {"AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE"} or not isinstance(config, dict)
                    or config.get("visual_mode") != "frames" or type(maximum) is not int or not 1 <= maximum <= 24):
                return None
            evidence = lease.stage_type == "AGENT_EVIDENCE"
            if (evidence and config.get("evidence_mode") != "structured"
                    or not evidence and "evidence_mode" in config):
                return None
            try:
                turn = self.client.agent_turn(config.get("turn_id"))
            except WorkerClientError:
                return None
            if not isinstance(turn, dict) or not isinstance(turn.get("stage"), dict) or not isinstance(turn.get("budget"), dict):
                return None
            stage, budget = turn["stage"], turn["budget"]
            if (turn.get("id") != config.get("turn_id") or turn.get("session_id") != config.get("session_id")
                    or turn.get("job_id") != lease.job_id or turn.get("visual_mode") != "frames"
                    or stage.get("id") != lease.stage_id or stage.get("stage_type") != lease.stage_type):
                return None
            if evidence and (turn.get("evidence_mode") != "structured"
                             or ("focus_timestamp_ms" in turn) != ("focus_timestamp_ms" in config)):
                return None
            if evidence and (("evidence_policy" in turn) != ("evidence_policy" in config)
                             or turn.get("evidence_policy") != config.get("evidence_policy")
                             or "evidence_policy" in config and not (
                                 config["evidence_policy"] == "speech_lookup_v1" and lease.required_worker_protocol == 2
                                 or config["evidence_policy"] == "screen_search_v1" and lease.required_worker_protocol == 4)):
                return None
            if evidence and config.get("evidence_policy") == "screen_search_v1":
                screen_context = config.get("screen_context")
                if (not isinstance(screen_context, dict) or not isinstance(screen_context.get("screen_source"), dict)
                        or not isinstance(turn.get("screen_source"), dict)
                        or json.dumps(turn["screen_source"], sort_keys=True, allow_nan=False) != json.dumps(screen_context["screen_source"], sort_keys=True, allow_nan=False)):
                    return None
            if (lease.stage_type == "AGENT_VISUAL_FOCUS" or evidence and "focus_timestamp_ms" in config) and (type(config.get("focus_timestamp_ms")) is not int
                    or type(turn.get("focus_timestamp_ms")) is not int
                    or turn["focus_timestamp_ms"] != config["focus_timestamp_ms"]):
                return None
            if (not isinstance(turn.get("status"), str) or not isinstance(stage.get("status"), str)
                    or type(stage.get("attempt")) is not int):
                return None
            if (turn.get("status") != "RUNNING" or stage.get("status") != "RUNNING"
                    or stage.get("attempt") != lease.attempt):
                self.context.guard.lose()
                self.context.guard.check()
            used = budget.get("text_calls_reserved")
            if (budget.get("max_text_calls") != maximum or type(budget.get("max_text_calls")) is not int
                    or type(used) is not int or not 0 <= used <= maximum
                    or self._visual_reserved is not None and used < self._visual_reserved):
                return None
            self._visual_reserved = used
            return maximum - used
        finally:
            self.context.guard.check()

    def _update(self, request_id: str, status: str, *, task_id: str | None = None,
                usage: dict | None = None, response_key: str | None = None,
                response_hash: str | None = None) -> dict:
        return self.client.update_call(request_id, {
            "stage_id": self.context.lease.stage_id, **self.context.lease.credentials,
            "status": status, "provider_task_id": task_id, "usage": usage or {},
            "response_key": response_key, "response_hash": response_hash,
        })

    def _replay(self, call: dict, request: httpx.Request) -> httpx.Response:
        from .worker import _read, sha256, shared_path

        key, digest = call.get("response_key"), call.get("response_hash")
        if not isinstance(key, str) or not isinstance(digest, str):
            raise ModelBudgetError("MODEL_CALL_REQUIRES_RECOVERY")
        path = shared_path(self.context.storage_root, key, must_exist=True)
        if sha256(path) != digest:
            raise ModelBudgetError("MODEL_RESPONSE_HASH_MISMATCH")
        wrapper = _read(path)
        status = wrapper.get("http_status")
        headers = wrapper.get("headers")
        if (type(status) is not int or not 100 <= status <= 599 or not isinstance(headers, dict)
                or any(key not in {"x-dashscope-partialresponse", "retry-after"} for key in headers)
                or "body" not in wrapper):
            raise ModelBudgetError("INVALID_MODEL_RESPONSE_RECORDING")
        if wrapper.get("body_is_json", True):
            return httpx.Response(status, json=wrapper["body"], headers=headers, request=request)
        if not isinstance(wrapper["body"], str):
            raise ModelBudgetError("INVALID_MODEL_RESPONSE_RECORDING")
        return httpx.Response(status, text=wrapper["body"], headers=headers, request=request)

    def _record(self, request_id: str, response: httpx.Response) -> tuple[str, str]:
        from .worker import _native_path, _write, sha256

        wrapper = self._response_wrapper(response)
        directory = self.context.directory / "provider-responses"
        path = directory / (request_id + ".json")
        if _native_path(path).exists():
            raise ModelBudgetError("MODEL_RESPONSE_ALREADY_EXISTS")
        _write(path, wrapper)
        return path.relative_to(self.context.storage_root).as_posix(), sha256(path)

    @staticmethod
    def _response_wrapper(response: httpx.Response) -> dict:
        try:
            body, is_json = response.json(), True
        except ValueError:
            body, is_json = response.text, False
        wrapper = {"http_status": response.status_code, "body": body,
                   "body_is_json": is_json, "headers": {}}
        if "x-dashscope-partialresponse" in response.headers:
            wrapper["headers"]["x-dashscope-partialresponse"] = response.headers["x-dashscope-partialresponse"]
        retry_after = response.headers.get("retry-after", "")
        if retry_after.isascii() and retry_after.isdigit() and len(retry_after) <= 6:
            wrapper["headers"]["retry-after"] = str(min(30, int(retry_after)))
        return wrapper

    @staticmethod
    def _accepted_provider_response(response: httpx.Response, body: object) -> bool:
        return (response.is_success and isinstance(body, dict) and not body.get("code") and not body.get("error")
                and response.headers.get("x-dashscope-partialresponse", "").lower() != "true")

    def _emergency_response(self, request_id: str, kind: str, response: httpx.Response) -> None:
        from .worker import _write

        wrapper = self._response_wrapper(response)
        body = wrapper["body"]
        task_id = _task_id(body) if kind == "ASR" and self._accepted_provider_response(response, body) else None
        # Best-effort paths are intentionally short. A known task ID is also
        # settled independently to Java, even if local disk remains unavailable.
        try:
            _write(self.context.directory / "provider-response-emergency.json", {
                "request_id": request_id, "kind": kind, "response": wrapper,
                "recovery_reason": "PRIMARY_RESPONSE_PERSISTENCE_FAILED",
            })
        except OSError:
            pass
        try:
            if task_id:
                self._update(request_id, "SUBMITTED", task_id=task_id)
            else:
                self._update(request_id, "UNKNOWN_OUTCOME")
        except WorkerClientError:
            pass

    def _preflight_recording(self, request_id: str) -> None:
        from .worker import _native_path, _write

        target = self.context.directory / "provider-responses" / (request_id + ".json")
        if _native_path(target).exists():
            raise ModelBudgetError("MODEL_RESPONSE_ALREADY_EXISTS")
        probe = target.with_suffix(".write-probe")
        try:
            _write(probe, {"writability_probe": True})
        except OSError:
            raise ModelBudgetError("MODEL_RESPONSE_STORAGE_UNAVAILABLE") from None
        finally:
            _native_path(probe).unlink(missing_ok=True)

    def _remember_asr(self, task_id: str, request_id: str) -> None:
        from .worker import _write

        self._asr_calls[task_id] = request_id
        _write(self._recovery_path, self._asr_calls)

    def _asr_identity(self, url: httpx.URL, model: str, parameters: object) -> dict:
        # Temporary upload URLs are deliberately excluded. Keep the existing
        # billable identity so an attempt can recover receipts from old builds.
        identity = {"kind": "ASR", "source_hash": self.context.lease.source_hash,
                    "audio_sha256": self.context.provider_input_hash,
                    "stage_input_hash": self.context.lease.input_hash,
                    "endpoint": {"scheme": url.scheme, "host": url.host, "port": url.port, "path": url.path},
                    "model": model, "parameters": parameters}
        if self.context.lease.required_worker_protocol == CHUNKED_ASR_PROTOCOL:
            if self.context.asr_chunk is None:
                raise ModelBudgetError("INVALID_ASR_CHUNK_IDENTITY")
            index, start_frame, end_frame, _ = self.context.asr_chunk
            identity["chunk"] = [CHUNKED_ASR_STRATEGY, index, start_frame, end_frame]
        return identity

    def _reservation_payload(self, kind: str, model: str, identity: dict) -> dict:
        serialized = json.dumps(identity, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":"), allow_nan=False).encode()
        input_hash = hashlib.sha256(serialized).hexdigest()
        operation_key = ("clip-vision" if self.clip_vision else kind.lower()) + "-" + input_hash
        stage = self.context.lease
        if kind == "ASR" and stage.required_worker_protocol == CHUNKED_ASR_PROTOCOL:
            index, _, _, round_number = self.context.asr_chunk
            operation_key = f"asr-chunk-{index}-{round_number}-{input_hash}"
        request_id = hashlib.sha256((stage.stage_id + ":" + operation_key).encode()).hexdigest()
        return {"stage_id": stage.stage_id, **stage.credentials, "request_id": request_id,
                "input_hash": input_hash, "operation_key": operation_key, "model_id": model, "kind": kind}

    def recover_asr_task(self, endpoint: str, model: str) -> str | None:
        """Resolve an exact prior ASR submit before contacting upload storage."""
        self.context.guard.check()
        stage = self.context.lease
        if stage.stage_type != "ASR" or self.clip_vision:
            raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
        identity = self._asr_identity(httpx.URL(endpoint + ASR_SUBMIT_PATH), model, file_asr_parameters())
        payload = self._reservation_payload("ASR", model, identity)
        try:
            result = self.client.lookup_asr_call(payload)
        except WorkerClientError as error:
            if stage.required_worker_protocol != CHUNKED_ASR_PROTOCOL and error.status_code == 404 and error.code == "RESOURCE_NOT_FOUND":
                # This dedicated route is absent on pre-upgrade Java. Keep
                # its existing reserve/replay guard and do not weaken dispatch.
                self.context.guard.check()
                return None
            raise
        self.context.guard.check()
        status = self._read_asr_lookup(result, payload)
        if status is None:
            if stage.required_worker_protocol == CHUNKED_ASR_PROTOCOL:
                # Bind budget and any explicit replacement authorization before
                # sending audio. Dispatch still requires the separate grant.
                reservation = self.client.reserve_call(payload)
                self.context.guard.check()
                call = reservation.get("call") if isinstance(reservation, dict) else None
                if (not isinstance(call, dict) or reservation.get("outcome") not in {"RESERVED", "EXISTING"}
                        or call.get("status") != "RESERVED" or call.get("provider_task_id") is not None
                        or any(call.get(key) != payload[key] for key in
                               ("stage_id", "request_id", "operation_key", "input_hash", "model_id", "kind"))):
                    raise ModelBudgetError("INVALID_BUDGET_RESPONSE")
            return None
        return status

    def _read_asr_lookup(self, result: object, payload: dict) -> str | None:
        if not isinstance(result, dict) or set(result) != {"outcome", "call"}:
            raise ModelBudgetError("INVALID_BUDGET_RESPONSE")
        if result["outcome"] == "NOT_FOUND" and result["call"] is None:
            return None
        call = result["call"]
        if (result["outcome"] != "EXISTING" or not isinstance(call, dict)
                or any(call.get(key) != payload[key] for key in
                       ("stage_id", "request_id", "operation_key", "input_hash", "model_id", "kind"))):
            raise ModelBudgetError("INVALID_BUDGET_RESPONSE")
        status, task_id = call.get("status"), call.get("provider_task_id")
        valid_task_id = isinstance(task_id, str) and bool(re.fullmatch(r"[A-Za-z0-9_-]{1,256}", task_id))
        if status == "RESERVED" and task_id is None:
            return None
        if status == "FAILED":
            if task_id is None:
                raise ModelBudgetError("ASR_SUBMISSION_REJECTED")
            if valid_task_id:
                # This code is emitted only from an exact durable FAIL record.
                code = "ASR_CHUNK_TASK_FAILED" if self.context.lease.required_worker_protocol == CHUNKED_ASR_PROTOCOL else "TASK_FAILED"
                raise ModelBudgetError(code)
            raise ModelBudgetError("INVALID_BUDGET_RESPONSE")
        if status in ("SUBMITTED", "SUCCEEDED", "UNKNOWN_OUTCOME") and valid_task_id:
            if status == "SUCCEEDED":
                self._settled_asr_calls.add((task_id, payload["request_id"]))
            self._remember_asr(task_id, payload["request_id"])
            return task_id
        raise ModelBudgetError("MODEL_CALL_REQUIRES_RECOVERY")

    def _query(self, request: httpx.Request) -> httpx.Response:
        response = self.inner.handle_request(request)
        task_id = unquote(request.url.path.rsplit("/", 1)[-1])
        request_id = self._asr_calls.get(task_id)
        if request_id and response.is_success:
            response.read()
            try:
                raw = response.json()
            except ValueError:
                return response
            output = raw.get("output") if isinstance(raw, dict) else None
            if not isinstance(output, dict) or output.get("task_id") != task_id:
                return response
            status = _file_task_status(output)
            if status in {"FAILED", "CANCELED", "SUBTASK_FAILED"}:
                # Older Workers could record parent success with a failed file.
                # Preserve a verified terminal receipt and let the adapter report the file error.
                if (task_id, request_id) in self._settled_asr_calls:
                    return response
                status = "FAILED"
            if status in {"SUCCEEDED", "FAILED"}:
                usage = raw.get("usage")
                if isinstance(usage, dict):
                    usage = {key: value for key, value in usage.items()
                             if type(value) is int and value >= 0}
                self._update(request_id, status, task_id=task_id, usage=usage if isinstance(usage, dict) else None)
        return response

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        request.extensions[WIRE_DISPATCHED] = False
        request.extensions[WIRE_RESPONSE_READ] = False
        request.extensions[LOOKUP_FOUND] = False
        self.context.guard.check()
        if self.context.lease.stage_type == "EXPORT_CLIP" or getattr(self.context.lease, "required_worker_protocol", None) == 3:
            raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
        path = request.url.path.rstrip("/")
        visual_cut = self.context.lease.stage_type == VISUAL_ROUGH_CUT_STAGE
        if self.clip_vision and (not visual_cut or self.context.lease.required_worker_protocol not in VISUAL_ROUGH_CUT_PROTOCOLS
                                 or request.method != "POST" or not path.endswith("/chat/completions")):
            raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
        if self.context.lease.stage_type in {"AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE"} and (request.method != "POST" or not path.endswith("/chat/completions")):
            raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
        kind = None
        if request.method == "POST" and path.endswith(ASR_SUBMIT_PATH):
            kind = "ASR"
        elif request.method == "POST" and path.endswith(("/services/aigc/text-generation/generation", "/chat/completions")):
            kind = "TEXT"
        if kind is None:
            if visual_cut:
                raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
            if request.method == "POST" and "/tasks/" in path:
                return self._query(request)
            return self.inner.handle_request(request)
        allowed = {"ASR": {"ASR"}, "TEXT": {"SEGMENT", "CAPTION_PROOFREAD", "ANCHOR_CLIP", "AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE", VISUAL_ROUGH_CUT_STAGE}}
        if self.context.lease.stage_type not in allowed[kind]:
            raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
        try:
            wire = request.read()
            if self.clip_vision and len(wire) > 6 * 1024 * 1024:
                raise ValueError
            body = json.loads(wire)
            model = body["model"]
            if not isinstance(model, str) or not model:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ModelBudgetError("INVALID_PROVIDER_REQUEST") from None
        if visual_cut:
            self._check_clip_content(request, model, body)
        endpoint = {"scheme": request.url.scheme, "host": request.url.host,
                    "port": request.url.port, "path": request.url.path}
        if kind == "ASR":
            identity = self._asr_identity(request.url, model, body.get("parameters", {}))
        else:
            identity = {"endpoint": endpoint, "body": body}
        recovery = request.extensions.get("livecut_text_retry")
        routed = request.extensions.get(ROUTED_IDENTITY, False)
        if type(routed) is not bool or routed and (kind != "TEXT" or recovery is None):
            raise ModelBudgetError("INVALID_TEXT_RETRY_STATE")
        if recovery is not None:
            if (kind != "TEXT" or not isinstance(recovery, dict)
                    or set(recovery) != {"slot", "logical_hash", "policy_hash"}
                    or type(recovery["slot"]) is not int or not 0 <= recovery["slot"] <= 2
                    or any(not isinstance(recovery[field], str)
                           or len(recovery[field]) != 64
                           or any(c not in "0123456789abcdef" for c in recovery[field])
                           for field in ("logical_hash", "policy_hash"))):
                raise ModelBudgetError("INVALID_TEXT_RETRY_STATE")
            # Ordinal zero retains the historic identity, so an already paid
            # success remains reusable when recovery is enabled for old work.
            if recovery["slot"] or routed:
                identity["recovery"] = recovery
        payload = self._reservation_payload(kind, model, identity)
        request_id, input_hash = payload["request_id"], payload["input_hash"]
        replay_only = request.extensions.get("livecut_text_replay_only", False)
        if replay_only:
            if kind != "TEXT" or recovery is None or replay_only is not True:
                raise ModelBudgetError("INVALID_TEXT_RETRY_STATE")
            reservation = self.client.lookup_call(payload)
            if reservation.get("outcome") == "NOT_FOUND":
                raise ModelBudgetError("TEXT_RECOVERY_NOT_RECORDED")
        else:
            reservation = self.client.reserve_call(payload)
        call = reservation.get("call", {})
        if (not isinstance(call, dict) or call.get("input_hash") != input_hash
                or call.get("request_id") != request_id):
            raise ModelBudgetError("INVALID_BUDGET_RESPONSE")
        if replay_only:
            request.extensions[LOOKUP_FOUND] = True
        status = call.get("status")
        if status == "SUCCEEDED" or (kind == "ASR" and status in {"SUBMITTED", "UNKNOWN_OUTCOME"}
                                      and call.get("provider_task_id")):
            response = self._replay(call, request)
            task_id = call.get("provider_task_id")
            if kind == "ASR" and isinstance(task_id, str) and task_id:
                self._remember_asr(task_id, request_id)
            return response
        if kind == "TEXT" and recovery is not None:
            if status in {"FAILED", "UNKNOWN_OUTCOME"} and call.get("response_key"):
                return self._replay(call, request)
            if status in {"DISPATCHING", "UNKNOWN_OUTCOME"}:
                # A new ordinal may be reserved under the explicit bounded
                # recovery policy, but this original dispatch is never resent.
                raise ModelBudgetError("TEXT_PREVIOUS_OUTCOME_UNKNOWN")
            if replay_only:
                raise ModelBudgetError("TEXT_RECOVERY_NOT_RECORDED")
        if status != "RESERVED":
            raise ModelBudgetError("MODEL_CALL_REQUIRES_RECOVERY")
        self._preflight_recording(request_id)
        self.context.guard.check()
        dispatch = self._update(request_id, "DISPATCHING")
        if dispatch.get("outcome") != "UPDATED" or dispatch.get("call", {}).get("status") != "DISPATCHING":
            raise ModelBudgetError("MODEL_DISPATCH_NOT_GRANTED")
        self.context.guard.check()
        response = None
        try:
            request.extensions[WIRE_DISPATCHED] = True
            response = self.inner.handle_request(request)
            response.read()
            request.extensions[WIRE_RESPONSE_READ] = True
        except Exception:
            if response is not None:
                response.close()
            try:
                self._update(request_id, "UNKNOWN_OUTCOME")
            except WorkerClientError:
                pass
            raise
        try:
            response_key, response_hash = self._record(request_id, response)
        except OSError:
            try:
                self._emergency_response(request_id, kind, response)
            finally:
                response.close()
            raise ModelBudgetError("MODEL_RESPONSE_PERSISTENCE_FAILED") from None
        except Exception:
            response.close()
            raise
        try:
            raw = response.json()
        except ValueError:
            raw = {}
        if not isinstance(raw, dict):
            raw = {}
        accepted = self._accepted_provider_response(response, raw)
        if kind == "ASR":
            task_id = _task_id(raw) if accepted else None
        else:
            output = raw.get("output")
            task_id = output.get("task_id") if isinstance(output, dict) else None
        usage = raw.get("usage", {})
        if not isinstance(usage, dict):
            usage = {}
        usage = {key: value for key, value in usage.items()
                 if isinstance(key, str) and type(value) is int and value >= 0}
        if accepted:
            status = "SUBMITTED" if kind == "ASR" and task_id else (
                "SUCCEEDED" if kind == "TEXT" and raw else "UNKNOWN_OUTCOME")
        elif (response.status_code in ASR_SUBMISSION_REJECTION_STATUS if kind == "ASR"
              else 400 <= response.status_code < 500):
            status = "FAILED"
        else:
            status = "UNKNOWN_OUTCOME"
        try:
            self._update(request_id, status, task_id=task_id, usage=usage,
                         response_key=response_key, response_hash=response_hash)
            if kind == "ASR" and status == "SUBMITTED" and isinstance(task_id, str):
                self._remember_asr(task_id, request_id)
        except Exception:
            response.close()
            raise
        return response

    def _check_clip_content(self, request: httpx.Request, model: str, body: dict) -> None:
        messages = body.get("messages", body.get("input", {}).get("messages") if isinstance(body.get("input"), dict) else None)
        if not isinstance(messages, list):
            raise ModelBudgetError("INVALID_PROVIDER_REQUEST")
        images = []
        for message in messages:
            content = message.get("content") if isinstance(message, dict) else None
            if isinstance(content, str):
                continue
            if not isinstance(content, list) or not self.clip_vision:
                raise ModelBudgetError("MODEL_OPERATION_NOT_ALLOWED")
            for part in content:
                if not isinstance(part, dict):
                    raise ModelBudgetError("INVALID_PROVIDER_REQUEST")
                if part.get("type") == "text" and isinstance(part.get("text"), str):
                    continue
                url = part.get("image_url")
                if (part.get("type") != "image_url" or not isinstance(url, dict) or not isinstance(url.get("url"), str)
                        or not url["url"].startswith("data:image/jpeg;base64,")):
                    raise ModelBudgetError("INVALID_PROVIDER_REQUEST")
                images.append(url["url"])
        if not self.clip_vision:
            return
        profile = configured_clip_vision()
        scope = self.context.lease.config.get("clip_request", {})
        if (profile is None or model != profile[0] or model != scope.get("visual_model_id")
                or str(request.url) != profile[1] or request.headers.get("Authorization") != "Bearer " + profile[2]
                or not 2 <= len(images) <= 4
                or "livecut_text_retry" in request.extensions):
            raise ModelBudgetError("INVALID_CLIP_VISION_REQUEST")


def transport_factory(client: WorkerClient):
    """Build a per-stage transport; operation labels never bypass path gating."""
    def create(context: StageContext, operation: str) -> httpx.BaseTransport:
        if operation not in {"asr", "text", "clip-vision"}:
            raise ModelBudgetError("UNSUPPORTED_PROVIDER_OPERATION")
        budget = BudgetTransport(client, context, clip_vision=operation == "clip-vision")
        if operation == "text":
            from .text_resilience import ResilientTextTransport

            def progress(value):
                client.callback("text-progress", context.lease.stage_id,
                                {**context.lease.credentials, "progress": value})

            return ResilientTextTransport(budget, context, progress=progress)
        return budget
    return create
