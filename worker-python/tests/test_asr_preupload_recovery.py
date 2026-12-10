"""Exercise durable ASR recovery across attempts with synthetic HTTP peers."""

import hashlib
import json
import threading
import wave
from contextlib import closing

import httpx
import pytest
from livecut.asr import ASRError, transcribe_file
from livecut.model_budget import BudgetTransport, ModelBudgetError
from livecut.worker import Lease, LeaseGuard, StageContext
from livecut.worker_client import WorkerClient, WorkerClientError
from test_asr import BASE, SECRET, TASK_ID, raw_transcript, successful_poll
from test_text_resilience import Ledger
from test_worker import claim

SUBMIT = "/api/v1/services/audio/asr/transcription"
QUERY = "/api/v1/tasks/" + TASK_ID
POLICY = "/api/v1/uploads"
RESULT = "/result.json"


class AsrLedger(Ledger):
    def __init__(self):
        super().__init__(limit=1)
        self.control = []
        self.lookup_failure = None

    def java(self, request):
        assert request.headers["X-Worker-Key"] == "synthetic-test-worker"
        assert request.method == "POST"
        payload = json.loads(request.content)
        path = request.url.path
        self.control.append((path.rsplit("/", 1)[-1], payload["attempt"]))
        assert payload["stage_id"] == "stage-1"
        assert payload["run_token"] == f"token-{payload['attempt']}"
        if path == "/internal/model-calls/asr-lookup":
            if self.lookup_failure:
                status, code = self.lookup_failure
                return httpx.Response(status, json={"error_code": code})
            result = self.lookup_call(payload)
            if result["outcome"] == "EXISTING":
                prior = result["call"]
                for field in ("request_id", "input_hash", "kind", "model_id", "operation_key"):
                    assert payload[field] == prior[field], field
        elif path == "/internal/model-calls/reserve":
            assert payload["kind"] == "ASR"
            result = self.reserve_call(payload)
        elif path.startswith("/internal/model-calls/") and path.endswith("/update"):
            result = self.update_call(path.split("/")[-2], payload)
        else:
            pytest.fail(f"Unexpected control request {path}")
        return httpx.Response(200, json=result)


class Provider:
    def __init__(self):
        self.requests = []
        self.lose_submit_receipt = False
        self.fail_queries = True
        self.query_result = successful_poll()
        self.query_status = 200

    def handle(self, request):
        host, path = request.url.host, request.url.path
        self.requests.append((request.method, host, path))
        if host == "asr.example":
            assert request.headers["Authorization"] == f"Bearer {SECRET}"
        else:
            assert "Authorization" not in request.headers
        if path == POLICY:
            return httpx.Response(200, json={"data": {
                "upload_dir": "temporary/test", "upload_host": "https://upload.example",
                "oss_access_key_id": "temporary-access-key", "signature": "temporary-signature",
                "policy": "temporary-policy", "x_oss_object_acl": "private",
                "x_oss_forbid_overwrite": "true",
            }})
        if host == "upload.example":
            assert b"RIFF" in request.content
            return httpx.Response(200)
        if path == SUBMIT:
            if self.lose_submit_receipt:
                raise httpx.ReadTimeout("synthetic ambiguous submission", request=request)
            return httpx.Response(200, json={"output": {"task_id": TASK_ID, "task_status": "PENDING"}})
        if path == QUERY:
            if self.fail_queries:
                raise httpx.ReadTimeout("synthetic polling interruption", request=request)
            return httpx.Response(self.query_status, json=self.query_result)
        if host == "result.example" and path == RESULT:
            return httpx.Response(200, json=raw_transcript())
        pytest.fail(f"Unexpected provider request {host}{path}")


