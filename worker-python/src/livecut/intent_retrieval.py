"""Source-bound text retrieval. Dense vectors are optional, never simulated."""
from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Callable

from .segmentation import SegmentationError, _discovery_directory_lock, _json, _save

INDEX_VERSION = "intent-chunks-v1-bm25-cjk-bigrams-dense-400char-mean"
MAX_CHAPTER_BRIDGE_CHARS = 2048
TOTAL_CHAPTER_BRIDGE_CHARS = 4096
_SHORT_CHAPTER_GAP_CUES = 8
_SHORT_CHAPTER_GAP_MS = 20_000
Embedder = Callable[[list[str]], list[list[float]]]


def terms(text: str) -> list[str]:
    """A documented local lexical tokenizer, not a learned semantic encoder."""
    normalized = unicodedata.normalize("NFKC", text).casefold()
    result = re.findall(r"[a-z0-9]+", normalized)
    for phrase in re.findall(r"[\u3400-\u9fff]+", normalized):
        result.extend(phrase)
        result.extend(phrase[i:i + 2] for i in range(len(phrase) - 1))
    return result


def _vectors(value: object, count: int, dimension: int | None = None) -> list[list[float]]:
    if not isinstance(value, list) or len(value) != count:
        raise SegmentationError("INVALID_EMBEDDINGS", "Embedding batch has an invalid row count")
    result = []
    for row in value:
        if not isinstance(row, list) or not 1 <= len(row) <= 4096:
            raise SegmentationError("INVALID_EMBEDDINGS", "Embedding dimensions are invalid")
        if dimension is None:
            dimension = len(row)
        if len(row) != dimension or any(type(x) not in {float, int} or not math.isfinite(x) for x in row):
            raise SegmentationError("INVALID_EMBEDDINGS", "Embedding values must be finite equal-sized vectors")
        norm = math.sqrt(sum(float(x) ** 2 for x in row))
        if not math.isfinite(norm) or norm <= 0:
            raise SegmentationError("INVALID_EMBEDDINGS", "Embedding vectors must have a positive norm")
        result.append([float(x) / norm for x in row])
    return result


def _chunks(items: list[dict], max_chars: int, max_items: int) -> list[dict]:
    result, cursor = [], 0
    while cursor < len(items):
        end, size = cursor, 0
        while end < len(items) and end - cursor < max_items:
            extra = len(items[end]["text"])
            if end > cursor and (size + extra > max_chars
                                 or items[end]["end_ms"] - items[cursor]["start_ms"] > 40000):
                break
            size += extra
            end += 1
        section = items[cursor:end]
        result.append({"chunk_id": f"chunk-{len(result) + 1:05d}",
            "utterance_ids": [u["utterance_id"] for u in section],
            "start_ms": section[0]["start_ms"], "end_ms": section[-1]["end_ms"],
            "text": "\n".join(u["text"] for u in section)})
        cursor = end if end == cursor + 1 else end - 1
        if end == len(items):
            break
    return result


def _document_vectors(chunks: list[dict], embedder: Embedder) -> list[list[float]]:
    """Cover long whole-source sentences without silently truncating their tail.

    Retrieval chunks still retain complete ASR IDs/text. Only the local encoder
    representation uses bounded character slices, averaged and L2 normalized.
    The CPU BGE tokenizer's 512-token limit can therefore accommodate each slice.
    """
    slices, groups = [], []
    for chunk in chunks:
        start = len(slices)
        text = chunk["text"]
        slices.extend(text[offset:offset + 400] for offset in range(0, len(text), 400))
        groups.append((start, len(slices)))
    if not slices:
        return []
    encoded = _vectors(embedder(slices), len(slices))
    pooled = [[sum(encoded[i][column] for i in range(start, end)) / (end - start)
               for column in range(len(encoded[0]))] for start, end in groups]
    return _vectors(pooled, len(chunks))


