"""Uploaded subtitles exercise the ASR slot without audio input or provider calls."""

import json
from contextlib import closing
from dataclasses import replace

import httpx
import pytest
import test_worker_export as export_fixtures
from livecut.media import MediaError
from livecut.segmentation import SegmentationError
from livecut.worker import AnalysisStageExecutor, Lease, WorkerError, sha256
from livecut.worker_client import WorkerClient, WorkerClientError
from test_worker import claim
from test_worker_execution import context, predecessor
from test_worker_presence import PresenceClient, worker

tools_and_sources = export_fixtures.tools_and_sources


def uploaded_config(**overrides):
    return {"transcript_source": "uploaded_srt_v1", "subtitle_sha256": "a" * 64,
            "asr_model": "uploaded-srt-v1", "max_asr_submissions": 0, **overrides}


def cues():
    return [
        {"utterance_id": "srt_u000001", "start_ms": 120, "end_ms": 600,
         "text": "字幕第一行\n第二行", "source_chunk_id": "uploaded_srt"},
        {"utterance_id": "srt_u000002", "start_ms": 700, "end_ms": 1000,
         "text": "字幕还允许在句间保留间隔。", "source_chunk_id": "uploaded_srt"},
    ]


@pytest.mark.parametrize("stage,protocol,private,resume,valid", [
    ("ASR", 12, True, False, True),
    ("ASR", 1, False, True, True),
    ("ASR", 13, False, True, True),
    ("MEDIA", 1, False, False, True),
    ("MEDIA", 13, False, False, True),
    ("MEDIA", 13, False, True, True),
    ("SEGMENT", 1, False, False, True),
    ("ASR", 1, False, False, False),
    ("ASR", 1, True, False, False),
    ("ASR", 12, False, False, False),
    ("ASR", 12, True, True, False),
    ("ASR", 13, False, False, False),
    ("ASR", 13, True, True, False),
    ("MEDIA", 12, True, False, False),
    ("SEGMENT", 12, True, False, False),
    ("SEGMENT", 13, False, False, False),
])
def test_private_cues_are_fenced_to_imported_asr(stage, protocol, private, resume, valid):
    config = uploaded_config()
    if private:
        config["imported_subtitle_cues"] = cues()
    if resume:
        config["preparation_reuse"] = {}
    value = claim(stage_type=stage, config=config, **({"required_worker_protocol": protocol} if protocol != 1 else {}))
    if valid:
        assert Lease.parse(value).config == config
    else:
        with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
            Lease.parse(value)


@pytest.mark.parametrize("bad_field", [
    {"asr_model": "paraformer-v2"}, {"max_asr_submissions": 1}, {"max_asr_submissions": False},
    {"subtitle_sha256": "A" * 64}, {"imported_subtitle_cues": []},
    {"imported_subtitle_cues": [{}] * 10001}, {"clip_request": {}},
])
def test_import_rejects_invalid_frozen_metadata_at_admission(bad_field):
    config = uploaded_config(imported_subtitle_cues=cues()) | bad_field
    with pytest.raises(WorkerError, match="INVALID_WORKER_PROTOCOL"):
        Lease.parse(claim(stage_type="ASR", required_worker_protocol=12, config=config))


