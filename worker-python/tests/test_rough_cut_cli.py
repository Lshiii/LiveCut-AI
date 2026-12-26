"""A single command runs the real planner. The provider is always synthetic here."""

import json
import os
import sys
from pathlib import Path

import httpx
import pytest
from livecut.cli import main
from livecut.draft_subtitles import read_draft_srt
from livecut.local_draft import video_id
from livecut.local_speech import _signature
from livecut.segmentation import SegmentationError
from test_intent import output, raw

SAMPLE = Path(__file__).resolve().parents[2] / "frontend/preview/public/sample/lesson.mp4"
GOALS = {"goals": [{"goal_id": "cache", "description": "cache", "queries": ["cache"]}],
         "constraints": {"keep_explanation_complete": True, "exclude": []}}
CUT = {"outputs": [output("cache", [("srt_u000002", "srt_u000002"), ("srt_u000004", "srt_u000005")],
                          ["srt_u000002", "srt_u000004", "srt_u000005"])]}


@pytest.fixture
def cli(monkeypatch, tmp_path, capsys):
    requests, replies = [], [GOALS, CUT]
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    monkeypatch.setenv("LIVECUT_TEXT_API_KEY", "private-unit-test-token")
    monkeypatch.setenv("LIVECUT_TEXT_API_STYLE", "dashscope")
    monkeypatch.setenv("LIVECUT_TEXT_MODEL", "synthetic-model")
    monkeypatch.setenv("LIVECUT_TEXT_BASE_URL", "https://model.invalid/api/v1")

    def provider(request):
        assert request.url.host == "model.invalid"
        requests.append(json.loads(request.content))
        reply = replies[len(requests) - 1]
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(200, json=raw(reply))

    monkeypatch.setattr("livecut.intent._new_text_client",
                        lambda *a: httpx.Client(transport=httpx.MockTransport(provider)))
    out = tmp_path / "draft"

    def invoke(*flags, brief="Explain stale cache reuse in under 20 seconds.", status=0, video=SAMPLE):
        assert main(["rough-cut", str(video), "--out", str(out), "--brief", brief, *flags]) == status
        io = capsys.readouterr()
        assert "private-unit-test-token" not in io.out + io.err
        return json.loads(io.out)
    return invoke, requests, replies, out


def test_preflight_checks_input_offline_with_no_output_or_config(cli, monkeypatch):
    invoke, requests, _, out = cli
    monkeypatch.delenv("LIVECUT_TEXT_API_KEY")
    result = invoke("--check")
    assert result == {"status": "checked", "duration_ms": 25000, "subtitle_count": 5, "passages": 1,
                      "requested_limit_ms": 20000, "max_text_calls": 2, "new_text_calls": 0,
                      "provider_configured": False, "provider_verified": False}
    assert invoke(status=2)["error_code"] == "MISSING_API_KEY"
    assert invoke("--max-calls", "1", status=2)["error_code"] == "INVALID_INPUT"
    assert not requests and not out.exists()


def test_local_transcription_preflight_and_draft_reuse(cli, monkeypatch):
    invoke, requests, _, out = cli
    runs = []

    def transcribe(args, directory):
        assert directory == out / "transcript" and args.language == "en"
        runs.append(args.check)
        report = {"duration_ms": 25000, "cloud_asr_calls": 0, "new_text_calls": 0}
        if args.check:
            return report
        directory.mkdir(exist_ok=True, parents=True)
        captions = directory / "source.srt"
        captions.write_bytes(SAMPLE.with_suffix(".srt").read_bytes())
        (directory / ".livecut-asr.json").touch()
        return {**report, "subtitles": str(captions), "source_sha256": video_id(SAMPLE),
                "transcript_sha256": _signature(read_draft_srt(captions, 25000))}

    monkeypatch.setattr("livecut.rough_cut_cli.make_captions", transcribe)
    flags = ("--transcribe", "--language", "en")
    assert invoke(*flags, "--check")["speech"]["cloud_asr_calls"] == 0
    assert runs == [True] and not out.exists() and not requests
    assert invoke(*flags)["edit_duration_ms"] == 16000
    assert invoke(*flags)["new_text_calls"] == 0 and len(requests) == 2
    assert runs == [True, False, False]


