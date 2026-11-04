import asyncio
import io
import json
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError

import pytest

from twits_mcp.oil_major import (JudgeConfig, OilMajorJudge, RequestBudget, SCHEMA,
    inventory_policy, major_flag, major_view, prepare_updates, redact_prices, validate_result)
from twits_mcp.oil_major_eval import case_payload, evaluate

AT = datetime(2026, 10, 15, 12, tzinfo=timezone.utc)


def msg(i, text, minutes=0):
    return {"id": i, "ts": (AT + timedelta(minutes=minutes)).isoformat(),
            "text": text, "permalink": f"https://t.me/marketfeed/{i}"}


def decision(**changes):
    return {"update_type": "disruption", "consequence": True, "novelty": "new", "specificity": True,
        "channel": "supply", "credibility": "attributed_report", "claim_status": "unconfirmed",
        "new_information": "A terminal halts exports", "reason": "Concrete new supply interruption",
        "evidence": "HALTS 500,000 BPD", **changes}


def payload(text="RAS TANURA HALTS 500,000 BPD OF EXPORT LOADINGS"):
    return {"instrument": "BRN1!", "as_of": AT.isoformat(),
        "current_update": {"id": "1", "ts": AT.isoformat(), "text": text},
        "prior_updates": [], "context_hours": 72, "context_truncated": False}


@pytest.mark.parametrize("changes,expected", [
    ({}, True), ({"credibility": "rumor"}, True),
    ({"specificity": False}, False), ({"consequence": False}, False),
    ({"novelty": "repeat"}, False), ({"novelty": "meaningful_update"}, True),
    ({"consequence": None}, None), ({"novelty": "unclear"}, None),
    ({"update_type": "forecast_only"}, False), ({"update_type": "discussion"}, False),
    ({"update_type": "unclear"}, None),
])
def test_three_tests_are_independent_of_credibility(changes, expected):
    assert major_flag(decision(**changes)) is expected


def test_hindsight_and_market_direction_are_not_in_model_text():
    a = redact_prices("BRENT SURGED 15% AFTER RAS TANURA HALTED 500,000 BPD OF LOADINGS.")
    b = redact_prices("BRENT FELL 15% AFTER RAS TANURA HALTED 500,000 BPD OF LOADINGS.")
    assert a == b and "15%" not in a and "500,000" in a
    assert redact_prices("BRENT CRUDE PRICES SURGED 15% TO $120 A BARREL.") == ""
    assert "500,000" in redact_prices("RAS TANURA HALTS 500,000 BPD OF LOADINGS WHILE BRENT ROSE 5%.")
    assert "5%" not in redact_prices("RAS TANURA HALTS 500,000 BPD OF LOADINGS WHILE BRENT ROSE 5%.")
    assert "EXPORTS FELL 500,000" in redact_prices("OIL EXPORTS FELL 500,000 BPD.")


def test_only_prior_updates_enter_context_even_when_future_events_passed():
    rows = [msg(1, "IRAN: HORMUZ IS OPEN", -1), msg(2, "IRAN: HORMUZ IS CLOSED"),
            msg(3, "IRAN: HORMUZ REOPENED; BRENT FELL 20%", 1)]
    current, = prepare_updates(rows, AT, AT)
    encoded = json.dumps(current["payload"])
    assert "REOPENED" not in encoded and "20%" not in encoded
    assert current["payload"]["prior_updates"][0]["id"] == "1"
    assert current["payload"]["current_update"]["id"] == "2"
    # Numeric source ordering resolves equal timestamps without future peers.
    prepared = prepare_updates([msg(10, "IRAN: HORMUZ IS CLOSED"), msg(2, "IRAN: HORMUZ IS CLOSED")], AT, AT)
    assert prepared[0]["message"]["id"] == 2 and prepared[1]["exact_repeat_of"] == "2"


def test_schema_and_verbatim_evidence_validation():
    assert validate_result(decision(), payload()["current_update"]["text"])["major"] is True
    for bad in [decision(evidence="invented quote"), decision(consequence="true"),
                decision(channel="none"), decision(credibility="verified"), decision(reason="x" * 401),
                {**decision(), "unexpected": True}]:
        with pytest.raises(ValueError):
            validate_result(bad, payload()["current_update"]["text"])


def test_evidence_recovers_only_whitespace_and_returns_exact_source_span():
    current = "RAS TANURA\nHALTS 500,000 BPD OF EXPORTS"
    r = validate_result(decision(evidence="RAS TANURA HALTS 500,000 BPD"), current)
    assert r["evidence"] == "RAS TANURA\nHALTS 500,000 BPD"
    assert r["evidence_whitespace_restored"] is True and r["evidence"] in current
    for bad in ("RAS TANURA HALTS 600,000 BPD", "ras tanura HALTS 500,000 BPD", "RAS TANURA ... EXPORTS"):
        with pytest.raises(ValueError):
            validate_result(decision(evidence=bad), current)


