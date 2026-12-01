"""Optional linked captions must neither widen networking nor change media receipts."""

import hashlib
import io
import json
import shutil
import subprocess
import time
from datetime import datetime, timezone
from urllib.parse import urlencode
from uuid import uuid4

import httpx
import pytest
from livecut import source_import as imp
from livecut import source_import_download as dl
from livecut import source_import_subtitle as sub
from livecut.worker_client import WorkerClient, WorkerClientError

VIDEO = "BaW_jenozKc"
SOURCE = f"https://www.youtube.com/watch?v={VIDEO}"
VTT = b"WEBVTT\n\n00:00.100 --> 00:00.900\nPublic authored words.\n"


def timedtext(**changes):
    query = {"v": VIDEO, "lang": "en", "fmt": "vtt", "signature": "fixture"} | changes
    return "https://www.youtube.com/api/timedtext?" + urlencode(query)


def metadata(**changes):
    return {"extractor_key": "Youtube", "id": VIDEO,
            "subtitles": {"en": [{"ext": "vtt", "url": timedtext()},
                                  {"ext": "srt", "url": timedtext(fmt="srt")}]}} | changes


def descriptor(data=VTT):
    return {"format": "vtt", "language": "en", "sha256": hashlib.sha256(data).hexdigest(), "size_bytes": len(data)}


@pytest.mark.parametrize("changes", [
    {"id": "not-the-same-video"}, {"extractor_key": "BiliBili"}, {"subtitles": {}},
    {"subtitles": None, "automatic_captions": metadata()["subtitles"]},
    {"subtitles": {"en": metadata()["subtitles"]["en"], "fr": []}},
    {"subtitles": {"en-orig": metadata()["subtitles"]["en"]}},
])
def test_track_must_be_single_original_language_on_exact_youtube_source(changes):
    assert sub._single_track(metadata(**changes), SOURCE) is None


@pytest.mark.parametrize("url", [
    timedtext(v="different00"), timedtext(lang="fr"), timedtext(tlang="en"),
    timedtext(kind="asr"), timedtext(caps="asr"), timedtext(fmt="json3"),
    timedtext().replace("https:", "http:"), timedtext().replace("www.youtube.com", "127.0.0.1"),
    timedtext().replace("www.youtube.com", "www.youtube.com.evil.example"),
    timedtext().replace("www.youtube.com", "www.youtube.com:8443"),
    timedtext().replace("www.youtube.com", "user:password@www.youtube.com"),
    timedtext().replace("/api/timedtext", "/watch"), timedtext() + "&v=" + VIDEO,
])
def test_track_never_accepts_credentials_other_video_translation_asr_or_unofficial_endpoint(url):
    assert sub._single_track(metadata(subtitles={"en": [{"ext": "vtt", "url": url}]}), SOURCE) is None


def test_two_formats_are_one_track_but_multiple_named_tracks_are_ambiguous():
    assert sub._single_track(metadata(), SOURCE) == (VIDEO, "en", "vtt", timedtext())
    info = metadata()
    info["subtitles"]["en"].append({"ext": "vtt", "url": timedtext(name="other")})
    assert sub._single_track(info, SOURCE) is None


def test_one_guarded_request_has_no_auth_headers_or_shared_cookie_jar_and_preserves_exact_bytes(tmp_path):
    from yt_dlp.networking import Request

    requests = []
    class Ydl:
        def urlopen(self, request):
            requests.append(request)
            response = io.BytesIO(VTT)
            response.url, response.headers = request.url, {"Content-Length": str(len(VTT))}
            return response
    assert sub.optional_subtitle(Ydl(), metadata(), SOURCE, tmp_path, Request) == descriptor()
    assert (tmp_path / sub.SUBTITLE_FILE).read_bytes() == VTT
    assert len(requests) == 1 and requests[0].extensions["timeout"] == 5
    assert not {"authorization", "cookie", "host"} & {key.lower() for key in requests[0].headers}
    policy = requests[0].extensions["cookiejar"]._policy
    assert not policy.set_ok(None, None) and not policy.return_ok(None, None)
    assert sub.verified_subtitle(descriptor(), tmp_path) == descriptor()
    (tmp_path / sub.SUBTITLE_FILE).write_bytes(VTT.replace(b"Public", b"Secret"))
    with pytest.raises(ValueError, match="changed"):
        sub.verified_subtitle(descriptor(), tmp_path)