def test_transcribe_checks_for_a_provider_and_protects_existing_srt_run(cli, monkeypatch):
    invoke, requests, _, out = cli
    monkeypatch.setattr("livecut.rough_cut_cli.make_captions", lambda *_: pytest.fail("unexpected ASR"))
    assert invoke("--download-model", status=2)["error_code"] == "INVALID_INPUT"
    with monkeypatch.context() as patch:
        patch.delenv("LIVECUT_TEXT_API_KEY")
        assert invoke("--transcribe", status=2)["error_code"] == "MISSING_API_KEY"
    assert not out.exists() and not requests
    assert invoke()["new_text_calls"] == 2
    assert invoke("--transcribe", status=2)["error_code"] == "OUTPUT_CONFLICT"


@pytest.mark.parametrize("key", ["source_sha256", "transcript_sha256"])
def test_transcribe_rechecks_both_hashes_before_the_first_request(cli, monkeypatch, key):
    invoke, requests, _, out = cli
    captions = SAMPLE.with_suffix(".srt")
    report = {"duration_ms": 25000, "subtitles": str(captions), "source_sha256": video_id(SAMPLE),
              "transcript_sha256": _signature(read_draft_srt(captions, 25000))}
    report[key] = "0" * 64
    monkeypatch.setattr("livecut.rough_cut_cli.make_captions", lambda *_: report)
    assert invoke("--transcribe", status=2)["error_code"] == "SOURCE_CHANGED"
    assert not out.exists() and not requests


def test_browser_draft_and_shifted_captions_preserve_gaps_and_reuse_one_ledger(cli, monkeypatch):
    invoke, requests, _, out = cli
    result = invoke()
    assert len(requests) == result["new_text_calls"] == result["text_calls"] == 2
    assert result["status"] == "draft" and result["selection"] == "FOUND" and not result["approved"]
    assert result["edit_duration_ms"] == 16000
    assert not (out / "preview.mp4").exists()
    draft = json.loads((out / "livecut-browser-draft.json").read_bytes())
    assert draft["kind"] == "livecut-local-cut" and draft["version"] == 2
    assert draft["review"]["status"] == "FOUND" and draft["review"]["reason"]
    fixture = SAMPLE.parents[4] / "fixtures/rough-cut-draft.synthetic.json"
    assert draft == json.loads(fixture.read_bytes())
    assert draft["review"]["brief"] == "Explain stale cache reuse in under 20 seconds."
    assert draft["source"]["sha256"] == "1ae04ea82aed61bbc344195ba2264869ef17c0113ffaeb6d393df08235e5282e"
    assert draft["edit"]["mode"] == "manual" and draft["edit"]["kept"] == [2, 4, 5]
    assert draft["edit"]["ranges"] == [{"start_ms": 4500, "end_ms": 9000}, {"start_ms": 13500, "end_ms": 25000}]
    assert draft["edit"]["sourceMs"] == 4500 and draft["edit"]["showSubtitles"]
    assert "background refresh" in draft["edit"]["subtitles"]["text"]
    shifted = read_draft_srt(out / "draft.srt", 16000)
    assert [row["start_ms"] for row in shifted] == [0, 4500, 9500]
    assert shifted[-1]["end_ms"] == 16000
    assert all("background refresh" not in row["text"] for row in shifted)
    assert all(b"private-unit-test-token" not in f.read_bytes() for f in out.rglob("*") if f.is_file())
    assert invoke()["new_text_calls"] == 0
    assert invoke(brief="Another instruction", status=2)["error_code"] == "INVALID_CHECKPOINT"
    assert invoke("--max-calls", "3", status=2)["error_code"] == "INVALID_CHECKPOINT"
    monkeypatch.setenv("LIVECUT_TEXT_MODEL", "other-model")
    assert invoke(status=2)["error_code"] == "INVALID_CHECKPOINT"
    assert len(requests) == 2


def test_previous_unversioned_run_replays_original_grammar_without_new_requests(cli, monkeypatch):
    invoke, requests, _, out = cli
    brief = "用两分钟讲清缓存的更新方式。"
    with monkeypatch.context() as legacy:
        legacy.setattr("livecut.rough_cut_cli.DEMONSTRATION_ROUGH_CUT_PROTOCOL", 37)
        assert invoke(brief=brief)["requested_limit_ms"] is None
    marker = out / ".livecut/run.json"
    receipt = json.loads(marker.read_bytes())
    assert receipt.pop("protocol") == 37
    marker.write_text(json.dumps(receipt), encoding="utf8")
    result = invoke(brief=brief)
    assert result["requested_limit_ms"] is None
    assert result["new_text_calls"] == 0 and len(requests) == 2


