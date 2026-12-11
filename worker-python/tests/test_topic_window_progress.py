"""Topic-window telemetry is fenced and cannot cause paid work to repeat."""
import json
import time
from contextlib import contextmanager

import httpx
import pytest
from livecut.worker import AnalysisStageExecutor, StageWorker
from livecut.worker_client import WorkerClient, WorkerClientError
from test_topics import raw, topic, utterances
from test_worker import FakeClient, claim, fake_executor
from test_worker_execution import context, predecessor


class ProgressClient(FakeClient):
    def __init__(self, failure=None, receipt=None):
        super().__init__()
        self.reply = claim(stage_type="SEGMENT", config={"analysis_mode": "topics"})
        self.failure, self.receipt = failure, receipt
        self.progress_calls, self.scope_bounds = [], []
        self.scope = None

    @contextmanager
    def request_scope(self, *, deadline_at=None, request_guard=None):
        previous, self.scope = self.scope, (deadline_at, request_guard)
        try:
            yield
        finally:
            self.scope = previous

    def callback(self, action, stage_id, payload):
        if action == "topic-window-progress":
            self.progress_calls.append((stage_id, payload))
            deadline, guard = self.scope
            guard()
            self.scope_bounds.append(deadline() - time.monotonic())
            if self.failure:
                failure, self.failure = self.failure, None
                raise failure
            if self.receipt is not None:
                receipt, self.receipt = self.receipt, None
                return receipt
            self.callbacks.append((action, stage_id, payload))
            return {"outcome": "ACCEPTED", "stage": {"id": stage_id, "attempt": self.reply["attempt"]}}
        return super().callback(action, stage_id, payload)


def run_stage(tmp_path, client, performed):
    def execute(ctx):
        assert ctx.topic_window_progress is not None
        ctx.topic_window_progress(0, 2)
        performed.append("first accepted window")
        ctx.topic_window_progress(1, 2)
        performed.append("second accepted window")
        ctx.topic_window_progress(2, 2)
        return fake_executor([])(ctx)

    return StageWorker(client, tmp_path / "storage", tmp_path / "journal", "worker-1", execute,
                       registry_enabled=False).run_once()


@pytest.mark.parametrize("receipt", [None, {"outcome": "ALREADY_APPLIED", "stage": {"id": "stage-1", "attempt": 1}}])
def test_topic_progress_uses_exact_granted_credentials_and_short_scope(tmp_path, receipt):
    client, performed = ProgressClient(receipt=receipt), []
    assert run_stage(tmp_path, client, performed) == "completed"
    assert len(performed) == 2
    assert client.progress_calls == [("stage-1", {"attempt": 1, "run_token": "token-1",
        "completed_windows": n, "total_windows": 2}) for n in range(3)]
    assert all(0 < seconds <= 2 for seconds in client.scope_bounds)


@pytest.mark.parametrize("failure,expected_reports", [
    (WorkerClientError("JAVA_HTTP_ERROR", status_code=404), 1),
    (WorkerClientError("JAVA_UNAVAILABLE", retryable=True), 1),
    (WorkerClientError("JAVA_HTTP_ERROR", retryable=True, status_code=503), 1),
    (WorkerClientError("JAVA_HTTP_ERROR", retryable=True, status_code=429), 1),
])
def test_old_route_or_transient_telemetry_failure_preserves_semantic_work(tmp_path, failure, expected_reports):
    client, performed = ProgressClient(failure=failure), []
    assert run_stage(tmp_path, client, performed) == "completed"
    assert len(performed) == 2 and len(client.progress_calls) == expected_reports
    assert not any(action == "fail" for action, _, _ in client.callbacks)


@pytest.mark.parametrize("failure", [
    WorkerClientError("STALE_ATTEMPT", status_code=409),
    WorkerClientError("LEASE_EXPIRED", status_code=409),
    WorkerClientError("WORKER_UNAUTHORIZED", status_code=401),
    WorkerClientError("WORKER_FORBIDDEN", status_code=403),
    WorkerClientError("MODEL_KIND_CONFLICT", status_code=409),
])
def test_rejected_topic_progress_stops_before_next_semantic_work(tmp_path, failure):
    client, performed = ProgressClient(failure=failure), []
    assert run_stage(tmp_path, client, performed) == "failed"
    assert performed == [] and len(client.progress_calls) == 1
    assert not any(action == "complete" for action, _, _ in client.callbacks)
    errors = [payload for action, _, payload in client.callbacks if action == "fail"]
    assert errors[0]["error_code"] == failure.code