@pytest.mark.parametrize("body,final_url,headers", [
    (b"\xff", timedtext(), {}), (b"<html>sign in</html>", timedtext(), {}),
    (VTT, timedtext(v="different00"), {}), (VTT, timedtext(), {"Content-Length": str(sub.MAX_SUBTITLE_BYTES + 1)}),
    (b"x" * (sub.MAX_SUBTITLE_BYTES + 1), timedtext(), {}),
], ids=["invalid-utf8", "html", "wrong-video", "content-length-limit", "stream-limit"])
def test_optional_bad_or_oversized_response_leaves_no_published_file(tmp_path, body, final_url, headers):
    from yt_dlp.networking import Request

    class Ydl:
        def urlopen(self, request):
            response = io.BytesIO(body)
            response.url, response.headers = final_url, headers
            return response
    assert sub.optional_subtitle(Ydl(), metadata(), SOURCE, tmp_path, Request) is None
    assert not (tmp_path / sub.SUBTITLE_FILE).exists()


@pytest.mark.parametrize("available", [True, False])
def test_download_uses_existing_guarded_transport_and_optional_failure_preserves_media(monkeypatch, tmp_path, available):
    import yt_dlp

    requests = []
    media_url = "https://media.example/fixture"
    class Ydl:
        def __init__(self, options, **kwargs):
            assert options["cookiefile"] is None and options["cookiesfrombrowser"] is None
            assert not options.get("writesubtitles") and not options.get("listsubtitles")
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def add_info_extractor(self, extractor):
            pass
        def build_request_director(self, handlers):
            assert [handler.RH_KEY for handler in handlers] == ["Urllib"]
        def extract_info(self, *args, **kwargs):
            return metadata(duration=1, formats=[{"protocol": "https", "url": media_url,
                "vcodec": "avc1", "acodec": "aac"}])
        def urlopen(self, request):
            requests.append(request.url)
            if request.url != media_url and not available:
                raise TimeoutError("optional captions unavailable")
            response = io.BytesIO(b"media" if request.url == media_url else VTT)
            response.url, response.headers = request.url, {}
            return response
    monkeypatch.setattr(yt_dlp, "YoutubeDL", Ydl)
    monkeypatch.setattr(dl, "install_network_guard", lambda: None)
    monkeypatch.setattr(dl.sys, "addaudithook", lambda hook: None)
    result = dl.download(SOURCE, tmp_path, 1024)
    assert result["files"] == ["stream-0.media"] and result["downloaded_bytes"] == 5
    assert (tmp_path / "stream-0.media").read_bytes() == b"media"
    assert (result.get("subtitle") == descriptor()) is available
    assert requests == [media_url, timedtext()]


@pytest.mark.parametrize("change", [
    {"format": "xml"}, {"language": "en;bad"}, {"language": "EN"}, {"language": "x" * 36},
    {"sha256": "A" * 64}, {"size_bytes": True}, {"size_bytes": 0},
    {"size_bytes": sub.MAX_SUBTITLE_BYTES + 1}, {"path": "other"},
])
def test_subtitle_descriptor_is_an_exact_small_header_safe_contract(change):
    with pytest.raises(ValueError):
        sub.subtitle_descriptor(descriptor() | change)


def claim():
    def instant(value):
        return datetime.fromtimestamp(value, timezone.utc).isoformat().replace("+00:00", "Z")
    now = time.time()
    return {"id": str(uuid4()), "url": SOURCE, "attempt": 1, "run_token": str(uuid4()),
            "lease_until": instant(now + 90), "hard_deadline_at": instant(now + 3600), "max_bytes": 8 * 1024 * 1024}


