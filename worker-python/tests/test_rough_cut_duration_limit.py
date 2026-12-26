"""Explicit limits are complete duration expressions, never interior substrings."""

import pytest
from livecut.rough_cut_duration_limit import rough_cut_edit_limit, rough_cut_max_duration_v2


@pytest.mark.parametrize(("brief", "expected"), [
    ("剪一条一分四十秒以内的完整讲解", 100_000),
    ("1分30秒以内", 90_000), ("不超过1分钟30秒", 90_000),
    ("一分三十秒以内", 90_000), ("最多两分钟五秒钟", 125_000),
    ("under 1 minute 30 seconds", 90_000), ("within 1 minute and 30 seconds", 90_000),
    ("under one minute thirty seconds", 90_000), ("1m30s maximum", 90_000),
    ("at most 1m30s", 90_000), ("不超过１分３０秒", 90_000),
    ("ＵＮＤＥＲ １ ＭＩＮＵＴＥ ３０ ＳＥＣＯＮＤＳ", 90_000),
    ("一分半以内", 90_000), ("不超过一分半钟", 90_000), ("一分钟半以内", 90_000),
    ("半分钟以内", 30_000), ("最多半分", 30_000),
    ("under one and a half minutes", 90_000), ("at most 1 minute and a half", 90_000),
    ("half a minute maximum", 30_000), ("under half a minute", 30_000),
    ("不超过0分30秒", 30_000), ("within 1 min 0 seconds", 60_000),
    ("under 1 min 30.125 seconds", 90_125),
    ("不超过 3 分钟", 180_000), ("两分钟以内", 120_000), ("三十秒之内", 30_000),
    ("最长 0.125 分钟", 7500), ("at most 2 minutes", 120_000), ("≤ 250 milliseconds", 250),
    ("not more than 45 seconds; 40 seconds maximum", 40_000),
    ("Make one beginner-friendly clip, no longer than 38 seconds. Keep the HTML input name example.", 38_000),
    ("Make the full cut not longer than 1 minute 30 seconds.", 90_000),
    ("no more than 30 minutes", 1_800_000), ("不超过1800000ms", 1_800_000),
    ("no more than 0.001 seconds", 1), ("保留关键讲解，时长上限为90秒。", 90_000),
    ("1,500 seconds maximum", 1_500_000), ("1,500秒以内", 1_500_000),
    ("under 1,234.125 seconds", 1_234_125),
])
def test_complete_explicit_caps(brief, expected):
    assert rough_cut_max_duration_v2(brief) == expected


@pytest.mark.parametrize("brief", [
    "源视频是120分钟，介绍 90 秒模型相关概念", "两三分钟左右", "1分30秒", "一分半", "半分钟",
    "不超过0秒", "under 0 minutes", "at most 31 minutes", "under 30 minutes 1 second",
    "under 1 minute 90 seconds", "1分60秒以内", "1分100秒以内", "under 1.5 min 30 seconds",
    "1分钟2分钟以内", "under 1 minute 2 minutes", "under 1 minute 30 seconds 2 seconds",
    "不超过1小时30秒", "1hour30seconds maximum", "1小时30秒以内", "under 1 minute 30 milliseconds",
    "1分三百秒以内", "under one hundred seconds", "under one point five minutes",
    "1/2分钟以内", "under +30 seconds", "under -30 seconds", "under 1-2 minutes",
    "不超过1到2分钟", "1至2分钟以内", "30秒到60秒以内", "under 1–2 minutes",
    "under 00:01:30", "00:01:30秒以内", "01:30以内", "从1分30秒以内找讲解",
    "在原片1分30秒以内找讲解", "从一分钟以内找", "find the first 90 seconds maximum",
    "when she says “under 90 seconds”, keep the explanation", '他说“不超过90秒”时的演示',
    'Keep the words "no longer than 38 seconds".', "Find the example no longer than 38 seconds from the start.",
    'keep the phrase "90 seconds maximum"', "when she says under 90 seconds keep the result",
    "原片提到一分半以内的规则", "不超过90秒左右", "大约不超过90秒", "roughly under 90 seconds",
    "90秒左右以内", "under about 90 seconds", "under 90 seconds or so", "under 90 seconds approximately",
    "比原片短不超过30秒", "shorten by under 30 seconds", "under 30 seconds shorter",
    "一分钟多以内", "至少90秒", "at least 90 seconds", "no less than 90 seconds", "少于约90秒",
    "under 0.0001 seconds", "30millisecondsomething maximum", "under 1minutebanana30seconds",
    "under 1 minute, 30 seconds", "1分钟，30秒以内", "not under 90 seconds",
    "under 1 minute 2 seconds 3 seconds 4 seconds 5 seconds maximum",
    "under 1 minute 2 seconds 3 seconds 4 seconds 5 seconds 6 seconds 7 seconds 8 seconds 9 seconds maximum",
    "1,50 seconds maximum", "12,34,500秒以内", "1,801 seconds maximum", "1,500 minutes maximum",
    "under 1 minute plus 30 seconds", "1分钟和30秒以内", "under 1 minute & 30 seconds",
    "从视频的1分30秒以内找出完整示例，不限制总长。", "原片的1分30秒以内展示了代码。",
    "原片在1分30秒以内讲到了定义，把这一段剪出来。", "截取原片中90秒以内出现的结果。",
    "Find the example within 90 seconds of the source video.",
    "Keep what happens within 1 minute 30 seconds after the intro.",
    "每段最多30秒，串成一条完整粗剪。", "开场不超过5秒，主体不超过90秒，结尾不超过5秒。",
    "Each segment must be under 30 seconds.", "30 seconds maximum per segment",
])
def test_unsupported_or_non_cap_runs_never_fall_back_to_an_inner_unit(brief):
    assert rough_cut_max_duration_v2(brief) is None
    assert rough_cut_edit_limit(brief) is None