def test_editorial_checkpoint_does_not_upgrade_or_repeat_requests(cli, monkeypatch):
    invoke, requests, _, out = cli
    with monkeypatch.context() as legacy:
        legacy.setattr("livecut.rough_cut_cli.DEMONSTRATION_ROUGH_CUT_PROTOCOL", 39)
        assert invoke()["new_text_calls"] == 2
    assert invoke()["new_text_calls"] == 0 and len(requests) == 2
    assert json.loads((out / ".livecut/run.json").read_bytes())["protocol"] == 39


def test_rough_cut_persists_latest_protocol_and_refuses_an_unknown_version(cli):
    invoke, requests, _, out = cli
    assert invoke(brief="剪成一条 60 秒的介绍。")["requested_limit_ms"] == 60_000
    marker = out / ".livecut/run.json"
    receipt = json.loads(marker.read_bytes())
    assert receipt["protocol"] == 40
    marker.write_text(json.dumps({**receipt, "protocol": 41}), encoding="utf8")
    assert invoke(brief="剪成一条 60 秒的介绍。", status=2)["error_code"] == "INVALID_CHECKPOINT"
    assert len(requests) == 2


def test_network_failure_is_recorded_without_repeating_an_uncertain_call(cli):
    invoke, requests, replies, _ = cli
    replies[1] = httpx.ReadTimeout("private-unit-test-token")
    assert invoke(status=2)["error_code"] == "PROVIDER_ERROR"
    repeated = invoke(status=2)
    assert repeated["error_code"] == "CALL_STATE_UNCERTAIN"
    assert len(requests) == repeated["recorded_calls"] == 2


def test_impossible_limit_identifies_the_cause_instead_of_only_exhausted_budget(cli):
    invoke, requests, _, out = cli
    result = invoke(brief="Explain the cache rule in under 2 seconds.", status=2)
    assert result["recorded_calls"] == len(requests) == 2
    assert "too long" in result["message"] and "--subtitles" in result["message"]
    assert not (out / "livecut-browser-draft.json").exists()


def test_no_selection_never_produces_a_spurious_preview(cli):
    invoke, requests, replies, out = cli
    replies[1] = {"outputs": [output("cache", [], [], status="NOT_FOUND")]}
    report = invoke("--preview", status=1)
    assert report["status"] == "no_selection" and report["selection"] == "NOT_FOUND"
    assert not (out / "livecut-browser-draft.json").exists() and not (out / "preview.mp4").exists()
    assert len(requests) == 2


def test_nonempty_destination_and_user_edits_are_never_overwritten(cli):
    invoke, requests, _, out = cli
    out.mkdir()
    source = out / "draft.srt"
    source.write_text("other project", encoding="utf-8")
    assert invoke(status=2)["error_code"] == "OUTPUT_CONFLICT" and not requests
    assert list(out.iterdir()) == [source]
    source.unlink()
    invoke()
    source.write_text("new wording", encoding="utf-8")
    assert invoke(status=2)["error_code"] == "OUTPUT_CONFLICT"
    assert source.read_text(encoding="utf-8") == "new wording"
    (out / ".livecut/intent/state.json").unlink()
    assert invoke(status=2)["error_code"] == "INVALID_CHECKPOINT"
    assert len(requests) == 2


def test_cli_refuses_aliasing_output_files_including_private_locks(cli, tmp_path):
    invoke, requests, _, out = cli
    out.mkdir()
    other = tmp_path / "own"
    other.touch()
    alias = out / ".discovery.lock"
    os.link(other, alias)
    assert invoke(status=2)["error_code"] == "OUTPUT_CONFLICT"
    assert not requests and other.read_bytes() == b""
    alias.unlink()
    invoke()
    os.link(other, out / ".livecut/intent/state.json.tmp")
    assert invoke(status=2)["error_code"] == "OUTPUT_CONFLICT"
    assert len(requests) == 2 and other.read_bytes() == b""