async def test_major_minor_cache_context_and_prompt_invalidation(tmp_path, monkeypatch):
    calls = []
    def transport(p):
        calls.append(p)
        return decision(), {"cost": .001, "prompt_tokens": 20, "completion_tokens": 10}
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    p = payload()
    first = await j.judge(p, RequestBudget(j.config))
    second = await j.judge(p, RequestBudget(j.config))
    assert not first["cache_hit"] and second["cache_hit"] and len(calls) == 1
    changed = {**p, "prior_updates": [{"id": "0", "text": "Prior report", "ts": (AT - timedelta(minutes=1)).isoformat()}]}
    await j.judge(changed, RequestBudget(j.config))
    assert len(calls) == 2
    monkeypatch.setattr("twits_mcp.oil_major.PROMPT_VERSION", "new-prompt")
    new = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    await new.judge(p, RequestBudget(new.config))
    assert len(calls) == 3


async def test_minor_and_pending_do_not_disappear_and_exact_repeats_are_free(tmp_path):
    def transport(p):
        if "FAIL" in p["current_update"]["text"]:
            raise RuntimeError("OpenRouter HTTP 503")
        if "ROUTINE" in p["current_update"]["text"]:
            return decision(consequence=False, specificity=False, evidence="ROUTINE"), {"cost": .001}
        return decision(), {"cost": .001}
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    rows = [msg(1, payload()["current_update"]["text"]), msg(2, payload()["current_update"]["text"], 1),
            msg(3, "ROUTINE ENERGY COOPERATION", 2), msg(4, "FAIL", 3)]
    r = await major_view(rows, AT, AT + timedelta(minutes=4), j)
    assert len(r["messages"]) == 1 and len(r["review_pending"]) == 1
    assert r["major_summary"]["minor_updates"] == 2
    assert not r["major_summary"]["complete"]
    assert r["major_summary"]["local_exact_repeats"] == 1
    assert r["major_summary"]["new_api_calls"] == 3
    assert r["major_summary"]["unmetered_failure_reserve_usd"] > 0
    # Cached minor judgments do not make another paid request.
    again = await major_view(rows[:3], AT, AT + timedelta(minutes=4), j)
    assert again["major_summary"]["new_api_calls"] == 0
    assert again["major_summary"]["cache_hits"] == 2


async def test_budget_exhaustion_is_pending_and_unknown_is_review(tmp_path):
    def transport(p):
        return decision(consequence=None, channel="unclear"), {"cost": 0}
    config = JudgeConfig(max_calls=0)
    j = OilMajorJudge(tmp_path / "judge.sqlite3", config, transport)
    result = await major_view([msg(1, payload()["current_update"]["text"])], AT, AT, j)
    assert result["major_summary"]["pending_updates"] == 1
    assert result["major_summary"]["new_api_calls"] == 0
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    result = await major_view([msg(1, payload()["current_update"]["text"])], AT, AT, j)
    assert result["review_pending"][0]["major"] is None
    with pytest.raises(ValueError):
        JudgeConfig(max_cost=float('nan'))
    with pytest.raises(ValueError, match="pinned"):
        JudgeConfig(model="another-model")


