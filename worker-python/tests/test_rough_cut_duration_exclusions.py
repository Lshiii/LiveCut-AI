"""Trusted first-plan exclusions survive every bounded duration recovery route."""

import copy
import json

import httpx
import pytest
from livecut.intent import ROUGH_CUT_SOURCE_TRIM_VERSION, build_clip_plan, validate_clip_plan
from livecut.rough_cut_duration_repair import MAX_DURATION_REPAIR_CHARS, SOURCE_TRIM_SYSTEM
from livecut.segmentation import SegmentationError, _json
from test_intent import arguments, raw, run
from test_rough_cut import demand, params, phase_payload, proposal, transcript

FLAGS = dict(stitch_chapter_context=True, extend_chapter_context=True, plan_duration_together=True,
             offer_shared_duration_ranges=True, select_duration_option=True, focus_duration_repair=True,
             offer_opening_context=True, preserve_duration_exclusions=True)
EXCLUDED = {"utterance_id": "u362", "reason": "An explicit excluded detour, unchanged from the first selection."}


def initial():
    value = proposal()
    value["outputs"][1]["excluded"] = [EXCLUDED.copy()]
    return value


def settings(**overrides):
    return params(**{"instruction": "说明玉米油价格条件及仓库发货，不超过45秒。", **FLAGS, **overrides})


def disable_options(monkeypatch):
    monkeypatch.setattr("livecut.intent._compact_rough_cut_combinations", lambda *args, **kwargs: [])
    monkeypatch.setattr("livecut.intent.shared_anchor_combinations", lambda *args, **kwargs: [])


def hint(shipping):
    return {"duration_ms": 20_000, "ranges": [
        {"goal_id": "price", "start_utterance_id": "u684", "end_utterance_id": "u684"},
        {"goal_id": "shipping", "start_utterance_id": shipping, "end_utterance_id": shipping},
    ]}


def covered(output):
    order = {row["utterance_id"]: i for i, row in enumerate(transcript())}
    return {f"u{i}" for part in output["parts"]
            for i in range(order[part["start_utterance_id"]], order[part["end_utterance_id"]] + 1)}


@pytest.mark.parametrize("enabled", [False, True])
def test_same_response_shorter_choices_cannot_erase_valid_primary_exclusions(tmp_path, monkeypatch, enabled):
    disable_options(monkeypatch)
    first = initial()
    shorter = proposal("u362")["outputs"]
    shorter[0].update(parts=[{"start_utterance_id": "u684", "end_utterance_id": "u684"}],
                      evidence_utterance_ids=["u684"])
    shorter[1].update(parts=[{"start_utterance_id": "u362", "end_utterance_id": "u362"}],
                      evidence_utterance_ids=["u362"])
    first["shorter_outputs"] = shorter
    frozen = copy.deepcopy(first)
    result, calls = run(tmp_path, [demand(), first], again=True,
                        **settings(preserve_duration_exclusions=enabled, max_calls=2))
    output, = result["outputs"]
    assert len(calls) == 2 and first == frozen
    assert output["status"] == "FOUND"
    assert ("u362" in covered(output)) is not enabled
    assert output["excluded"] == ([EXCLUDED] if enabled else [])
    validate_clip_plan(result, transcript())


@pytest.mark.parametrize("source_trim", [False, True])
def test_focused_repair_filters_excluded_options_and_restores_absent_original_metadata(tmp_path, monkeypatch, source_trim):
    monkeypatch.setattr("livecut.intent._compact_rough_cut_combinations", lambda *a, **k: [hint("u362"), hint("u360")])
    monkeypatch.setattr("livecut.intent.shared_anchor_combinations", lambda *a, **k: [])
    monkeypatch.setattr("livecut.intent.opening_context_combination", lambda *a, **k: None)
    requests = []

    def provider(request):
        body = json.loads(request.content)
        requests.append(body)
        if len(requests) < 3:
            return httpx.Response(200, json=raw(demand() if len(requests) == 1 else initial()))
        payload = phase_payload(body)
        option, = payload["options"]
        assert {row["utterance_id"] for row in payload["utterances"]} == {"u360", "u684"}
        assert option["ranges"][1]["utterance_ids"] == ["u360"]
        selected = proposal("u360")["outputs"]
        for row in selected:
            del row["parts"]
        selected[0]["evidence_utterance_ids"] = ["u684"]
        return httpx.Response(200, json=raw({"combination_id": option["combination_id"], "outputs": selected}))

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        args = arguments(tmp_path, client=client, **settings(parse_compound_duration=source_trim,
                                                            join_touching_parts=source_trim, trim_duration_source=source_trim))
        result = build_clip_plan(**args)
        assert build_clip_plan(**args) == result
    output, = result["outputs"]
    assert len(requests) == 3 and output["status"] == "FOUND"
    assert output["excluded"] == [EXCLUDED] and "u362" not in covered(output)
    assert covered(output) == {"u360", "u684"}


