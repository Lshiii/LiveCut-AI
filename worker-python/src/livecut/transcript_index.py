"""A local, extractive map of a transcript for the first rough cut.

Only the map is compressed. All utterances remain searchable and clip boundaries
are still validated against the original transcript.
"""

import hashlib
import math
import re
from collections import Counter
from itertools import accumulate

from .clip_rough_cut_protocol import TRANSCRIPT_INDEX_PROTOCOL
from .intent_retrieval import terms
from .segmentation import _inputs, _json
from .topic_contracts import validate_topic_result

_MAX_SECTIONS = 48  # RoughCutTopics.freeze keeps at most this many sections.
_PASSAGE_MS = 95_000
STRATEGY = "transcript_index_v1"
_SENTENCE_END = re.compile(r"""[.!?。！？…][」”'")\]]*\s*$""")


def _boundaries(items: list[dict], tokens: list[Counter]) -> list[int]:
    # Silent stretches should neither consume sections nor hide dense passages.
    elapsed = list(accumulate((u["end_ms"] - u["start_ms"] for u in items), initial=0))
    count = min(_MAX_SECTIONS, max(1, round(elapsed[-1] / _PASSAGE_MS)))
    width = elapsed[-1] / count
    starts = [0]

    def cost(pos: int) -> float:
        before, after = items[pos - 1], items[pos]
        left = set().union(*tokens[max(0, pos - 3):pos])
        right = set().union(*tokens[pos:pos + 3])
        continuity = len(left & right) / max(1, len(left | right))
        pause = min(1, (after["start_ms"] - before["end_ms"]) / 1500)
        complete = bool(_SENTENCE_END.search(before["text"]))
        return (abs(elapsed[pos] - target) / width + 0.5 * continuity
                - 0.14 * pause - 0.09 * complete)

    pos = 1
    for n in range(1, count):
        target = n * width
        while pos < len(items) and elapsed[pos] < target - width * 0.35:
            pos += 1
        first = pos
        while pos < len(items) and elapsed[pos] <= target + width * 0.35:
            pos += 1
        if pos > first:
            starts.append(min(range(first, pos), key=cost))
    return [*starts, len(items)]


def _excerpt(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text.rfind(" ", limit * 2 // 3, limit)
    return text[:cut if cut > 0 else limit - 1].rstrip() + "…"


def _passage(items: list[dict], tokens: list[Counter], weights: dict[str, float]) -> tuple[str, str]:
    # Reward distinctive phrases repeated within this passage. A duplicate cue
    # (e.g. a repeated intro) should not crowd out the rest of the excerpt.
    ranked = sorted(range(len(items)), key=lambda i: (
        -sum(weights[t] for t in sorted(tokens[i])) / math.sqrt(max(1, len(tokens[i]))), i
    ))
    chosen, covered = [], set()
    for i in ranked:
        band = 4 * i // len(items)
        if band in covered or any(tokens[i] == tokens[j] for j in chosen):
            continue
        chosen.append(i)
        covered.add(band)
        if len(covered) == 4:
            break
    title = _excerpt(items[chosen[0]]["text"], 76)
    if len(chosen) == 1:
        return title, _excerpt(items[chosen[0]]["text"], 300)
    limit = 300 // (len(chosen) - 1)
    summary = "\n…\n".join(_excerpt(items[i]["text"], limit) for i in sorted(chosen[1:]))
    return title, summary


def index_segments(items: list[dict]) -> list[dict]:
    """Partition validated, ordered utterances. Never invent evidence or times."""
    if not items:
        return []
    tokens = [Counter(t for t in terms(item["text"]) if len(t) > 1) for item in items]
    bounds = _boundaries(items, tokens)
    spans = list(zip(bounds[:-1], bounds[1:], strict=True))
    counts = [Counter(t for row in tokens[a:b] for t in row) for a, b in spans]
    frequency = Counter(t for passage in counts for t in passage)
    sections = []
    for number, ((a, b), passage) in enumerate(zip(spans, counts, strict=True), 1):
        weights = {t: math.log1p(count) * math.log(1 + len(spans) / frequency[t]) ** 2
                   for t, count in passage.items()}
        title, summary = _passage(items[a:b], tokens[a:b], weights)
        first, last = items[a], items[b - 1]
        sections.append({
            "segment_id": f"passage_{number:03d}", "title": title, "summary": summary,
            "keywords": [], "start_utterance_id": first["utterance_id"],
            "end_utterance_id": last["utterance_id"], "start_ms": first["start_ms"],
            "end_ms": last["end_ms"],
            "audio_evidence_utterance_ids": [u["utterance_id"] for u in items[a:b]],
        })
    return sections


def index_claim_matches(config: dict, stage: str, protocol: int) -> bool:
    if "topic_strategy" not in config:
        return protocol != TRANSCRIPT_INDEX_PROTOCOL
    return (config["topic_strategy"] == STRATEGY and config.get("analysis_mode") == "topics"
            and type(config.get("max_text_calls")) is int and config["max_text_calls"] == 0
            and config.get("visual_provider") == "none"
            and stage in {"MEDIA", "ASR", "SEGMENT", "TIMELINE"}
            and (protocol == TRANSCRIPT_INDEX_PROTOCOL) == (stage in {"SEGMENT", "TIMELINE"})
            and config.keys().isdisjoint({"clip_request", "agent_turn", "preparation_reuse"}))


def build_transcript_index(utterances, duration_ms, *, job_id, video_id, generation, asr_model_id):
    items = _inputs(utterances, duration_ms)
    source = {"pipeline_version": STRATEGY, "duration_ms": duration_ms, "utterances": items}
    result = {
        **source, "schema_version": "1.0", "analysis_mode": "topics", "data_kind": "transcript_index",
        "job_id": job_id, "video_id": video_id, "analysis_generation": generation,
        "transcript_version": "asr-v1", "review_status": "DRAFT",
        "provenance": {"asr_model_id": asr_model_id, "config_hash": hashlib.sha256(_json(source).encode()).hexdigest()},
        "frames": [], "segments": index_segments(items),
    }
    validate_topic_result(result)
    return result
