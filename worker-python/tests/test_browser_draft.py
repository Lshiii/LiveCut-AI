"""Round trips for both edit modes. Neither model credentials nor a server are required."""

import hashlib
import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
import test_worker_export as export_fixtures
from livecut.browser_draft import parse_browser_draft, read_browser_draft
from livecut.cli import main
from livecut.media import probe_media
from livecut.segmentation import SegmentationError

tools_and_sources = export_fixtures.tools_and_sources
ROOT = Path(__file__).resolve().parents[2]
LESSON = ROOT / "frontend/preview/public/sample/lesson.mp4"
FIXTURE = ROOT / "fixtures/rough-cut-draft.synthetic.json"


def document():
    return json.loads(FIXTURE.read_bytes())


def span(a, b):
    return {"start_ms": a, "end_ms": b}


def test_editor_and_cli_use_the_same_synthetic_selection():
    original = document()
    draft = read_browser_draft(FIXTURE)
    assert draft.mode == "manual" and draft.review == "FOUND"
    assert draft.parts == [span(4500, 9000), span(13500, 25000)]
    assert draft.duration_ms == 16000 and not draft.audio
    assert "background refresh" not in draft.captions
    assert draft.captions.startswith("1\n00:00:00,000 --> 00:00:04,500\n")
    assert draft.captions.endswith("\n\n")
    assert original == document()


def test_v1_restores_chronological_union_and_clips_overlapping_speakers_at_each_join():
    data = document()
    data["version"] = 1
    del data["review"]
    data["edit"].update(ranges=[span(5000, 6000), span(0, 1500), span(1000, 2000), span(2000, 2500)],
                        kept=[], subtitles={"filename": "track.srt", "text":
                            "3\n00:00:02,000 --> 00:00:06,000\nB\n\n"
                            "4 00:00:00.500 --> 00:00:05.250 X1:0 X2:12 Y1:0 Y2:12\nA\n\n"
                            "00:00:07,000 --> 00:00:08,000\nNot kept\n"})
    saved = deepcopy(data)
    draft = parse_browser_draft(data)
    assert data == saved and draft.review is None
    assert draft.parts == [span(0, 2500), span(5000, 6000)]
    assert draft.captions == (
        "1\n00:00:00,500 --> 00:00:02,500\nA\n\n"
        "2\n00:00:02,000 --> 00:00:02,500\nB\n\n"
        "3\n00:00:02,500 --> 00:00:02,750\nA\n\n"
        "4\n00:00:02,500 --> 00:00:03,500\nB\n\n")
    data["edit"].update(mode="subtitles", kept=[1])
    selected = parse_browser_draft(data)
    assert selected.parts == [span(2000, 6000)]
    assert selected.captions == "1\n00:00:00,000 --> 00:00:04,000\nB\n\n"


def test_active_subtitle_selection_is_clipped_to_source_duration_and_never_uses_inactive_ranges():
    data = document()
    data["edit"].update(mode="subtitles", kept=[3, 1],
                        subtitles={"filename": "track.srt", "text":
                                   "00:00:23,000 --> 00:00:35,000\nB\n\n"
                                   "00:00:23,500 --> 00:00:24,000\nIgnored\n\n"
                                   "00:00:22,000 --> 00:00:23,100\nA\n"})
    draft = parse_browser_draft(data)
    assert draft.duration_ms == 3000 and draft.parts == [span(22000, 25000)]
    assert draft.captions == "1\n00:00:00,000 --> 00:00:01,100\nA\n\n2\n00:00:01,000 --> 00:00:03,000\nB\n\n"


@pytest.mark.parametrize("edit", [
    {"mode": "unknown"}, {"mode": "subtitles", "kept": []}, {"ranges": []}, {"kept": [1, 1]},
    {"kept": [0]}, {"kept": [True]}, {"kept": [6]}, {"subtitles": None}, {"includeAudio": 0},
    {"showSubtitles": "yes"}, {"sourceMs": 30000}, {"sourceMs": False}, {"ranges": [span(False, 15)]},
    {"ranges": [span(1, 1)]}, {"ranges": [span(0, 25001)]}, {"ranges": [span(0, 25000)] * 3001},
    {"ranges": [dict(span(0, 500), source="other.mp4")]}, {"extra": True},
    {"subtitles": {"filename": "../other.srt", "text": "bad"}},
    {"subtitles": {"filename": "titles.srt", "text": "bad"}},
])
def test_invalid_or_empty_edit_never_falls_back_to_another_mode(edit):
    data = document()
    data["edit"].update(edit)
    with pytest.raises(SegmentationError):
        parse_browser_draft(data)


@pytest.mark.parametrize("change", [
    {"kind": "livecut-workbench"}, {"version": 3}, {"version": True}, {"version": 1},
    {"source": None}, {"source": {"filename": "../other.mp4"}}, {"output": "user.mp4"},
    {"review": {"brief": "hello", "reason": "why", "status": "AUTOMATICALLY_APPROVED"}},
])
def test_drafts_cannot_supply_file_paths_or_bogus_review_state(change):
    with pytest.raises(SegmentationError):
        parse_browser_draft({**document(), **change})