@pytest.mark.parametrize("receipt", [
    {"outcome": "UPDATED"},
    {"outcome": "ACCEPTED", "stage": {"id": "other-stage", "attempt": 1}},
    {"outcome": "ACCEPTED", "stage": {"id": "stage-1", "attempt": 2}},
    {"outcome": "ACCEPTED", "stage": {"id": "stage-1", "attempt": True}},
])
def test_invalid_observation_receipt_is_not_a_model_failure(tmp_path, receipt):
    client, performed = ProgressClient(receipt=receipt), []
    assert run_stage(tmp_path, client, performed) == "completed"
    assert len(performed) == 2 and len(client.progress_calls) == 1


def test_new_attempt_retries_previously_degraded_telemetry(tmp_path):
    client = ProgressClient(failure=WorkerClientError("JAVA_UNAVAILABLE", retryable=True))
    assert run_stage(tmp_path / "first", client, []) == "completed"
    assert len(client.progress_calls) == 1
    client.reply.update(attempt=2, run_token="token-2")
    assert run_stage(tmp_path / "second", client, []) == "completed"
    assert [payload["attempt"] for _, payload in client.progress_calls] == [1, 2, 2, 2]


def test_topic_observer_is_not_installed_for_another_stage(tmp_path):
    client = FakeClient()
    def execute(ctx):
        assert ctx.topic_window_progress is None
        return fake_executor([])(ctx)
    assert StageWorker(client, tmp_path / "storage", tmp_path / "journal", "worker-1", execute,
                       registry_enabled=False).run_once() == "completed"


@pytest.mark.parametrize("boundary", ["before", "after"])
def test_topic_progress_checks_lease_before_and_after_telemetry(tmp_path, boundary):
    captured, performed = {}, []
    class LostLeaseClient(ProgressClient):
        def callback(self, action, stage_id, payload):
            result = super().callback(action, stage_id, payload)
            if action == "topic-window-progress" and boundary == "after":
                captured["context"].guard.lose()
            return result
    client = LostLeaseClient()
    def execute(ctx):
        captured["context"] = ctx
        if boundary == "before":
            ctx.guard.lose()
        ctx.topic_window_progress(0, 1)
        performed.append("provider would run")
        return fake_executor([])(ctx)
    runner = StageWorker(client, tmp_path / "storage", tmp_path / "journal", "worker-1", execute,
                         registry_enabled=False)
    assert runner.run_once() == "failed" and performed == []
    assert len(client.progress_calls) == (boundary == "after")
    failure = next(payload for action, _, payload in client.callbacks if action == "fail")
    assert failure["error_code"] == "LEASE_LOST"


def test_worker_client_uses_authenticated_dedicated_progress_route():
    requests = []
    def receive(request):
        requests.append(request)
        assert request.headers["X-Worker-Key"] == "synthetic-worker-key"
        assert "Authorization" not in request.headers
        return httpx.Response(200, json={"outcome": "ACCEPTED", "stage": {"id": "stage-1", "attempt": 1}})
    client = WorkerClient("http://127.0.0.1:8080", "synthetic-worker-key", transport=httpx.MockTransport(receive))
    try:
        client.callback("topic-window-progress", "stage-1", {"attempt": 1, "run_token": "token-1",
                        "completed_windows": 0, "total_windows": 2})
    finally:
        client.close()
    assert len(requests) == 1 and requests[0].method == "POST"
    assert requests[0].url.path == "/internal/stages/stage-1/topic-window-progress"
    assert json.loads(requests[0].content) == {"attempt": 1, "run_token": "token-1",
                                            "completed_windows": 0, "total_windows": 2}


def test_analysis_executor_forwards_observer_without_changing_provider_requests(tmp_path, monkeypatch):
    ctx = context(tmp_path, "SEGMENT")
    ctx.lease.config.update(analysis_mode="topics", visual_provider="none", max_text_calls=2)
    predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 4000})
    predecessor(ctx, "ASR", "transcript", utterances())
    events, requests = [], []
    ctx.topic_window_progress = lambda completed, total: events.append((completed, total))
    monkeypatch.setenv("DASHSCOPE_API_KEY", "synthetic-key")
    def provider(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, json=raw({"topics": [topic("u0")]}))
    AnalysisStageExecutor(transport_factory=lambda *args: httpx.MockTransport(provider))(ctx)
    assert events == [(0, 1), (1, 1)] and len(requests) == 1
    assert "completed_windows" not in json.dumps(requests)
