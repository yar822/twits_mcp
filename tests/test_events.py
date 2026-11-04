from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from twits_mcp.events import build_events, facts, same_fact


def msg(i, text, minutes=0, channel="marketfeed"):
    return {"id": f"{channel}:{i}", "channel": channel, "text": text,
            "ts": (datetime(2026, 10, 15, 12, tzinfo=timezone.utc) + timedelta(minutes=minutes)).isoformat(),
            "permalink": f"https://t.me/{channel}/{i}"}


def test_repeats_keep_sources_and_new_credit_development_is_retained():
    messages = [msg(1, "HUANG: COREWEAVE'S COST OF CAPITAL IS ACTUALLY DECREASING"),
                msg(2, "HUANG: COREWEAVE'S COST OF CAPITAL IS ACTUALLY DECREASING", 1),
                msg(3, "HUANG: COREWEAVE'S COST OF CAPITAL IS INCREASING TO 15%", 2)]
    result = build_events(messages)
    event, = result["events"]
    assert result["repeat_only_message_count"] == 1
    assert event["message_count"] == 3
    assert len(event["facts"]) == 2
    assert event["facts"][0]["source_ids"] == ["marketfeed:1", "marketfeed:2"]
    assert event["updates"][-1]["new_fact_indices"] == [1]
    assert event["last_updated"] == messages[-1]["ts"]
    assert event["materiality"] == "high"
    assert len(event["source_links"]) == 3


@pytest.mark.parametrize("a,b", [
    ("COREWEAVE DEBT COST IS 15%", "COREWEAVE DEBT COST IS 16%"),
    ("NVIDIA EPS ACTUAL 3 FORECAST 2", "NVIDIA EPS ACTUAL 2 FORECAST 3"),
    ("NVIDIA EPS ACTUAL 3", "NVIDIA EPS FORECAST 3"),
    ("NVIDIA DOES NOT BACKSTOP COREWEAVE", "NVIDIA DOES BACKSTOP COREWEAVE"),
    ("NVIDIA REVENUE 3 BILLION", "NVIDIA REVENUE 3 MILLION"),
    ("NVIDIA REVENUE $3 BILLION", "NVIDIA REVENUE €3 BILLION"),
    ("NVIDIA REVENUE +3%", "NVIDIA REVENUE -3%"),
    ("NVIDIA SEPTEMBER REVENUE IS 3 BILLION", "NVIDIA OCTOBER REVENUE IS 3 BILLION"),
    ("NVIDIA CPI M/M ACTUAL 0.3%", "NVIDIA CPI Y/Y ACTUAL 0.3%"),
    ("NVIDIA FINAL REVENUE FOR THE QUARTER IS 3 BILLION", "NVIDIA PRELIMINARY REVENUE FOR THE QUARTER IS 3 BILLION"),
    ("FED'S WALLER: INTEREST RATES NEED TO BE HIGHER", "FED'S HAMMACK: INTEREST RATES NEED TO BE HIGHER"),
])
def test_different_information_never_deduplicates(a, b):
    assert not same_fact(a, b)


def test_negative_values_and_table_rows_survive():
    assert facts("-0.3% (EXP. -0.2%, PREV. 0.3%)")[0].startswith("-0.3")
    event, = build_events([msg(1, "US CPI SEPTEMBER\nM/M: 0.3% (EXP. 0.2%, PREV. 0.3%)")])["events"]
    assert event["facts"][1]["materiality"] == "high"


def test_fixed_window_channel_speaker_and_indicator_isolation():
    messages = [msg(1, "FED'S HAMMACK: HIGHER INTEREST RATES NEEDED"),
                msg(2, "FED'S HAMMACK: MORE TIGHTENING NEEDED", 100),
                msg(3, "FED'S HAMMACK: MORE TIGHTENING NEEDED", 150),
                msg(4, "FED'S WALLER: MORE TIGHTENING NEEDED", 100),
                msg(5, "FED'S HAMMACK: HIGHER INTEREST RATES NEEDED", channel="other"),
                msg(6, "US CPI ACTUAL 3% FORECAST 2%"),
                msg(7, "US PPI ACTUAL 3% FORECAST 2%")]
    assert build_events(messages)["grouped_event_count"] == 6


def test_priority_filter_is_event_level_and_never_discards_new_facts():
    messages = [msg(1, "HUANG: COREWEAVE'S STRENGTH IS IMPROVING"),
                msg(2, "HUANG: COREWEAVE'S COST OF CAPITAL IS DECREASING", 1),
                msg(3, "ALTMAN PRAISES TESLA ROADSTER, LOOKS AMAZING"),
                msg(4, "SUBSCRIBE TO OUR PODCAST\nNVIDIA REVENUE AND EPS PREVIEW")]
    result = build_events(messages, "medium")
    assert result["grouped_event_count"] == 3
    assert result["returned_event_count"] == 1
    event, = result["events"]
    assert event["materiality"] == "high"
    assert len(event["facts"]) == 2  # medium-priority first observation stays visible
    assert result == build_events(list(reversed(messages)), "medium")


def test_unknown_events_do_not_group_just_because_same_company():
    result = build_events([msg(1, "NVIDIA EXPORT BAN TO CHINA"),
                           msg(2, "NVIDIA ANNOUNCES NEW HEADQUARTERS", 1)])
    assert result["grouped_event_count"] == 2
    with pytest.raises(ValueError):
        build_events([], "invalid")


def test_cpi_core_headline_context_and_causal_price_news():
    rows = facts("US CPI SEPTEMBER\nCORE:\nM/M: 0.3% (EXP. 0.2%)\nHEADLINE\nM/M: 0.6% (EXP. 0.6%)")
    assert "CORE M/M" in rows[1]
    assert "HEADLINE M/M" in rows[2]
    result = build_events([msg(1, "NVIDIA SHARES UP 3% AFTER EARNINGS BEAT EXPECTATIONS")], "medium")
    assert result["returned_event_count"] == 1


def test_real_archive_critical_updates_and_sources_survive():
    messages = json.loads((Path(__file__).parent / "fixtures/marketfeed_event_review.json").read_text(encoding="utf-8"))
    result = build_events(messages)
    groups = result["events"]
    assert sorted(i for g in groups for i in g["source_ids"]) == sorted(m["id"] for m in messages)
    coreweave = next(g for g in groups if 1058912 in g["source_ids"])
    assert coreweave["message_count"] == 8
    assert len(coreweave["source_links"]) == 8
    assert coreweave["materiality"] == "high"
    capital_update = next(u for u in coreweave["updates"] if u["source_id"] == 1058913)
    assert capital_update["new_fact_indices"]
    assert coreweave["first_seen"] == "2026-10-15T15:09:30Z"
    credit = next(g for g in groups if 1059102 in g["source_ids"])
    assert credit["event_id"] != coreweave["event_id"]
    assert credit["materiality"] == "high"
    assert "1,194.5" in credit["facts"][0]["text"] and "82.75" in credit["facts"][0]["text"]
    cpi = next(g for g in groups if 1057907 in g["source_ids"])
    assert any("CORE M/M: 0.3% (EXP. 0.2%" in f["text"] for f in cpi["facts"])
    for source in (1057905, 1057907):
        assert next(u for u in cpi["updates"] if u["source_id"] == source)["new_fact_indices"]
    retained = build_events(messages, "high")["events"]
    retained_ids = {i for g in retained for i in g["source_ids"]}
    assert {1058912, 1058913, 1059102, 1057907, 1058762, 1058763, 1056504, 1056507} <= retained_ids
    assert not {1059639, 1059501, 1056485} & retained_ids