@pytest.fixture
def cli(tmp_path, monkeypatch, capsys):
    def block(*args, **kwargs):
        pytest.fail("Offline draft export contacted an HTTP transport")

    monkeypatch.setattr(httpx.Client, "send", block)
    monkeypatch.delenv("LIVECUT_TEXT_API_KEY", raising=False)
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    out, path = tmp_path / "render", tmp_path / "edited.json"

    def invoke(*flags, video=LESSON, data=None, code=0):
        if isinstance(data, bytes):
            path.write_bytes(data)
        else:
            path.write_text(json.dumps(data or document()), encoding="utf8")
        actual = main(["render-draft", str(video), str(path), "--out", str(out), *flags])
        result = json.loads(capsys.readouterr().out)
        assert actual == code, result
        return result

    return invoke, out, path


def test_duplicate_keys_invalid_utf8_oversized_files_and_wrong_source_are_refused(cli, tmp_path):
    invoke, out, _ = cli
    for bad in (b"{", b"\xff", FIXTURE.read_bytes().replace(b"{", b'{"version":2,', 1)):
        assert invoke(data=bad, code=2)["error_code"] == "INVALID_BROWSER_DRAFT"
    assert invoke(data=b" " * (16 * 1024 * 1024 + 1), code=2)["error_code"] == "DRAFT_TOO_LARGE"
    wrong = tmp_path / LESSON.name
    wrong.write_bytes(b"x" * LESSON.stat().st_size)
    assert invoke(video=wrong, code=2)["error_code"] == "SOURCE_MISMATCH"
    assert not out.exists()


def test_check_rejects_wrong_durations_and_render_preserves_existing_files(cli):
    invoke, out, _ = cli
    check = invoke("--check")
    assert check["source_verified"] and check["new_text_calls"] == 0 and not out.exists()
    data = document()
    data["source"]["durationMs"] += 3000
    assert invoke("--check", data=data, code=2)["error_code"] == "DURATION_MISMATCH"
    data = document()
    data["edit"]["ranges"] = [span(i, i + 200) for i in range(0, 13000, 1000)]
    assert invoke("--check", data=data, code=2)["error_code"] == "TOO_MANY_PARTS"
    assert not out.exists()
    out.mkdir()
    (out / "cut.mp4").write_bytes(b"saved")
    assert invoke(code=2)["error_code"] == "OUTPUT_CONFLICT"
    assert (out / "cut.mp4").read_bytes() == b"saved"


def test_fixture_renders_a_silent_cut_and_matching_utf8_subtitles(cli, tools_and_sources):
    invoke, out, _ = cli
    result = invoke()
    assert result["status"] == "rendered" and result["edit_duration_ms"] == 16000
    assert result["audio"] is False and result["captions"]
    assert (out / "cut.srt").read_bytes() == read_browser_draft(FIXTURE).captions.encode("utf8")
    assert (out / "cut.mp4").stat().st_size > 0


@pytest.mark.parametrize("audio", [True, False])
def test_real_mp4_audio_follows_the_browser_toggle_and_missing_captions_stay_absent(cli, tools_and_sources, audio):
    _, ffprobe, sources = tools_and_sources
    video = sources[True]
    invoke, out, _ = cli
    data = document()
    data["source"].update(sizeBytes=video.stat().st_size, sha256=hashlib.sha256(video.read_bytes()).hexdigest(),
                          durationMs=3999, filename="renamed.mp4")
    data["edit"].update(subtitles=None, kept=[], ranges=[span(0, 1000), span(3000, 3999)],
                        includeAudio=audio, sourceMs=0)
    result = invoke(video=video, data=data)
    assert result["status"] == "rendered" and result["new_text_calls"] == 0
    assert result["audio"] == audio and not result["captions"]
    assert not (out / "cut.srt").exists()
    movie = probe_media(out / "cut.mp4", ffprobe_path=ffprobe)
    assert (movie.audio_codec is not None) == audio and abs(movie.duration_ms - 1999) <= 100
    assert invoke(video=video, data=data, code=2)["error_code"] == "OUTPUT_CONFLICT"


@pytest.mark.parametrize("change", ["draft", "source", "output"])
def test_stale_or_conflicting_export_never_publishes(cli, tmp_path, monkeypatch, change):
    invoke, out, path = cli
    source = tmp_path / "renamed.mp4"
    source.write_bytes(LESSON.read_bytes())

    def render(video, movie, *args, **kwargs):
        movie.write_bytes(b"temporary")
        if change == "output":
            out.mkdir()
            (out / "cut.mp4").write_bytes(b"existing")
        else:
            (source if change == "source" else path).write_bytes(b"replacement")
    monkeypatch.setattr("livecut.render_draft.export_composed_clip", render)
    result = invoke(video=source, code=2)
    if change == "output":
        assert result["error_code"] == "OUTPUT_CONFLICT"
        assert (out / "cut.mp4").read_bytes() == b"existing"
    else:
        assert result["error_code"] == change.upper() + "_CHANGED"
        assert not out.exists()