def build_index(items: list[dict], *, source_hash: str, transcript_hash: str,
                cache_dir: str | Path, dense_embedder: Embedder | None = None,
                embedding_model_id: str | None = None, max_chars: int = 900,
                max_items: int = 8) -> dict:
    """Reuse a validated index only for identical source, transcript and encoder."""
    if type(max_chars) is not int or not 100 <= max_chars <= 4000 or type(max_items) is not int or not 1 <= max_items <= 20:
        raise SegmentationError("INVALID_INPUT", "Invalid evidence chunk limits")
    if dense_embedder is not None and (not isinstance(embedding_model_id, str)
                                       or not 1 <= len(embedding_model_id.strip()) <= 200):
        raise SegmentationError("INVALID_INPUT", "A dense encoder requires a stable model fingerprint")
    if dense_embedder is None and embedding_model_id is not None:
        raise SegmentationError("INVALID_INPUT", "An encoder identity cannot imply absent embeddings")
    chunks = _chunks(items, max_chars, max_items)
    config = {"version": INDEX_VERSION, "source_hash": source_hash, "transcript_hash": transcript_hash,
              "utterances": items, "max_chars": max_chars, "max_items": max_items,
              "embedding_model_id": embedding_model_id}
    fingerprint = hashlib.sha256(_json(config).encode()).hexdigest()
    path = Path(cache_dir) / f"index-{fingerprint}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = "bm25_dense_rrf" if dense_embedder is not None else "bm25"
    with _discovery_directory_lock(path.parent / fingerprint):
        return _index_file(path, fingerprint, chunks, source_hash, transcript_hash,
                           embedding_model_id, dense_embedder, mode)


def _index_file(path: Path, fingerprint: str, chunks: list[dict], source_hash: str, transcript_hash: str,
                embedding_model_id: str | None, dense_embedder: Embedder | None, mode: str) -> dict:
    if path.exists():
        import json
        try:
            index = json.loads(path.read_text(encoding="utf-8"))
            if (set(index) != {"index_hash", "version", "source_hash", "transcript_hash", "embedding_model_id",
                              "retrieval_mode", "chunks", "vectors", "content_hash"}
                    or index["index_hash"] != fingerprint or index["chunks"] != chunks
                    or index["retrieval_mode"] != mode or index["version"] != INDEX_VERSION
                    or index["source_hash"] != source_hash or index["transcript_hash"] != transcript_hash
                    or index["embedding_model_id"] != embedding_model_id
                    or index["content_hash"] != hashlib.sha256(_json({k: v for k, v in index.items() if k != "content_hash"}).encode()).hexdigest()):
                raise ValueError
            if dense_embedder is not None:
                _vectors(index["vectors"], len(chunks))
            elif index["vectors"] is not None:
                raise ValueError
            return index
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise SegmentationError("INVALID_RETRIEVAL_INDEX", "Cached evidence index is malformed") from exc
    vectors = _document_vectors(chunks, dense_embedder) if dense_embedder else None
    index = {"index_hash": fingerprint, "version": INDEX_VERSION, "source_hash": source_hash,
             "transcript_hash": transcript_hash, "embedding_model_id": embedding_model_id,
             "retrieval_mode": mode, "chunks": chunks, "vectors": vectors}
    index["content_hash"] = hashlib.sha256(_json(index).encode()).hexdigest()
    _save(path, index)
    return index