def test_generic_repair_cannot_restore_an_excluded_id_and_returns_verified_partial(tmp_path, monkeypatch):
    disable_options(monkeypatch)
    repaired = proposal("u362")
    repaired["outputs"][0].update(parts=[{"start_utterance_id": "u684", "end_utterance_id": "u684"}],
                                  evidence_utterance_ids=["u684"])
    result, calls = run(tmp_path, [demand(), initial(), repaired], again=True, **settings())
    output, = result["outputs"]
    assert len(calls) == 3 and output["status"] == "NEEDS_REVIEW" and not output["enabled"]
    assert output["excluded"] == [EXCLUDED] and "u362" not in covered(output)
    state = json.loads((tmp_path / "intent/state.json").read_text())
    assert state["calls"][-1]["validation_rule"] == "MONTAGE_EXCLUSION_CONFLICT"
    assert state["duration_recovery"]["attempt"] == 0
    assert not (tmp_path / "intent/phase-1-repair-input.json").exists()


@pytest.mark.parametrize("scenario", [
    "selected", "unknown_option", "hand_written_parts", "wrong_citation", "declined", "budget",
])
def test_source_trim_reuses_only_each_goals_accepted_overflow_ranges(tmp_path, monkeypatch, scenario):
    monkeypatch.setattr("livecut.intent._compact_rough_cut_combinations", lambda *a, **k: [hint("u362")])
    monkeypatch.setattr("livecut.intent.shared_anchor_combinations", lambda *a, **k: [])
    monkeypatch.setattr("livecut.intent.opening_context_combination", lambda *a, **k: None)
    first = initial()
    # Even visible cues between two original parts are unavailable to the trimmer.
    first["outputs"][1]["parts"] = [{"start_utterance_id": uid, "end_utterance_id": uid}
                                    for uid in ("u360", "u363")]
    calls, retained = [], set()

    def provider(request):
        body = json.loads(request.content)
        calls.append(body)
        if len(calls) < 3:
            return httpx.Response(200, json=raw(demand() if len(calls) == 1 else first))
        assert len(calls) == 3 and scenario != "budget"
        messages = body["input"]["messages"]
        assert len(messages) == 2 and messages[0]["content"] == SOURCE_TRIM_SYSTEM
        payload = phase_payload(body)
        assert len(_json(payload)) <= MAX_DURATION_REPAIR_CHARS
        assert payload["maximum_ms"] == 45_000
        assert payload["previous_duration_check"]["combined_duration_ms"] == 50_000
        assert 1 <= len(payload["options"]) <= 3
        for option in payload["options"]:
            assert option["combination_id"].startswith("trim-") and option["duration_ms"] <= 45_000
            price, shipping = option["ranges"]
            assert price["goal_id"] == "price" and set(price["utterance_ids"]) <= {"u684", "u685", "u686"}
            assert shipping["goal_id"] == "shipping" and shipping["utterance_ids"] in (["u360"], ["u363"])
        assert {row["utterance_id"] for row in payload["utterances"]} == {
            uid for option in payload["options"] for span in option["ranges"] for uid in span["utterance_ids"]
        }
        chosen = payload["options"][0]
        selected = proposal()["outputs"]
        for row, span in zip(selected, chosen["ranges"], strict=True):
            del row["parts"]
            row["evidence_utterance_ids"] = span["utterance_ids"]
            retained.update(span["utterance_ids"])
        reply = {"combination_id": chosen["combination_id"], "outputs": selected}
        if scenario == "unknown_option":
            reply["combination_id"] = "trim-foreign"
        if scenario == "hand_written_parts":
            selected[1]["parts"] = first["outputs"][1]["parts"]
        if scenario == "wrong_citation":
            selected[1]["evidence_utterance_ids"] = ["u362"]
        if scenario == "declined":
            reply = {"combination_id": None}
        return httpx.Response(200, json=raw(reply))

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        args = arguments(tmp_path, client=client, **settings(
            parse_compound_duration=True, join_touching_parts=True, trim_duration_source=True,
            max_calls=2 if scenario == "budget" else 3))
        result = build_clip_plan(**args)
        assert build_clip_plan(**args) == result
    assert len(calls) == (2 if scenario == "budget" else 3)
    output, = result["outputs"]
    assert result["provenance"]["prompt_version"] == ROUGH_CUT_SOURCE_TRIM_VERSION
    assert output["excluded"] == [EXCLUDED]
    if scenario == "selected":
        assert output["status"] == "FOUND"
        assert covered(output) == retained
    else:
        assert output["status"] == "NEEDS_REVIEW"
        state = json.loads((tmp_path / "intent/state.json").read_text())
        assert state["duration_recovery"]["attempt"] == 0
        expected = {
            "unknown_option": "ROUGH_CUT_OPTION_REFERENCE", "hand_written_parts": "ROUGH_CUT_OPTION_STRUCTURE",
            "wrong_citation": "EVIDENCE_REFERENCE", "declined": "ROUGH_CUT_REPAIR_DECLINED",
            "budget": "ROUGH_CUT_DURATION_LIMIT",
        }
        assert state["calls"][-1]["validation_rule"] == expected[scenario]
    validate_clip_plan(result, transcript())


