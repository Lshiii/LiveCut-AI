"""Synthetic retrieval/index integrity cases, not relevance benchmark claims."""
import json
import math
from copy import deepcopy

import pytest
from livecut.intent import _InvalidOutput, _rows
from livecut.intent_retrieval import _chapter_gaps, build_index, retrieve
from livecut.segmentation import SegmentationError, _json


def source():
    return [{"utterance_id": f"u{i}", "start_ms": i * 10000, "end_ms": i * 10000 + 9000,
             "text": text, "source_chunk_id": "audio-0"} for i, text in enumerate([
                 "讲解开始，先介绍问题。", "修改历史消息造成缓存失效。", "这是因果解释的结论。",
                 "现在转到解决方法。", "保持前缀并追加消息。", "最后总结。"])]


def index(tmp_path, **kwargs):
    return build_index(source(), source_hash="a" * 64, transcript_hash="b" * 64,
                       cache_dir=tmp_path, max_items=1, **kwargs)


def test_lexical_ranking_expands_whole_sentence_context_in_source_order(tmp_path):
    data = index(tmp_path)
    result = retrieve(data, ["缓存失效"], source(), top_k=1)
    assert result["candidates"][0]["utterance_ids"] == ["u1"]
    assert [u["utterance_id"] for u in result["utterances"]] == ["u0", "u1", "u2", "u3"]
    assert data["retrieval_mode"] == "bm25" and data["vectors"] is None


def test_no_keyword_match_does_not_manufacture_lexical_candidates(tmp_path):
    result = retrieve(index(tmp_path), ["火星天气"], source(), top_k=1)
    assert not result["candidates"] and not result["utterances"]


def test_montage_balances_asr_intro_and_later_exact_keyword(tmp_path):
    rows = source()
    rows[1]["text"] = "现在介绍 reran 是什么，它给问题与文档打分。"
    rows[-1]["text"] = "reranker reranker 评测榜单。"
    idx = build_index(rows, source_hash="a"*64, transcript_hash="b"*64, cache_dir=tmp_path, max_items=1)
    first = retrieve(idx, ["reranker"], rows, top_k=1)
    combined = retrieve(idx, ["reranker"], rows, top_k=2, montage_description="介绍 reranker")
    assert first["candidates"][0]["utterance_ids"] == ["u5"]
    assert [c["utterance_ids"] for c in combined["candidates"]] == [["u1"], ["u5"]]
    assert rows[1] in combined["utterances"]


def test_dense_queries_and_documents_are_both_encoded_and_index_is_reused(tmp_path):
    calls = []
    def encoder(texts):
        calls.append(list(texts))
        return [[1.0, 0.0] if "保持" in text or "稳定" in text else [0.0, 1.0] for text in texts]
    data = index(tmp_path, dense_embedder=encoder, embedding_model_id="synthetic-encoder-v1")
    assert len(calls) == 1 and len(calls[0]) == len(source())
    again = index(tmp_path, dense_embedder=encoder, embedding_model_id="synthetic-encoder-v1")
    assert data == again and len(calls) == 1
    result = retrieve(data, ["稳定"], source(), dense_embedder=encoder, top_k=1)
    assert calls[-1] == ["稳定"]
    assert result["candidates"][0]["utterance_ids"] == ["u4"]
    assert data["retrieval_mode"] == "bm25_dense_rrf"