@pytest.mark.parametrize(("brief", "seconds"), [
    ("剪成一条 90 秒的入门教程。先说解决什么问题，再保留一个完整的操作示例和结果。", 90),
    ("跳过寒暄和广告，控制在 2 分钟内。", 120), ("剪一条 60 秒的商品介绍。", 60),
    ("成片90秒", 90), ("剪成一分半。", 90), ("用两分钟讲清如何检索。", 120),
    ("20秒内讲清原理。", 20), ("请在两分钟内介绍。", 120), ("剪成 1 分 30 秒。", 90),
    ("总时长 １２０ 秒，开场不要超过5秒。", 120), ("60秒讲清楚", 60), ("剪个三分钟的干货。", 180),
    ("成片 2 分钟，最多 90 秒。", 90), ("原片前20秒是广告，成片1分30秒。", 90),
    ("Make a 90-second recap.", 90), ("Explain CSS in two minutes.", 120),
    ("Make a two-minute video.", 120), ("A 30-second recap.", 30), ("Trim to 45 seconds.", 45),
    ("Make a twenty-five-second summary.", 25), ("Keep it to 30 seconds.", 30),
])
def test_editorial_duration_is_part_of_an_edit_request(brief, seconds):
    assert rough_cut_edit_limit(brief) == seconds * 1000


@pytest.mark.parametrize("brief", [
    "保留原片前20秒", "原片第20秒内开始", "每段剪成12秒", "30秒到60秒", "剪一段30秒到60秒的介绍",
    "他用20秒讲清", "会议里说「剪成一分钟」", "标题是《三分钟看懂》", "按钮在 30 秒内失效",
    "删除30秒以内的片段", "保留最后20秒", "不要剪成30秒", "剪成大约90秒", "剪成2分钟左右",
    "Skip a 30-second clip of ads.", "Skip a two-minute video.", "Cut 20 seconds.", "Keep 20 seconds.",
    "I watched a 2-minute video.", "Remove the first 20 seconds.", "The drug works in 30 seconds.",
    "A minute ago", "Trim by 20 seconds.", "Make a 10-20 second video.", "Make a 45-minute recap.",
])
def test_editorial_duration_does_not_capture_source_ranges_searches_and_quoted_content(brief):
    assert rough_cut_edit_limit(brief) is None


def test_separate_valid_limits_survive_an_unsupported_expression():
    assert rough_cut_max_duration_v2("under 1 minute 90 seconds; 最长2分钟") == 120_000
    assert rough_cut_max_duration_v2("他说‘90秒以内’是广告，成片不超过1分30秒。") == 90_000


@pytest.mark.parametrize(("brief", "expected"), [
    ("整片不超过2分钟，每段不超过30秒。", 120_000),
    ("第一段最多30秒，第二段最多45秒，整片不超过2分钟。", 120_000),
    ("每段不超过30秒但总时长不超过90秒。", 90_000),
    ("总时长90秒以内，每段控制在20秒以内。", 90_000),
    ("不要超过90秒，分成三个各30秒以内的小节。", 90_000),
    ("90秒以内，每个例子不超过15秒。", 90_000),
    ("Keep the opening under 5 seconds and the whole video under 90 seconds.", 90_000),
    ("Each segment must be under 30 seconds; total length under 2 minutes.", 120_000),
    ("Make a cut under 90 seconds; each example under 20 seconds.", 90_000),
    ("It's important: total duration under 90 seconds; don't include ads.", 90_000),
    ("It's a useful explanation; keep it under 90 seconds and don't include the recap.", 90_000),
    ("I don't want ads; keep the full video under 90 seconds, and don't include the recap.", 90_000),
    ("从视频的1分30秒以内找出完整示例，成片不超过2分钟。", 120_000),
    ("定位到第1分30秒以内的演示，输出不超过2分钟。", 120_000),
    ("Make the full cut within 1 minute 30 seconds, preserving the setup.", 90_000),
    ("剪一条视频不超过90秒。", 90_000),
    ("保留要点，90秒以内。", 90_000), ("Use the key facts, 90 seconds maximum.", 90_000),
])
def test_scope_and_apostrophes_do_not_replace_the_global_cap(brief, expected):
    assert rough_cut_max_duration_v2(brief) == expected


@pytest.mark.parametrize("value", [None, 90, True, "", "x" * 2001])
def test_bounded_invalid_input(value):
    assert rough_cut_max_duration_v2(value) is None
