"""Token times are model predictions. These cases exercise only the deterministic post-processing."""

import math
from types import SimpleNamespace

import pytest
from livecut.asr import ASRError
from livecut.speech_timing import timed_cues


def output(tokens, timestamps):
    return SimpleNamespace(text="".join(tokens).strip(), tokens=tokens, timestamps=timestamps)


def test_empty_silent_windows_and_stray_punctuation_do_not_invent_speech():
    assert timed_cues(output([], []), 0, 1000) == []
    assert timed_cues(output(["."], [1.50]), 800, 2400) == []
    result = output([".", " Say", " hello", "."], [0.2, 2.3, 2.65, 2.85])
    rows = timed_cues(result, 12000, 15000)
    assert len(rows) == 1 and rows[0]["text"] == "Say hello."
    assert 13500 < rows[0]["start_ms"] < 14500 < rows[0]["end_ms"] <= 15000


def test_time_groups_preserve_conditions_names_decimals_and_contractions():
    tokens = [" Don't", " pay", " more", " than", " 1", ".", "99", ".", " 支付", "前", "先", "领", "券", "。"]
    output_row = output(tokens, [0.24, 0.6, 1.08, 1.44, 2, 2.16, 2.34, 2.56, 4.3, 4.5, 4.8, 5.1, 5.4, 5.7])
    rows = timed_cues(output_row, 80000, 90000)
    assert [r["text"] for r in rows] == ["Don't pay more than 1.99.", "支付前先领券。"]
    assert 80000 <= rows[0]["start_ms"] < 80600
    assert 82560 < rows[0]["end_ms"] < 83800 < rows[1]["start_ms"] <= 84300
    assert 85700 <= rows[1]["end_ms"] < 87000
    result = output([" We", "'", "ll", " keep", " Q", "wen", "3", "."], [0, 0.06, 0.12, 1.2, 1.8, 1.9, 2.1, 2.2])
    assert [r["text"] for r in timed_cues(result, 0, 2400)] == ["We'll", "keep Qwen3."]


def test_no_word_is_lost_or_repeated_when_long_speech_is_split():
    tokens = [" word" + str(i) for i in range(60)]
    result = output(tokens, [i * 0.30 for i in range(60)])
    rows = timed_cues(result, 1_000_000, 1_018_000)
    assert 4 <= len(rows) <= 8
    assert " ".join(r["text"] for r in rows) == result.text
    assert all(0 < r["end_ms"] - r["start_ms"] <= 7000 for r in rows)
    assert all(a["end_ms"] <= b["start_ms"] for a, b in zip(rows, rows[1:]))


@pytest.mark.parametrize("timestamps", [[1], [0, math.nan], [-1, 0], [1.1, 1], [0, 3.0]])
def test_invalid_token_times_are_not_approximated(timestamps):
    with pytest.raises(ASRError, match="times disagree"):
        timed_cues(output([" a", " word"], timestamps), 12000, 14000)


def test_if_engine_text_no_longer_agrees_with_tokens_fail_closed():
    result = output(["hello"], [0.3])
    result.text = "different"
    with pytest.raises(ASRError):
        timed_cues(result, 0, 3000)