def retrieve(index: dict, queries: list[str], items: list[dict], *, dense_embedder: Embedder | None = None,
             top_k: int = 4, context_before: int = 1, context_after: int = 2,
             max_visible_chars: int = 16000, montage_description: str | None = None,
             rough_cut_duration_ms: int | None = None, section_hints: tuple[dict, ...] = (),
             chapter_follow_up: bool = False, stitch_chapter_context: bool = False,
             chapter_bridge_chars: int = 0) -> dict:
    """Rank each goal independently, then expose bounded whole-sentence context."""
    if (not isinstance(queries, list) or not 1 <= len(queries) <= 3
            or any(not isinstance(q, str) or not 1 <= len(q) <= 300 for q in queries)
            or type(top_k) is not int or not 1 <= top_k <= 12
            or type(context_before) is not int or not 0 <= context_before <= 5
            or type(context_after) is not int or not 0 <= context_after <= 5
            or type(max_visible_chars) is not int or max_visible_chars < 100
            or type(stitch_chapter_context) is not bool
            or type(chapter_bridge_chars) is not int or not 0 <= chapter_bridge_chars <= MAX_CHAPTER_BRIDGE_CHARS
            or chapter_bridge_chars and not stitch_chapter_context):
        raise SegmentationError("INVALID_INPUT", "Invalid retrieval bounds")
    if (rough_cut_duration_ms is not None and (type(rough_cut_duration_ms) is not int or rough_cut_duration_ms <= 0)
            or (section_hints or chapter_follow_up or stitch_chapter_context) and rough_cut_duration_ms is None):
        raise SegmentationError("INVALID_INPUT", "Invalid whole-video retrieval bounds")
    chunks = index["chunks"]
    if not chunks:
        empty = {"queries": queries, "candidates": [], "utterances": [], "context_truncated": False}
        if rough_cut_duration_ms is not None:
            empty["coverage"] = {"scanned_chunks": 0, "time_bands": 0, "matched_bands": [], "visible_bands": [],
                                 "section_ids": []}
        return empty
    corpus = [Counter(terms(c["text"])) for c in chunks]
    frequencies = Counter(token for document in corpus for token in document)
    lengths = [sum(document.values()) for document in corpus]
    average = sum(lengths) / len(lengths) or 1
    lexical = [0.0] * len(corpus)
    for query in queries:
        for token in set(terms(query)):
            df = frequencies[token]
            idf = math.log(1 + (len(corpus) - df + .5) / (df + .5))
            for i, document in enumerate(corpus):
                tf = document[token]
                lexical[i] += idf * tf * 2.2 / (tf + 1.2 * (.25 + .75 * lengths[i] / average))
    ranks = [[i for i in sorted(range(len(chunks)), key=lambda i: (-lexical[i], i)) if lexical[i] > 0]]
    if index["retrieval_mode"] == "bm25_dense_rrf":
        if dense_embedder is None:
            raise SegmentationError("MISSING_EMBEDDER", "Dense evidence index requires its original encoder")
        vectors = _vectors(index["vectors"], len(chunks))
        query_vectors = _vectors(dense_embedder(queries), len(queries), len(vectors[0]))
        dense = [max(sum(a * b for a, b in zip(row, query, strict=True)) for query in query_vectors)
                 for row in vectors]
        ranks.append(sorted(range(len(chunks)), key=lambda i: (-dense[i], i)))
    fused: Counter = Counter()
    for ranking in ranks:
        for rank, i in enumerate(ranking, 1):
            fused[i] += 1 / (60 + rank)
    ranking = sorted(fused, key=lambda i: (-fused[i], i))
    if rough_cut_duration_ms is not None:
        return _rough_cut_evidence(chunks, items, queries, ranking, fused, rough_cut_duration_ms, section_hints,
                                   top_k, context_before, context_after, max_visible_chars, chapter_follow_up,
                                   stitch_chapter_context, chapter_bridge_chars)
    if montage_description:
        # Keep a slot for the passage that introduces a term. An exact term can
        # be far more frequent in later benchmarks than in its ASR introduction.
        opening = re.search(r"开头|片头|开场|起始|opening|beginning", montage_description, re.I)
        introduction = re.search(r"介绍|定义|简介|是什么|introduc|definition", montage_description, re.I)
        if opening:
            opening_end = max(1, math.ceil(len(chunks) / 5))
            early = next((i for i in ranking if i < opening_end and lexical[i] > 0), None)
            if early is not None:
                ranking = [early, *(i for i in ranking if i != early)]
        elif introduction:
            # Four-letter stems here are recall hints only, e.g. ASR "reran"
            # for "reranker". Published evidence always contains original text.
            words = {t[:4] for query in queries for t in terms(query)
                     if len(t) >= 5 and t.isascii() and t.isalpha()}
            early = next((i for i, chunk in enumerate(chunks)
                          if any(len(t) >= 5 and t[:4] in words for t in corpus[i])
                          and re.search(r"开源|推出|发布|介绍|是什么|指的是|定义|作为输入", chunk["text"])), None)
            if early is not None:
                ranking = [early, *(i for i in ranking if i != early)]
    chosen = ranking[:top_k]
    order = {u["utterance_id"]: i for i, u in enumerate(items)}
    visible: set[int] = set()
    candidates, size, truncated = [], 0, False
    for i in chosen:
        chunk = chunks[i]
        first, last = order[chunk["utterance_ids"][0]], order[chunk["utterance_ids"][-1]]
        positions = set(range(max(0, first - context_before), min(len(items), last + context_after + 1)))
        extra = sum(len(items[p]["text"]) for p in positions - visible)
        if size + extra > max_visible_chars:
            truncated = True
            continue
        visible.update(positions)
        size += extra
        candidates.append({"chunk_id": chunk["chunk_id"], "utterance_ids": chunk["utterance_ids"],
                           "rank_score": fused[i]})
    return {"queries": queries, "candidates": candidates,
            "utterances": [items[i] for i in sorted(visible)], "context_truncated": truncated}