def test_index_identity_changes_for_source_transcript_chunking_or_encoder(tmp_path):
    first = index(tmp_path)
    changed = build_index(source(), source_hash="c" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    transcript = build_index(source(), source_hash="a" * 64, transcript_hash="d" * 64, cache_dir=tmp_path, max_items=1)
    chunk = build_index(source(), source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=2)
    assert len({x["index_hash"] for x in [first, changed, transcript, chunk]}) == 4


def test_finite_but_tampered_vectors_fail_content_integrity_check(tmp_path):
    def encoder(texts):
        return [[1.0, 0.0] for _ in texts]
    data = index(tmp_path, dense_embedder=encoder, embedding_model_id="synthetic-v1")
    path = tmp_path / ("index-" + data["index_hash"] + ".json")
    altered = json.loads(path.read_text())
    altered["vectors"][0] = [0.0, 1.0]
    path.write_text(json.dumps(altered))
    with pytest.raises(SegmentationError) as error:
        index(tmp_path, dense_embedder=encoder, embedding_model_id="synthetic-v1")
    assert error.value.code == "INVALID_RETRIEVAL_INDEX"


@pytest.mark.parametrize("vectors", [[[math.nan, 1.0]], [[0.0, 0.0]], [["1", 0.0]], [[True, 1.0]], [[1.0], [1.0, 2.0]]])
def test_invalid_dense_vectors_are_rejected_without_lexical_fallback(tmp_path, vectors):
    with pytest.raises(SegmentationError) as error:
        index(tmp_path, dense_embedder=lambda texts: vectors, embedding_model_id="invalid-v1")
    assert error.value.code == "INVALID_EMBEDDINGS"


def test_dense_encoder_identity_cannot_be_claimed_without_encoder(tmp_path):
    with pytest.raises(SegmentationError):
        index(tmp_path, embedding_model_id="missing-v1")
    with pytest.raises(SegmentationError):
        index(tmp_path, dense_embedder=lambda texts: [[1.0] for _ in texts])


def test_empty_dense_index_can_be_cached_and_replayed(tmp_path):
    for _ in range(2):
        result = build_index([], source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path,
                             dense_embedder=lambda texts: pytest.fail("no empty inference"), embedding_model_id="synthetic-v1")
        assert result["vectors"] == []


def test_long_source_sentence_tail_is_encoded_without_splitting_its_asr_id(tmp_path):
    item = {**source()[0], "text": "甲" * 850 + "结尾关键解释"}
    calls = []
    def encoder(texts):
        calls.extend(texts)
        return [[1.0, 1.0] for _ in texts]
    data = build_index([item], source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path,
                       dense_embedder=encoder, embedding_model_id="bounded-synthetic-v1")
    assert len(calls) == 3 and max(map(len, calls)) <= 400
    assert "".join(calls) == item["text"] and calls[-1].endswith("结尾关键解释")
    assert data["chunks"][0]["utterance_ids"] == [item["utterance_id"]]


def chapter_source():
    rows = [{"utterance_id": f"u{i}", "start_ms": i * 1000, "end_ms": i * 1000 + 800,
             "text": "plain context", "source_chunk_id": "audio"} for i in range(41)]
    for pos, repeats in ((16, 3), (24, 2), (40, 1)):
        rows[pos]["text"] = " ".join(["signal"] * repeats)
    rows[40].update(start_ms=6_000_000, end_ms=6_000_800)
    return rows


def chapter(rows, first, last, sid="chapter"):
    return {"segment_id": sid, "start_ms": rows[first]["start_ms"], "end_ms": rows[last]["end_ms"],
            "start_utterance_id": rows[first]["utterance_id"], "end_utterance_id": rows[last]["utterance_id"]}


def test_chapter_stitch_makes_an_interior_range_visible_without_losing_a_distant_hit(tmp_path):
    rows = chapter_source()
    original = deepcopy(rows)
    idx = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    needed = {16, *range(17, 24), 24, 40}
    limit = len(_json([rows[i] for i in sorted(needed)]))
    options = {"top_k": 3, "context_before": 0, "context_after": 0, "max_visible_chars": limit,
               "rough_cut_duration_ms": 7_200_000, "section_hints": (chapter(rows, 0, 35),)}
    legacy = retrieve(idx, ["signal"], rows, **options)
    assert _json(legacy) == _json(retrieve(idx, ["signal"], rows, **options, stitch_chapter_context=False))
    stitched = retrieve(idx, ["signal"], rows, **options, stitch_chapter_context=True)
    assert stitched["utterances"] == [rows[i] for i in sorted(needed)]
    assert len(_json(stitched["utterances"])) == limit
    assert rows == original
    # This response has valid visible endpoints, but the legacy evidence has missing interior cues.
    reply = [{"goal_id": "g", "title": "Selected explanation", "status": "FOUND", "reason": "Both statements",
              "parts": [{"start_utterance_id": "u16", "end_utterance_id": "u24"}],
              "excluded": [], "evidence_utterance_ids": ["u16", "u24"]}]
    for evidence, accepted in ((legacy, False), (stitched, True)):
        visible = {"g": {u["utterance_id"] for u in evidence["utterances"]}}
        if accepted:
            assert _rows(reply, [{"goal_id": "g"}], rows, timed=False, visible=visible)
        else:
            with pytest.raises(_InvalidOutput, match="UNSEEN_SOURCE"):
                _rows(reply, [{"goal_id": "g"}], rows, timed=False, visible=visible)


@pytest.mark.parametrize("bounds", [[(0, 35)], [(0, 19), (20, 35)]])
def test_chapter_stitch_joins_same_or_touching_selected_chapters(tmp_path, bounds):
    rows = chapter_source()
    idx = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    needed = [rows[i] for i in [*range(16, 25), 40]]
    result = retrieve(idx, ["signal"], rows, top_k=3, context_before=0, context_after=0,
                      max_visible_chars=len(_json(needed)), rough_cut_duration_ms=7_200_000,
                      section_hints=tuple(chapter(rows, a, b, f"c{n}") for n, (a, b) in enumerate(bounds)),
                      stitch_chapter_context=True)
    assert {r["utterance_id"] for r in needed}.issubset(r["utterance_id"] for r in result["utterances"])


def test_chapter_stitch_never_borrows_budget_or_chapters(tmp_path):
    rows = chapter_source()
    idx = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    required = [rows[i] for i in [*range(16, 25), 40]]
    limit = len(_json(required)) - 1
    options = {"top_k": 3, "context_before": 0, "context_after": 0, "max_visible_chars": limit,
               "rough_cut_duration_ms": 7_200_000, "stitch_chapter_context": True}
    result = retrieve(idx, ["signal"], rows, **options, section_hints=(chapter(rows, 0, 35),))
    visible = {r["utterance_id"] for r in result["utterances"]}
    assert len(_json(result["utterances"])) <= limit
    assert {"u16", "u24", "u40"} <= visible and not {r["utterance_id"] for r in required} <= visible
    no_chapter = retrieve(idx, ["signal"], rows, **options)
    assert {r["utterance_id"] for r in no_chapter["utterances"]} == {"u16", "u24", "u40"}
    separated = retrieve(idx, ["signal"], rows, **options,
                         section_hints=(chapter(rows, 0, 18, "a"), chapter(rows, 21, 35, "b")))
    assert {"u19", "u20"}.isdisjoint(r["utterance_id"] for r in separated["utterances"])


@pytest.mark.parametrize("bounds,joined", [
    ([(0, 35)], True),
    ([(0, 27), (28, 35)], True),
    ([(0, 26), (28, 35)], False),
])
def test_long_chapter_join_adds_all_cues_without_spending_base_budget(tmp_path, bounds, joined):
    rows = chapter_source()
    rows[28]["text"], rows[24]["text"] = rows[24]["text"], rows[28]["text"]
    idx = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    anchors = [rows[i] for i in (16, 28, 40)]
    expected = [*rows[16:29], rows[40]]
    base_chars = len(_json(anchors))
    extra_chars = len(_json(expected)) - base_chars
    options = {"top_k": 3, "context_before": 0, "context_after": 0, "max_visible_chars": base_chars,
               "rough_cut_duration_ms": 7_200_000, "stitch_chapter_context": True,
               "section_hints": tuple(chapter(rows, a, b, f"c{n}") for n, (a, b) in enumerate(bounds))}
    base = retrieve(idx, ["signal"], rows, **options)
    assert base["utterances"] == anchors
    assert retrieve(idx, ["signal"], rows, **options, chapter_bridge_chars=extra_chars - 1) == base
    extended = retrieve(idx, ["signal"], rows, **options, chapter_bridge_chars=extra_chars)
    assert extended["utterances"] == (expected if joined else anchors)


@pytest.mark.parametrize("count,span,allowed", [
    (12, 45_000, True), (13, 45_000, False), (12, 45_001, False),
])
def test_long_chapter_gap_enforces_both_source_limits(count, span, allowed):
    rows = chapter_source()
    right = count + 2
    rows[right]["start_ms"] = rows[1]["end_ms"] + span
    assert bool(_chapter_gaps(rows, {1, right}, [(0, 20)], max_cues=12, max_ms=45_000)) is allowed


def test_chapter_gap_is_not_partially_added_when_the_whole_join_misses_the_cap_by_one(tmp_path):
    rows = chapter_source()
    rows[16]["text"] = rows[24]["text"] = "plain context"
    for pos, repeats in ((0, 4), (20, 3), (28, 2)):
        rows[pos]["text"] = " ".join(["signal"] * repeats)
    idx = build_index(rows, source_hash="a" * 64, transcript_hash="b" * 64, cache_dir=tmp_path, max_items=1)
    required = [rows[i] for i in [0, *range(20, 29), 40]]
    limit = len(_json(required)) - 1
    result = retrieve(idx, ["signal"], rows, top_k=4, context_before=0, context_after=0,
                      max_visible_chars=limit, rough_cut_duration_ms=7_200_000,
                      section_hints=(chapter(rows, 0, 35),), stitch_chapter_context=True)
    visible = {r["utterance_id"] for r in result["utterances"]}
    assert {"u0", "u20", "u28", "u40"} <= visible
    # Guided context surrounds u0, so the only way to add these seven rows would be the atomic join.
    assert {f"u{i}" for i in range(21, 28)}.isdisjoint(visible)
    assert len(_json(result["utterances"])) <= limit


@pytest.mark.parametrize("left,right,bounds,span,allowed", [
    (1, 10, [(0, 12)], 20_000, True),  # Eight missing cues, at the inclusive time boundary.
    (1, 11, [(0, 12)], 20_000, False),
    (1, 10, [(0, 12)], 20_001, False),
    (1, 4, [(0, 2)], 5000, False),
    (1, 4, [(0, 2), (4, 12)], 5000, False),  # An unselected source cue lies between the chapters.
    (1, 4, [(0, 1), (2, 2), (3, 12)], 5000, False),  # Do not bridge three selected chapters.
])
def test_chapter_gap_bounds_are_applied_before_adding_any_source_rows(left, right, bounds, span, allowed):
    rows = chapter_source()
    rows[right]["start_ms"] = rows[left]["end_ms"] + span
    assert bool(_chapter_gaps(rows, {left, right}, bounds)) is allowed


@pytest.mark.parametrize("flag", [None, 0, 1, "true"])
def test_chapter_stitch_requires_a_boolean_and_the_whole_video_route(tmp_path, flag):
    with pytest.raises(SegmentationError, match="Invalid retrieval bounds"):
        retrieve(index(tmp_path), ["缓存"], source(), stitch_chapter_context=flag)
    with pytest.raises(SegmentationError, match="Invalid whole-video retrieval bounds"):
        retrieve(index(tmp_path), ["缓存"], source(), stitch_chapter_context=True)
