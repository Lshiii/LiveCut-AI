"""Generic execution protocol negotiation is read-only and fail-closed."""
import copy
import json
import threading
from contextlib import closing, contextmanager
from uuid import uuid4

import httpx
import pytest
from livecut.clip_rough_cut_protocol import MAX_WORKER_PROTOCOL
from livecut.worker import Lease, WorkerError
from livecut.worker_client import WorkerClient, WorkerClientError
from test_worker import claim
from test_worker_presence import PresenceClient, worker


@pytest.mark.parametrize("new_protocols", [(), (5,), (6,), (5, 6), (7,), (5, 6, 7), (7, 8), (7, 8, 10),
                                           (10, 20), (10, 20, 21), (10, 20, 21, 22), (10, 20, 21, 22, 23),
                                           (10, 20, 21, 22, 23, 24), (10, 20, 21, 22, 23, 24, 25),
                                           (10, 20, 21, 22, 23, 24, 25, 26),
                                           (10, 20, 21, 22, 23, 24, 25, 26, 27),
                                           (10, 20, 21, 22, 23, 24, 25, 26, 27, 28),
                                           (10, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29),
                                           (10, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30),
                                           (10, *range(20, 31), 34), (10, *range(20, 31), 34, 37),
                                           (10, *range(20, 31), 34, 37, 38),
                                           (10, *range(20, 31), 34, 37, 38, 39),
                                           (10, *range(20, 31), 34, 37, 38, 39, 40)])
