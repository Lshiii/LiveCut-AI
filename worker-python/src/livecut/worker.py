"""Single-slot computing Worker. Java alone changes business stage state.

The local journal records uncertain claims and pending callbacks. A lost
completion response replays the same callback without rerunning computation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Callable, Iterator, Protocol
from uuid import uuid4

import httpx

from .asr import ASRError, transcribe_file
from .asr_chunk_protocol import CHUNKED_ASR_PROTOCOL, chunked_asr_claim_matches
from .clip_rough_cut_protocol import (
    MAX_WORKER_PROTOCOL,
    ROUGH_CUT_BRIDGE_PROTOCOL,
    ROUGH_CUT_CHAPTER_PROTOCOLS,
    ROUGH_CUT_CONTEXT_PROTOCOL,
    ROUGH_CUT_CONTIGUOUS_PROTOCOL,
    ROUGH_CUT_CONTIGUOUS_PROTOCOLS,
    ROUGH_CUT_DURATION_PHRASES_PROTOCOL,
    ROUGH_CUT_DURATION_PHRASES_PROTOCOLS,
    ROUGH_CUT_DURATION_PROTOCOL,
    ROUGH_CUT_DURATION_PROTOCOLS,
    ROUGH_CUT_EXCLUSIONS_PROTOCOL,
    ROUGH_CUT_EXCLUSIONS_PROTOCOLS,
    ROUGH_CUT_OPENING_PROTOCOL,
    ROUGH_CUT_OPENING_PROTOCOLS,
    ROUGH_CUT_OPTIONS_PROTOCOL,
    ROUGH_CUT_OPTIONS_PROTOCOLS,
    ROUGH_CUT_PROTOCOL,
    ROUGH_CUT_PROTOCOLS,
    ROUGH_CUT_REPAIR_PROTOCOL,
    ROUGH_CUT_REPAIR_PROTOCOLS,
    ROUGH_CUT_SHARED_PROTOCOL,
    ROUGH_CUT_SHARED_PROTOCOLS,
    ROUGH_CUT_SOURCE_TRIM_PROTOCOL,
)
from .clip_vision_provider import (
    VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL,
    VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL,
    VISUAL_ROUGH_CUT_FOCUS_PROTOCOL,
    VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL,
    VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL,
    VISUAL_ROUGH_CUT_POLICY,
    VISUAL_ROUGH_CUT_PROTOCOL,
    VISUAL_ROUGH_CUT_PROTOCOLS,
    VISUAL_ROUGH_CUT_SCREEN_PROTOCOL,
    VISUAL_ROUGH_CUT_STAGE,
    configured_clip_vision,
)
from .contracts import validate_analysis_result
from .kafka_wakeup import KafkaWakeup
from .local_whisper_protocol import (
    LOCAL_WHISPER_CHECKPOINT_PROTOCOL,
    LOCAL_WHISPER_PROTOCOL,
    LOCAL_WHISPER_PROTOCOLS,
    local_whisper_claim_matches,
)
from .media import _require_aligned_timeline, extract_audio, probe_media
from .ocr import ocr_model_id
from .ocr_cache import cached_observe_video_ocr
from .segmentation import LOCAL_TEXT_STYLE, discover_products
from .srt_transcript import (
    SILENT_SRT_PROTOCOL,
    UPLOADED_SRT_CUES,
    UPLOADED_SRT_PROTOCOL,
    srt_claim_matches,
    validate_srt_rows,
)
from .topic_contracts import validate_topic_result
from .topics import discover_topics
from .worker_client import WorkerClient, WorkerClientError

STAGES = ("MEDIA", "ASR", "SEGMENT", "CAPTION_PROOFREAD", "ANCHOR_CLIP", "AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE", "TIMELINE", "EXPORT_CLIP", VISUAL_ROUGH_CUT_STAGE)
VISUAL_STAGES = {"AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "AGENT_EVIDENCE"}


class WorkerError(Exception):
    def __init__(self, code: str, *, retryable: bool = False) -> None:
        super().__init__(code)
        self.code, self.retryable = code, retryable


class _FencedCallbackError(WorkerClientError):
    """A pending callback was durably archived after an explicit fence."""

    def __init__(self) -> None:
        super().__init__("STALE_ATTEMPT")


def _json_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       allow_nan=False, default=str) + "\n").encode()


def _native_path(path: Path) -> Path:
    """Use Win32 extended paths for filesystem I/O, never for storage keys."""
    if os.name != "nt":
        return path
    absolute = os.path.abspath(path)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def _write(path: Path, value: object, *, guard: Callable[[], None] | None = None) -> None:
    if guard is not None:
        guard()
    target = _native_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=target.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(_json_bytes(value))
            handle.flush()
            os.fsync(handle.fileno())
        if guard is not None:
            guard()
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _read(path: Path) -> dict:
    try:
        value = json.loads(_native_path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise WorkerError("INVALID_WORKER_JOURNAL") from None
    if not isinstance(value, dict):
        raise WorkerError("INVALID_WORKER_JOURNAL")
    return value


def sha256(path: Path, *, guard: Callable[[], None] | None = None) -> str:
    digest = hashlib.sha256()
    with _native_path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            if guard is not None:
                guard()
            digest.update(block)
    if guard is not None:
        guard()
    return digest.hexdigest()


def shared_path(root: Path, key: str, *, must_exist: bool = False) -> Path:
    """Confine POSIX storage keys, including symlink targets, to one shared root."""
    if (not isinstance(key, str) or not key or "\\" in key or ":" in key
            or "\x00" in key or key.startswith("/") or "//" in key
            or any(part in {"", ".", ".."} for part in key.split("/"))):
        raise WorkerError("UNSAFE_STORAGE_KEY")
    base = root.resolve()
    target = (base / PurePosixPath(key)).resolve()
    if not target.is_relative_to(base):
        raise WorkerError("UNSAFE_STORAGE_KEY")
    if must_exist and not _native_path(target).is_file():
        raise WorkerError("MISSING_ARTIFACT")
    return target


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value):
        raise WorkerError("INVALID_CLAIM")
    return value


def _timestamp(value: object) -> float:
    if not isinstance(value, str):
        raise WorkerError("INVALID_CLAIM")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.timestamp()
    except (ValueError, OverflowError):
        raise WorkerError("INVALID_CLAIM") from None


@dataclass(frozen=True)
class Lease:
    job_id: str
    video_id: str
    generation: int
    stage_id: str
    stage_type: str
    attempt: int
    run_token: str
    lease_until: str
    hard_deadline_at: str
    source_key: str
    source_hash: str
    config: dict
    artifacts: list[dict]
    input_hash: str | None = None
    required_worker_protocol: int | None = None
    checkpoint_key: str | None = None
    checkpoint_hash: str | None = None

    @classmethod
    def parse(cls, value: dict, *, validate_export: bool = True) -> Lease:
        if value.get("outcome") not in {"CLAIMED", "ALREADY_CLAIMED"}:
            raise WorkerError("INVALID_CLAIM")
        for field in ("job_id", "video_id", "stage_id", "run_token"):
            _identifier(value.get(field))
        if (value.get("stage_type") not in STAGES or type(value.get("attempt")) is not int
                or value["attempt"] <= 0 or not isinstance(value.get("source_key"), str)
                or type(value.get("generation")) is not int or value["generation"] <= 0
                or not isinstance(value.get("source_hash"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", value["source_hash"])
                or not isinstance(value.get("config"), dict)
                or not isinstance(value.get("artifacts"), list)):
            raise WorkerError("INVALID_CLAIM")
        _timestamp(value.get("lease_until"))
        _timestamp(value.get("hard_deadline_at"))
        if value.get("input_hash") is not None:
            if not isinstance(value["input_hash"], str) or not re.fullmatch(r"[a-f0-9]{64}", value["input_hash"]):
                raise WorkerError("INVALID_CLAIM")
        protocol = value.get("required_worker_protocol", 1)
        turn = value["config"].get("agent_turn", {})
        policy = turn.get("evidence_policy") if isinstance(turn, dict) else None
        replay = isinstance(turn, dict) and "cache_replay" in turn
        clip = value["config"].get("clip_request", {})
        anchor_source = clip.get("answer_source", {}) if isinstance(clip, dict) else {}
        has_output_policy = isinstance(clip, dict) and "output_policy" in clip
        output_policy = clip.get("output_policy") if isinstance(clip, dict) else None
        rough_cut = output_policy == "whole_video_rough_cut_v1"
        visual_cut = output_policy == VISUAL_ROUGH_CUT_POLICY
        has_review = isinstance(clip, dict) and ("review_mode" in clip or "review_model_id" in clip)
        anchor_v2 = isinstance(anchor_source, dict) and anchor_source.get("schema_version") == "1.1"
        qa_policy = turn.get("qa_policy") if isinstance(turn, dict) else None
        paper = isinstance(turn, dict) and turn.get("kind") == "PAPER_CUT"
        if (type(protocol) is not int or not 1 <= protocol <= MAX_WORKER_PROTOCOL
                or "required_worker_protocol" in value and protocol == 1
                or not chunked_asr_claim_matches(value["config"], value["stage_type"], protocol)
                or not local_whisper_claim_matches(value["config"], value["stage_type"], protocol)
                or protocol == LOCAL_WHISPER_PROTOCOL and (value.get("checkpoint_key") is not None or value.get("checkpoint_hash") is not None)
                or protocol == LOCAL_WHISPER_CHECKPOINT_PROTOCOL and (not isinstance(value.get("input_hash"), str)
                      or not re.fullmatch(r"[a-f0-9]{64}", value["input_hash"]))
                or not srt_claim_matches(value["config"], value["stage_type"], protocol)
                or has_output_policy and output_policy not in ("single_montage_v1", "whole_video_rough_cut_v1", VISUAL_ROUGH_CUT_POLICY)
                or protocol == 7 and output_policy != "single_montage_v1"
                or output_policy == "single_montage_v1" and protocol not in {7, 9}
                or rough_cut != (protocol in ROUGH_CUT_PROTOCOLS)
                or visual_cut != (protocol in VISUAL_ROUGH_CUT_PROTOCOLS) or visual_cut != (value["stage_type"] == VISUAL_ROUGH_CUT_STAGE)
                or isinstance(clip, dict) and ("visual_model_id" in clip) != visual_cut
                or isinstance(clip, dict) and ("screen_context" in clip) != (protocol == VISUAL_ROUGH_CUT_SCREEN_PROTOCOL)
                or protocol == VISUAL_ROUGH_CUT_SCREEN_PROTOCOL and not isinstance(clip.get("screen_context"), dict)
                or visual_cut and (not isinstance(clip.get("visual_model_id"), str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", clip["visual_model_id"])
                    or "answer_source" in clip or "agent_turn" in value["config"])
                or isinstance(clip, dict) and ("topic_hints" in clip) != (rough_cut or visual_cut)
                or (rough_cut or visual_cut) and (not isinstance(clip.get("topic_hints"), list)
                    or len(clip["topic_hints"]) > 48 or type(clip.get("max_text_calls")) is not int
                    or not (3 if visual_cut else 2) <= clip["max_text_calls"] <= 24 or "component_candidates_enabled" in clip)
                or has_review != (protocol == 9)
                or has_review and (clip.get("review_mode") != "independent_v1"
                    or not isinstance(clip.get("review_model_id"), str)
                    or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}", clip["review_model_id"])
                    or not isinstance(clip.get("text_model_id"), str)
                    or clip["review_model_id"].casefold() == clip["text_model_id"].casefold()
                    or type(clip.get("max_text_calls")) is not int or not 3 <= clip["max_text_calls"] <= 24
                    or "answer_source" in clip or "agent_turn" in value["config"] or value["stage_type"] != "SEGMENT")
                or paper != (protocol == 8)
                or paper and (value["stage_type"] != "SEGMENT" or not isinstance(turn.get("paper_context"), dict)
                              or "clip_request" in value["config"])
                or protocol in {7, *ROUGH_CUT_PROTOCOLS} and (value["stage_type"] != "SEGMENT" or "answer_source" in clip
                                      or "agent_turn" in value["config"])
                or protocol == 5 and (value["stage_type"] != "ANCHOR_CLIP" or not anchor_v2)
                or anchor_v2 and protocol != 5
                or protocol == 6 and (value["stage_type"] != "SEGMENT" or qa_policy != "coverage_v1"
                                     or turn.get("visual_mode", "none") != "none")
                or qa_policy is not None and qa_policy != "none" and (qa_policy != "coverage_v1" or protocol != 6)
                or protocol == 2 and (value["stage_type"] != "AGENT_EVIDENCE" or policy != "speech_lookup_v1")
                or protocol == 3 and (value["stage_type"] != "AGENT_EVIDENCE" or policy != "speech_lookup_v1" or not replay
                                     or type(value["config"].get("max_text_calls")) is not int or value["config"]["max_text_calls"] != 0)
                or protocol == 4 and (value["stage_type"] != "AGENT_EVIDENCE" or policy != "screen_search_v1" or not isinstance(turn.get("screen_context"), dict))
                or replay and protocol != 3 or policy == "speech_lookup_v1" and protocol not in {2, 3}
                or policy == "screen_search_v1" and protocol != 4
                or policy is not None and policy not in {"speech_lookup_v1", "screen_search_v1"}):
            raise WorkerError("INVALID_WORKER_PROTOCOL")
        lease = cls(**{field: value[field] for field in cls.__dataclass_fields__ if field in value})
        if validate_export and lease.stage_type == "EXPORT_CLIP":
            from .worker_export import ExportSpec

            ExportSpec.from_lease(lease)
        return lease

    @property
    def attempt_key(self) -> str:
        return (f"jobs/{self.job_id}/stages/{self.stage_id}/attempts/"
                f"{self.attempt}/{self.run_token}")

    @property
    def credentials(self) -> dict:
        return {"attempt": self.attempt, "run_token": self.run_token}


class LeaseGuard:
    def __init__(self, lease: Lease, stop: threading.Event,
                 *, now: Callable[[], float] = time.time,
                 presence_check: Callable[[], None] | None = None) -> None:
        self._now, self._stop = now, stop
        self._lease_until = _timestamp(lease.lease_until)
        self._deadline = _timestamp(lease.hard_deadline_at)
        self._lost = threading.Event()
        self._lock = threading.Lock()
        self._presence_check = presence_check

    def check(self) -> None:
        if self._stop.is_set():
            raise WorkerError("WORKER_STOPPED")
        if self._presence_check is not None:
            self._presence_check()
        if self._lost.is_set():
            raise WorkerError("LEASE_LOST")
        with self._lock:
            now = self._now()
            if now >= self._deadline:
                raise WorkerError("HARD_DEADLINE_EXCEEDED")
            if now >= self._lease_until:
                raise WorkerError("LEASE_LOST")

    def remaining_seconds(self) -> float:
        self.check()
        with self._lock:
            return max(0.001, self._deadline - self._now())

    def renew(self, response: dict) -> None:
        try:
            stage = response["stage"]
            until = _timestamp(stage["lease_until"])
            deadline = _timestamp(stage["hard_deadline_at"])
            with self._lock:
                if deadline != self._deadline or until > deadline:
                    raise WorkerError("INVALID_HEARTBEAT")
                self._lease_until = until
        except (KeyError, TypeError, WorkerError):
            self.lose()
            raise WorkerError("INVALID_HEARTBEAT") from None

    def lose(self) -> None:
        self._lost.set()


@dataclass
class StageContext:
    lease: Lease
    storage_root: Path
    directory: Path
    guard: LeaseGuard
    provider_input_hash: str | None = None
    render_progress: Callable[[dict], None] | None = None
    source_client: WorkerClient | None = None
    publish_checkpoint: Callable[[Path], None] | None = None
    asr_chunk: tuple[int, int, int, int] | None = None
    topic_window_progress: Callable[[int, int], None] | None = None

    def source_path(self, *, verify: bool = True) -> Path:
        lease, guard = self.lease, self.guard.check
        if self.source_client is None:
            path = shared_path(self.storage_root, lease.source_key, must_exist=True)
        else:
            path = shared_path(self.storage_root, lease.source_key)
            if not _native_path(path).is_file():
                self._refill_source(path)
                return path
        if verify and sha256(path, guard=guard) != lease.source_hash:
            raise WorkerError("SOURCE_HASH_MISMATCH")
        return path

    def _refill_source(self, path: Path) -> None:
        guard = self.guard.check
        guard()
        target = _native_path(path)
        temporary: Path | None = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with self.source_client.source_bytes(self.lease.video_id, guard=guard) as (length, blocks):
                digest, size = hashlib.sha256(), 0
                with tempfile.NamedTemporaryFile("wb", dir=target.parent, prefix=".source-", delete=False) as out:
                    temporary = Path(out.name)
                    for block in blocks:
                        guard()
                        size += len(block)
                        if size > length:
                            raise WorkerError("INVALID_SOURCE_DOWNLOAD")
                        out.write(block)
                        digest.update(block)
                    if size != length or digest.hexdigest() != self.lease.source_hash:
                        raise WorkerError("SOURCE_HASH_MISMATCH")
                    out.flush()
                    os.fsync(out.fileno())
            guard()
            try:
                os.link(temporary, target)
            except FileExistsError:
                # Another executor may have refilled the same immutable source.
                if sha256(path, guard=guard) != self.lease.source_hash:
                    raise WorkerError("SOURCE_HASH_MISMATCH") from None
        except OSError:
            raise WorkerError("SOURCE_CACHE_UNAVAILABLE", retryable=True) from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def artifact(self, kind: str, path: Path) -> dict:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.directory.resolve()) or not _native_path(resolved).is_file():
            raise WorkerError("UNSAFE_OUTPUT_ARTIFACT")
        return {"kind": kind, "key": resolved.relative_to(self.storage_root.resolve()).as_posix(),
                "sha256": sha256(resolved, guard=self.guard.check)}

    def predecessor(self, stage_type: str, kind: str) -> Path:
        matches = [item for item in self.lease.artifacts if item.get("stage_type") == stage_type]
        if len(matches) != 1:
            raise WorkerError("MISSING_PREDECESSOR")
        reference = matches[0]
        manifest_path = shared_path(self.storage_root, reference["manifest_key"], must_exist=True)
        if sha256(manifest_path, guard=self.guard.check) != reference["manifest_hash"]:
            raise WorkerError("ARTIFACT_HASH_MISMATCH")
        manifest = _read(manifest_path)
        if (manifest.get("job_id") != self.lease.job_id
                or manifest.get("video_id") != self.lease.video_id
                or manifest.get("analysis_generation") != self.lease.generation
                or manifest.get("stage_id") != reference.get("stage_id")
                or manifest.get("stage_type") != stage_type
                or manifest.get("input_sha256") != self.lease.source_hash):
            raise WorkerError("ARTIFACT_INPUT_MISMATCH")
        files = [item for item in manifest.get("artifacts", []) if item.get("kind") == kind]
        if len(files) != 1:
            raise WorkerError("MISSING_ARTIFACT")
        artifact = files[0]
        if not artifact["key"].startswith(manifest_path.parent.relative_to(
                self.storage_root.resolve()).as_posix() + "/"):
            raise WorkerError("UNSAFE_STORAGE_KEY")
        path = shared_path(self.storage_root, artifact["key"], must_exist=True)
        if not path.is_relative_to(manifest_path.parent.resolve()):
            raise WorkerError("UNSAFE_STORAGE_KEY")
        if sha256(path, guard=self.guard.check) != artifact["sha256"]:
            raise WorkerError("ARTIFACT_HASH_MISMATCH")
        return path


def _local_prompt_profile(context: StageContext, checkpoint: str) -> str | None:
    """Freeze the prompt before dispatch, across attempts of the same local text stage."""
    if os.environ.get("LIVECUT_TEXT_API_STYLE") != LOCAL_TEXT_STYLE:
        return None
    if checkpoint not in ("intent", "topics"):
        raise WorkerError("INVALID_LOCAL_PROMPT_PROFILE")
    from .text_circuit import atomic_state, read_state, stage_state_directory
    from .text_resilience import _MANAGED_LOCAL_MODEL

    profiles = ("legacy", "compact-v1", "compact-v2", "focused-v3", "direct-local-v1", "direct-local-v2", "direct-local-v3") if checkpoint == "intent" else ("legacy", "compact-v1")
    model = os.environ.get("LIVECUT_TEXT_MODEL", "")
    default_profile = "direct-local-v3" if checkpoint == "intent" and _MANAGED_LOCAL_MODEL.fullmatch(model) else "legacy"
    context.guard.check()
    try:
        path = stage_state_directory(context, "text-prompt-profiles") / f"{checkpoint}.json"
        try:
            state = read_state(path)
        except FileNotFoundError:
            context.guard.check()
            try:
                atomic_state(path, {"version": 1, "profile": default_profile}, create_only=True)
            except FileExistsError:
                pass
            state = read_state(path)
        if (not isinstance(state, dict) or set(state) != {"version", "profile"}
                or type(state["version"]) is not int or state["version"] != 1
                or state["profile"] not in profiles):
            raise ValueError
    except (OSError, ValueError) as error:
        raise WorkerError("INVALID_LOCAL_PROMPT_PROFILE") from error
    context.guard.check()
    return state["profile"]


class StageExecutor(Protocol):
    def __call__(self, context: StageContext) -> dict: ...


@contextmanager
def _single_worker(directory: Path) -> Iterator[None]:
    with _native_path(directory / ".worker.lock").open("a+b") as handle:
        if handle.tell() == 0:
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise WorkerError("WORKER_BUSY") from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


class StageWorker:
    """One execution slot, durable claim ID and durable completion outbox."""

    def __init__(
        self, client: WorkerClient, storage_root: Path, journal_dir: Path,
        worker_id: str, executor: StageExecutor, *, heartbeat_seconds: float = 10,
        stop: threading.Event | None = None, target_job_id: str | None = None,
        registry_enabled: bool = True, worker_heartbeat_seconds: float = 10,
        registration_wait_seconds: float = 45,
        reconnect_wait_seconds: float = 180,
        lifecycle_observer: Callable[[dict], None] | None = None,
        cached_answer_replay_only: bool = False,
        analysis_readiness: dict[str, str] | None = None,
    ) -> None:
        self.client, self.storage_root = client, storage_root.resolve()
        self.journal_dir, self.worker_id, self.executor = journal_dir.resolve(), _identifier(worker_id), executor
        if heartbeat_seconds <= 0 or heartbeat_seconds > 15:
            raise WorkerError("INVALID_HEARTBEAT_INTERVAL")
        self.heartbeat_seconds = heartbeat_seconds
        if worker_heartbeat_seconds <= 0 or worker_heartbeat_seconds > 15:
            raise WorkerError("INVALID_WORKER_HEARTBEAT_INTERVAL")
        self.registry_enabled = registry_enabled
        if type(cached_answer_replay_only) is not bool or cached_answer_replay_only and not registry_enabled:
            raise WorkerError("INVALID_CACHED_REPLAY_CONFIGURATION")
        self.cached_answer_replay_only = cached_answer_replay_only
        self.analysis_readiness = None if analysis_readiness is None else dict(analysis_readiness)
        self.worker_heartbeat_seconds = worker_heartbeat_seconds
        if (type(registration_wait_seconds) not in (int, float)
                or not 0 <= registration_wait_seconds <= 3600
                or not math.isfinite(registration_wait_seconds)):
            raise WorkerError("INVALID_REGISTRATION_WAIT_CONFIGURATION")
        self.registration_wait_seconds = registration_wait_seconds
        if (type(reconnect_wait_seconds) not in (int, float)
                or not 0 <= reconnect_wait_seconds <= 3600
                or not math.isfinite(reconnect_wait_seconds)):
            raise WorkerError("INVALID_RECONNECT_WAIT_CONFIGURATION")
        self.reconnect_wait_seconds = reconnect_wait_seconds
        self._lifecycle_observer = lifecycle_observer
        self.session_id: str | None = None
        self._protocol_versions: tuple[int, ...] | None = None
        self._evidence_protocol_versions: tuple[int, ...] | None = None
        self._job_protocol_support: dict[int, bool] = {}
        self._session_ready_supported = False
        self._presence_error: WorkerClientError | None = None
        self._presence_deadline: float | None = None
        self._presence_lock = threading.RLock()
        self._presence_epoch = 0
        self._continuous = False
        self._reconnect_started: float | None = None
        self._runtime_deadline: float | None = None
        self._presence_thread: threading.Thread | None = None
        self._stage_thread: threading.Thread | None = None
        self._presence_success_at: float | None = None
        self._ready_epoch: int | None = None
        self._presence_renewals = 0
        self._outage_epoch: int | None = None
        self._outage_renewals = 0
        self._reconnect_exhausted_observed = False
        self._presence_wake = threading.Event()
        self._monotonic = time.monotonic
        self._ready_cursor = 0
        self.stop = stop if stop is not None else threading.Event()
        self.target_job_id = (WorkerClient._job_id(target_job_id)
                              if target_job_id is not None else None)
        _native_path(self.journal_dir).mkdir(parents=True, exist_ok=True)

    def _recover_local_result(self) -> None:
        """A completed old attempt may publish its exact callback without a new claim."""
        claim_path = self.journal_dir / "pending-claim.json"
        callback_path = self.journal_dir / "pending-callback.json"
        if not _native_path(claim_path).exists() or _native_path(callback_path).exists():
            return
        pending = _read(claim_path)
        self._check_target_record(pending)
        attempt_key = pending.get("attempt_key")
        if attempt_key is None:
            return
        if pending.get("worker_id") != self.worker_id:
            raise WorkerError("WORKER_ID_MISMATCH")
        result_path = shared_path(self.storage_root, attempt_key) / "worker-result.json"
        if _native_path(result_path).exists():
            callback = _read(result_path)
            self._check_target_record(callback)
            if callback.get("stage_id") != pending.get("stage_id"):
                raise WorkerError("CLAIM_TARGET_CHANGED")
            _write(callback_path, callback)
            _native_path(claim_path).unlink()

    def _runtime_retryable(self, error: WorkerClientError) -> bool:
        if error.code.startswith("INVALID_") or error.code in {
            "WORKER_UNAUTHORIZED", "WORKER_FORBIDDEN", "WORKER_REGISTRATION_CONFLICT",
            "STALE_ATTEMPT",
        }:
            return False
        if error.code == "WORKER_SESSION_CONFLICT" and self.registration_wait_seconds == 0:
            return False
        return error.retryable or error.code in {
            "WORKER_SESSION_EXPIRED", "WORKER_SESSION_CONFLICT", "WORKER_NOT_REGISTERED",
        }

    def _note_outage(self, error: WorkerClientError) -> None:
        if not self._continuous or not self.reconnect_wait_seconds or not self._runtime_retryable(error):
            return
        with self._presence_lock:
            if self._reconnect_started is None:
                self._reconnect_started = self._monotonic()
                self._runtime_deadline = self._reconnect_started + self.reconnect_wait_seconds
                self._outage_epoch = self._presence_epoch
                self._outage_renewals = self._presence_renewals
                self._ready_epoch = None
                self._reconnect_exhausted_observed = False
                # Probe a genuinely working heartbeat promptly, even when the
                # recovery window is shorter than the ordinary pulse interval.
                self._presence_wake.set()

    def _maybe_recovered(self) -> None:
        recovered = None
        with self._presence_lock:
            now = self._monotonic()
            started, deadline = self._reconnect_started, self._runtime_deadline
            heartbeat = (not self.registry_enabled or self._presence_renewals > (
                self._outage_renewals if self._outage_epoch == self._presence_epoch else 0))
            live = (not self.registry_enabled or (self._presence_deadline is not None
                    and now < self._presence_deadline))
            if (started is not None and deadline is not None and not self.stop.is_set()
                    and self._presence_error is None and self._ready_epoch == self._presence_epoch
                    and heartbeat and live and now < deadline):
                recovered = (now - started, deadline - now)
                self._reconnect_started = None
                self._runtime_deadline = None
        if recovered is not None:
            self._observe_lifecycle("recovered", elapsed_seconds=recovered[0],
                                    remaining_seconds=recovered[1])

    def _ready_succeeded(self) -> None:
        with self._presence_lock:
            self._ready_epoch = self._presence_epoch
        self._maybe_recovered()

    def _presence_failed(self, error: WorkerClientError, epoch: int) -> None:
        with self._presence_lock:
            if epoch != self._presence_epoch:
                return
            if self._presence_error is None:
                self._presence_error = error
            self._note_outage(error)
            # The explicit one-shot command remains fail-fast. Continuous mode
            # never clears or repurposes the user's permanent cancellation event.
            if not self._continuous:
                self.stop.set()

    def _check_presence(self, epoch: int | None = None) -> None:
        if not self.registry_enabled:
            return
        with self._presence_lock:
            if epoch is not None and epoch != self._presence_epoch:
                raise WorkerError("WORKER_PRESENCE_LOST")
            if (self._presence_error is not None or self._presence_deadline is None
                    or self._monotonic() >= self._presence_deadline):
                self._presence_failed(self._presence_error or WorkerClientError(
                    "WORKER_SESSION_EXPIRED"), self._presence_epoch)
                raise WorkerError("WORKER_PRESENCE_LOST")

    def _request_guard(self) -> None:
        if self.stop.is_set():
            raise WorkerClientError("WORKER_STOPPED")
        # Heartbeat recovery can clear both fields concurrently. Read the
        # clock and compare under the same lock that publishes that recovery.
        with self._presence_lock:
            now = self._monotonic()
            deadline = self._runtime_deadline
            if deadline is not None and now >= deadline:
                raise WorkerClientError("WORKER_RECONNECT_EXHAUSTED")

    def _client_scope(self, *, deadline: float | Callable[[], float | None] | None = None, guard=None):
        scope = getattr(self.client, "request_scope", None)
        if scope is None:
            return nullcontext()

        def native_deadline():
            # HTTP transports use the process monotonic clock. Translate a
            # remaining duration so injected protocol clocks cannot become an
            # already-expired absolute HTTP deadline (notably during cleanup).
            with self._presence_lock:
                now = self._monotonic()
                value = deadline() if callable(deadline) else deadline
                remaining = None if value is None else value - now
            return None if remaining is None else time.monotonic() + remaining

        return scope(deadline_at=native_deadline, request_guard=guard or self._request_guard)

    def _worker_heartbeat(self, finished: threading.Event, interval: float,
                          session_id: str, epoch: int) -> None:
        # Scheduling uses actual elapsed wall time. The injectable presence
        # clock is also used by protocol simulations and can remain frozen.
        next_pulse = time.monotonic() + (0 if self._reconnect_started is not None else interval)
        while not finished.is_set():
            remaining = next_pulse - time.monotonic()
            if remaining > 0 and not self._presence_wake.wait(min(.05, remaining)):
                continue
            self._presence_wake.clear()
            if finished.is_set():
                return
            if self.stop.is_set():
                return
            try:
                self._check_presence(epoch)
                self._request_guard()
                started = self._monotonic()
                with self._presence_lock:
                    if (finished.is_set() or epoch != self._presence_epoch
                            or self.session_id != session_id or self._presence_deadline is None):
                        return
                    deadlines = [started + interval, self._presence_deadline]
                    if self._runtime_deadline is not None:
                        deadlines.append(self._runtime_deadline)
                    deadline = min(deadlines)
                with self._client_scope(deadline=deadline):
                    receipt = self.client.heartbeat_worker(self.worker_id, session_id,
                                                           timeout_seconds=interval)
                # Request start is deliberately conservative: a delayed receipt
                # must not resurrect a session whose locally known TTL elapsed.
                self._check_presence(epoch)
                self._request_guard()
                with self._presence_lock:
                    if finished.is_set() or epoch != self._presence_epoch or self.session_id != session_id:
                        return
                    deadline = started + receipt["heartbeat_timeout_seconds"]
                    if self._monotonic() >= deadline:
                        raise WorkerClientError("WORKER_SESSION_EXPIRED")
                    self._presence_deadline = deadline
                    self._presence_success_at = self._monotonic()
                    self._presence_renewals += 1
                interval = min(self.worker_heartbeat_seconds, receipt["heartbeat_timeout_seconds"] / 3)
                next_pulse = time.monotonic() + interval
                self._maybe_recovered()
            except (WorkerClientError, WorkerError) as exc:
                # A task lease and a live executor are separate requirements.
                # Stop acquiring/external dispatching as soon as presence is uncertain.
                if self.stop.is_set():
                    return
                self._presence_failed(exc if isinstance(exc, WorkerClientError)
                                      else WorkerClientError("WORKER_SESSION_EXPIRED"), epoch)
                return

    def _observe_lifecycle(self, status: str, **fields: object) -> None:
        if self._lifecycle_observer is not None:
            self._lifecycle_observer({"status": status, "worker_id": self.worker_id, **fields})

    def _registration_guard(self) -> None:
        self._request_guard()

    def _register_with_wait(self, session_id: str, capabilities: list[str],
                            target: dict) -> tuple[dict, float, float | None] | None:
        """Wait for an old owner to leave, without changing its session or lease."""
        started = self._monotonic()
        deadline = started + self.registration_wait_seconds
        with self._presence_lock:
            runtime_deadline = self._runtime_deadline
        if runtime_deadline is not None:
            deadline = min(deadline, runtime_deadline)
        conflict: WorkerClientError | None = None
        while not self.stop.is_set():
            request_started = self._monotonic()
            remaining = deadline - request_started
            if conflict is not None and remaining <= 0:
                raise conflict
            options = dict(target)
            if self._protocol_versions and self._protocol_versions != (1,):
                options["supported_protocol_versions"] = list(self._protocol_versions)
            options["request_guard"] = self._registration_guard
            if self.registration_wait_seconds > 0:
                # Each attempt has its own timeout and presence start time. A
                # successful retry must not inherit the first attempt's age.
                if remaining <= 0:
                    raise WorkerClientError("WORKER_SESSION_CONFLICT")
                options["timeout_seconds"] = remaining
            try:
                receipt = self.client.register_worker(
                    self.worker_id, session_id, capabilities, **options)
                return receipt, request_started, deadline if self.registration_wait_seconds else None
            except WorkerClientError as exc:
                if exc.code == "WORKER_STOPPED" and self.stop.is_set():
                    return None
                if exc.code != "WORKER_SESSION_CONFLICT" or self.registration_wait_seconds == 0:
                    raise
                conflict = exc
                now = self._monotonic()
                remaining = deadline - now
                if remaining <= 0:
                    raise
                self._observe_lifecycle("registration-wait", elapsed_seconds=now - started,
                                        remaining_seconds=remaining)
                remaining = deadline - self._monotonic()
                if remaining <= 0:
                    raise
                if self.stop.wait(min(1, remaining)):
                    return None
        return None

    def _available_stages(self, stage_type: str | None) -> list[str]:
        if self.cached_answer_replay_only:
            if stage_type not in {None, "AGENT_EVIDENCE"}:
                raise WorkerError("INVALID_CACHED_REPLAY_CONFIGURATION")
            return ["AGENT_EVIDENCE"]
        if stage_type is not None and stage_type not in STAGES:
            raise WorkerError("INVALID_STAGE_TYPE")
        from .agent_visual import endpoint

        ready = False
        key, base = os.environ.get("LIVECUT_AGENT_VISUAL_API_KEY", ""), os.environ.get("LIVECUT_AGENT_VISUAL_BASE_URL", "")
        if key and "\r" not in key and "\n" not in key and base:
            try:
                endpoint(base)
                ready = True
            except Exception:
                pass
        if stage_type in VISUAL_STAGES and not ready:
            raise WorkerError("VISUAL_NOT_CONFIGURED")
        cut_ready = configured_clip_vision() is not None
        if stage_type == VISUAL_ROUGH_CUT_STAGE and not cut_ready:
            raise WorkerError("VISUAL_NOT_CONFIGURED")
        return [stage_type] if stage_type is not None else [
            stage for stage in STAGES if (stage not in VISUAL_STAGES or ready)
            and (stage != VISUAL_ROUGH_CUT_STAGE or cut_ready)]

    @contextmanager
    def _registered(self, stage_type: str | None, *, candidate_session: str | None = None) -> Iterator[bool]:
        capabilities = self._available_stages(stage_type)
        if not self.registry_enabled:
            yield True
            return
        # Never advertise capabilities we will not poll for. This process has
        # exactly one computation slot, independent of its heartbeat threads.
        if any(thread is not None and thread.is_alive()
               for thread in (self._presence_thread, self._stage_thread)):
            raise WorkerError("WORKER_HEARTBEAT_NOT_STOPPED")
        if any(stage in capabilities for stage in ("AGENT_EVIDENCE", "ANCHOR_CLIP", "SEGMENT", VISUAL_ROUGH_CUT_STAGE)):
            if self._evidence_protocol_versions is None:
                bootstrap = getattr(self.client, "cached_answer_replay_supported" if self.cached_answer_replay_only
                                    else "worker_protocol_versions", None)
                try:
                    with self._client_scope(deadline=lambda: self._runtime_deadline, guard=self._registration_guard):
                        if self.cached_answer_replay_only:
                            if not callable(bootstrap) or bootstrap() is not True:
                                raise WorkerClientError("CACHED_REPLAY_NOT_SUPPORTED")
                            protocols = (3,)
                        else:
                            protocols = bootstrap() if callable(bootstrap) else (1,)
                except WorkerClientError as error:
                    if error.code == "WORKER_STOPPED" and self.stop.is_set():
                        yield False
                        return
                    raise
                if (not isinstance(protocols, tuple) or any(type(v) is not int for v in protocols)
                        or protocols not in {(1,), (3,)} and (protocols[:2] != (1, 2)
                            or protocols != tuple(sorted(set(protocols)))
                            or any(not 1 <= v <= MAX_WORKER_PROTOCOL for v in protocols)
                            or VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL in protocols and VISUAL_ROUGH_CUT_PROTOCOL not in protocols
                            or VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL in protocols and VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL not in protocols
                            or VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL in protocols and VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL not in protocols
                            or VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL in protocols and VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL not in protocols
                            or VISUAL_ROUGH_CUT_FOCUS_PROTOCOL in protocols and VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL not in protocols
                            or VISUAL_ROUGH_CUT_SCREEN_PROTOCOL in protocols and VISUAL_ROUGH_CUT_FOCUS_PROTOCOL not in protocols
                            or ROUGH_CUT_CONTEXT_PROTOCOL in protocols and ROUGH_CUT_PROTOCOL not in protocols
                            or ROUGH_CUT_BRIDGE_PROTOCOL in protocols and ROUGH_CUT_CONTEXT_PROTOCOL not in protocols
                            or ROUGH_CUT_DURATION_PROTOCOL in protocols and ROUGH_CUT_BRIDGE_PROTOCOL not in protocols
                            or ROUGH_CUT_SHARED_PROTOCOL in protocols and ROUGH_CUT_DURATION_PROTOCOL not in protocols
                            or ROUGH_CUT_OPTIONS_PROTOCOL in protocols and ROUGH_CUT_SHARED_PROTOCOL not in protocols
                            or ROUGH_CUT_REPAIR_PROTOCOL in protocols and ROUGH_CUT_OPTIONS_PROTOCOL not in protocols
                            or ROUGH_CUT_OPENING_PROTOCOL in protocols and ROUGH_CUT_REPAIR_PROTOCOL not in protocols
                            or ROUGH_CUT_EXCLUSIONS_PROTOCOL in protocols and ROUGH_CUT_OPENING_PROTOCOL not in protocols
                            or ROUGH_CUT_DURATION_PHRASES_PROTOCOL in protocols and ROUGH_CUT_EXCLUSIONS_PROTOCOL not in protocols
                            or ROUGH_CUT_CONTIGUOUS_PROTOCOL in protocols and ROUGH_CUT_DURATION_PHRASES_PROTOCOL not in protocols
                            or ROUGH_CUT_SOURCE_TRIM_PROTOCOL in protocols and ROUGH_CUT_CONTIGUOUS_PROTOCOL not in protocols)):
                    raise WorkerClientError("INVALID_WORKER_PROTOCOL_CAPABILITY")
                self._evidence_protocol_versions = tuple(protocols)
            self._protocol_versions = self._evidence_protocol_versions
        else:
            # MEDIA/ASR/export-only sessions do not depend on a speech route.
            self._protocol_versions = (1,)
        job_probes = []
        if getattr(self.executor, "asr_reuse_source", None) is None:
            if "ASR" in capabilities:
                job_probes.append((UPLOADED_SRT_PROTOCOL, "srt_transcript_supported"))
                job_probes.append((CHUNKED_ASR_PROTOCOL, "chunked_asr_supported"))
                local_ready = getattr(self.executor, "local_whisper_supported", None)
                if callable(local_ready) and local_ready(guard=self._registration_guard):
                    job_probes.append((LOCAL_WHISPER_PROTOCOL, "local_whisper_supported"))
                    job_probes.append((LOCAL_WHISPER_CHECKPOINT_PROTOCOL, "local_whisper_checkpoint_supported"))
            if {"MEDIA", "ASR"}.intersection(capabilities):
                job_probes.append((SILENT_SRT_PROTOCOL, "silent_srt_transcript_supported"))
        for protocol, probe_name in job_probes:
            if protocol not in self._job_protocol_support:
                probe = getattr(self.client, probe_name, None)
                try:
                    with self._client_scope(deadline=lambda: self._runtime_deadline, guard=self._registration_guard):
                        self._job_protocol_support[protocol] = callable(probe) and probe() is True
                except WorkerClientError as error:
                    if error.code == "WORKER_STOPPED" and self.stop.is_set():
                        yield False
                        return
                    raise
            if self._job_protocol_support[protocol]:
                self._protocol_versions = tuple(sorted((*self._protocol_versions, protocol)))
        if VISUAL_ROUGH_CUT_STAGE in capabilities and VISUAL_ROUGH_CUT_PROTOCOL not in self._protocol_versions:
            if stage_type == VISUAL_ROUGH_CUT_STAGE:
                raise WorkerError("VISUAL_ROUGH_CUT_PROTOCOL_UNAVAILABLE")
            capabilities.remove(VISUAL_ROUGH_CUT_STAGE)
        session_id = candidate_session or str(uuid4())
        with self._presence_lock:
            self._presence_epoch += 1
            epoch = self._presence_epoch
            self._presence_error = None
            self._presence_success_at = None
            self._presence_renewals = 0
            self._ready_epoch = None
        target = {"target_job_id": self.target_job_id} if self.target_job_id is not None else {}
        readiness_supported = getattr(self.client, "analysis_readiness_supported", None)
        if self.analysis_readiness is not None and callable(readiness_supported):
            try:
                with self._client_scope(deadline=lambda: self._runtime_deadline, guard=self._registration_guard):
                    if readiness_supported() is True:
                        target["analysis_readiness"] = self.analysis_readiness
            except WorkerClientError as error:
                if error.code == "WORKER_STOPPED" and self.stop.is_set():
                    yield False
                    return
                if error.code == "WORKER_RECONNECT_EXHAUSTED":
                    raise
                # This optional read must not prevent normal stage registration.
        registration = self._register_with_wait(session_id, capabilities, target)
        if registration is None:
            yield False
            return
        receipt, started, registration_deadline = registration
        self.session_id = session_id
        self._session_ready_supported = receipt.get("session_ready_supported") is True
        with self._presence_lock:
            self._presence_deadline = started + receipt["heartbeat_timeout_seconds"]
        finished = threading.Event()
        interval = min(self.worker_heartbeat_seconds, receipt["heartbeat_timeout_seconds"] / 3)
        thread = threading.Thread(target=self._worker_heartbeat,
                                  args=(finished, interval, session_id, epoch), daemon=True)
        self._presence_thread = thread
        thread.start()
        try:
            # A custom transport can return a valid receipt after its timeout.
            # We own this session and must unregister it, but cannot begin work.
            if (registration_deadline is not None
                    and self._monotonic() >= registration_deadline):
                raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True)
            self._request_guard()
            self._check_presence()
            if self.stop.is_set():
                yield False
            else:
                self._observe_lifecycle("registered")
                yield True
            if self._presence_error is not None:
                raise self._presence_error
        except WorkerError as exc:
            if exc.code == "WORKER_PRESENCE_LOST":
                # The main thread and heartbeat may observe the same deadline
                # in either order. Expose one lifecycle error in both cases.
                raise self._presence_error or WorkerClientError("WORKER_SESSION_EXPIRED") from None
            raise
        finally:
            finished.set()
            thread.join(timeout=12)
            if thread.is_alive():
                # A custom transport must not let an old heartbeat overlap a
                # new registration, even when it ignores our request deadline.
                with self._presence_lock:
                    self._presence_epoch += 1
                    self._presence_deadline = None
                    self.session_id = None
                    self._session_ready_supported = False
                raise WorkerError("WORKER_HEARTBEAT_NOT_STOPPED")
            # A failed unregister leaves presence to expire; it cannot replace
            # the original computation/protocol exception or release its lease.
            try:
                deadline = self._monotonic() + 2
                with self._presence_lock:
                    runtime_deadline = self._runtime_deadline
                if runtime_deadline is not None:
                    deadline = min(deadline, runtime_deadline)

                def cleanup_guard():
                    if self._monotonic() >= deadline:
                        raise WorkerClientError("JAVA_UNAVAILABLE", retryable=True)

                with self._client_scope(deadline=deadline, guard=cleanup_guard):
                    self.client.unregister_worker(self.worker_id, session_id)
            except WorkerClientError:
                pass
            self.session_id = None
            self._session_ready_supported = False
            with self._presence_lock:
                self._presence_epoch += 1
                self._presence_deadline = None

    def _check_target_record(self, value: dict) -> None:
        if self.target_job_id is not None and value.get("job_id") != self.target_job_id:
            raise WorkerError("WORKER_JOB_TARGET_MISMATCH")

    def _archive_abandoned_claim(self) -> None:
        """A new session must never turn an old unknown request into a new claim."""
        path = self.journal_dir / "pending-claim.json"
        if not self.registry_enabled or not _native_path(path).exists():
            return
        value = _read(path)
        self._check_target_record(value)
        if value.get("worker_id") != self.worker_id:
            raise WorkerError("WORKER_ID_MISMATCH")
        # Hashes, not untrusted stage/request identifiers, form filesystem names.
        digest = hashlib.sha256(_json_bytes(value)).hexdigest()
        archive = self.journal_dir / "session-abandoned" / (digest + ".json")
        if _native_path(archive).exists():
            if _read(archive) != value:
                raise WorkerError("INVALID_WORKER_JOURNAL")
        else:
            _write(archive, value)
        _native_path(path).unlink()

    def _pending_callback(self) -> bool:
        pending = self.journal_dir / "pending-callback.json"
        if not _native_path(pending).exists():
            return False
        value = _read(pending)
        self._check_target_record(value)
        try:
            # Settlement uses the exact old credentials even when old executor
            # presence is lost. Only user cancellation and API deadlines gate it.
            with self._client_scope(deadline=lambda: self._runtime_deadline):
                response = self.client.callback(value["action"], value["stage_id"], value["payload"])
            if response.get("outcome") not in {"ACCEPTED", "ALREADY_APPLIED"}:
                raise WorkerClientError("INVALID_JAVA_RESPONSE", retryable=True)
        except WorkerClientError as exc:
            if exc.code == "STALE_ATTEMPT":
                # A stale result stays auditable locally but can never overwrite
                # the current business attempt.
                _write(self.journal_dir / "rejected-callback.json", value)
                digest = hashlib.sha256(_json_bytes(value)).hexdigest()
                _write(self.journal_dir / "fenced-callbacks" / (digest + ".json"), value)
                _native_path(pending).unlink()
                raise _FencedCallbackError() from None
            raise
        _native_path(pending).unlink()
        return True

    def _heartbeat(self, context: StageContext, finished: threading.Event) -> None:
        while not finished.wait(self.heartbeat_seconds):
            try:
                context.guard.check()
                deadline = self._monotonic() + self.heartbeat_seconds
                with self._presence_lock:
                    runtime_deadline = self._runtime_deadline
                if runtime_deadline is not None:
                    deadline = min(deadline, runtime_deadline)
                def heartbeat_guard():
                    context.guard.check()
                    self._request_guard()

                with self._client_scope(deadline=deadline, guard=heartbeat_guard):
                    response = self.client.callback("heartbeat", context.lease.stage_id,
                                                    context.lease.credentials)
                context.guard.renew(response)
            except (WorkerClientError, WorkerError):
                context.guard.lose()
                return

    def run_once(self, *, stage_type: str | None = None) -> str:
        with _single_worker(self.journal_dir):
            self._recover_local_result()
            if self.stop.is_set():
                return "stopped"
            if self._pending_callback():
                return "callback_replayed"
            if self.stop.is_set():
                return "stopped"
            self._archive_abandoned_claim()
            with self._registered(stage_type) as registered:
                if not registered:
                    return "stopped"
                return self._run_once(stage_type=stage_type)

    def _next_claim(self, stage_type: str | None) -> tuple[dict, dict] | str:
        """Try a bounded ready page so a full resource pool cannot block every pool."""
        claim_path = self.journal_dir / "pending-claim.json"
        pending = None
        if _native_path(claim_path).exists():
            pending = _read(claim_path)
            self._check_target_record(pending)
        target = {"job_id": self.target_job_id} if self.target_job_id is not None else {}
        maximum_claims = 20 if self.registry_enabled else 1
        if self.registry_enabled and stage_type is None:
            # Query each capability independently. Twenty old MEDIA stages must
            # not hide a runnable SEGMENT stage beyond the first global page.
            available = self._available_stages(None)
            query_stages = available[self._ready_cursor:] + available[:self._ready_cursor]
            self._ready_cursor = (self._ready_cursor + 1) % len(available)
            page_size = 4
        else:
            query_stages, page_size = [stage_type], maximum_claims
        candidates, query_index, attempted = [], 0, set()
        query_stage = stage_type
        for _ in range(maximum_claims):
            if self.stop.is_set():
                return "stopped"
            self._check_presence()
            if pending is None:
                while not candidates:
                    if query_index == len(query_stages):
                        return "unavailable" if attempted else "idle"
                    query_stage = query_stages[query_index]
                    query_index += 1
                    ready_options = dict(target)
                    if self.registry_enabled and (self._session_ready_supported or self._protocol_versions != (1,)):
                        ready_options.update(worker_id=self.worker_id, session_id=self.session_id)
                    ready = self.client.ready(stage_type=query_stage, limit=page_size, **ready_options)
                    candidates = ready.get("items")
                    if not isinstance(candidates, list) or len(candidates) > page_size:
                        raise WorkerError("INVALID_JAVA_RESPONSE")
                    for row in candidates:
                        if not isinstance(row, dict):
                            raise WorkerError("INVALID_JAVA_RESPONSE")
                        _identifier(row.get("id"))
                        protocol = row.get("required_worker_protocol", 1)
                        if (type(protocol) is not int or protocol not in (self._protocol_versions or (1,))
                                or "required_worker_protocol" in row and not 2 <= protocol <= MAX_WORKER_PROTOCOL
                                or (protocol in VISUAL_ROUGH_CUT_PROTOCOLS) != (row.get("stage_type") == VISUAL_ROUGH_CUT_STAGE)
                                or protocol in {UPLOADED_SRT_PROTOCOL, CHUNKED_ASR_PROTOCOL, *LOCAL_WHISPER_PROTOCOLS} and row.get("stage_type") != "ASR"
                                or protocol == SILENT_SRT_PROTOCOL and row.get("stage_type") not in {"MEDIA", "ASR"}
                                or protocol in ROUGH_CUT_CHAPTER_PROTOCOLS and row.get("stage_type") != "SEGMENT"):
                            raise WorkerError("INVALID_WORKER_PROTOCOL")
                        if self.target_job_id is not None and row.get("job_id") != self.target_job_id:
                            raise WorkerError("CLAIM_TARGET_CHANGED")
                        if self.registry_enabled and query_stage is not None and row.get("stage_type") != query_stage:
                            raise WorkerError("CLAIM_STAGE_TYPE_CHANGED")
                    self._ready_succeeded()
                    candidates = [item for item in candidates if (not isinstance(item, dict)
                                  or not isinstance(item.get("id"), str) or item["id"] not in attempted)
                                  and (item.get("stage_type") not in VISUAL_STAGES or item["stage_type"] in self._available_stages(stage_type))]
                item = candidates.pop(0)
                if not isinstance(item, dict):
                    raise WorkerError("INVALID_JAVA_RESPONSE")
                if self.target_job_id is not None and item.get("job_id") != self.target_job_id:
                    raise WorkerError("CLAIM_TARGET_CHANGED")
                if self.registry_enabled and query_stage is not None and item.get("stage_type") != query_stage:
                    raise WorkerError("CLAIM_STAGE_TYPE_CHANGED")
                pending = {"stage_id": _identifier(item.get("id")),
                           "worker_id": self.worker_id, "claim_request_id": str(uuid4()), **target}
                if item.get("required_worker_protocol") in range(2, MAX_WORKER_PROTOCOL + 1):
                    pending["required_worker_protocol"] = item["required_worker_protocol"]
                _write(claim_path, pending)
            if pending.get("worker_id") != self.worker_id:
                raise WorkerError("WORKER_ID_MISMATCH")
            options = dict(target)
            if self.registry_enabled:
                options["session_id"] = self.session_id
                if pending.get("session_id") is None:
                    pending["session_id"] = self.session_id
                    _write(claim_path, pending)
                # Persist the identity before dispatch; only this same live
                # session may retry an uncertain request with its original ID.
            if self.stop.is_set():
                return "stopped"
            self._check_presence()
            claim = self.client.claim(pending["stage_id"], self.worker_id, pending["claim_request_id"], **options)
            if claim.get("outcome") not in {"NO_WORK", "EXPIRED", "NO_CAPACITY"}:
                required_protocol = claim.get("required_worker_protocol", 1)
                if (type(required_protocol) is not int or required_protocol not in (self._protocol_versions or (1,))
                        or required_protocol != pending.get("required_worker_protocol", 1)):
                    raise WorkerError("CLAIM_PROTOCOL_CHANGED")
                return claim, pending
            attempted.add(pending["stage_id"])
            _native_path(claim_path).unlink()
            pending = None
        return "unavailable"

    def _run_once(self, *, stage_type: str | None = None) -> str:
        if self._pending_callback():
            return "callback_replayed"
        if self.stop.is_set():
            return "stopped"
        selected = self._next_claim(stage_type)
        if isinstance(selected, str):
            return selected
        claim, pending = selected
        claim_path = self.journal_dir / "pending-claim.json"
        # A malformed frozen export still has valid fenced credentials. Defer
        # its configuration check into the failure callback boundary below.
        lease = Lease.parse(claim, validate_export=False)
        if self.target_job_id is not None and lease.job_id != self.target_job_id:
            raise WorkerError("CLAIM_TARGET_CHANGED")
        if lease.stage_id != pending["stage_id"]:
            raise WorkerError("CLAIM_TARGET_CHANGED")
        if stage_type is not None and lease.stage_type != stage_type:
            raise WorkerError("CLAIM_STAGE_TYPE_CHANGED")
        if self.registry_enabled:
            if pending["session_id"] != self.session_id:
                raise WorkerError("WORKER_SESSION_CHANGED")
            pending["attempt_key"] = lease.attempt_key
            _write(claim_path, pending)
        # A replayed uncertain claim skips ready. Its validated frozen lease is
        # also a healthy control-plane cycle, before potentially long compute.
        self._ready_succeeded()
        directory = shared_path(self.storage_root, lease.attempt_key)
        _native_path(directory).mkdir(parents=True, exist_ok=True)
        epoch = self._presence_epoch
        guard = LeaseGuard(lease, self.stop, presence_check=lambda: self._check_presence(epoch))
        context = StageContext(lease, self.storage_root, directory, guard)
        if os.environ.get("LIVECUT_STORAGE_MODE", "local").strip().lower() == "oss":
            context.source_client = self.client

        def render_progress(value):
            guard.check()
            deadline = self._monotonic() + min(2, guard.remaining_seconds())
            try:
                with self._client_scope(deadline=deadline, guard=guard.check):
                    receipt = self.client.callback("render-progress", lease.stage_id,
                                                   {**lease.credentials, **value})
                if receipt.get("outcome") not in {"ACCEPTED", "ALREADY_APPLIED"}:
                    raise WorkerClientError("INVALID_RENDER_PROGRESS_RESPONSE")
            except WorkerClientError as error:
                if (error.retryable and not error.code.startswith("INVALID_")
                        and error.code not in {"STALE_ATTEMPT", "WORKER_UNAUTHORIZED", "WORKER_FORBIDDEN"}):
                    return
                guard.lose()
                raise
            guard.check()

        context.render_progress = render_progress
        if (lease.stage_type == "SEGMENT" and lease.config.get("analysis_mode") == "topics"
                and "clip_request" not in lease.config):
            topic_progress_supported = True

            def topic_window_progress(completed, total):
                nonlocal topic_progress_supported
                guard.check()
                if not topic_progress_supported:
                    return
                deadline = self._monotonic() + min(2, guard.remaining_seconds())
                try:
                    with self._client_scope(deadline=deadline, guard=guard.check):
                        receipt = self.client.callback("topic-window-progress", lease.stage_id, {
                            **lease.credentials, "completed_windows": completed, "total_windows": total,
                        })
                    stage = receipt.get("stage")
                    if (receipt.get("outcome") not in {"ACCEPTED", "ALREADY_APPLIED"}
                            or not isinstance(stage, dict) or stage.get("id") != lease.stage_id
                            or type(stage.get("attempt")) is not int or stage["attempt"] != lease.attempt):
                        raise WorkerClientError("INVALID_TOPIC_PROGRESS_RESPONSE", retryable=True)
                except WorkerClientError as error:
                    if (error.code in {"STALE_ATTEMPT", "LEASE_EXPIRED", "WORKER_UNAUTHORIZED", "WORKER_FORBIDDEN"}
                            or error.status_code in {401, 403, 409, 410}):
                        guard.lose()
                        raise
                    elif error.status_code == 404:
                        # Old backends lack this optional observation route.
                        topic_progress_supported = False
                    elif error.retryable:
                        # Avoid another bounded network wait on every window.
                        # A fresh attempt creates a new observer and tries again.
                        topic_progress_supported = False
                    else:
                        raise
                    # Transient observation failures must not turn a completed
                    # window into failed work or repeat a paid model request.
                guard.check()

            context.topic_window_progress = topic_window_progress
        if lease.required_worker_protocol in {CHUNKED_ASR_PROTOCOL, LOCAL_WHISPER_CHECKPOINT_PROTOCOL}:
            def publish_checkpoint(path):
                reference = context.artifact("asr_checkpoint", path)
                with self._client_scope(guard=guard.check):
                    receipt = self.client.callback("checkpoint", lease.stage_id, {
                        **lease.credentials, "checkpoint_key": reference["key"], "checkpoint_hash": reference["sha256"],
                    })
                row = receipt.get("stage", {})
                if (receipt.get("outcome") not in {"ACCEPTED", "ALREADY_APPLIED"}
                        or row.get("id") != lease.stage_id or row.get("attempt") != lease.attempt
                        or row.get("checkpoint_key") != reference["key"]):
                    raise WorkerError("INVALID_ASR_CHECKPOINT_RECEIPT")
                guard.check()
                if lease.required_worker_protocol == LOCAL_WHISPER_CHECKPOINT_PROTOCOL:
                    context.lease = replace(context.lease, checkpoint_key=reference["key"], checkpoint_hash=reference["sha256"])

            context.publish_checkpoint = publish_checkpoint
        callback_path = self.journal_dir / "pending-callback.json"
        result_path = directory / "worker-result.json"
        if _native_path(result_path).exists():
            # Crash after computation but before publishing the local callback.
            previous = _read(result_path)
            self._check_target_record(previous)
            _write(callback_path, previous)
            _native_path(claim_path).unlink()
            self._pending_callback()
            return "callback_replayed"
        finished = threading.Event()
        thread = threading.Thread(target=self._heartbeat, args=(context, finished), daemon=True)
        self._stage_thread = thread
        thread.start()
        try:
            guard.check()
            if lease.stage_type == "EXPORT_CLIP":
                from .worker_export import ExportSpec

                ExportSpec.from_lease(lease)
            manifest = self.executor(context)
            guard.check()
            expected = {"job_id": lease.job_id, "stage_id": lease.stage_id,
                        "stage_type": lease.stage_type, "attempt": lease.attempt,
                        "video_id": lease.video_id, "analysis_generation": lease.generation,
                        "run_token": lease.run_token, "input_sha256": lease.source_hash}
            if lease.stage_type == "EXPORT_CLIP":
                from .worker_export import ExportSpec

                export_spec = ExportSpec.from_lease(lease)
                expected.update({key: value for key, value in asdict(export_spec).items()
                                 if key != "caption_render"})
                expected.update(data_kind="captioned_export" if export_spec.render_mode == "CAPTIONED" else "reviewed_export", review_status="CONFIRMED",
                                stage_input_hash=lease.input_hash)
            if any(manifest.get(key) != value for key, value in expected.items()):
                raise WorkerError("INVALID_RESULT_MANIFEST")
            if not isinstance(manifest.get("artifacts"), list):
                raise WorkerError("INVALID_RESULT_MANIFEST")
            for artifact in manifest["artifacts"]:
                if not isinstance(artifact, dict) or not isinstance(artifact.get("key"), str):
                    raise WorkerError("INVALID_RESULT_MANIFEST")
                file = shared_path(self.storage_root, artifact["key"], must_exist=True)
                if (not file.is_relative_to(directory.resolve())
                        or sha256(file, guard=guard.check) != artifact.get("sha256")):
                    raise WorkerError("INVALID_RESULT_MANIFEST")
            manifest_path = directory / "manifest.json"
            guard.check()
            _write(manifest_path, manifest, guard=guard.check)
            payload = {**lease.credentials, "manifest_key": lease.attempt_key + "/manifest.json",
                       "manifest_hash": sha256(manifest_path, guard=guard.check)}
            if lease.stage_type == "EXPORT_CLIP" and lease.config.get("oss_export_preparation") is True:
                with self._client_scope(guard=guard.check):
                    self.client.prepare_export(lease.stage_id, payload)
                guard.check()
            callback = {"action": "complete", "stage_id": lease.stage_id, "payload": payload}
        except Exception as exc:
            code = getattr(exc, "code", "WORKER_EXECUTION_FAILED")
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", code):
                code = "WORKER_EXECUTION_FAILED"
            try:
                _write(directory / "worker-error.json", {
                    "error_code": code, "exception_type": type(exc).__name__,
                    "frames": [{"file": Path(frame.filename).name, "line": frame.lineno,
                                "function": frame.name} for frame in traceback.extract_tb(exc.__traceback__)],
                })
            except OSError:
                pass
            callback = {"action": "fail", "stage_id": lease.stage_id,
                        "payload": {**lease.credentials, "error_code": code,
                                    "retryable": bool(getattr(exc, "retryable", False))}}
            from .diagnostics import failure_diagnostic

            diagnostic = failure_diagnostic(exc, code)
            if diagnostic is not None:
                callback["payload"]["diagnostic"] = diagnostic
        finally:
            finished.set()
            thread.join(timeout=12)
            if thread.is_alive():
                guard.lose()
                raise WorkerError("STAGE_HEARTBEAT_NOT_STOPPED")
        # Write the exact callback before any network mutation. Never regenerate
        # its hash or recompute a stage merely because the response was lost.
        if self.target_job_id is not None:
            callback["job_id"] = self.target_job_id
        _write(result_path, callback)
        _write(callback_path, callback)
        _native_path(claim_path).unlink(missing_ok=True)
        self._pending_callback()
        return "completed" if callback["action"] == "complete" else "failed"

    def _wait_runtime_recovery(self, error: WorkerClientError, backoff: float) -> float | None:
        with self._presence_lock:
            self._note_outage(error)
            if (error.code != "WORKER_RECONNECT_EXHAUSTED"
                    and (not self.reconnect_wait_seconds or not self._runtime_retryable(error))):
                raise error
            now = self._monotonic()
            started, deadline = self._reconnect_started, self._runtime_deadline
            if started is None or deadline is None:
                raise error
            remaining = deadline - now
            elapsed = now - started
            observe_exhausted = remaining <= 0 and not self._reconnect_exhausted_observed
            if observe_exhausted:
                self._reconnect_exhausted_observed = True
        if remaining <= 0:
            if observe_exhausted:
                self._observe_lifecycle("reconnect-exhausted", error_code=error.code,
                                        elapsed_seconds=elapsed, remaining_seconds=0.0)
            raise WorkerClientError("WORKER_RECONNECT_EXHAUSTED") from None
        self._observe_lifecycle("reconnecting", error_code=error.code,
                                elapsed_seconds=elapsed, remaining_seconds=remaining)
        if self.stop.wait(min(backoff, remaining)):
            return None
        return min(10.0, backoff * 2)

    def _idle_wait(self, seconds: float) -> None:
        """An operator stop or executor failure must interrupt even a long poll."""
        deadline = self._monotonic() + seconds
        while not self.stop.is_set():
            if self._presence_error is not None:
                raise self._presence_error
            self._request_guard()
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                return
            with self._presence_lock:
                now = self._monotonic()
                runtime_deadline = self._runtime_deadline
            if runtime_deadline is not None:
                remaining = min(remaining, runtime_deadline - now)
            self.stop.wait(max(0, min(.05, remaining)))

    def run(self, *, poll_seconds: float = 3, stage_type: str | None = None,
            wakeup: KafkaWakeup | None = None, reconcile_seconds: float = 60) -> None:
        if type(poll_seconds) not in (int, float) or not math.isfinite(poll_seconds) or poll_seconds <= 0:
            raise WorkerError("INVALID_POLL_INTERVAL")
        if (type(reconcile_seconds) not in (int, float) or not math.isfinite(reconcile_seconds)
                or not 10 <= reconcile_seconds <= 3600):
            raise WorkerError("INVALID_RECONCILE_INTERVAL")
        # The same process owns its journal for the entire advertised lifetime.
        # Registering outside this lock could let two processes share an identity.
        with _single_worker(self.journal_dir):
            self._continuous = True
            candidate_session = str(uuid4())
            backoff = min(1.0, self.reconnect_wait_seconds / 4) if self.reconnect_wait_seconds else 1.0
            try:
                # Subscribe/assign before the initial ready drain. A notification
                # racing that drain stays pending; a pre-subscription READY row
                # is found by the drain. Kafka objects stay on their own thread.
                if wakeup is not None and not wakeup.start(self.stop, self._request_guard):
                    return
                while not self.stop.is_set():
                    try:
                        with self._client_scope(deadline=lambda: self._runtime_deadline):
                            self._request_guard()
                            self._recover_local_result()
                            self._pending_callback()
                            self._archive_abandoned_claim()
                            with self._registered(stage_type, candidate_session=candidate_session) as registered:
                                if not registered:
                                    return
                                # This UUID is now an acknowledged old session.
                                # A later failure must never adopt its attempts.
                                candidate_session = str(uuid4())
                                while not self.stop.is_set():
                                    try:
                                        if wakeup is not None:
                                            wakeup.check()
                                        with self._client_scope(deadline=lambda: self._runtime_deadline):
                                            status = self._run_once(stage_type=stage_type)
                                    except WorkerClientError as exc:
                                        if isinstance(exc, _FencedCallbackError):
                                            continue
                                        self._note_outage(exc)
                                        # A healthy, still-owned session may replay its
                                        # uncertain claim with the exact same receipt ID.
                                        if (self._presence_error is None and exc.retryable
                                                and self.reconnect_wait_seconds
                                                and self._runtime_retryable(exc)):
                                            backoff = self._wait_runtime_recovery(exc, backoff)
                                            if backoff is None:
                                                return
                                            continue
                                        raise
                                    if self._presence_error is not None:
                                        raise self._presence_error
                                    self._request_guard()
                                    self._maybe_recovered()
                                    if self._reconnect_started is None:
                                        backoff = min(1.0, self.reconnect_wait_seconds / 4)
                                    if status in {"idle", "unavailable"}:
                                        if wakeup is None:
                                            self._idle_wait(poll_seconds)
                                        else:
                                            def dispatch_guard():
                                                if self._presence_error is not None:
                                                    raise self._presence_error
                                                self._request_guard()
                                            # Notifications coalesce while busy;
                                            # no 3-second ready scan in this mode.
                                            wakeup.wait(reconcile_seconds, self.stop, dispatch_guard)
                    except WorkerClientError as exc:
                        if self.stop.is_set():
                            return
                        if isinstance(exc, _FencedCallbackError):
                            continue
                        self._note_outage(exc)
                        if exc.code == "WORKER_SESSION_EXPIRED":
                            # Java definitively fenced this candidate UUID.
                            candidate_session = str(uuid4())
                        backoff = self._wait_runtime_recovery(exc, backoff)
                        if backoff is None:
                            return
            finally:
                self._continuous = False
                if wakeup is not None:
                    wakeup.close()


ProviderTransportFactory = Callable[[StageContext, str], httpx.BaseTransport]


class AnalysisStageExecutor:
    """Existing real computation adapters with injected durable billing guard.

    There is deliberately no unbudgeted provider fallback. The transport factory
    must reserve paid submissions in Java before forwarding them to the provider.
    """

    def __init__(self, *, transport_factory: ProviderTransportFactory | None = None,
                 ffmpeg_path: str = "ffmpeg", ffprobe_path: str = "ffprobe",
                 asr_reuse_source: dict | None = None) -> None:
        self.transport_factory = transport_factory
        self.ffmpeg_path, self.ffprobe_path = ffmpeg_path, ffprobe_path
        self.asr_reuse_source = deepcopy(asr_reuse_source)

    def local_whisper_supported(self, *, guard=lambda: None) -> bool:
        from .local_whisper import validated_runtime

        try:
            validated_runtime(guard=guard)
            return self.asr_reuse_source is None
        except ASRError:
            return False

    def _execute_agent(self, context: StageContext) -> dict:
        if context.lease.required_worker_protocol == 8:
            return self._execute_paper_cut(context)
        if context.lease.required_worker_protocol == 3:
            from .agent_cached_replay import execute_cached_replay

            return execute_cached_replay(context, ffmpeg_path=self.ffmpeg_path, ffprobe_path=self.ffprobe_path)
        from .agent_visual import build_visual_answer
        from .caption_proofread import build_caption_proofread, validate_caption_context
        from .video_agent import build_video_answer

        lease, directory = context.lease, context.directory
        config = lease.config.get("agent_turn")
        caption = lease.stage_type == "CAPTION_PROOFREAD"
        visual = lease.stage_type in VISUAL_STAGES
        evidence = lease.stage_type == "AGENT_EVIDENCE"
        focus = lease.stage_type == "AGENT_VISUAL_FOCUS"
        required = {"turn_id", "session_id", "question", "source_job_id", "source_transcript_key",
                    "source_transcript_hash", "source_analysis_key", "source_analysis_hash",
                    "duration_ms", "history", "max_tool_steps"}
        if (not isinstance(config, dict) or not required.issubset(config)
                or config["source_job_id"] != lease.job_id
                or type(config["duration_ms"]) is not int or config["duration_ms"] <= 0
                or type(config["max_tool_steps"]) is not int or not (0 if caption else 1) <= config["max_tool_steps"] <= 4
                or type(lease.config.get("max_text_calls")) is not int
                or not 1 <= lease.config["max_text_calls"] <= 24
                or type(lease.config.get("max_asr_submissions")) is not int
                or lease.config["max_asr_submissions"] != 0):
            raise WorkerError("INVALID_AGENT_INPUT")
        if (evidence and config.get("evidence_mode") != "structured"
                or not evidence and "evidence_mode" in config):
            raise WorkerError("INVALID_AGENT_EVIDENCE_INPUT")
        coverage = config.get("qa_policy") == "coverage_v1"
        if ("qa_policy" in config and not coverage
                or coverage and (lease.required_worker_protocol != 6 or lease.stage_type != "SEGMENT"
                                 or visual or caption or config.get("visual_mode", "none") != "none"
                                 or config.get("kind", "VIDEO") != "VIDEO")
                or lease.required_worker_protocol == 6 and not coverage):
            raise WorkerError("INVALID_AGENT_COVERAGE_INPUT")
        if "cache_replay" in config or "replay_source_turn_id" in config or "replay_snapshot_hash" in config:
            raise WorkerError("INVALID_CACHED_REPLAY_SOURCE")
        speech = config.get("evidence_policy") == "speech_lookup_v1"
        screen = config.get("evidence_policy") == "screen_search_v1"
        if ("evidence_policy" in config and not (speech or screen)
                or speech and (not evidence or lease.required_worker_protocol != 2)
                or lease.required_worker_protocol == 2 and not speech):
            raise WorkerError("INVALID_AGENT_SPEECH_INPUT")
        if (screen and (not evidence or lease.required_worker_protocol != 4 or not isinstance(config.get("screen_context"), dict))
                or lease.required_worker_protocol == 4 and not screen or not screen and "screen_context" in config):
            raise WorkerError("INVALID_AGENT_SCREEN_INPUT")
        focus |= evidence and "focus_timestamp_ms" in config
        if caption:
            if config.get("kind") != "CAPTION" or not isinstance(config.get("caption_context"), dict) or config["history"] != []:
                raise WorkerError("INVALID_CAPTION_PROOFREAD_INPUT")
        elif config.get("kind", "VIDEO") != "VIDEO" or "caption_context" in config:
            raise WorkerError("INVALID_AGENT_INPUT")
        if visual:
            if config.get("visual_mode") != "frames" or lease.config.get("text_fallback_models", []) != []:
                raise WorkerError("INVALID_AGENT_VISUAL_INPUT")
            if not os.environ.get("LIVECUT_AGENT_VISUAL_API_KEY") or not os.environ.get("LIVECUT_AGENT_VISUAL_BASE_URL"):
                raise WorkerError("VISUAL_NOT_CONFIGURED")
        elif config.get("visual_mode", "none") != "none":
            raise WorkerError("INVALID_AGENT_VISUAL_INPUT")
        if ((focus and (type(config.get("focus_timestamp_ms")) is not int
                       or not 0 <= config["focus_timestamp_ms"] < min(config["duration_ms"], 2**53)))
                or not focus and "focus_timestamp_ms" in config):
            raise WorkerError("INVALID_AGENT_FOCUS_INPUT")
        sources = {}
        for name, stage, kind in (("transcript", "ASR", "transcript"),
                                   ("analysis", "TIMELINE", "analysis_result")):
            path = context.predecessor(stage, kind)
            expected = shared_path(context.storage_root, config[f"source_{name}_key"], must_exist=True)
            if path != expected or sha256(path, guard=context.guard.check) != config[f"source_{name}_hash"]:
                raise WorkerError("SOURCE_HASH_MISMATCH")
            sources[name] = _read(path) if name == "analysis" else json.loads(
                _native_path(path).read_text(encoding="utf-8"))
        analysis, transcript = sources["analysis"], sources["transcript"]
        if caption and analysis.get("analysis_mode") != "topics":
            validate_analysis_result(analysis)
        else:
            validate_topic_result(analysis)
        if (analysis.get("job_id") != lease.job_id or analysis.get("video_id") != lease.video_id
                or analysis.get("analysis_generation") != lease.generation
                or analysis.get("duration_ms") != config["duration_ms"]
                or analysis.get("utterances") != transcript):
            raise WorkerError("INVALID_AGENT_INPUT")
        if caption:
            validate_caption_context(config["caption_context"], transcript, config["duration_ms"], config["source_transcript_hash"])
        screen_index = None
        if screen:
            from .agent_screen import load_screen_context

            if config["screen_context"].get("analysis") != {"key": config["source_analysis_key"], "sha256": config["source_analysis_hash"]}:
                raise WorkerError("AGENT_SCREEN_SOURCE_INVALID")
            screen_index = load_screen_context(context.storage_root, config["screen_context"], job_id=lease.job_id,
                video_id=lease.video_id, generation=lease.generation, source_hash=lease.source_hash,
                duration_ms=config["duration_ms"], analysis=analysis, predecessors=lease.artifacts, guard=context.guard.check)
        if self.transport_factory is None:
            raise WorkerError("DURABLE_BUDGET_REQUIRED")
        embedder = None
        if not (speech or screen) and os.environ.get("LIVECUT_INTENT_EMBEDDING_DIR"):
            from .intent_embedding import LocalIntentEmbedder

            context.guard.check()
            embedder = LocalIntentEmbedder(os.environ["LIVECUT_INTENT_EMBEDDING_DIR"])

        def bound_timeout(request: httpx.Request) -> None:
            context.guard.check()
            remaining = context.guard.remaining_seconds()
            request.extensions["timeout"] = {"connect": min(30, remaining), "read": min(300, remaining),
                                              "write": min(30, remaining), "pool": min(30, remaining)}

        text_transport = self.transport_factory(context, "text")
        with httpx.Client(transport=text_transport, timeout=min(300, context.guard.remaining_seconds()),
                          event_hooks={"request": [bound_timeout]}, follow_redirects=False, trust_env=False) as client:
            from .text_resilience import ResilientTextTransport

            client.livecut_resumable_text = isinstance(text_transport, ResilientTextTransport)
            options = dict(session_id=config["session_id"], turn_id=config["turn_id"], job_id=lease.job_id,
                video_id=lease.video_id, source_hash=lease.source_hash, transcript_hash=config["source_transcript_hash"],
                model=lease.config["text_model"], max_calls=lease.config["max_text_calls"],
                max_tool_steps=min(config["max_tool_steps"], lease.config["max_text_calls"] - 1) if caption else config["max_tool_steps"],
                client=client, base_url=os.environ.get("LIVECUT_TEXT_BASE_URL"),
                dense_embedder=embedder, embedding_model_id=embedder.model_id if embedder else None,
                index_cache_dir=_native_path(context.storage_root / "cache" / "intent-index-v1"), guard=context.guard.check)
            if caption:
                budget_reader = getattr(text_transport, "caption_text_budget", None)
                options["budget_remaining"] = budget_reader if callable(budget_reader) else lambda: None
                options["max_request_attempts"] = text_transport.policy.max_attempts if isinstance(text_transport, ResilientTextTransport) else 1
                build_caption_proofread(transcript, config["duration_ms"], config["question"], config["caption_context"],
                                        _native_path(directory), **options)
            elif visual:
                options["base_url"] = os.environ.get("LIVECUT_AGENT_VISUAL_BASE_URL")
                options["api_key"] = os.environ.get("LIVECUT_AGENT_VISUAL_API_KEY")
                options["ffmpeg_path"] = self.ffmpeg_path
                options["ffprobe_path"] = self.ffprobe_path
                options["media_info"] = _read(context.predecessor("MEDIA", "media_info"))
                if focus:
                    options["focus_timestamp_ms"] = config["focus_timestamp_ms"]
                if evidence:
                    options["evidence_mode"] = "structured"
                if speech:
                    options["evidence_policy"] = "speech_lookup_v1"
                if screen:
                    options.update(evidence_policy="screen_search_v1", screen_index=screen_index)
                options["budget_remaining"] = getattr(text_transport, "visual_text_budget", lambda: None)
                options["max_request_attempts"] = text_transport.policy.max_attempts if isinstance(text_transport, ResilientTextTransport) else 1
                build_visual_answer(transcript, analysis["segments"], config["duration_ms"], config["question"],
                                    _native_path(directory), source=_native_path(shared_path(context.storage_root, lease.source_key, must_exist=True)),
                                    history=config["history"], **options)
            else:
                if coverage:
                    options["qa_policy"] = "coverage_v1"
                    options["budget_remaining"] = getattr(text_transport, "coverage_text_budget", lambda: None)
                    options["max_request_attempts"] = text_transport.policy.max_attempts if isinstance(text_transport, ResilientTextTransport) else 1
                build_video_answer(transcript, analysis["segments"], config["duration_ms"], config["question"],
                                   _native_path(directory), history=config["history"], **options)
        context.guard.check()
        artifacts = [context.artifact("caption_proofread" if caption else "agent_answer",
                                      directory / ("caption-proofread.json" if caption else "agent-answer.json"))]
        if visual:
            result = _read(directory / "agent-answer.json")
            artifacts.extend(context.artifact("agent_visual_frame", directory / "visual-frames" / (frame["frame_id"] + ".jpg")) for frame in result["visual_evidence"])
        if _native_path(directory / "text-execution-trace.json").is_file():
            artifacts.append(context.artifact("text_execution_trace", directory / "text-execution-trace.json"))
        return {"schema_version": 1, "job_id": lease.job_id, "video_id": lease.video_id,
                "analysis_generation": lease.generation, "stage_id": lease.stage_id,
                "stage_type": lease.stage_type, "attempt": lease.attempt, "run_token": lease.run_token,
                "input_sha256": lease.source_hash, "data_kind": "model_result", "review_status": "DRAFT",
                "artifacts": artifacts}

    def _execute_paper_cut(self, context: StageContext) -> dict:
        from .paper_cut_suggestion import generate_proposal

        lease, directory = context.lease, context.directory
        config = lease.config["agent_turn"]
        if (config.get("kind") != "PAPER_CUT" or lease.stage_type != "SEGMENT"
                or lease.config.get("max_text_calls") != 2 or lease.config.get("max_asr_submissions") != 0):
            raise WorkerError("INVALID_PAPER_CUT_INPUT")
        if self.transport_factory is None:
            raise WorkerError("DURABLE_BUDGET_REQUIRED")
        with httpx.Client(transport=self.transport_factory(context, "text"),
                          timeout=min(90, context.guard.remaining_seconds()), follow_redirects=False, trust_env=False) as client:
            result = generate_proposal(config["paper_context"], config["turn_id"], lease.config["text_model"],
                                       client, _native_path(directory / "paper"), context.guard.check)
        context.guard.check()
        path = directory / "paper-cut-suggestion.json"
        _write(path, result)
        artifacts = [context.artifact("paper_cut_suggestion", path)]
        trace = directory / "text-execution-trace.json"
        if _native_path(trace).is_file():
            artifacts.append(context.artifact("text_execution_trace", trace))
        return {"schema_version": 1, "job_id": lease.job_id, "video_id": lease.video_id,
                "analysis_generation": lease.generation, "stage_id": lease.stage_id, "stage_type": lease.stage_type,
                "attempt": lease.attempt, "run_token": lease.run_token, "input_sha256": lease.source_hash,
                "data_kind": "model_result", "review_status": "DRAFT", "artifacts": artifacts}

    def _execute_intent(self, context: StageContext) -> dict:
        from .clip_independent_review import REVIEW_MODE, REVIEW_PROTOCOL, configured_reviewer
        from .intent import build_clip_plan

        lease, directory = context.lease, context.directory
        anchored = lease.stage_type == "ANCHOR_CLIP"
        with_vision = lease.required_worker_protocol in VISUAL_ROUGH_CUT_PROTOCOLS
        with_screen = lease.required_worker_protocol == VISUAL_ROUGH_CUT_SCREEN_PROTOCOL
        with_focus = with_screen or lease.required_worker_protocol == VISUAL_ROUGH_CUT_FOCUS_PROTOCOL
        with_long_cue_windows = with_focus or lease.required_worker_protocol == VISUAL_ROUGH_CUT_LONG_CUE_PROTOCOL
        with_evidence = with_long_cue_windows or lease.required_worker_protocol == VISUAL_ROUGH_CUT_EVIDENCE_PROTOCOL
        with_comparison = with_evidence or lease.required_worker_protocol == VISUAL_ROUGH_CUT_COMPARISON_PROTOCOL
        with_guidance = with_comparison or lease.required_worker_protocol == VISUAL_ROUGH_CUT_GUIDANCE_PROTOCOL
        config = lease.config.get("clip_request")
        required = {"request_id", "instruction", "source_job_id", "source_transcript_key",
                    "source_transcript_hash", "duration_ms", "max_text_calls", "text_model_id"}
        if (not isinstance(config, dict) or not required.issubset(config)
                or config["source_job_id"] != lease.job_id
                or type(config["max_text_calls"]) is not int or not 1 <= config["max_text_calls"] <= 24
                or type(config["duration_ms"]) is not int or config["duration_ms"] <= 0):
            raise WorkerError("INVALID_INTENT_INPUT")
        if (("screen_context" in config) != with_screen
                or with_screen and not isinstance(config["screen_context"], dict)):
            raise WorkerError("INVALID_INTENT_INPUT")
        if (anchored and (not isinstance(config.get("answer_source"), dict)
                         or lease.config.get("max_asr_submissions") != 0
                         or type(lease.config.get("max_asr_submissions")) is not int
                         or type(lease.config.get("max_text_calls")) is not int
                         or lease.config.get("max_text_calls") != config["max_text_calls"]
                         or lease.config.get("text_model") != config["text_model_id"])
                or not anchored and "answer_source" in config):
            raise WorkerError("INVALID_ANCHOR_CLIP_INPUT")
        if anchored and ((config["answer_source"].get("schema_version") == "1.1")
                         != (lease.required_worker_protocol == 5)):
            raise WorkerError("INVALID_ANCHOR_CLIP_INPUT")
        review_options = {}
        if ("review_mode" in config or "review_model_id" in config) != (lease.required_worker_protocol == REVIEW_PROTOCOL):
            raise WorkerError("INVALID_CLIP_REVIEW_CONFIGURATION")
        if lease.required_worker_protocol == REVIEW_PROTOCOL:
            reviewer = configured_reviewer()
            if (config.get("review_mode") != REVIEW_MODE or anchored or reviewer is None
                    or reviewer[0] != config.get("review_model_id")):
                raise WorkerError("INVALID_CLIP_REVIEW_CONFIGURATION")
            review_options = dict(zip(("review_model", "review_endpoint", "review_key"), reviewer, strict=True))
        transcript_path = context.predecessor("ASR", "transcript")
        expected_path = shared_path(context.storage_root, config["source_transcript_key"], must_exist=True)
        if (transcript_path != expected_path
                or sha256(transcript_path, guard=context.guard.check) != config["source_transcript_hash"]):
            raise WorkerError("SOURCE_HASH_MISMATCH")
        media = _read(context.predecessor("MEDIA", "media_info"))
        if media.get("duration_ms") != config["duration_ms"]:
            raise WorkerError("INVALID_INTENT_INPUT")
        transcript = json.loads(_native_path(transcript_path).read_text(encoding="utf-8"))
        screen_index = None
        if with_screen:
            from .agent_screen import load_screen_context

            analysis_path = context.predecessor("TIMELINE", "analysis_result")
            reference = config["screen_context"].get("analysis")
            if (not isinstance(reference, dict) or set(reference) != {"key", "sha256"}
                    or analysis_path != shared_path(context.storage_root, reference["key"], must_exist=True)
                    or sha256(analysis_path, guard=context.guard.check) != reference["sha256"]):
                raise WorkerError("AGENT_SCREEN_SOURCE_INVALID")
            analysis = _read(analysis_path)
            validate_topic_result(analysis)
            if (analysis.get("job_id") != lease.job_id or analysis.get("video_id") != lease.video_id
                    or analysis.get("analysis_generation") != lease.generation
                    or analysis.get("duration_ms") != config["duration_ms"]
                    or analysis.get("utterances") != transcript):
                raise WorkerError("AGENT_SCREEN_SOURCE_INVALID")
            screen_index = load_screen_context(context.storage_root, config["screen_context"], job_id=lease.job_id,
                video_id=lease.video_id, generation=lease.generation, source_hash=lease.source_hash,
                duration_ms=config["duration_ms"], analysis=analysis, predecessors=lease.artifacts, guard=context.guard.check)
        if anchored:
            from .anchor_clip import validate_answer_source
            from .segmentation import _inputs

            validate_answer_source(config["answer_source"], _inputs(transcript, config["duration_ms"]),
                config["duration_ms"], expected={"job_id": lease.job_id, "video_id": lease.video_id,
                    "source_hash": lease.source_hash, "transcript_hash": config["source_transcript_hash"]})
        if self.transport_factory is None:
            raise WorkerError("DURABLE_BUDGET_REQUIRED")
        embedder = None
        if not anchored and os.environ.get("LIVECUT_INTENT_EMBEDDING_DIR"):
            from .intent_embedding import LocalIntentEmbedder

            context.guard.check()
            embedder = LocalIntentEmbedder(os.environ["LIVECUT_INTENT_EMBEDDING_DIR"])

        def bound_timeout(request: httpx.Request) -> None:
            context.guard.check()
            remaining = context.guard.remaining_seconds()
            request.extensions["timeout"] = {"connect": min(30, remaining), "read": min(300, remaining),
                                              "write": min(30, remaining), "pool": min(30, remaining)}

        scouted: dict[tuple[int, int], dict | None] = {}

        def scout_candidate(start_ms: int, end_ms: int) -> dict | None:
            from .rough_cut_visual import _scout_transition, candidate_bounds

            context.guard.check()
            if not candidate_bounds({"start_ms": start_ms, "end_ms": end_ms}, config["duration_ms"]):
                raise WorkerError("INVALID_VISUAL_ROUGH_CUT_INPUT")
            interval = start_ms, end_ms
            if interval not in scouted:
                source = _native_path(shared_path(context.storage_root, lease.source_key, must_exist=True))
                scouted[interval] = _scout_transition(source, start_ms, end_ms, ffmpeg_path=self.ffmpeg_path,
                                                      guard=context.guard.check)
            context.guard.check()
            return deepcopy(scouted[interval])

        def use_visual_tool(factory, *args):
            profile = configured_clip_vision()
            if profile is None or profile[0] != config["visual_model_id"]:
                return None
            model, endpoint, key = profile

            def visual_deadline(request):
                bound_timeout(request)
                request.extensions["livecut_deadline_at"] = time.monotonic() + min(90, context.guard.remaining_seconds())
                request.extensions["livecut_guard"] = context.guard.check

            with httpx.Client(transport=self.transport_factory(context, "clip-vision"), follow_redirects=False,
                              timeout=min(90, context.guard.remaining_seconds()),
                              event_hooks={"request": [visual_deadline]}) as vision_client:
                tool = factory(
                    source=_native_path(shared_path(context.storage_root, lease.source_key, must_exist=True)),
                    output_dir=_native_path(directory), source_hash=lease.source_hash, duration_ms=config["duration_ms"],
                    client=vision_client, model=model, api_key=key, base_url=endpoint, guard=context.guard.check,
                    ffmpeg_path=self.ffmpeg_path, ffprobe_path=self.ffprobe_path, media_info=media,
                    scout=scout_candidate if with_guidance else None)
                return tool(*args)

        def check_candidate(brief, goal, candidate, question):
            from .rough_cut_visual import build_visual_tool

            result = use_visual_tool(build_visual_tool, brief, goal, candidate, question)
            return result if result is not None else {
                "status": "UNAVAILABLE", "summary": "本执行器的视觉模型配置与请求不一致。", "frames": [],
            }

        def compare_candidates(brief, goal, primary, alternative, question):
            from .rough_cut_visual import build_visual_comparison_tool

            result = use_visual_tool(build_visual_comparison_tool, brief, goal, primary, alternative, question)
            if result is not None:
                return result
            unavailable = {"status": "UNAVAILABLE", "summary": "本执行器的视觉模型配置与请求不一致。", "frames": []}
            return unavailable, unavailable

        options = {}
        rough_cut = lease.required_worker_protocol in ROUGH_CUT_PROTOCOLS
        if with_vision or rough_cut:
            options["topic_hints"] = config["topic_hints"]
        if rough_cut and (profile := _local_prompt_profile(context, "intent")):
            options["local_prompt_profile"] = profile
        if lease.required_worker_protocol in ROUGH_CUT_CHAPTER_PROTOCOLS:
            options["stitch_chapter_context"] = True
        if lease.required_worker_protocol in {ROUGH_CUT_BRIDGE_PROTOCOL, *ROUGH_CUT_DURATION_PROTOCOLS}:
            options["extend_chapter_context"] = True
        if lease.required_worker_protocol in ROUGH_CUT_DURATION_PROTOCOLS:
            options["plan_duration_together"] = True
        if lease.required_worker_protocol in ROUGH_CUT_SHARED_PROTOCOLS:
            options["offer_shared_duration_ranges"] = True
        if lease.required_worker_protocol in ROUGH_CUT_OPTIONS_PROTOCOLS:
            options["select_duration_option"] = True
        if lease.required_worker_protocol in ROUGH_CUT_REPAIR_PROTOCOLS:
            options["focus_duration_repair"] = True
        if lease.required_worker_protocol in ROUGH_CUT_OPENING_PROTOCOLS:
            options["offer_opening_context"] = True
        if lease.required_worker_protocol in ROUGH_CUT_EXCLUSIONS_PROTOCOLS:
            options["preserve_duration_exclusions"] = True
        if lease.required_worker_protocol in ROUGH_CUT_DURATION_PHRASES_PROTOCOLS:
            options["parse_compound_duration"] = True
        if lease.required_worker_protocol in ROUGH_CUT_CONTIGUOUS_PROTOCOLS:
            options["join_touching_parts"] = True
        if lease.required_worker_protocol == ROUGH_CUT_SOURCE_TRIM_PROTOCOL:
            options["trim_duration_source"] = True
        if with_vision:
            options["visual_tool"] = check_candidate
        if with_guidance:
            options.update(visual_guidance_version=4 if with_comparison else 3, visual_scout=scout_candidate)
        if with_comparison:
            options["visual_comparison_tool"] = compare_candidates
        if with_evidence:
            options["visual_guidance_version"] = 6 if with_long_cue_windows else 5
        if with_focus:
            options["visual_guidance_version"] = 7
        if with_screen:
            options.update(visual_guidance_version=8, screen_index=screen_index)
        frames = []
        text_transport = self.transport_factory(context, "text")
        with httpx.Client(transport=text_transport,
                          timeout=min(300, context.guard.remaining_seconds()),
                          event_hooks={"request": [bound_timeout]}, follow_redirects=False, trust_env=False) as client:
            from .text_resilience import ResilientTextTransport

            client.livecut_resumable_text = isinstance(text_transport, ResilientTextTransport)
            if anchored:
                from .anchor_clip import build_anchor_clip_plan

                build_anchor_clip_plan(transcript, config["duration_ms"], config["instruction"],
                    config["answer_source"], _native_path(directory), request_id=config["request_id"],
                    job_id=lease.job_id, video_id=lease.video_id, source_hash=lease.source_hash,
                    transcript_hash=config["source_transcript_hash"], model=config["text_model_id"],
                    max_calls=config["max_text_calls"], client=client,
                    base_url=os.environ.get("LIVECUT_TEXT_BASE_URL"), guard=context.guard.check)
            else:
                plan = build_clip_plan(transcript, config["duration_ms"], config["instruction"], _native_path(directory),
                    request_id=config["request_id"], job_id=lease.job_id, video_id=lease.video_id,
                    source_hash=lease.source_hash, transcript_hash=config["source_transcript_hash"],
                    model=config["text_model_id"], max_calls=config["max_text_calls"], client=client,
                    base_url=os.environ.get("LIVECUT_TEXT_BASE_URL"), dense_embedder=embedder,
                    embedding_model_id=embedder.model_id if embedder else None,
                    output_policy=config.get("output_policy"),
                    component_candidates_enabled=config.get("component_candidates_enabled") is True,
                    index_cache_dir=_native_path(context.storage_root / "cache" / "intent-index-v1"),
                    **review_options, **options)
                if with_vision:
                    provenance = plan["provenance"]
                    if comparison := provenance.get("visual_comparison"):
                        frames = comparison["primary"]["frames"] + comparison["alternative"]["frames"]
                    else:
                        frames = provenance["visual_review"]["frames"]
        context.guard.check()
        artifacts = [context.artifact(kind, directory / filename) for kind, filename in (
            ("clip_plan", "clip-plan.json"), ("retrieval_index", "retrieval-index.json"),
            ("retrieval_trace", "retrieval-trace.json"))]
        artifacts.extend(context.artifact("clip_visual_frame", directory / "visual-frames" / (frame["frame_id"] + ".jpg"))
                         for frame in frames)
        if _native_path(directory / "text-execution-trace.json").is_file():
            artifacts.append(context.artifact("text_execution_trace", directory / "text-execution-trace.json"))
        return {"schema_version": 1, "job_id": lease.job_id, "video_id": lease.video_id,
                "analysis_generation": lease.generation, "stage_id": lease.stage_id,
                "stage_type": lease.stage_type, "attempt": lease.attempt, "run_token": lease.run_token,
                "input_sha256": lease.source_hash, "data_kind": "model_result", "review_status": "DRAFT",
                "artifacts": artifacts}

    def __call__(self, context: StageContext) -> dict:
        if context.lease.stage_type == "EXPORT_CLIP":
            from .worker_export import ExportStageExecutor

            return ExportStageExecutor(ffmpeg_path=self.ffmpeg_path,
                                       ffprobe_path=self.ffprobe_path)(context)
        context.guard.check()
        lease, directory = context.lease, context.directory
        config = lease.config
        protocol = 1 if lease.required_worker_protocol is None else lease.required_worker_protocol
        if (not srt_claim_matches(config, lease.stage_type, protocol)
                or not chunked_asr_claim_matches(config, lease.stage_type, protocol)
                or not local_whisper_claim_matches(config, lease.stage_type, protocol)):
            raise WorkerError("INVALID_WORKER_PROTOCOL")
        if "preparation_reuse" in config and self.asr_reuse_source is not None:
            raise WorkerError("PREPARATION_REUSE_CONFLICT")
        preparation_copy = lease.stage_type in {"MEDIA", "ASR"} and "preparation_reuse" in config
        # Preparation-copy stages verify the source while copying it.
        source = context.source_path(verify=not preparation_copy)
        if "agent_turn" in config and "clip_request" in config:
            raise WorkerError("INVALID_AGENT_INPUT")
        if lease.stage_type == "ANCHOR_CLIP":
            if "clip_request" not in config or "agent_turn" in config:
                raise WorkerError("INVALID_ANCHOR_CLIP_INPUT")
            return self._execute_intent(context)
        if lease.stage_type == VISUAL_ROUGH_CUT_STAGE:
            if lease.required_worker_protocol not in VISUAL_ROUGH_CUT_PROTOCOLS or "clip_request" not in config:
                raise WorkerError("INVALID_VISUAL_ROUGH_CUT_INPUT")
            return self._execute_intent(context)
        if lease.stage_type == "CAPTION_PROOFREAD":
            if "agent_turn" not in config or "clip_request" in config:
                raise WorkerError("INVALID_CAPTION_PROOFREAD_INPUT")
            return self._execute_agent(context)
        if lease.stage_type in VISUAL_STAGES:
            if "agent_turn" not in config or "clip_request" in config:
                raise WorkerError("INVALID_AGENT_VISUAL_INPUT")
            return self._execute_agent(context)
        if lease.stage_type == "SEGMENT" and "clip_request" in config:
            return self._execute_intent(context)
        if lease.stage_type == "SEGMENT" and "agent_turn" in config:
            return self._execute_agent(context)
        artifacts: list[dict] = []
        if preparation_copy:
            from .preparation_reuse import reuse_preparation

            artifacts = reuse_preparation(context, config["preparation_reuse"])
        elif lease.stage_type == "MEDIA":
            info = probe_media(_native_path(source), ffprobe_path=self.ffprobe_path,
                               timeout_seconds=min(30, context.guard.remaining_seconds()),
                               guard=context.guard.check)
            context.guard.check()
            audio = directory / "audio.wav"
            extract_wav = protocol != SILENT_SRT_PROTOCOL or info.audio_codec is not None
            if extract_wav:
                extract_audio(_native_path(source), _native_path(audio), ffmpeg_path=self.ffmpeg_path,
                              ffprobe_path=self.ffprobe_path,
                              timeout_seconds=min(300, context.guard.remaining_seconds()),
                              guard=context.guard.check)
            else:
                _require_aligned_timeline(info)
            media_path = directory / "media-info.json"
            _write(media_path, {key: value for key, value in asdict(info).items() if key != "path"},
                   guard=context.guard.check)
            artifacts = [context.artifact("media_info", media_path)]
            if extract_wav:
                artifacts.append(context.artifact("audio", audio))
        elif lease.stage_type == "ASR" and protocol == UPLOADED_SRT_PROTOCOL:
            if self.asr_reuse_source is not None:
                raise WorkerError("PREPARATION_REUSE_CONFLICT")
            media = _read(context.predecessor("MEDIA", "media_info"))
            rows = validate_srt_rows(config[UPLOADED_SRT_CUES], media.get("duration_ms"))
            output = directory / "asr" / "transcript.json"
            _write(output, rows, guard=context.guard.check)
            artifacts = [context.artifact("transcript", output)]
        elif lease.stage_type == "ASR" and protocol in LOCAL_WHISPER_PROTOCOLS:
            from .local_whisper import transcribe_local

            if self.asr_reuse_source is not None:
                raise WorkerError("PREPARATION_REUSE_CONFLICT")
            transcript, runtime = transcribe_local(context)
            artifacts = [context.artifact("transcript", transcript), context.artifact("asr_runtime", runtime)]
        elif lease.stage_type == "ASR" and protocol == CHUNKED_ASR_PROTOCOL:
            from .asr_chunks import transcribe_chunks

            if self.asr_reuse_source is not None or self.transport_factory is None:
                raise WorkerError("DURABLE_BUDGET_REQUIRED")
            output = transcribe_chunks(context, self.transport_factory)
            artifacts = [context.artifact("transcript", output)]
        elif lease.stage_type == "ASR":
            audio = context.predecessor("MEDIA", "audio")
            context.provider_input_hash = sha256(audio, guard=context.guard.check)
            if self.asr_reuse_source is not None:
                from .asr_reuse import reuse_asr

                artifacts = reuse_asr(context, self.asr_reuse_source, audio)
            else:
                if self.transport_factory is None:
                    raise WorkerError("DURABLE_BUDGET_REQUIRED")
                transport = self.transport_factory(context, "asr")
                transcribe_file(_native_path(audio), _native_path(directory / "asr"), transport=transport,
                                model=config.get("asr_model", "paraformer-v2"),
                                timeout_seconds=context.guard.remaining_seconds(),
                                request_timeout_seconds=min(30, context.guard.remaining_seconds()),
                                base_url=os.environ.get("LIVECUT_ASR_BASE_URL"))
                artifacts = [context.artifact("transcript", directory / "asr" / "transcript.json")]
        elif lease.stage_type == "SEGMENT":
            media = _read(context.predecessor("MEDIA", "media_info"))
            transcript = json.loads(_native_path(context.predecessor("ASR", "transcript")).read_text(encoding="utf-8"))
            observations = []
            visual_artifacts: list[dict] = []
            observer_id = "unspecified-observer"
            if config.get("visual_provider", "ocr") == "ocr":
                cached = cached_observe_video_ocr(
                    _native_path(source), _native_path(directory / "ocr"), duration_ms=media["duration_ms"],
                    cache_root=_native_path(context.storage_root / "cache" / "ocr-v1"),
                    ffmpeg_path=self.ffmpeg_path, guard=context.guard.check,
                    sampling_policy=config.get("ocr_sampling", "prefix"),
                    max_frames=config.get("ocr_max_frames", 16),
                )
                observations = cached.observations
                context.guard.check()
                provenance_path = directory / "ocr" / "cache-provenance.json"
                _write(provenance_path, cached.provenance)
                visual_artifacts = [
                    context.artifact("ocr_cache_provenance", provenance_path),
                    context.artifact("ocr_observations", directory / "ocr" / "observations.json"),
                    context.artifact("ocr_frames", directory / "ocr" / "frames.json"),
                    context.artifact("ocr_state", directory / "ocr" / "ocr-state.json"),
                ]
                visual_artifacts.extend(context.artifact(
                    f"ocr_frame_{index + 1:06d}", directory / "ocr" / item["object_key"])
                    for index, item in enumerate(observations))
                observer_id = ocr_model_id()
            elif config.get("visual_provider") != "none":
                raise WorkerError("UNSUPPORTED_VISUAL_PROVIDER")
            # Persist frame keys relative to the shared root so Java/frontend can
            # serve them without exposing Windows paths.
            observations = [dict(item, object_key=context.artifact(
                "frame", directory / "ocr" / item["object_key"])["key"]) for item in observations]
            if self.transport_factory is None:
                raise WorkerError("DURABLE_BUDGET_REQUIRED")
            context.guard.check()
            topics = config.get("analysis_mode", "commerce") == "topics"

            def bound_topic_timeout(request: httpx.Request) -> None:
                # Generation may be slow; refresh every wait limit against the
                # current stage deadline before the budget transport dispatches.
                remaining = context.guard.remaining_seconds()
                request.extensions["timeout"] = {
                    "connect": min(30, remaining), "read": min(300, remaining),
                    "write": min(30, remaining), "pool": min(30, remaining),
                }

            text_transport = self.transport_factory(context, "text")
            with httpx.Client(transport=text_transport,
                              timeout=min(300 if topics else 120, context.guard.remaining_seconds()),
                              event_hooks={"request": [bound_topic_timeout]} if topics else None,
                              follow_redirects=False, trust_env=False) as client:
                from .text_resilience import ResilientTextTransport

                client.livecut_resumable_text = isinstance(text_transport, ResilientTextTransport)
                if topics:
                    profile = _local_prompt_profile(context, "topics")
                    discover_topics(
                        transcript, media["duration_ms"], _native_path(directory), client=client,
                        model=config.get("text_model", "qwen-plus"), video_id=lease.video_id,
                        job_id=lease.job_id, asr_model_id=config.get("asr_model", "paraformer-v2"),
                        analysis_generation=lease.generation,
                        max_calls=config.get("max_text_calls", 12), visual_observations=observations,
                        base_url=os.environ.get("LIVECUT_TEXT_BASE_URL"), local_prompt_profile=profile,
                        window_progress=context.topic_window_progress)
                elif config.get("analysis_mode", "commerce") == "commerce":
                    discover_products(
                        transcript, media["duration_ms"], _native_path(directory), client=client,
                        model=config.get("text_model", "qwen-plus"), video_id=lease.video_id,
                        job_id=lease.job_id, asr_model_id=config.get("asr_model", "paraformer-v2"),
                        analysis_generation=lease.generation,
                        max_calls=config.get("max_text_calls", 12), visual_observations=observations,
                        visual_model_id=observer_id, two_pass=True,
                        base_url=os.environ.get("LIVECUT_TEXT_BASE_URL"),
                    )
                else:
                    raise WorkerError("UNSUPPORTED_ANALYSIS_MODE")
            artifacts = [context.artifact("analysis_result", directory / "analysis-result.json"),
                         *visual_artifacts]
            if _native_path(directory / "text-execution-trace.json").is_file():
                artifacts.append(context.artifact("text_execution_trace", directory / "text-execution-trace.json"))
        elif lease.stage_type == "TIMELINE":
            result_path = context.predecessor("SEGMENT", "analysis_result")
            result = _read(result_path)
            if config.get("analysis_mode", "commerce") == "topics":
                validate_topic_result(result)
            elif config.get("analysis_mode", "commerce") == "commerce":
                validate_analysis_result(result)
            else:
                raise WorkerError("UNSUPPORTED_ANALYSIS_MODE")
            if (result.get("data_kind") != "model_result" or result.get("job_id") != lease.job_id
                    or result.get("video_id") != lease.video_id
                    or result.get("analysis_generation") != lease.generation
                    or result.get("review_status") != "DRAFT"):
                raise WorkerError("ARTIFACT_INPUT_MISMATCH")
            _write(directory / "analysis-result.json", result)
            artifacts = [context.artifact("analysis_result", directory / "analysis-result.json")]
        context.guard.check()
        return {"schema_version": 1, "job_id": lease.job_id, "stage_id": lease.stage_id,
                "video_id": lease.video_id, "analysis_generation": lease.generation,
                "stage_type": lease.stage_type, "attempt": lease.attempt,
                "run_token": lease.run_token,
                "input_sha256": lease.source_hash, "data_kind": "model_result",
                "review_status": "DRAFT", "artifacts": artifacts}