async def test_live_client_uses_exact_model_structured_json_and_does_not_expose_key(tmp_path, monkeypatch):
    key = "fake-test-key-value"
    path = tmp_path / "key.txt"
    path.write_text(key)
    monkeypatch.setenv("OPENROUTER_API_KEY", "wrong-key-should-not-be-used")
    def opener(req, timeout):
        assert req.get_header("Authorization") == "Bearer " + key
        body = json.loads(req.data)
        assert body["model"] == "deepseek/deepseek-v4.1-flash-1017"
        assert body["response_format"]["type"] == "json_schema"
        assert body["temperature"] == 0 and "tools" not in body and "plugins" not in body
        return io.BytesIO(json.dumps({"model": body["model"], "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(decision())}}], "usage": {"cost": .001}}).encode())
    monkeypatch.setattr("urllib.request.urlopen", opener)
    j = OilMajorJudge(tmp_path / "judge.sqlite3", JudgeConfig(key_file=path))
    await j.judge(payload(), RequestBudget(j.config))
    with j.cache.connect() as db:
        text = str(db.execute("select * from oil_major_judgments").fetchall())
    assert key not in text
    def bad_opener(req, timeout):
        raise HTTPError(req.full_url, 401, key, {}, None)
    monkeypatch.setattr("urllib.request.urlopen", bad_opener)
    with pytest.raises(RuntimeError, match="^OpenRouter HTTP 401$"):
        j._complete(payload())


def test_evaluation_does_not_send_expected_labels_or_descriptive_case_ids():
    case = {"case_id": "must-be-major", "expected_major": True, "text": "Oil news", "prior": [], "ts": AT.isoformat()}
    p = case_payload(case, 1)
    assert "expected_major" not in json.dumps(p) and "must-be-major" not in json.dumps(p)


async def test_evaluation_separates_network_failures_from_decision_instability(tmp_path):
    calls = 0
    def transport(p):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("OpenRouter network timeout/error")
        return decision(consequence=False, evidence="ROUTINE"), {"cost": 0}
    case = {"case_id": "routine", "split": "holdout", "kind": "synthetic",
            "expected_major": False, "text": "ROUTINE REMARK", "prior": [], "ts": AT.isoformat()}
    report = await evaluate([case], OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport), 2)
    assert report["correct_judgments"] == 1 and report["pending_or_errors"] == 1
    assert report["unstable_cases"] == [] and report["incomplete_cases"] == ["routine"]


def test_inventory_policy_exact_thresholds_and_no_guessing_mixed_news():
    assert inventory_policy("EIA CRUDE OIL INVENTORIES ACTUAL -4.45M (FORECAST 0.06M, PREVIOUS 0.095M)")["eligible"] is False
    assert inventory_policy("EIA TOTAL CRUDE INVENTORIES ACTUAL -4.94M; FORECAST +0.06M.")["eligible"] is True
    assert inventory_policy("API CRUDE STOCK CHANGE ACTUAL -9M; PREVIOUS +5M.")["eligible"] is False
    assert inventory_policy("EIA CRUDE CUSHING INVENTORIES ACTUAL -15M (FORECAST -, PREVIOUS 0M)")["eligible"] is False
    assert inventory_policy("EIA INVENTORIES SURPRISE ANALYSTS") is None
    assert inventory_policy("EIA CRUDE INVENTORIES ACTUAL -1M; FORECAST +1M. NEW ATTACK HALTS RAS TANURA.") is None


async def test_model_cannot_override_exact_inventory_policy_and_decision_is_audited(tmp_path):
    text = "EIA CRUDE OIL INVENTORIES ACTUAL -4.45M (FORECAST 0.06M, PREVIOUS 0.095M)"
    def transport(p):
        assert p["inventory_policy"]["eligible"] is False
        return decision(channel="inventory", evidence="ACTUAL -4.45M"), {"cost": 0}
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    result = await j.judge(payload(text), RequestBudget(j.config))
    assert result["major"] is False and result["policy_override"]["llm_major"] is True
    cached = await j.judge(payload(text), RequestBudget(j.config))
    assert cached["cache_hit"] and cached["inventory_policy"]["magnitude_million_barrels"] == "4.51"


@pytest.mark.parametrize("meaningful_change", [False, True])
async def test_near_duplicate_verification_preserves_new_facts_and_surfaces_disagreement(tmp_path, meaningful_change):
    old = "OPERATOR: RAS TANURA EXPORT LOADINGS HALTED AT 500,000 BPD AFTER A FIRE"
    new = old.replace("500,000", "750,000") if meaningful_change else old + " ON OCTOBER 11TH"
    def transport(p):
        return decision(evidence="RAS TANURA", novelty="repeat" if p.get("purpose") and not meaningful_change else "new"), {"cost": 0}
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    rows = [msg(1, old, -1), msg(2, new)]
    report = await major_view(rows, AT, AT, j)
    assert report["major_summary"]["novelty_checks"] == 1
    assert report["major_summary"]["new_api_calls"] == 2
    assert len(report["messages"]) == int(meaningful_change)
    assert len(report["review_pending"]) == int(not meaningful_change)
    repeated = await major_view(rows, AT, AT, j)
    assert repeated["major_summary"]["new_api_calls"] == 0
    assert repeated["major_summary"]["novelty_check_cache_hits"] == 1


async def test_manual_spot_review_withholds_a_specific_judgment_without_rewriting_it(tmp_path):
    def transport(p):
        return decision(), {"cost": 0}
    j = OilMajorJudge(tmp_path / "judge.sqlite3", transport=transport)
    rows = [msg(1, payload()["current_update"]["text"])]
    first = await major_view(rows, AT, AT, j)
    key = first["messages"][0]["cache_key"]
    j.cache.flag_review(key, "Specificity needs manual review", "test-reviewer")
    second = await major_view(rows, AT, AT, j)
    assert second["messages"] == [] and second["major_summary"]["manual_review_pending"] == 1
    assert second["review_pending"][0]["initial_judgment"]["major"] is True
    assert second["major_summary"]["new_api_calls"] == 0
    assert j.cache.get(key)[0]["major"] is True  # original assessment stays auditable