@pytest.mark.parametrize("version,expected", [
    (404, False), (12, True), (11, None), (True, None), (503, None),
])
def test_srt_capability_requires_exact_server_protocol(version, expected):
    paths = []

    def receive(request):
        paths.append(request.url.path)
        if version in (404, 503):
            return httpx.Response(version)
        return httpx.Response(200, json={"srt_transcript_supported": True, "worker_protocol": version})

    with closing(WorkerClient("http://127.0.0.1", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        if expected is None:
            with pytest.raises(WorkerClientError):
                client.srt_transcript_supported()
        else:
            assert client.srt_transcript_supported() is expected
    assert paths == ["/api/job-capabilities/srt-transcript"]


@pytest.mark.parametrize("stage,supported,protocols", [
    ("ASR", False, (1,)), ("ASR", True, (1, 12)),
    (None, True, (1, 2, 12)), ("MEDIA", True, (1,)),
])
def test_only_registered_asr_capabilities_negotiate_import_protocol(tmp_path, stage, supported, protocols):
    client = PresenceClient(idle=True)
    seen = []

    def probe():
        seen.append(True)
        return supported

    client.srt_transcript_supported = probe
    client.worker_protocol_versions = lambda: (1, 2)
    runner = worker(tmp_path, client, [])
    with runner._registered(stage) as registered:
        assert registered and runner._protocol_versions == protocols
    assert client.registrations[-1][3].get("supported_protocol_versions", [1]) == list(protocols)
    assert bool(seen) == (stage in (None, "ASR"))


def imported_context(tmp_path, rows):
    ctx = context(tmp_path, "ASR")
    ctx.lease = replace(ctx.lease, required_worker_protocol=12, config=uploaded_config(imported_subtitle_cues=rows))
    _, media_info = predecessor(ctx, "MEDIA", "media_info", {"duration_ms": 1000})
    return ctx, media_info


def never_provider(*args, **kwargs):
    pytest.fail("Imported transcripts must not access ASR")


def test_valid_import_publishes_standard_transcript_with_no_wav_or_provider(tmp_path, monkeypatch):
    monkeypatch.setattr("livecut.worker.transcribe_file", never_provider)
    ctx, _ = imported_context(tmp_path, cues())
    executor = AnalysisStageExecutor(transport_factory=never_provider)
    manifest = executor(ctx)
    artifact, = manifest["artifacts"]
    transcript = ctx.directory / "asr" / "transcript.json"
    assert artifact["kind"] == "transcript" and artifact["sha256"] == sha256(transcript)
    assert json.loads(transcript.read_bytes()) == cues()
    assert manifest == executor(ctx)
    assert ctx.provider_input_hash is None and {p.name for p in transcript.parent.iterdir()} == {"transcript.json"}


@pytest.mark.parametrize("change", [
    {"start_ms": 599}, {"end_ms": 1001}, {"end_ms": True}, {"end_ms": 1000.0},
    {"text": "\u0000"}, {"text": "\t"}, {"text": "\ud800"}, {"text": "😀" * 1001},
    {"utterance_id": "srt_u000001"}, {"source_chunk_id": "provider"}, {"unknown": 1},
])
def test_invalid_normalized_rows_never_publish_or_request_provider(tmp_path, change):
    rows = cues()
    rows[1].update(change)
    ctx, _ = imported_context(tmp_path, rows)
    with pytest.raises(SegmentationError, match="Uploaded subtitle cues do not fit"):
        AnalysisStageExecutor(transport_factory=never_provider)(ctx)
    assert not (ctx.directory / "asr").exists()


def test_import_rejects_mismatched_media_artifact_before_publication(tmp_path):
    ctx, media_info = imported_context(tmp_path, cues())
    media_info.write_text('{"duration_ms": 10000}', encoding="utf-8")
    with pytest.raises(WorkerError, match="ARTIFACT_HASH_MISMATCH"):
        AnalysisStageExecutor(transport_factory=never_provider)(ctx)
    assert not (ctx.directory / "asr").exists()


@pytest.mark.parametrize("stage,import_supported,silent_supported,protocols", [
    ("MEDIA", True, True, (1, 13)), ("ASR", True, True, (1, 12, 13)),
    ("ASR", False, True, (1, 13)), ("ASR", True, False, (1, 12)),
])
def test_media_and_asr_scoped_workers_negotiated_independent_srt_support(
    tmp_path, stage, import_supported, silent_supported, protocols
):
    client = PresenceClient(idle=True)
    client.srt_transcript_supported = lambda: import_supported
    client.silent_srt_transcript_supported = lambda: silent_supported
    runner = worker(tmp_path, client, [])
    with runner._registered(stage) as registered:
        assert registered
    assert client.registrations[-1][2] == [stage]
    assert client.registrations[-1][3]["supported_protocol_versions"] == list(protocols)


@pytest.mark.parametrize("response,expected", [(404, False), (13, True), (12, None), (True, None)])
def test_silent_srt_capability_checks_exact_contract(response, expected):
    def receive(request):
        assert request.url.path == "/api/job-capabilities/silent-srt-transcript"
        if response == 404:
            return httpx.Response(response)
        return httpx.Response(200, json={"silent_srt_transcript_supported": True, "worker_protocol": response})

    with closing(WorkerClient("http://127.0.0.1", "synthetic-key", transport=httpx.MockTransport(receive))) as client:
        if expected is None:
            with pytest.raises(WorkerClientError):
                client.silent_srt_transcript_supported()
        else:
            assert client.silent_srt_transcript_supported() is expected


@pytest.mark.parametrize("audio", [False, True])
def test_srt_media_prepares_actual_h264_without_inventing_audio(tmp_path, tools_and_sources, audio):
    ffmpeg, ffprobe, sources = tools_and_sources
    ctx = context(tmp_path, "MEDIA")
    source = ctx.storage_root / ctx.lease.source_key
    source.write_bytes(sources[audio].read_bytes())
    ctx.lease = replace(ctx.lease, source_hash=sha256(source))
    executor = AnalysisStageExecutor(ffmpeg_path=ffmpeg, ffprobe_path=ffprobe, transport_factory=never_provider)
    if not audio:
        with pytest.raises(MediaError, match="Source has no audio stream"):
            executor(ctx)
        assert not (ctx.directory / "media-info.json").exists()
    ctx.lease = replace(ctx.lease, required_worker_protocol=13, config=uploaded_config())
    manifest = executor(ctx)
    assert {a["kind"] for a in manifest["artifacts"]} == ({"audio", "media_info"} if audio else {"media_info"})
    assert (ctx.directory / "audio.wav").exists() is audio
    info = json.loads((ctx.directory / "media-info.json").read_bytes())
    assert info["audio_codec"] == ("aac" if audio else None)