@pytest.fixture
def harness(tmp_path):
    source = tmp_path / "audio.wav"
    with wave.open(str(source), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(b"\x00\x00" * 16000)
    audio_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    ledger, provider = AsrLedger(), Provider()
    with closing(WorkerClient("http://127.0.0.1", "synthetic-test-worker",
                              transport=httpx.MockTransport(ledger.java))) as api:
        def run(attempt):
            lease = Lease.parse(claim(stage_type="ASR", attempt=attempt, run_token=f"token-{attempt}",
                                      config={"asr_model": "paraformer-v2"}))
            context = StageContext(lease, tmp_path, tmp_path / f"attempt-{attempt}",
                                   LeaseGuard(lease, threading.Event()))
            context.provider_input_hash = audio_hash
            transport = BudgetTransport(api, context, inner=httpx.MockTransport(provider.handle))
            return transcribe_file(source, context.directory / "asr", api_key=SECRET, base_url=BASE,
                                   max_query_retries=0, transport=transport)

        yield ledger, provider, run


@pytest.mark.parametrize("settled_status,keep_recording", [
    ("SUBMITTED", True), ("SUBMITTED", False), ("UNKNOWN_OUTCOME", False), ("SUCCEEDED", True),
])
def test_new_attempt_queries_same_task_before_any_upload_or_submit(harness, tmp_path, settled_status, keep_recording):
    ledger, provider, run = harness
    with pytest.raises(ASRError, match="resume existing state") as interrupted:
        run(1)
    assert interrupted.value.code == "QUERY_TIMEOUT"
    assert interrupted.value.retryable
    assert [path for _, _, path in provider.requests] == [POLICY, "/", SUBMIT, QUERY]
    assert len(ledger.calls) == 1
    row, = ledger.calls.values()
    assert row["status"] == "SUBMITTED" and row["provider_task_id"] == TASK_ID

    row["status"] = settled_status
    if not keep_recording:
        (tmp_path / row["response_key"]).unlink()
        row.update(response_key=None, response_hash=None)
    provider.fail_queries = False
    provider.requests.clear()
    ledger.control.clear()
    result = run(2)

    assert result[0] == {"utterance_id": "c_001_u000001", "start_ms": 100, "end_ms": 600,
                         "text": "先介绍这款商品。", "source_chunk_id": "c_001"}
    assert provider.requests == [("POST", "asr.example", QUERY), ("GET", "result.example", RESULT)]
    assert ledger.control == [("asr-lookup", 2), ("update", 2)]
    assert len(ledger.calls) == 1 and row["status"] == "SUCCEEDED"
    checkpoint = json.loads((tmp_path / "attempt-2/asr/checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["state"] == "SUCCEEDED" and checkpoint["provider_task_id"] == TASK_ID
    assert "file_url" not in checkpoint


def test_ambiguous_submission_without_task_id_blocks_even_nonbillable_provider_steps(harness):
    ledger, provider, run = harness
    provider.lose_submit_receipt = True
    with pytest.raises(ASRError) as failed:
        run(1)
    assert failed.value.code == "UNKNOWN_OUTCOME"
    row, = ledger.calls.values()
    assert row["status"] == "UNKNOWN_OUTCOME" and row["provider_task_id"] is None
    provider.requests.clear()
    ledger.control.clear()

    with pytest.raises(ModelBudgetError, match="MODEL_CALL_REQUIRES_RECOVERY") as fenced:
        run(2)
    assert fenced.value.code == "MODEL_CALL_REQUIRES_RECOVERY"
    assert not fenced.value.retryable
    assert provider.requests == []
    assert ledger.control == [("asr-lookup", 2)]
    assert len(ledger.calls) == 1 and row["status"] == "UNKNOWN_OUTCOME"


def test_reconciled_task_id_recovers_local_unknown_checkpoint(harness, tmp_path):
    ledger, provider, run = harness
    provider.lose_submit_receipt = True
    with pytest.raises(ASRError, match="outcome is unknown"):
        run(1)
    row, = ledger.calls.values()
    assert row["status"] == "UNKNOWN_OUTCOME" and row["provider_task_id"] is None
    # Reconciliation may bind the real task before the same attempt is restored.
    # The local checkpoint still has no task ID or saved submission response.
    row.update(status="SUBMITTED", provider_task_id=TASK_ID)
    assert not (tmp_path / "attempt-1/asr/raw-submit.json").exists()
    provider.fail_queries = False
    provider.requests.clear()
    ledger.control.clear()

    assert run(1)
    assert provider.requests == [("POST", "asr.example", QUERY), ("GET", "result.example", RESULT)]
    assert ledger.control == [("asr-lookup", 1), ("update", 1)]
    assert len(ledger.calls) == 1 and row["status"] == "SUCCEEDED"


def test_legacy_missing_lookup_preserves_old_submit_path(harness):
    ledger, provider, run = harness
    ledger.lookup_failure = 404, "RESOURCE_NOT_FOUND"
    provider.fail_queries = False

    assert run(1)
    assert [path for _, _, path in provider.requests] == [POLICY, "/", SUBMIT, QUERY, RESULT]
    assert ledger.control[:2] == [("asr-lookup", 1), ("reserve", 1)]
    assert len(ledger.calls) == 1


@pytest.mark.parametrize("status,code", [(503, "SERVICE_UNAVAILABLE"), (404, "STAGE_NOT_FOUND")])
def test_failed_lookup_is_not_treated_as_new_audio_to_upload(harness, status, code):
    ledger, provider, run = harness
    ledger.lookup_failure = status, code

    with pytest.raises(WorkerClientError, match=code):
        run(1)
    assert provider.requests == []
    assert ledger.control == [("asr-lookup", 1)]
    assert ledger.calls == {}


@pytest.mark.parametrize("wrong_task,http_status,code", [
    (True, 200, "INVALID_RESPONSE"), (False, 503, "PROVIDER_UNAVAILABLE"),
])
def test_untrusted_terminal_poll_cannot_settle_original_ledger(harness, wrong_task, http_status, code):
    ledger, provider, run = harness
    with pytest.raises(ASRError):
        run(1)
    row, = ledger.calls.values()
    provider.fail_queries = False
    provider.query_status = http_status
    if wrong_task:
        provider.query_result["output"]["task_id"] = "wrong-cloud-task"
    provider.requests.clear()
    ledger.control.clear()

    with pytest.raises(ASRError) as fenced:
        run(2)
    assert fenced.value.code == code
    assert provider.requests == [("POST", "asr.example", QUERY)]
    assert ledger.control == [("asr-lookup", 2)]
    assert row["status"] == "SUBMITTED" and row["provider_task_id"] == TASK_ID


@pytest.mark.parametrize("parent,child,code", [
    ("SUCCEEDED", "FAILED", "SUBTASK_FAILED"),
    ("SUCCEEDED", "CANCELED", "SUBTASK_FAILED"),
    ("FAILED", None, "TASK_FAILED"),
    ("CANCELED", None, "TASK_FAILED"),
])
def test_confirmed_terminal_failure_settles_without_download_or_fresh_submission(harness, parent, child, code):
    ledger, provider, run = harness
    provider.fail_queries = False
    output = {"task_id": TASK_ID, "task_status": parent}
    if child:
        output["results"] = [{"subtask_status": child, "code": "InvalidFile.DownloadFailed"}]
    provider.query_result = {"output": output}

    with pytest.raises(ASRError) as failed:
        run(1)

    assert failed.value.code == code
    row, = ledger.calls.values()
    assert row["status"] == "FAILED" and row["provider_task_id"] == TASK_ID
    assert [path for _, _, path in provider.requests] == [POLICY, "/", SUBMIT, QUERY]
    provider.requests.clear()
    ledger.control.clear()
    with pytest.raises(ModelBudgetError, match="^TASK_FAILED$"):
        run(2)
    assert provider.requests == []
    assert ledger.control == [("asr-lookup", 2)]


@pytest.mark.parametrize("results", [None, [], [{}], [{"subtask_status": "RUNNING"}],
                                     [{"subtask_status": "SUCCEEDED"}],
                                     [{"subtask_status": "FAILED"}, {"subtask_status": "FAILED"}]])
def test_malformed_or_nonterminal_subtask_does_not_settle_ledger(harness, results):
    ledger, provider, run = harness
    provider.fail_queries = False
    provider.query_result["output"]["results"] = results

    with pytest.raises(ASRError) as failed:
        run(1)

    assert failed.value.code == "INVALID_RESPONSE"
    row, = ledger.calls.values()
    assert row["status"] == "SUBMITTED" and row["provider_task_id"] == TASK_ID
    assert [path for _, _, path in provider.requests] == [POLICY, "/", SUBMIT, QUERY]
    assert ledger.events == ["DISPATCHING", "SUBMITTED"]


def test_unknown_parent_status_does_not_settle_ledger(harness):
    ledger, provider, run = harness
    provider.fail_queries = False
    provider.query_result = {"output": {"task_id": TASK_ID, "task_status": "UNKNOWN"}}

    with pytest.raises(ASRError) as failed:
        run(1)

    assert failed.value.code == "ASR_TASK_STATUS_UNKNOWN"
    row, = ledger.calls.values()
    assert row["status"] == "SUBMITTED" and row["provider_task_id"] == TASK_ID
    assert ledger.events == ["DISPATCHING", "SUBMITTED"]


def test_recovery_distinguishes_submission_rejection_without_task(harness):
    ledger, provider, run = harness
    with pytest.raises(ASRError):
        run(1)
    row, = ledger.calls.values()
    row.update(status="FAILED", provider_task_id=None)
    provider.requests.clear()
    ledger.control.clear()

    with pytest.raises(ModelBudgetError, match="^ASR_SUBMISSION_REJECTED$"):
        run(2)

    assert provider.requests == []
    assert ledger.control == [("asr-lookup", 2)]


def test_historical_parent_success_preserves_ledger_and_reports_confirmed_file_failure(harness):
    ledger, provider, run = harness
    with pytest.raises(ASRError):
        run(1)
    row, = ledger.calls.values()
    row["status"] = "SUCCEEDED"
    provider.fail_queries = False
    provider.query_result["output"]["results"] = [{"subtask_status": "FAILED"}]
    provider.requests.clear()
    ledger.control.clear()

    with pytest.raises(ASRError) as failed:
        run(2)

    assert failed.value.code == "SUBTASK_FAILED"
    assert row["status"] == "SUCCEEDED" and row["provider_task_id"] == TASK_ID
    assert [path for _, _, path in provider.requests] == [QUERY]
    assert ledger.control == [("asr-lookup", 2)]
