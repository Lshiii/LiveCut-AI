"""Partition PCM near pauses and turn timed SenseVoiceSmall tokens into source cues."""

import math
import re

from .asr import ASRError

SAMPLE_RATE = 16_000
FRAME_MS = 20
MAX_MS = 20_000
_FRAME = SAMPLE_RATE * FRAME_MS // 1000
_STOP = re.compile(r"[。！？!?…\.]$")
_CLAUSE = re.compile(r"[,，;；:：、]")


def window_ms(pcm, remaining_ms: int, np) -> int:
    """Prefer the middle of a quiet run. Force progress even for nonstop speech."""
    if remaining_ms <= MAX_MS:
        return remaining_ms
    # Leave at least four seconds for the tail instead of decoding a few samples.
    end = min(MAX_MS, remaining_ms - 4000)
    raw = np.frombuffer(pcm, dtype="<i2")
    frames = min(end // FRAME_MS, len(raw) // _FRAME)
    samples = raw[:frames * _FRAME].reshape(-1, _FRAME).astype(np.float32)
    power = np.sqrt(np.mean(samples * samples, axis=1))
    # A low local noise floor, capped to avoid treating music as silence.
    gate = max(24, min(480, float(np.percentile(power, 10)) * 1.5))
    quiet = power <= gate
    edges = np.flatnonzero(np.diff(np.r_[False, quiet, False]))
    best, score = end // FRAME_MS, 0.0
    for left, right in zip(edges[::2], edges[1::2], strict=True):
        center = int((left + right) // 2)
        if right == frames:
            center = max(center, int(right) - 3)
        length = int(right - left)
        if center * FRAME_MS < 10_000 or length < 4:
            continue
        value = min(length, 35) + center / 90
        if value > score:
            score, best = value, center
    return best * FRAME_MS


def _words(tokens: list[str]) -> str:
    return "".join(tokens).replace("▁", " ").strip()


def _boundary(tokens, at, i):
    token, following = tokens[i], tokens[i + 1]
    gap = at[i + 1] - at[i]
    if gap <= 0 or re.fullmatch(r"[,，;；:：、。！？!?….'’\-]+", following.strip()):
        return None
    # Keep contractions, decimal numbers and continued English word pieces together.
    if not following.startswith((" ", "▁")) and token[-1:].isascii() and following[:1].isascii():
        if token[-1:] in {"'", "-"} or (token[-1:].isalnum() and following[:1].isalnum()):
            return None
        if token.endswith(".") and following[:1].isdigit():
            return None
    if _STOP.search(token):
        return 0
    if _CLAUSE.search(token):
        return 1.5
    return max(1.0, 5.5 - gap / 120)


def _groups(tokens, at, end_ms):
    # Optimize one bounded speech window at a time. Prefer sentence ends and
    # pauses, without stranding the last one or two words in a separate cue.
    lengths = [0]
    breaks = {}
    for i, token in enumerate(tokens):
        lengths.append(lengths[-1] + sum(1 if c.isascii() else 2 for c in token))
        if i + 1 < len(tokens):
            value = _boundary(tokens, at, i)
            if value is not None:
                breaks[i + 1] = value
    breaks[len(tokens)] = 0
    costs = {0: 0.0}
    previous = {}
    for stop, penalty in breaks.items():
        end = min(end_ms if stop == len(tokens) else at[stop], at[stop - 1] + 520)
        best = math.inf
        for first in reversed(costs):
            width = lengths[stop] - lengths[first]
            seconds = (end - at[first]) / 1000
            if best < math.inf and (seconds > 8 or width > 125):
                break
            cost = (costs[first] + penalty + 1 + max(0, 1.5 - seconds) ** 2 * 4
                    + max(0, seconds - 4.5) ** 2 + (max(0, width - 72) / 11) ** 2)
            if cost < best:
                best, previous[stop] = cost, first
            if first and (at[first] - at[first - 1] >= 850 or breaks[first] == 0):
                break
        costs[stop] = best
    stop = len(tokens)
    parts = []
    while stop:
        parts.append((previous[stop], stop - 1))
        stop = previous[stop]
    return reversed(parts)


def timed_cues(result, start_ms: int, end_ms: int) -> list[dict]:
    tokens = list(result.tokens)
    times = list(result.timestamps)
    error = ASRError("ASR_TIMING", "Speech tokens and source times disagree. Retry the unfinished chunk")
    if (len(tokens) != len(times) or len(tokens) > 2000 or any(not isinstance(v, str) for v in tokens)
            or not isinstance(result.text, str) or _words(tokens) != result.text.strip()
            or any(not math.isfinite(t) or t < 0 for t in times)):
        raise error
    if not tokens:
        return []
    at = [start_ms + round(t * 1000) for t in times]
    if any(right < left for left, right in zip(at, at[1:])) or (at and at[-1] > end_ms + 100):
        raise error
    cues = []
    left = start_ms
    for begin, i in _groups(tokens, at, end_ms):
        point = at[i]
        # Timestamps mark token starts, not their ends. Share a boundary across
        # running speech and keep genuine long pauses out of the cut.
        following = at[i + 1] if i + 1 < len(at) else end_ms
        right = min(end_ms, point + 520, following - min(70, (following - point) // 3)
                    if i + 1 < len(at) else end_ms)
        text = _words(tokens[begin:i + 1])
        lo = max(left, at[begin] - 120)
        if any(c.isalnum() for c in text):
            if right <= lo or re.search(r"[\x00-\x1f\x7f-\x9f\ufeff]", text):
                raise error
            cues.append({"start_ms": lo, "end_ms": right, "text": text})
        left = right
    return cues


def position_boundaries(cues, start_ms, power):
    """Use 10-ms RMS bins to leave some onset before the first recognized token.

    A token peak often falls inside the spoken word. Share the new boundary
    across tightly adjoining lines. Never reach into a different audio window.
    """
    for i, row in enumerate(cues):
        prev = cues[i - 1] if i else None
        start = row["start_ms"]
        gap = start - prev["end_ms"] if prev else None
        tight = gap is not None and gap < 80
        target = start - (200 if tight else 150)
        # Preserve the previous cue's minimum playable span and at least half
        # of a real break. A chunk start is itself a hard boundary.
        floor = start_ms
        if prev:
            floor = max(floor, prev["start_ms"] + 480)
            if not tight:
                floor = max(floor, prev["end_ms"] + min(100, gap // 2))
        first = max(0, (max(floor, target - 80) - start_ms + 9) // 10)
        last = min(len(power), (target + 80 - start_ms) // 10 + 1)
        if last <= first:
            continue
        best = min(range(first, last), key=lambda j: float(power[j]) + 1.4 * abs(start_ms + j * 10 - target))
        new_start = start_ms + best * 10
        if tight:
            prev["end_ms"] = new_start
        row["start_ms"] = new_start
    return cues


def recognize(recognizer, pcm: bytes, start_ms: int, end_ms: int, np) -> list[dict]:
    audio = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    if audio.size == 0 or np.max(np.abs(audio)) <= 8:
        return []
    try:
        stream = recognizer.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio / 32768)
        recognizer.decode_stream(stream)
        cues = timed_cues(stream.result, start_ms, end_ms)
        step = SAMPLE_RATE // 100
        frames = audio[:len(audio) // step * step].reshape(-1, step)
        power = np.sqrt(np.mean(frames * frames, axis=1))
        return position_boundaries(cues, start_ms, power)
    except (TypeError, AttributeError, ValueError, RuntimeError, OSError, OverflowError):
        raise ASRError("LOCAL_ASR_FAILED", "Local recognition failed. Retry with the same output directory") from None