def test_optional_subtitle_header_and_exact_journal_replay_survive_lost_response_after_lease(tmp_path):
    value, requests, downloads = claim(), [], []
    def respond(request):
        body = json.loads(request.content)
        if request.url.path.endswith("/claim"):
            return httpx.Response(200, json={"claim": value})
        if request.url.path.endswith("/heartbeat"):
            return httpx.Response(200, json={key: value[key] for key in ("lease_until", "hard_deadline_at")})
        assert request.url.path.endswith("/complete")
        requests.append((body, request.headers.get("X-LiveCut-Source-Subtitle")))
        assert "subtitle" not in body
        if len(requests) == 1:
            raise httpx.ReadTimeout("lost response")
        return httpx.Response(200, json={"id": value["id"], "url": SOURCE, "status": "COMPLETED", "phase": "COMPLETED",
            "progress_percent": 100, "downloaded_bytes": 5, "video_id": str(uuid4()), "error_code": None,
            "attempt": 1, "created_at": "now", "updated_at": "now"})
    client = imp.SourceImportClient(WorkerClient("https://java.test", "fixture", transport=httpx.MockTransport(respond)))
    def download(*args):
        downloads.append(1)
        return {}
    def normalize(result, parsed, directory, guard):
        (directory / "source.mp4").write_bytes(b"media")
        (directory / sub.SUBTITLE_FILE).write_bytes(VTT)
        return {**parsed.identity(), "sha256": "a" * 64, "size_bytes": 5, "subtitle": descriptor()}
    worker = imp.SourceImportWorker(client, tmp_path / "storage", tmp_path / "journal", downloader=download, normalizer=normalize)
    with pytest.raises(WorkerClientError):
        worker.run_once()
    journal = tmp_path / "journal/pending-callback.json"
    pending = json.loads(journal.read_text())
    assert pending["body"]["subtitle"] == descriptor()
    pending["lease_until"], pending["hard_deadline_at"] = 1, 2
    imp._atomic(journal, pending)
    restarted = imp.SourceImportWorker(client, tmp_path / "storage", tmp_path / "journal", downloader=download, normalizer=normalize)
    assert restarted.run_once() == "callback_replayed"
    assert len(downloads) == 1 and requests[0] == requests[1]
    assert requests[0][1] == f"vtt;en;{descriptor()['sha256']};{len(VTT)}"
    assert list((tmp_path / "storage").rglob(sub.SUBTITLE_FILE))[0].read_bytes() == VTT


FFMPEG, FFPROBE = shutil.which("ffmpeg"), shutil.which("ffprobe")


@pytest.mark.skipif(not (FFMPEG and FFPROBE), reason="real FFmpeg required")
@pytest.mark.parametrize("offset,tampered,valid", [(0, False, True), (0.2, False, False), (0, True, False)])
def test_real_normalization_only_retains_subtitle_for_unchanged_zero_clock(tmp_path, offset, tampered, valid):
    source = tmp_path / "stream-0.media"
    subprocess.run([FFMPEG, "-nostdin", "-v", "error", "-itsoffset", str(offset), "-f", "lavfi",
        "-i", "color=size=64x64:rate=10", "-f", "lavfi", "-i", "sine=sample_rate=48000", "-t", "1.2",
        "-c:v", "mpeg4", "-c:a", "pcm_s16le", "-f", "matroska", str(source)],
        check=True, capture_output=True, timeout=15)
    (tmp_path / sub.SUBTITLE_FILE).write_bytes(VTT)
    parsed = imp.ImportClaim.parse(claim())
    class Guard:
        phase, next_heartbeat, downloaded_bytes = "DOWNLOADING", 0, 0
        def check(self):
            pass
        def remaining(self):
            return 30
    candidate = descriptor() | ({"sha256": "b" * 64} if tampered else {})
    result = imp.normalize_download({"files": [source.name], "subtitle": candidate}, parsed, tmp_path, Guard(),
                                   ffmpeg_path=FFMPEG, ffprobe_path=FFPROBE)
    imp._cleanup_temporary(tmp_path, keep_subtitle="subtitle" in result)
    assert (result.get("subtitle") == descriptor()) is valid
    assert (tmp_path / sub.SUBTITLE_FILE).exists() is valid
    assert (tmp_path / "source.mp4").is_file()