def test_context_bootstrap_advertises_only_exact_supported_versions(new_protocols):
    paths = []
    def receive(request):
        paths.append(request.url.path)
        routes = {"/api/agent-capabilities/speech-lookup": ("speech_lookup_supported", 2),
                  "/api/clip-capabilities/anchor-context": ("anchor_context_supported", 5),
                  "/api/agent-capabilities/text-coverage": ("text_coverage_supported", 6),
                  "/api/clip-capabilities/single-montage": ("single_montage_supported", 7),
                  "/api/clip-capabilities/paper-cut-suggestions": ("paper_cut_supported", 8),
                  "/api/clip-capabilities/whole-video-rough-cut": ("whole_video_rough_cut_supported", 10),
                  "/api/clip-capabilities/whole-video-rough-cut-context": ("whole_video_rough_cut_context_supported", 20),
                  "/api/clip-capabilities/whole-video-rough-cut-bridge": ("whole_video_rough_cut_bridge_supported", 21),
                  "/api/clip-capabilities/whole-video-rough-cut-duration": ("whole_video_rough_cut_duration_supported", 22),
                  "/api/clip-capabilities/whole-video-rough-cut-shared": ("whole_video_rough_cut_shared_supported", 23),
                  "/api/clip-capabilities/whole-video-rough-cut-options": ("whole_video_rough_cut_options_supported", 24),
                  "/api/clip-capabilities/whole-video-rough-cut-repair": ("whole_video_rough_cut_repair_supported", 25),
                  "/api/clip-capabilities/whole-video-rough-cut-opening": ("whole_video_rough_cut_opening_supported", 26),
                  "/api/clip-capabilities/whole-video-rough-cut-exclusions": ("whole_video_rough_cut_exclusions_supported", 27),
                  "/api/clip-capabilities/whole-video-rough-cut-duration-phrases": ("whole_video_rough_cut_duration_phrases_supported", 28),
                  "/api/clip-capabilities/whole-video-rough-cut-contiguous": ("whole_video_rough_cut_contiguous_supported", 29),
                  "/api/clip-capabilities/whole-video-rough-cut-source-trim": ("whole_video_rough_cut_source_trim_supported", 30),
                  "/api/clip-capabilities/whole-video-rough-cut-coverage": ("whole_video_rough_cut_coverage_supported", 34),
                  "/api/clip-capabilities/whole-video-rough-cut-indexed": ("whole_video_rough_cut_indexed_supported", 37),
                  "/api/clip-capabilities/whole-video-rough-cut-editorial": ("whole_video_rough_cut_editorial_supported", 39),
                  "/api/clip-capabilities/whole-video-rough-cut-demonstration": (
                      "whole_video_rough_cut_demonstration_supported", 40),
                  "/api/job-capabilities/transcript-index": ("transcript_index_supported", 38)}
        entry = routes.get(request.url.path)
        if entry and entry[1] in (2, *new_protocols):
            return httpx.Response(200, json={entry[0]: True, "worker_protocol": entry[1]})
        return httpx.Response(404)
    with closing(WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        assert client.worker_protocol_versions() == (1, 2, *new_protocols)
    assert "/api/clip-capabilities/anchor-context" in paths
    assert ("/api/clip-capabilities/whole-video-rough-cut-context" in paths) == (10 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-bridge" in paths) == (20 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-duration" in paths) == (21 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-shared" in paths) == (22 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-options" in paths) == (23 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-repair" in paths) == (24 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-opening" in paths) == (25 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-exclusions" in paths) == (26 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-duration-phrases" in paths) == (27 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-contiguous" in paths) == (28 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-source-trim" in paths) == (29 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-coverage" in paths) == (30 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-indexed" in paths) == (34 in new_protocols)
    assert ("/api/job-capabilities/transcript-index" in paths) == (37 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-editorial" in paths) == (37 in new_protocols)
    assert ("/api/clip-capabilities/whole-video-rough-cut-demonstration" in paths) == (39 in new_protocols)


@pytest.mark.parametrize("status,body,accepted", [
    (404, {}, True),
    (200, {"whole_video_rough_cut_exclusions_supported": False, "worker_protocol": 27}, False),
    (503, {}, False), (403, {"error_code": "NOT_FOUND"}, False),
    (200, {"whole_video_rough_cut_exclusions_supported": True, "worker_protocol": 26}, False),
    (200, {"whole_video_rough_cut_exclusions_supported": 1, "worker_protocol": 27}, False),
    (200, {"whole_video_rough_cut_exclusions_supported": True, "worker_protocol": True}, False),
    (200, {"whole_video_rough_cut_exclusions_supported": True, "worker_protocol": 27, "extra": True}, False),
])
@pytest.mark.parametrize("protocol", [27, 28, 29, 30, 34])
def test_rough_cut_capabilities_require_exact_negotiated_support(status, body, accepted, protocol):
    fields = {"speech-lookup": ("speech_lookup_supported", 2),
              "whole-video-rough-cut": ("whole_video_rough_cut_supported", 10),
              "whole-video-rough-cut-context": ("whole_video_rough_cut_context_supported", 20),
              "whole-video-rough-cut-bridge": ("whole_video_rough_cut_bridge_supported", 21),
              "whole-video-rough-cut-duration": ("whole_video_rough_cut_duration_supported", 22),
              "whole-video-rough-cut-shared": ("whole_video_rough_cut_shared_supported", 23),
              "whole-video-rough-cut-options": ("whole_video_rough_cut_options_supported", 24),
              "whole-video-rough-cut-repair": ("whole_video_rough_cut_repair_supported", 25),
              "whole-video-rough-cut-opening": ("whole_video_rough_cut_opening_supported", 26)}
    probes = []
    capability = "whole-video-rough-cut-exclusions"
    predecessor = "whole-video-rough-cut-opening"
    expected = (1, 2, 10, 20, 21, 22, 23, 24, 25, 26)
    suffix = "exclusions"
    for version, next_suffix in ((27, "duration-phrases"), (28, "contiguous"), (29, "source-trim"), (30, "coverage")):
        if protocol > version:
            fields[capability] = (f"whole_video_rough_cut_{suffix.replace('-', '_')}_supported", version)
            predecessor = capability
            suffix = next_suffix
            capability = f"whole-video-rough-cut-{suffix}"
            expected = (*expected, version)
    body = {key.replace("exclusions_supported", f"{suffix.replace('-', '_')}_supported"): value
            for key, value in body.items()}
    if type(body.get("worker_protocol")) is int and body["worker_protocol"] == 27:
        body["worker_protocol"] = protocol

    def receive(request):
        name = request.url.path.rsplit("/", 1)[-1]
        probes.append(name)
        if name == capability:
            return httpx.Response(status, json=body)
        if name in fields:
            field, protocol = fields[name]
            return httpx.Response(200, json={field: True, "worker_protocol": protocol})
        return httpx.Response(404)

    with closing(WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        if accepted:
            assert client.worker_protocol_versions() == expected
        else:
            with pytest.raises(WorkerClientError):
                client.worker_protocol_versions()
    assert probes[-2:] == [predecessor, capability]


@pytest.mark.parametrize("missing", [10, *range(20, 31)])
def test_rough_cut_registration_cannot_omit_its_predecessor(tmp_path, missing):
    client = ProtocolClient()
    chain = (1, 2, 10, *range(20, 31), 34)
    client.worker_protocol_versions = lambda: tuple(value for value in chain if value != missing)
    runner = worker(tmp_path, client, [])
    with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_CAPABILITY"):
        with runner._registered("SEGMENT"):
            pytest.fail("Invalid capability chain cannot register")
    assert client.registrations == []


@pytest.mark.parametrize("local,remote,expected", [(False, True, (1, 2)), (True, False, (1, 2)), (True, True, (1, 2, 9))])
def test_review_protocol_requires_both_local_model_profile_and_server(local, remote, expected, monkeypatch):
    paths = []
    for name, value in {"MODEL": "review-model", "BASE_URL": "https://review.example/v1",
                        "API_STYLE": "openai", "API_KEY": "synthetic-review-key"}.items():
        monkeypatch.delenv(f"LIVECUT_CLIP_REVIEW_{name}", raising=False)
        if local:
            monkeypatch.setenv(f"LIVECUT_CLIP_REVIEW_{name}", value)

    def receive(request):
        paths.append(request.url.path)
        if request.url.path.endswith("speech-lookup"):
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2})
        if request.url.path.endswith("independent-review"):
            return httpx.Response(200, json={"independent_review_supported": remote, "worker_protocol": 9})
        return httpx.Response(404)

    with closing(WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        assert client.worker_protocol_versions() == expected
    assert ("/api/clip-capabilities/independent-review" in paths) == local


@pytest.mark.parametrize("status,body", [(503, {}), (200, {"anchor_context_supported": False, "worker_protocol": 5}),
    (200, {"anchor_context_supported": True, "worker_protocol": True}),
    (200, {"anchor_context_supported": True, "worker_protocol": 6}),
    (200, {"anchor_context_supported": True, "worker_protocol": 5, "extra": 1})])
def test_context_capability_failures_do_not_downgrade_or_advertise_version(status, body):
    def receive(request):
        if request.url.path.endswith("speech-lookup"):
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2})
        return httpx.Response(status, json=body) if request.url.path.endswith("anchor-context") else httpx.Response(404)
    with closing(WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        with pytest.raises(WorkerClientError):
            client.worker_protocol_versions()


@pytest.mark.parametrize("stage", ["ANCHOR_CLIP", "SEGMENT"])
def test_context_only_worker_sessions_negotiate_new_versions(tmp_path, stage):
    client = ProtocolClient()
    client.worker_protocol_versions = lambda: (1, 2, 5, 6)
    runner = worker(tmp_path, client, [])
    with runner._registered(stage) as registered:
        assert registered and runner._protocol_versions == (1, 2, 5, 6)
    assert client.registrations[-1][3]["supported_protocol_versions"] == [1, 2, 5, 6]


@pytest.mark.parametrize("protocol,stage,config,accepted", [
    (5, "ANCHOR_CLIP", {"clip_request": {"answer_source": {"schema_version": "1.1"}}}, True),
    (1, "ANCHOR_CLIP", {"clip_request": {"answer_source": {"schema_version": "1.1"}}}, False),
    (5, "ANCHOR_CLIP", {"clip_request": {"answer_source": {"schema_version": "1.0"}}}, False),
    (5, "SEGMENT", {"clip_request": {"answer_source": {"schema_version": "1.1"}}}, False),
    (6, "SEGMENT", {"agent_turn": {"qa_policy": "coverage_v1"}}, True),
    (1, "SEGMENT", {"agent_turn": {"qa_policy": "coverage_v1"}}, False),
    (6, "SEGMENT", {"agent_turn": {"qa_policy": "coverage_v1", "visual_mode": "frames"}}, False),
    (6, "AGENT_EVIDENCE", {"agent_turn": {"qa_policy": "coverage_v1"}}, False),
    (7, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, True),
    (1, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (7, "ASR", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (7, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1", "answer_source": {}}}, False),
    (7, "SEGMENT", {"clip_request": {}}, False),
    (8, "SEGMENT", {"agent_turn": {"kind": "PAPER_CUT", "paper_context": {}}}, True),
    (1, "SEGMENT", {"agent_turn": {"kind": "PAPER_CUT", "paper_context": {}}}, False),
    (8, "ASR", {"agent_turn": {"kind": "PAPER_CUT", "paper_context": {}}}, False),
    (8, "SEGMENT", {"agent_turn": {"kind": "VIDEO"}}, False),
    (9, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "review-model",
                                     "text_model_id": "planner-model", "max_text_calls": 3}}, True),
    (9, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "review-model",
                                     "text_model_id": "planner-model", "max_text_calls": 3,
                                     "output_policy": "single_montage_v1"}}, True),
    (9, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "planner-model",
                                     "text_model_id": "planner-model", "max_text_calls": 3}}, False),
    (9, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "Planner-Model",
                                     "text_model_id": "planner-model", "max_text_calls": 3}}, False),
    (9, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "review-model",
                                     "max_text_calls": 2}}, False),
    (9, "SEGMENT", {"clip_request": {}}, False),
    (1, "SEGMENT", {"clip_request": {"review_mode": "independent_v1", "review_model_id": "review-model",
                                     "max_text_calls": 3}}, False),
    (10, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (20, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (20, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (20, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (21, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (21, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (22, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (22, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (23, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (23, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (24, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (24, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (25, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 3}}, True),
    (25, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 3}}, False),
    (26, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (26, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (27, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (27, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (27, "VISUAL_ROUGH_CUT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (27, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (28, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (28, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (28, "VISUAL_ROUGH_CUT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (28, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (34, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 2}}, True),
    (34, "ASR", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (34, "VISUAL_ROUGH_CUT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                  "topic_hints": [], "max_text_calls": 2}}, False),
    (34, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
    (7, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                     "topic_hints": [], "max_text_calls": 2}}, False),
    (10, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "topic_hints": [], "max_text_calls": 1}}, False),
    (10, "SEGMENT", {"clip_request": {"output_policy": "whole_video_rough_cut_v1",
                                      "max_text_calls": 2}}, False),
    (10, "SEGMENT", {"clip_request": {"output_policy": "single_montage_v1"}}, False),
])
def test_context_protocols_are_bound_to_exact_execution_policy(protocol, stage, config, accepted):
    value = claim(stage_type=stage, config=config, **({"required_worker_protocol": protocol} if protocol != 1 else {}))
    if accepted:
        assert Lease.parse(value).required_worker_protocol == protocol
    else:
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(value)


@pytest.mark.parametrize("supported", [False, True])
def test_bootstrap_controls_exact_legacy_or_versioned_register_and_ready_wire(supported):
    seen = []
    worker_id, session_id = "worker-1", str(uuid4())
    def receive(request):
        seen.append(request)
        if request.url.path == "/api/agent-capabilities/speech-lookup":
            return httpx.Response(200, json={"speech_lookup_supported": True, "worker_protocol": 2}) if supported else httpx.Response(404, text="old server")
        if request.url.path == "/api/agent-capabilities/cached-answer-replay":
            return httpx.Response(404, text="old server")
        if request.url.path == "/api/agent-capabilities/screen-search":
            return httpx.Response(404, text="old server")
        if request.url.path in {"/api/clip-capabilities/anchor-context", "/api/agent-capabilities/text-coverage",
                                "/api/clip-capabilities/single-montage", "/api/clip-capabilities/paper-cut-suggestions",
                                "/api/clip-capabilities/whole-video-rough-cut"}:
            return httpx.Response(404, text="old server")
        if request.url.path == "/internal/workers/register":
            return httpx.Response(200, json={"worker_id": worker_id, "session_id": session_id, "outcome": "REGISTERED",
                "heartbeat_timeout_seconds": 35, "last_seen_at": "2026-11-11T00:00:00Z"})
        return httpx.Response(200, json={"items": []})
    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))
    try:
        protocols = client.worker_protocol_versions()
        assert protocols == ((1, 2) if supported else (1,))
        extra = {"supported_protocol_versions": list(protocols)} if supported else {}
        client.register_worker(worker_id, session_id, ["MEDIA"], **extra)
        client.ready(**({"worker_id": worker_id, "session_id": session_id} if supported else {}))
    finally:
        client.close()
    registered = json.loads(next(r for r in seen if r.url.path == "/internal/workers/register").content)
    ready = next(r for r in seen if r.url.path == "/internal/stages/ready")
    assert ("supported_protocol_versions" in registered) == supported
    assert ("worker_id" in ready.url.params) == ("session_id" in ready.url.params) == supported
    if supported:
        assert registered["supported_protocol_versions"] == [1, 2]
    else:
        assert set(registered) == {"worker_id", "session_id", "stage_types", "slots"}
        assert dict(ready.url.params) == {"limit": "10"}


@pytest.mark.parametrize("status,body", [(503, {}), (403, {"error_code": "NOT_FOUND"}),
    (200, {"speech_lookup_supported": True, "worker_protocol": True}),
    (200, {"speech_lookup_supported": True, "worker_protocol": 2, "extra": 1}),
    (200, {"speech_lookup_supported": False, "worker_protocol": 2}), (200, {"outcome": "ACCEPTED"})])
def test_only_actual_http_404_can_select_old_protocol(status, body):
    requests = []
    def receive(request):
        requests.append(request.url.path)
        return httpx.Response(status, json=body)
    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(receive))
    try:
        with pytest.raises(WorkerClientError):
            client.worker_protocol_versions()
    finally:
        client.close()
    assert requests == ["/api/agent-capabilities/speech-lookup"]


@pytest.mark.parametrize("versions", [[], [True], [1, 1], [MAX_WORKER_PROTOCOL + 1], [None], "1,2"])
def test_invalid_registration_versions_are_rejected_before_dispatch(versions):
    client = WorkerClient("http://localhost", "synthetic-key", transport=httpx.MockTransport(lambda _: pytest.fail("No register dispatch")))
    try:
        with pytest.raises(WorkerClientError, match="INVALID_WORKER_PROTOCOL_VERSIONS"):
            client.register_worker("worker-1", str(uuid4()), ["MEDIA"], supported_protocol_versions=versions)
    finally:
        client.close()


class ProtocolClient(PresenceClient):
    def __init__(self, *, versioned=True, mismatch=False):
        super().__init__()
        self.versioned, self.mismatch, self.bootstraps = versioned, mismatch, 0
        if versioned:
            self.reply = claim(stage_type="AGENT_EVIDENCE", required_worker_protocol=2,
                               config={"agent_turn": {"evidence_policy": "speech_lookup_v1"}})

    def worker_protocol_versions(self):
        self.bootstraps += 1
        return (1, 2) if self.versioned else (1,)

    def ready(self, **kwargs):
        result = super().ready(**kwargs)
        if self.versioned and result["items"]:
            result["items"][0]["required_worker_protocol"] = 2
        return result

    def claim(self, *args, **kwargs):
        result = super().claim(*args, **kwargs)
        if self.mismatch:
            result = copy.deepcopy(result)
            result.pop("required_worker_protocol", None)
        return result


@pytest.mark.parametrize("versioned", [False, True])
def test_stage_worker_uses_one_immutable_bootstrap_and_matching_ready_session(tmp_path, monkeypatch, versioned):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    client, executions = ProtocolClient(versioned=versioned), []
    runner = worker(tmp_path, client, executions)
    assert runner.run_once() == "completed"
    assert client.bootstraps == 1 and executions == ["stage-1"]
    registration = client.registrations[0]
    assert ("supported_protocol_versions" in registration[3]) == versioned
    for options in client.ready_calls:
        assert ("worker_id" in options) == ("session_id" in options) == versioned
        if versioned:
            assert options["worker_id"] == "worker-1" and options["session_id"] == registration[1]


def test_versioned_claim_cannot_lose_the_ready_protocol_echo(tmp_path, monkeypatch):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    client, executions = ProtocolClient(mismatch=True), []
    with pytest.raises(WorkerError, match="CLAIM_PROTOCOL_CHANGED"):
        worker(tmp_path, client, executions).run_once()
    assert executions == [] and client.callbacks == []


@pytest.mark.parametrize("protocol,legacy", [(34, 30), (35, 18), (36, 19)])
@pytest.mark.parametrize("mode", ["success", "unsupported", "changed", "wrong-stage"])
def test_rough_cut_ready_and_claim_must_match_the_negotiated_protocol(tmp_path, monkeypatch, protocol, legacy, mode):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_MODEL", "visual-model")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    client, executions = PresenceClient(), []
    versions = (1, 2, 10, 11, 14, 15, 16, 17, 18, 19, *range(20, 31), 34, 35, 36)
    client.worker_protocol_versions = lambda: versions[:-3] if mode == "unsupported" else versions
    stage = "SEGMENT" if protocol == 34 else "VISUAL_ROUGH_CUT"
    clip = {"output_policy": "whole_video_rough_cut_v1", "topic_hints": [], "max_text_calls": 3}
    if protocol in (35, 36):
        clip.update(output_policy="whole_video_visual_rough_cut_v1", visual_model_id="visual-model")
    if protocol == 36:
        clip["screen_context"] = {}
    client.reply = claim(stage_type=stage, required_worker_protocol=legacy if mode == "changed" else protocol,
                         config={"clip_request": clip})
    client.ready = lambda **_: {"items": [{"id": "stage-1", "stage_type": "ASR" if mode == "wrong-stage" else stage,
                                          "required_worker_protocol": protocol}]}
    runner = worker(tmp_path, client, executions)
    if mode == "success":
        assert runner.run_once(stage_type=stage) == "completed"
        assert client.registrations[0][3]["supported_protocol_versions"] == list(versions)
        assert executions == ["stage-1"]
    else:
        code = "CLAIM_PROTOCOL_CHANGED" if mode == "changed" else "INVALID_WORKER_PROTOCOL"
        with pytest.raises(WorkerError, match=code):
            runner.run_once(stage_type=stage)
        assert len(client.claims) == int(mode == "changed")
        assert executions == [] and client.callbacks == []


def test_bootstrap_uses_cancellation_guard_before_any_registration(tmp_path, monkeypatch):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    stop = threading.Event()
    class CancelClient(ProtocolClient):
        @contextmanager
        def request_scope(self, *, deadline_at, request_guard):
            self.control_guard = request_guard
            yield

        def worker_protocol_versions(self):
            stop.set()
            self.control_guard()
            pytest.fail("A cancelled bootstrap cannot continue")
    client = CancelClient()
    assert worker(tmp_path, client, [], stop=stop).run_once(stage_type="AGENT_EVIDENCE") == "stopped"
    assert client.registrations == client.ready_calls == client.claims == []


@pytest.mark.parametrize("stage", ["MEDIA", "ASR", "CAPTION_PROOFREAD", "AGENT_VISUAL", "AGENT_VISUAL_FOCUS", "TIMELINE", "EXPORT_CLIP"])
def test_non_evidence_sessions_never_depend_on_speech_capability(tmp_path, monkeypatch, stage):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    client = ProtocolClient()
    client.worker_protocol_versions = lambda: pytest.fail("An unrelated v1 session must not probe the speech endpoint")
    runner = worker(tmp_path, client, [])
    with runner._registered(stage) as registered:
        assert registered and runner._protocol_versions == (1,)
    assert "supported_protocol_versions" not in client.registrations[0][3]


def test_protocol_one_worker_uses_scoped_ready_only_while_server_advertises_it(tmp_path):
    class SingleCapability(ProtocolClient):
        advertise_session_ready = True

        def register_worker(self, *args, **kwargs):
            receipt = super().register_worker(*args, **kwargs)
            if self.advertise_session_ready:
                receipt["session_ready_supported"] = True
            return receipt

    client = SingleCapability(versioned=False)
    client.idle = True
    runner = worker(tmp_path, client, [])
    assert runner.run_once(stage_type="MEDIA") == "idle"
    registration = client.registrations[0]
    assert "supported_protocol_versions" not in registration[3]
    assert client.ready_calls == [{"stage_type": "MEDIA", "limit": 20, "worker_id": registration[0],
                                   "session_id": registration[1]}]
    client.ready_calls.clear()
    client.advertise_session_ready = False
    assert runner.run_once(stage_type="MEDIA") == "idle"
    assert client.ready_calls == [{"stage_type": "MEDIA", "limit": 20}]
    assert client.bootstraps == 0


def test_one_process_can_switch_declared_stage_sessions_without_reusing_the_wrong_protocol(tmp_path, monkeypatch):
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_API_KEY", "synthetic-key")
    monkeypatch.setenv("LIVECUT_AGENT_VISUAL_BASE_URL", "https://visual.invalid/v1")
    client = ProtocolClient()
    runner = worker(tmp_path, client, [])
    for stage, expected in (("MEDIA", (1,)), ("AGENT_EVIDENCE", (1, 2)), ("MEDIA", (1,)), ("AGENT_EVIDENCE", (1, 2))):
        with runner._registered(stage) as registered:
            assert registered and runner._protocol_versions == expected
        assert ("supported_protocol_versions" in client.registrations[-1][3]) == (2 in expected)
    assert client.bootstraps == 1


@pytest.mark.parametrize("protocol,stage,policy", [(True, "AGENT_EVIDENCE", "speech_lookup_v1"),
    (3, "AGENT_EVIDENCE", "speech_lookup_v1"), (2, "AGENT_EVIDENCE", None),
    (None, "AGENT_EVIDENCE", "speech_lookup_v1"), (2, "MEDIA", "speech_lookup_v1")])
def test_lease_cannot_admit_policy_and_protocol_mismatch(protocol, stage, policy):
    value = claim(stage_type=stage, config={"agent_turn": {"evidence_policy": policy}})
    if protocol is not None:
        value["required_worker_protocol"] = protocol
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(value)
