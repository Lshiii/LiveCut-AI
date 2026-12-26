"""Exercise real offline renders without touching a provider or the user's media."""

import json
from pathlib import Path

import httpx
import pytest
from livecut import bundled
from livecut.browser_draft import read_browser_draft
from livecut.cli import main


@pytest.fixture
def demo(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "do-not-echo-the-token")
    monkeypatch.setattr(httpx.Client, "send", lambda *a, **kw: pytest.fail("Unexpected API call"))

    def run(*args, error=None):
        status = main(["demo", *args])
        logs = capsys.readouterr()
        assert "do-not-echo-the-token" not in logs.err + logs.out
        result = json.loads(logs.out)
        assert status == (2 if error else 0), result
        assert result.get("error_code") == error
        assert not list(tmp_path.glob(".livecut-demo-*"))
        return result

    return run


@pytest.mark.parametrize("args, picks, duration, count", [
    ([], [2, 4, 5], 16000, 2),
    (["--pick", "4-5", "--out", "简短 版"], [4, 5], 11500, 1),
    (["--pick", "1", "--pick", "5"], [1, 5], 11000, 2),
])
def test_sample_edits_have_a_playable_cut_and_an_editable_project(demo, args, picks, duration, count):
    result = demo(*args)
    assert result["status"] == "rendered" and result["sample"] and result["new_text_calls"] == 0
    assert result["selection"] == ("manual" if args else "preset")
    assert not result["audio"] and not result["approved"] and result["initial_review"] == "NEEDS_REVIEW"
    assert result["source_duration_ms"] == 25000 and result["parts"] == count
    assert result["edit_duration_ms"] == duration and abs(result["duration_ms"] - duration) <= 100
    out = Path(result["output_directory"])
    assert {p.name for p in out.iterdir()} == {
        "lesson.mp4", "lesson.srt", "livecut-browser-draft.json", "cut.mp4", "cut.srt",
    }
    for name in ("lesson.mp4", "lesson.srt"):
        assert (out / name).read_bytes() == (bundled.SAMPLE / name).read_bytes()
    assert (out / "cut.mp4").stat().st_size > 0
    draft = out / "livecut-browser-draft.json"
    assert json.loads(draft.read_bytes())["edit"]["kept"] == picks
    assert read_browser_draft(draft).captions.encode() == (out / "cut.srt").read_bytes()
    assert main(["render-draft", str(out / "lesson.mp4"), str(draft), "--check"]) == 0


@pytest.mark.parametrize("args,error", [
    (["--pick", "6"], "INVALID_CUE_RANGE"),
    (["--pick", "2-4", "--pick", "4"], "CUE_ORDER"),
    (["--pick", "5", "--pick", "1"], "CUE_ORDER"),
])
def test_invalid_selection_leaves_no_project(demo, tmp_path, args, error):
    demo(*args, error=error)
    assert not list(tmp_path.iterdir())


def test_sample_never_overwrites_or_publishes_on_tool_failure(demo, monkeypatch, tmp_path):
    monkeypatch.setenv("LIVECUT_FFPROBE_PATH", "missing-tool-for-test")
    demo(error="FFMPEG_REQUIRED")
    assert not list(tmp_path.iterdir())
    out = tmp_path / "livecut-demo"
    out.mkdir()
    (out / "cut.mp4").write_bytes(b"existing work")
    demo(error="OUTPUT_CONFLICT")
    assert (out / "cut.mp4").read_bytes() == b"existing work"


def test_demo_handles_output_appearing_during_render(demo, monkeypatch, tmp_path):
    from livecut import sample_edit

    original = sample_edit.render
    out = tmp_path / "livecut-demo"

    def concurrent(*args):
        result = original(*args)
        out.mkdir()
        (out / "lesson.srt").write_text("my edit")
        return result

    monkeypatch.setattr(sample_edit, "render", concurrent)
    demo(error="OUTPUT_CONFLICT")
    assert list(out.iterdir()) == [out / "lesson.srt"]
    assert (out / "lesson.srt").read_text() == "my edit"