def test_preview_preflights_tools_and_only_renders_once(cli, monkeypatch, tmp_path):
    invoke, requests, _, out = cli
    monkeypatch.setenv("LIVECUT_FFMPEG_PATH", str(tmp_path / "missing"))
    assert invoke("--preview", status=2)["error_code"] == "FFMPEG_REQUIRED"
    assert not requests and not out.exists()
    monkeypatch.setenv("LIVECUT_FFMPEG_PATH", sys.executable)
    calls = []

    def render(video, path, ranges, **kwargs):
        path.write_bytes(b"example")
        calls.append(ranges)

    monkeypatch.setattr("livecut.rough_cut_cli.export_composed_clip", render)
    invoke()
    result = invoke("--preview")
    assert result["new_text_calls"] == 0 and Path(result["preview"]).read_bytes() == b"example"
    assert invoke("--preview")["new_text_calls"] == 0
    (out / "preview.mp4").write_bytes(b"editor")
    assert invoke("--preview", status=2)["error_code"] == "OUTPUT_CONFLICT"
    assert len(requests) == 2 and len(calls) == 1
    assert (out / "preview.mp4").read_bytes() == b"editor"


def test_render_never_replaces_a_new_user_file(cli, monkeypatch):
    invoke, requests, _, out = cli
    monkeypatch.setenv("LIVECUT_FFMPEG_PATH", sys.executable)

    def render(video, path, ranges, **kwargs):
        (out / "preview.mp4").write_bytes(b"mine")
        path.write_bytes(b"other")

    monkeypatch.setattr("livecut.rough_cut_cli.export_composed_clip", render)
    assert invoke("--preview", status=2)["error_code"] == "OUTPUT_CONFLICT"
    assert (out / "preview.mp4").read_bytes() == b"mine"
    assert not (out / ".livecut/preview.json").exists()


def test_source_replaced_during_planning_cannot_produce_a_wrong_preview(cli, tmp_path, monkeypatch):
    invoke, requests, _, out = cli
    from livecut import rough_cut_cli
    plan = rough_cut_cli._plan
    video = tmp_path / "copy.mp4"
    video.write_bytes(SAMPLE.read_bytes())

    def changed(*args):
        result = plan(*args)
        video.write_bytes(b"new")
        return result

    monkeypatch.setattr(rough_cut_cli, "_plan", changed)
    assert invoke("--subtitles", str(SAMPLE.with_suffix(".srt")), video=video, status=2)["error_code"] == "SOURCE_CHANGED"
    assert len(requests) == 2 and not (out / "livecut-browser-draft.json").exists()


@pytest.mark.parametrize("text, code", [
    (b"\xff", "SRT_ENCODING"), (b"", "SRT_COUNT"), (b"1\nbad\ntext", "SRT_FORMAT"),
    (b"1\n00:00:00,000 --> 00:00:01,000\ntext\n00:00:01,000 --> 00:00:02,000\nlost", "SRT_FORMAT"),
    (b"00:00:00,000 --> 00:00:25,001\ntext", "SRT_TIMING"),
    (b"00:00:00,000 --> 00:00:01,100\ntext\n\n00:00:01,000 --> 00:00:02,000\ntext", "SRT_TIMING"),
    pytest.param(b"X" * (1024 * 1024 + 1), "SRT_TOO_LARGE", id="over-1-MiB"),
])
def test_invalid_subtitles_are_rejected_before_any_provider_call(cli, tmp_path, text, code):
    invoke, requests, _, out = cli
    path = tmp_path / "example.srt"
    path.write_bytes(text)
    assert invoke("--subtitles", str(path), status=2)["error_code"] == code
    assert not requests and not out.exists()


def test_srt_normalization_uses_block_identity_without_reordering(tmp_path):
    srt = tmp_path / "课程.srt"
    srt.write_bytes("\ufeff99\r\n00:00:00.000 --> 00:00:03,000\r\n上\r\n下\r\n\r\n"
                    "00:00:03,000 --> 00:00:05,000\r\n结束".encode())
    rows = read_draft_srt(srt, 5000)
    assert rows[0]["text"] == "上\n下" and rows[1]["utterance_id"] == "srt_u000002"
    with pytest.raises(SegmentationError, match="cue 2"):
        read_draft_srt(srt, 4200)
