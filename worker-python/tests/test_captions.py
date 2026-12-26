"""Exercise real FFmpeg with an injected CPU decoder and no network or model files."""

import hashlib
import io
import json
import os
import subprocess
import tarfile
from pathlib import Path
from types import SimpleNamespace

import pytest
from livecut import local_speech as speech
from livecut import sense_voice_model as model
from livecut.asr import ASRError
from livecut.cli import main
from livecut.draft_subtitles import read_draft_srt
from livecut.speech_timing import position_boundaries

SAMPLE = Path(__file__).resolve().parents[2] / "frontend/preview/public/sample/lesson.mp4"


@pytest.fixture
def local(monkeypatch, tmp_path, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(model, "_download", lambda *_: pytest.fail("No download expected"))
    monkeypatch.setattr(model, "dependencies", lambda: (None, None))
    monkeypatch.setattr(model, "recognizer", lambda *args: object())
    monkeypatch.setattr(speech, "window_ms", lambda pcm, remaining, np: min(20_000, remaining))
    assets = tmp_path / "assets"
    assets.mkdir()
    monkeypatch.setattr(model, "FILES", {
        name: (len(name), hashlib.sha256(name.encode()).hexdigest()) for name in model.FILES
    })
    for name in model.FILES:
        (assets / name).write_bytes(name.encode())
    video = tmp_path / "original.mp4"
    subprocess.run([os.getenv("LIVECUT_FFMPEG_PATH", "ffmpeg"), "-v", "error", "-nostdin",
                    "-i", str(SAMPLE), "-f", "lavfi", "-i", "sine=440:d=25", "-c:v", "copy",
                    "-c:a", "aac", str(video)], check=True)
    out = tmp_path / "transcript"

    def invoke(*extra, code=None, source=video, directory=assets):
        status = main(["captions", str(source), "--model-dir", str(directory), "--out", str(out), *extra])
        result = json.loads(capsys.readouterr().out)
        assert status == (2 if code else 0), result
        assert result.get("error_code") == code, result
        return result

    return invoke, directory_view(video, assets, out)


def directory_view(video, assets, out):
    return SimpleNamespace(video=video, assets=assets, out=out, lock=out / ".asr.lock",
                           state=out / ".livecut-asr.json", captions=out / "source.srt")


def first(_engine, pcm, start, end, _np):
    assert abs(len(pcm) - (end - start) * 32) < 2048
    return [{"text": f"word {start}", "start_ms": start + 100, "end_ms": end - 100}]


def test_preflight_never_downloads_writes_or_starts_asr(local, monkeypatch):
    invoke, d = local
    monkeypatch.setattr(model, "recognizer", lambda *_: pytest.fail("check must not infer"))
    assert invoke("--check", "--download-model")["model_ready"]
    assert not invoke("--check", "--download-model", directory=d.assets / "missing")["model_ready"]
    assert not d.out.exists() and not (d.assets / "missing").exists()
    invoke("--check", source=SAMPLE, code="NO_AUDIO")
    monkeypatch.setattr(model, "dependencies", lambda: None)
    assert not invoke("--check")["runtime_ready"]
    invoke("--download-model", code="SPEECH_EXTRA_REQUIRED")
    assert not d.out.exists()


def test_restore_after_an_interruption_reuses_silence_and_never_overwrites_user_changes(local, monkeypatch):
    invoke, d = local
    windows = []

    def partial(engine, pcm, start, end, np):
        windows.append((start, end))
        if start == 0:
            return []
        if len(windows) == 2:
            raise ASRError("LOCAL_ASR_FAILED", "interrupted")
        return first(engine, pcm, start, end, np)

    monkeypatch.setattr(speech, "recognize", partial)
    invoke(code="LOCAL_ASR_FAILED")
    assert json.loads(d.state.read_bytes())["next_ms"] == 20000
    assert not d.captions.exists()
    partial_temp = d.out / ".livecut-local-0_xx4z6r.tmp"
    partial_temp.write_bytes(b"incomplete record")
    invoke("--language", "en", code="INVALID_CHECKPOINT")
    result = invoke()
    assert result["reused_chunks"] == result["new_chunks"] == 1
    assert result["cloud_asr_calls"] == result["new_text_calls"] == 0
    assert partial_temp.read_bytes() == b"incomplete record"
    assert windows == [(0, 20000), (20000, 25000), (20000, 25000)]
    assert read_draft_srt(d.captions, 25000)[0]["start_ms"] == 20100
    monkeypatch.setattr(speech, "extract_audio", lambda *_a, **_k: pytest.fail("no second decode"))
    assert invoke()["new_chunks"] == 0
    d.captions.write_bytes(b"edited")
    invoke(code="OUTPUT_CONFLICT")
    assert d.captions.read_bytes() == b"edited"
    assert not list(d.out.glob(".livecut-local-*.tmp"))[1:]


def test_mismatch_invalid_progress_and_tampering_are_not_treated_as_new_runs(local, monkeypatch):
    invoke, d = local
    monkeypatch.setattr(speech, "recognize", first)
    assert invoke()["subtitle_count"] == 2
    original = d.video.read_bytes()
    d.video.write_bytes(original + b"extra")
    invoke(code="INVALID_CHECKPOINT")
    d.video.write_bytes(original)
    actual = json.loads(d.state.read_bytes())
    actual["rows"][1]["start_ms"] = 1
    d.state.write_text(json.dumps(actual), encoding="utf-8")
    invoke(code="INVALID_CHECKPOINT")
    actual.pop("digest")
    d.state.write_text(json.dumps({**actual, "digest": speech._signature(actual)}), encoding="utf-8")
    invoke(code="INVALID_CHECKPOINT")
    d.state.write_bytes(b"{")
    invoke(code="INVALID_CHECKPOINT")


def test_wrong_weights_missing_assets_and_overlapping_owners(local, monkeypatch):
    invoke, d = local
    monkeypatch.setattr(speech, "recognize", first)
    invoke(code="MODEL_REQUIRED", directory=d.assets / "absent")
    with speech._exclusive_output(d.out):
        invoke(code="ASR_BUSY")
    (d.assets / "model.int8.onnx").write_bytes(b"changed")
    invoke("--download-model", code="INVALID_MODEL")
    d.lock.unlink()
    other = d.out.parent / "existing"
    other.write_bytes(b"do not change")
    os.link(other, d.lock)
    invoke(code="OUTPUT_CONFLICT")
    assert other.read_bytes() == b"do not change"


def test_all_silent_completes_no_file_and_no_cloud_fallback(local, monkeypatch):
    invoke, d = local
    monkeypatch.setattr(speech, "recognize", lambda *_: [])
    invoke(code="NO_SPEECH")
    assert not d.captions.exists()
    assert json.loads(d.state.read_bytes())["next_ms"] == 25000
    monkeypatch.setattr(speech, "recognize", lambda *_: pytest.fail("already complete"))
    invoke(code="NO_SPEECH")


def test_changed_source_during_decoding_never_publishes_a_partial_result(local, monkeypatch):
    invoke, d = local

    def change(*args):
        with d.video.open("ab") as handle:
            handle.write(b"modified")
        return []

    monkeypatch.setattr(speech, "recognize", change)
    invoke(code="SOURCE_CHANGED")
    assert not d.captions.exists() and not d.state.exists()


def test_download_verifies_both_layers_and_never_extracts_unrequested_files(tmp_path, monkeypatch):
    target = tmp_path / "model"
    files = {"model.int8.onnx": b"test model", "tokens.txt": b"test tokens"}
    monkeypatch.setattr(model, "FILES", {k: (len(v), hashlib.sha256(v).hexdigest()) for k, v in files.items()})
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:bz2") as bundle:
        for name, data in {**files, "../other": b"not wanted"}.items():
            entry = tarfile.TarInfo(model.PACKAGE + "/" + name)
            entry.size = len(data)
            bundle.addfile(entry, io.BytesIO(data))
    body = buffer.getvalue()
    monkeypatch.setattr(model, "ARCHIVE_BYTES", len(body))
    monkeypatch.setattr(model.urllib.request, "build_opener", lambda *_: SimpleNamespace(
        open=lambda req, timeout: io.BytesIO(body)))
    with pytest.raises(ASRError, match="incomplete or changed"):
        model.prepare_model(target, True)
    assert not list(target.iterdir())
    monkeypatch.setattr(model, "ARCHIVE_SHA", hashlib.sha256(body).hexdigest())
    model.prepare_model(target, True)
    assert model.model_ready(target) and set(p.name for p in target.iterdir()) == set(files)
    monkeypatch.setattr(model, "_download", lambda *_: pytest.fail("already verified"))
    model.prepare_model(target, True)
    for url in ("file:///temp", "http://github.com/path", "https://other.invalid/"):
        with pytest.raises(ASRError):
            model._ReleaseRedirect().redirect_request(None, None, 302, "", {}, url)


def test_playback_edges_choose_quiet_audio_without_crossing_windows_or_previous_short_cues():
    power = [1200] * 600
    power[52] = power[275] = power[390] = 2
    rows = [{"start_ms": 10620, "end_ms": 12990}, {"start_ms": 12990, "end_ms": 13900},
            {"start_ms": 14000, "end_ms": 14320}]
    a, b, c = position_boundaries(rows, 10000, power)
    assert a["start_ms"] == 10520
    assert a["end_ms"] == b["start_ms"] == 12750
    assert b["end_ms"] <= c["start_ms"] == 14000
    assert all(10000 <= cue["start_ms"] < cue["end_ms"] <= 16000 for cue in rows)
