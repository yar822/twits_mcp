import asyncio
from datetime import datetime, timedelta, timezone

from twits_mcp.oil_batch_benchmark import (BatchExperiment, batch_payload,
    batch_schema, compare, future_only_payload, validate_batch)
from twits_mcp.oil_major import JudgeConfig


AT = datetime(2026, 10, 12, tzinfo=timezone.utc)


def update(i, text="RAS TANURA HALTS 500,000 BPD", prior=()):
    message = {"id": str(i), "ts": (AT + timedelta(minutes=i)).isoformat(), "text": text}
    return {"message": message, "payload": {"instrument": "BRN1!", "as_of": message["ts"],
        "current_update": message, "prior_updates": list(prior), "context_hours": 72,
        "context_truncated": False}, "exact_repeat_of": None}


def row(i, **changes):
    return {"id": str(i), "update_type": "disruption", "consequence": True,
        "novelty": "new", "specificity": True, "channel": "supply",
        "credibility": "attributed_report", "claim_status": "unconfirmed",
        "new_information": "Terminal halts loadings", "reason": "Concrete new supply loss",
        "evidence": "HALTS 500,000 BPD", **changes}


def test_pool_deduplicates_context_but_keeps_causal_allowlists_and_no_labels():
    first = update(1)
    second = update(2, prior=[first["message"]])
    second["baseline_major"] = True  # must never enter model input
    payload = batch_payload([first, second])
    assert len(payload["message_pool"]) == 2
    assert payload["targets"][0]["allowed_prior_ids"] == []
    assert payload["targets"][1]["allowed_prior_ids"] == ["1"]
    assert "baseline_major" not in str(payload)
    # The second target's text IS physically visible to the first judgment.
    assert any(m["id"] == "2" for m in payload["message_pool"])
    assert len(batch_payload([first])["message_pool"]) == 1


def test_schema_has_one_result_per_target_with_all_original_fields():
    schema = batch_schema(20)
    assert schema["properties"]["results"]["minItems"] == 20
    assert schema["properties"]["results"]["maxItems"] == 20
    assert "evidence" in schema["properties"]["results"]["items"]["required"]


def test_future_only_control_preserves_extra_earlier_context_outside_allowlist():
    first = update(1)
    second = update(2, prior=[first["message"]])
    distractor = {"id": "99", "ts": (AT + timedelta(minutes=1, seconds=30)).isoformat(), "text": "EARLIER DOE ANNOUNCEMENT"}
    later = update(3, prior=[distractor])
    group = [first, second, later]
    pool = batch_payload(group)["message_pool"]
    prefix, payload = future_only_payload(group, pool, second["message"])
    assert [u["message"]["id"] for u in prefix] == ["1", "2"]
    assert {m["id"] for m in payload["message_pool"]} == {"1", "2", "99"}
    assert payload["targets"][1]["allowed_prior_ids"] == ["1"]


def test_duplicate_or_missing_ids_are_not_silently_assigned_to_another_post():
    payload = batch_payload([update(1), update(2)])
    valid, errors = validate_batch({"results": [row(1), row(1)]}, payload)
    assert valid == {} and set(errors) == {"1", "2"}
    valid, errors = validate_batch({"results": [row(1), row(99)]}, payload)
    assert valid == {} and set(errors) == {"1", "2"}


def test_bad_row_stays_pending_while_other_row_and_inventory_guard_survive():
    text = "EIA CRUDE OIL INVENTORIES ACTUAL -4.45M (FORECAST 0.06M, PREVIOUS 0.095M)"
    payload = batch_payload([update(1, text), update(2)])
    valid, errors = validate_batch({"results": [row(1, evidence="ACTUAL -4.45M"), row(2, evidence="invented")]}, payload)
    assert valid["1"]["major"] is False
    assert valid["1"]["policy_override"]["llm_major"] is True
    assert errors == {"2": "judge evidence is not an exact current-update quote"}


async def test_retry_only_missing_rows_and_persist_actual_cost_without_key(tmp_path):
    calls = []
    def transport(payload, max_tokens):
        calls.append(payload)
        targets = payload["targets"]
        if len(targets) == 2:
            return {"results": [row(1)]}, {"cost": .01}
        return {"results": [row(targets[0]["id"])]}, {"cost": .02}
    exp = BatchExperiment(10, tmp_path, JudgeConfig(), asyncio.Semaphore(2), transport)
    await exp.group([update(1), update(2)], 0)
    assert len(calls) == 2 and len(calls[1]["targets"]) == 1
    assert set(exp.results) == {"1", "2"} and exp.errors == {}
    assert round(exp.budget.cost, 4) == .03
    assert exp.initial["2"] is None
    resumed = BatchExperiment(10, tmp_path, JudgeConfig(), asyncio.Semaphore(2), transport)
    await resumed.group([update(1), update(2)], 0)
    assert len(calls) == 2 and resumed.budget.calls == 0 and resumed.cache_hits == 2


async def test_lookahead_control_billing_label_is_not_shown_to_model(tmp_path):
    def transport(payload, max_tokens):
        assert payload["experiment_phase"] == "primary"
        assert "_billing_phase" not in payload
        return {"results": [row(1)]}, {"cost": .001}
    exp = BatchExperiment(10, tmp_path, JudgeConfig(), asyncio.Semaphore(2), transport)
    valid, errors, _ = await exp.call([update(1)], "prefix_check", model_phase="primary")
    assert valid["1"]["major"] is True and errors == {}
    assert exp.store.ledger()[0]["phase"] == "prefix_check"


def test_compare_separates_missed_major_from_deferred_and_extra_major():
    before = [{"id": str(i), "major": flag, "ts": AT.isoformat(), "permalink": "https://example.com",
               "text": "News", "reason": "Original"} for i, flag in enumerate([True, True, False, None])]
    after = [{**d, "major": flag, "reason": "Batch"} for d, flag in zip(before, [False, None, True, False])]
    report = compare({"decisions": before}, after)
    assert report["missed_major_to_minor"] == 1
    assert report["major_deferred_to_pending"] == 1
    assert report["additional_major_from_minor"] == 1
    assert report["disagreements"] == 4
