import hashlib
import threading
from uuid import uuid4

import httpx
import pytest
from livecut.worker import Lease, LeaseGuard, StageContext, WorkerError
from livecut.worker_client import WorkerClient, WorkerClientError
from test_worker import claim


class Body(httpx.SyncByteStream):
    def __init__(self, data):
        self.data, self.closed = data, False

    def __iter__(self):
        yield self.data[:3]
        yield self.data[3:]

    def close(self):
        self.closed = True


@pytest.mark.parametrize("status,data,expected_error", [
    (200, b"expected original", None),
    (200, b"tampered original", "SOURCE_HASH_MISMATCH"),
    (503, b"unexpected failure", "SOURCE_DOWNLOAD_FAILED"),
    (302, b"unexpected redirect", "SOURCE_DOWNLOAD_FAILED"),
])
def test_source_is_cached_only_after_independent_stream_validation(tmp_path, status, data, expected_error):
    expected = b"expected original"
    source_id = str(uuid4())
    lease = Lease.parse(claim(video_id=source_id, source_hash=hashlib.sha256(expected).hexdigest()))
    guard = LeaseGuard(lease, threading.Event())
    requests, stream = [], Body(data)

    def receive(request):
        requests.append(request)
        assert request.url.path == f"/api/videos/{source_id}/content"
        assert request.headers["Accept-Encoding"] == "identity"
        return httpx.Response(status, headers={"content-length": str(len(data)), "content-type": "video/mp4",
                                             "location": "https://unused.invalid"}, stream=stream)

    client = WorkerClient("http://127.0.0.1:8080", "fixture", transport=httpx.MockTransport(receive))
    try:
        context = StageContext(lease, tmp_path, tmp_path / "stage", guard, source_client=client)
        if expected_error:
            with pytest.raises((WorkerError, WorkerClientError), match=expected_error):
                context.source_path()
            assert not list((tmp_path / "videos").iterdir())
        else:
            assert context.source_path().read_bytes() == expected
            assert context.source_path().read_bytes() == expected
            assert len(list((tmp_path / "videos").iterdir())) == 1
        assert stream.closed and len(requests) == 1
    finally:
        client.close()