@pytest.mark.parametrize("tamper", [None, "reason", "missing", "uncertain"])
def test_later_partial_recovery_rebuilds_first_exclusions_without_dispatch(tmp_path, monkeypatch, tamper):
    disable_options(monkeypatch)
    first = initial()
    for row in first["outputs"]:
        row["status"] = "NEEDS_REVIEW"
    result, calls = run(tmp_path, [demand(), first, proposal()], **settings())
    output, = result["outputs"]
    assert len(calls) == 3 and output["status"] == "NEEDS_REVIEW"
    assert output["excluded"] == [EXCLUDED] and "u362" not in covered(output)
    state_path = tmp_path / "intent/state.json"
    state = json.loads(state_path.read_text())
    assert state["duration_recovery"]["attempt"] == 1
    source_path = tmp_path / "intent/window-0001-attempt-0.json"
    if tamper == "reason":
        response = json.loads(source_path.read_text(encoding="utf-8"))
        message = response["output"]["choices"][0]["message"]
        selection = json.loads(message["content"])
        selection["outputs"][1]["excluded"][0]["reason"] = "Changed after fallback acceptance"
        message["content"] = json.dumps(selection)
        source_path.write_text(json.dumps(response), encoding="utf-8")
    elif tamper == "missing":
        source_path.unlink()
    elif tamper == "uncertain":
        state["calls"][1]["status"] = "uncertain"
        state_path.write_text(json.dumps(state), encoding="utf-8")
    if tamper is None:
        replay, requests = run(tmp_path, [], **settings())
        assert replay == result and requests == []
    else:
        with pytest.raises(SegmentationError, match="rough-cut|Rough-cut") as exc:
            run(tmp_path, [], **settings())
        assert exc.value.code == "INVALID_CHECKPOINT"


def test_conflicting_untrusted_first_selection_cannot_freeze_its_exclusions(tmp_path, monkeypatch):
    disable_options(monkeypatch)
    goals = demand()
    goals["goals"][0]["queries"].append("仓库发货")
    bad = proposal()
    bad["outputs"][0]["excluded"] = [{"utterance_id": "u360", "reason": "Conflicts with another retained goal"}]
    result, calls = run(tmp_path, [goals, bad, proposal("u360")], **settings())
    output, = result["outputs"]
    assert len(calls) == 3 and output["status"] == "FOUND"
    assert "u360" in covered(output) and output["excluded"] == []
    state = json.loads((tmp_path / "intent/state.json").read_text())
    assert state["calls"][1]["validation_rule"] == "MONTAGE_EXCLUSION_CONFLICT"


def test_unknown_repair_is_not_replaced_by_a_partial_or_dispatched_again(tmp_path, monkeypatch):
    disable_options(monkeypatch)
    requests = []

    def provider(request):
        requests.append(request)
        if len(requests) <= 2:
            return httpx.Response(200, json=raw(demand() if len(requests) == 1 else initial()))
        raise httpx.ReadTimeout("Synthetic unknown repair", request=request)

    with httpx.Client(transport=httpx.MockTransport(provider)) as client:
        args = arguments(tmp_path, client=client, **settings())
        with pytest.raises(SegmentationError, match="provider transport failed"):
            build_clip_plan(**args)
        with pytest.raises(SegmentationError, match="did not finish safely"):
            build_clip_plan(**args)
    assert len(requests) == 3 and not (tmp_path / "clip-plan.json").exists()


def test_new_policy_is_fingerprinted_only_for_capped_requests_and_requires_opening_context(tmp_path):
    capped = settings(instruction="说明玉米油价格条件及仓库发货，不超过60秒。", max_calls=2)
    result, _ = run(tmp_path, [demand(), proposal()], **capped)
    with pytest.raises(SegmentationError, match="different inputs"):
        run(tmp_path, [], **{**capped, "preserve_duration_exclusions": False})
    with pytest.raises(SegmentationError, match="Unsupported clip option"):
        run(tmp_path / "invalid", [], **params(preserve_duration_exclusions=True))
    assert result["outputs"]
    directory = tmp_path / "uncapped"
    uncapped = settings(instruction="说明玉米油价格条件及仓库发货。", max_calls=2)
    baseline, _ = run(directory, [demand(), proposal()], **{**uncapped, "preserve_duration_exclusions": False})
    replay, requests = run(directory, [], **uncapped)
    assert replay == baseline and not requests