def _chapter_gaps(items, visible, chapter_bounds, *,
                  max_cues=_SHORT_CHAPTER_GAP_CUES, max_ms=_SHORT_CHAPTER_GAP_MS):
    """Eligible joins between visible portions of explicitly selected source chapters."""
    gaps = []
    positions = sorted(visible)
    for left, right in zip(positions, positions[1:]):
        if not 1 <= right - left - 1 <= max_cues or items[right]["start_ms"] - items[left]["end_ms"] > max_ms:
            continue
        a = next((n for n, (first, last) in enumerate(chapter_bounds) if first <= left <= last), None)
        b = next((n for n, (first, last) in enumerate(chapter_bounds) if first <= right <= last), None)
        if a is None or b is None or not (a == b or b == a + 1 and chapter_bounds[a][1] + 1 == chapter_bounds[b][0]):
            continue
        gaps.append((right - left - 1, left, right))
    return sorted(gaps)


def _rough_cut_evidence(chunks, items, queries, ranking, fused, duration_ms, sections,
                        top_k, context_before, context_after, char_limit, chapter_follow_up,
                        stitch_chapter_context, chapter_bridge_chars=0):
    """Survey scored hits across the whole source before filling nearby context."""
    band_count = min(12, (duration_ms + 299_999) // 300_000)

    def band(row):
        midpoint = (row["start_ms"] + row["end_ms"]) // 2
        return min(band_count - 1, midpoint * band_count // duration_ms)

    by_band = {}
    for i in ranking:
        by_band.setdefault(band(chunks[i]), i)

    order = {item["utterance_id"]: pos for pos, item in enumerate(items)}
    hinted = []
    for section in sections:
        candidates = [i for i, chunk in enumerate(chunks)
                      if chunk["start_ms"] < section["end_ms"] and section["start_ms"] < chunk["end_ms"]]
        if candidates:
            # Use the section's best scored hit, or its first source chunk when the wording does not match.
            hinted.append((max(candidates, key=lambda i: (fused[i], -i)), section))

    chosen = []
    for i in dict.fromkeys([*ranking[:1], *(i for i, _ in hinted), *by_band.values(), *ranking]):
        chunk = chunks[i]
        bounds = order[chunk["utterance_ids"][0]], order[chunk["utterance_ids"][-1]]
        if any(bounds[0] <= last and first <= bounds[1] for _, first, last in chosen):
            continue
        chosen.append((i, *bounds))
        if len(chosen) == top_k:
            break

    query_terms = {token for query in queries for token in terms(query)}

    def center(first, last):
        return max(range(first, last + 1),
                   key=lambda pos: (len(query_terms.intersection(terms(items[pos]["text"]))), -pos))

    windows = []
    for _, first, last in chosen:
        windows.append((center(first, last), max(0, first - context_before), min(len(items) - 1, last + context_after)))

    # Explicit chapter hints deserve a larger contiguous passage around the hit. The whole chapter can be much longer.
    guided = []
    # A visible demonstration often follows its spoken introduction. Keep the same total evidence cap.
    following_rows, following_ms = (24, 75_000) if chapter_follow_up else (16, 60_000)
    for i, section in hinted:
        chunk = chunks[i]
        first = max(order[chunk["utterance_ids"][0]], order[section["start_utterance_id"]])
        last = min(order[chunk["utterance_ids"][-1]], order[section["end_utterance_id"]])
        anchor = center(first, last)
        near = range(max(order[section["start_utterance_id"]], anchor - 16),
                     min(order[section["end_utterance_id"]], anchor + following_rows) + 1)
        bounded = [pos for pos in near if items[anchor]["start_ms"] - items[pos]["start_ms"] <= 60_000
                   and items[pos]["end_ms"] - items[anchor]["end_ms"] <= following_ms]
        guided.append((anchor, bounded[0], bounded[-1]))

    visible, used = set(), 2  # The evidence array's opening and closing brackets.

    def take(pos):
        nonlocal used
        if pos in visible:
            return
        cost = len(_json(items[pos])) + (2 if stitch_chapter_context else 1) * int(bool(visible))
        if used + cost <= char_limit:
            visible.add(pos)
            used += cost

    for anchor, _, _ in (*guided, *windows):
        take(anchor)

    def take_whole(positions, limit=char_limit):
        nonlocal used
        missing = set(positions) - visible
        cost = sum(len(_json(items[pos])) + 2 for pos in missing) - (2 if missing and not visible else 0)
        if used + cost <= limit:
            visible.update(missing)
            used += cost

    chapter_bounds = (sorted((order[s["start_utterance_id"]], order[s["end_utterance_id"]]) for s in sections)
                      if stitch_chapter_context else [])

    def stitch():
        for _, left, right in _chapter_gaps(items, visible, chapter_bounds):
            take_whole(range(left + 1, right))

    if stitch_chapter_context:
        # Keep globally spread anchors first. Spend chapter context on whole hit chunks and short joins
        # before unrelated padding can exhaust the fixed evidence budget.
        for _, first, last in chosen:
            for chapter_first, chapter_last in chapter_bounds:
                take_whole(range(max(first, chapter_first), min(last, chapter_last) + 1))
        stitch()
    # Preserve one hit per region when possible, then complete passages without leaping over unaffordable sentences.
    for group in (guided, windows):
        farthest = max((max(anchor - first, last - anchor) for anchor, first, last in group), default=0)
        for distance in range(1, farthest + 1):
            for anchor, first, last in group:
                before, after = anchor - distance, anchor + distance
                if before >= first and before + 1 in visible:
                    take(before)
                if after <= last and after - 1 in visible:
                    take(after)
        if stitch_chapter_context:
            stitch()

    # Use a separate allowance after the ordinary retrieval. A longer join can only add whole cues.
    if chapter_bridge_chars:
        bridge_limit = used + chapter_bridge_chars
        for count, left, right in _chapter_gaps(items, visible, chapter_bounds, max_cues=12, max_ms=45_000):
            if count > _SHORT_CHAPTER_GAP_CUES or items[right]["start_ms"] - items[left]["end_ms"] > _SHORT_CHAPTER_GAP_MS:
                take_whole(range(left + 1, right), bridge_limit)

    selected = [items[pos] for pos in sorted(visible)]
    visible_bands = {band(row) for row in selected}
    candidates = [{"chunk_id": chunks[i]["chunk_id"], "rank_score": fused[i],
                   "utterance_ids": [items[pos]["utterance_id"] for pos in range(first, last + 1) if pos in visible]}
                  for i, first, last in chosen if any(pos in visible for pos in range(first, last + 1))]
    truncated = any(pos not in visible for _, first, last in (*guided, *windows) for pos in range(first, last + 1))
    return {"queries": queries, "candidates": candidates, "utterances": selected,
            "context_truncated": truncated or not set(by_band).issubset(visible_bands),
            "coverage": {"scanned_chunks": len(chunks), "time_bands": band_count, "matched_bands": sorted(by_band),
                         "visible_bands": sorted(visible_bands), "section_ids": [s["segment_id"] for s in sections]}}
