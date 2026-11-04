import json
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import pytest

from twits_mcp.events import build_events, identity, same_fact
from twits_mcp.relevance import TopicClassifier
from twits_mcp.russia_events import FORECAST, OFFICIAL_POLICY
from twits_mcp.config import load_settings
from twits_mcp.models import ChannelMessage
from twits_mcp.storage import MessageStorage
from twits_mcp.weekly_report import compare_weekly

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("text", [
    "RUSSIA’S SBERBANK SEES CENTRAL BANK HOLDING RATES STEADY AT ITS OCTOBER 23 MEETING",
    "SBERBANK EXPECTS THE CENTRAL BANK TO CUT RATES",
    "VTB FORECASTS DOMESTIC CENTRAL BANK HOLDING RATES STEADY",
    "NABIULLINA: MAY CUT RATES IF INFLATION SLOWS",
    "ZABOTKIN: CAPITAL CONTROLS WILL BE RETAINED",
    "CENTRAL BANK OF RUSSIA LEAVES KEY RATE AT 14%",
])
def test_currency_policy_is_direct_for_si_and_macro_for_mx(text):
    classifier = TopicClassifier(ROOT)
    result = classifier.classify(text)
    assert "#ruble_policy" in result["topic_tags"]
    assert classifier.relevance(result, "USDRUB")["tier"] == "direct"
    # A bank company mention can additionally qualify as direct equity news.
    assert "#ruble_policy" in {t["tag"] for t in classifier.relevance(result, "MX1!")["matched_topics"]}
    assert identity(text)[0].startswith("ru:")


@pytest.mark.parametrize("text", [
    "SBERBANK EXPECTS EUROPEAN CENTRAL BANK TO CUT RATES",
    "SBERBANK EXPECTS EUROPEAN  CENTRAL BANK TO CUT RATES",
    "VTB EXPECTS CENTRAL BANK OF BRAZIL TO CUT RATES",
    "RUSSIA EXPORTS RISE AS EUROPEAN CENTRAL BANK HOLDS RATES",
    "UKRAINE CENTRAL BANK GOVERNOR: RUSSIAN REMARKS TO IMFC",
    "CBRT HOLDS RATES AS RUSSIA EXPORTS INCREASE",
    "CEREBRAS $CBRS RAISES GUIDANCE",
    "SBERBANK SECURES APPROVAL TO TRADE CRYPTO",
    "KREMLIN ON CENTRAL BANK'S NABIULLINA SICK LEAVE: THERE SHOULD NOT BE ANY CONSPIRACY THEORIES",
    "NABIULLINA ATTENDS A CHARITY CONCERT",
])
def test_foreign_policy_and_company_noise_do_not_become_ruble_policy(text):
    classifier = TopicClassifier(ROOT)
    assert "#ruble_policy" not in classifier.classify(text)["topic_tags"]
    assert not identity(text)[0].startswith("ru:cbr:")


def test_policy_detector_and_data_rule_stay_aligned():
    rules = json.loads((ROOT / "topic_rules.json").read_text(encoding="utf-8"))
    assert FORECAST in rules["signals"]["ruble"]
    assert OFFICIAL_POLICY in rules["signals"]["ruble"]


@pytest.mark.parametrize("a,b", [
    ("US PROPOSES UNFREEZING RUSSIAN ASSETS", "EU REJECTS UNFREEZING RUSSIAN ASSETS"),
    ("RUSSIA CENTRAL BANK EXPECTS RATES AT 14%", "RUSSIA CENTRAL BANK KEEPS RATES AT 14%"),
    ("EU APPROVES 22ND PACKAGE OF RUSSIA SANCTIONS", "EU PROPOSES 22ND PACKAGE OF RUSSIA SANCTIONS"),
    ("PUTIN: UKRAINE PEACE DEAL AGREED", "TRUMP: UKRAINE PEACE DEAL AGREED"),
    ("EU LIFTS SANCTIONS ON GAZPROM", "EU IMPOSES SANCTIONS ON GAZPROM"),
])
def test_changed_position_actor_or_decision_is_a_new_fact(a, b):
    assert not same_fact(a, b)


def test_distinct_tracks_targets_and_foreign_release_do_not_merge():
    assert identity("RUSSIA AND UKRAINE DISCUSS TERRITORY IN PEACE TALKS")[0] != identity(
        "RUSSIA AND UKRAINE DISCUSS SECURITY GUARANTEES IN PEACE TALKS")[0]
    assert identity("EU APPROVES 22ND PACKAGE OF RUSSIA SANCTIONS")[0] != identity(
        "EU APPROVES 23RD PACKAGE OF RUSSIA SANCTIONS")[0]
    assert identity("BANK OF RUSSIA CPI INFLATION ACTUAL 5%")[0] != identity("US CPI ACTUAL 5%")[0]
    assert identity("RUSSIA OIL EXPORT DEAL WITH INDIA")[0] != identity("RUSSIA OIL EXPORT DEAL WITH CHINA")[0]
    assert identity("FED CHAIR BEFORE NEXT MEETING COMMENTS ON RUSSIA")[0] != "fed:before"


def test_real_updates_survive_and_records_are_not_lost():
    messages = json.loads((ROOT / "tests/fixtures/marketfeed_russia_events.json").read_text(encoding="utf-8"))
    result = build_events(messages)
    assert sorted(i for e in result["events"] for i in e["source_ids"]) == sorted(m["id"] for m in messages)
    assets = next(e for e in result["events"] if 1058279 in e["source_ids"])
    assert assets["message_count"] == 6
    assert 1058281 in assets["source_ids"] and assets["materiality"] == "high"
    reject = next(u for u in assets["updates"] if u["source_id"] == 1058281)
    assert reject["new_fact_indices"]
    assert any("REJECT" in assets["facts"][i]["text"] for i in reject["new_fact_indices"])
    assert assets["first_seen"] == "2026-10-14T23:11:26Z"
    rate = next(e for e in result["events"] if 1004284 in e["source_ids"])
    assert rate["source_ids"] == [1004284, 1004287]
    assert len(rate["facts"]) == 2 and rate["materiality"] == "high"
    assert next(u for u in rate["updates"] if u["source_id"] == 1004287)["new_fact_indices"]
    assert "25BPS" in rate["facts"][1]["text"]
    package = next(e for e in result["events"] if 1059393 in e["source_ids"])
    assert package["message_count"] == 3
    assert any("UNLESS" in f["text"] for f in package["facts"])
    for e in result["events"]:
        assert all((e["last_seen"] >= u["ts"] >= e["first_seen"]) for u in e["updates"])


def test_ceasefire_announcement_conditions_and_subsequent_attack_stay_distinct():
    messages = json.loads((ROOT / "tests/fixtures/marketfeed_energy_ceasefire.json").read_text(encoding="utf-8"))
    result = build_events(messages, "high")
    event, = result["events"]
    assert event["message_count"] == 13
    assert event["event_family"] == "ru:peace:energy-ceasefire"
    for source in [1055894, 1055902, 1055915, 1055932]:
        update = next(u for u in event["updates"] if u["source_id"] == source)
        assert update["new_fact_indices"]
    assert next(u for u in event["updates"] if u["source_id"] == 1055895)["repeat_only"]
    assert any("AWAITING DETAILS" in f["text"] for f in event["facts"])
    assert any("KHARKIV" in f["text"] for f in event["facts"])
    statement = "ZELENSKIY: UKRAINE AGREES TO RUSSIA'S ENERGY CEASEFIRE PROPOSAL TO STOP ALL ATTACKS ON ENERGY INFRASTRUCTURE"
    assert not same_fact(statement, statement + " IF CONDITIONS ARE MET")


def test_weekly_report_uses_reclassified_cache_and_partitions_sources(tmp_path, monkeypatch):
    settings = replace(load_settings().for_channel("marketfeed"), database_path=tmp_path / "cache.sqlite3")
    storage = MessageStorage(settings.database_path)
    raw = json.loads((ROOT / "tests/fixtures/marketfeed_russia_events.json").read_text(encoding="utf-8"))
    messages = [ChannelMessage(settings.channel_id, m["id"], datetime.fromisoformat(m["ts"].replace("Z", "+00:00")), m["text"], 1, ()) for m in raw]
    storage.upsert_messages(messages)
    monkeypatch.setattr("twits_mcp.weekly_report.load_settings", lambda: settings)
    with pytest.raises(ValueError, match="stale"):
        compare_weekly("marketfeed", ["MX1!", "SI1!"])
    storage.ensure_topics(settings.channel_id, min(m.message_datetime for m in messages),
                          max(m.message_datetime for m in messages), TopicClassifier(ROOT))
    report, groups, matches = compare_weekly("marketfeed", ["MX1!", "SI1!"])
    assert report["archive_message_count"] == 21
    assert report["instruments"] == ["MX1!", "USDRUB"]
    for asset in report["instruments"]:
        assert report["totals"][asset]["messages"] == 20
        assert sum(w[asset]["messages"] for w in report["weeks"]) == 20
        assert sum(e["message_count"] for e in groups[asset]) == 20
    assert matches["USDRUB"][1057721]["relevance"]["tier"] == "direct"
    assert matches["USDRUB"][916538]["relevance"]["tier"] == "direct"
    assert 1059897 not in matches["USDRUB"]


def test_policy_cache_upgrade_updates_index_without_changing_raw_text(tmp_path):
    rules = json.loads((ROOT / "topic_rules.json").read_text(encoding="utf-8"))
    rules["version"] = 3
    rules["signals"]["ruble"] = r"\b(?:Bank of Russia|Russian central bank|CBR)\b"
    (tmp_path / "topic_rules.json").write_text(json.dumps(rules), encoding="utf-8")
    (tmp_path / "instrument_topics.csv").write_text((ROOT / "instrument_topics.csv").read_text(), encoding="utf-8")
    text = "RUSSIA’S SBERBANK SEES CENTRAL BANK HOLDING RATES STEADY AT ITS OCTOBER 23 MEETING"
    storage = MessageStorage(tmp_path / "cache.sqlite3")
    at = datetime(2026, 10, 14, tzinfo=timezone.utc)
    storage.upsert_messages([ChannelMessage(1, 42, at, text, 1, ())])
    old, new = TopicClassifier(tmp_path), TopicClassifier(ROOT)
    assert storage.ensure_topics(1, at, at, old) == 1
    assert storage.window_messages(1, at, at, topics=("#ruble_policy",)) == []
    assert storage.ensure_topics(1, at, at, new) == 1
    row, = storage.window_messages(1, at, at, topics=("#ruble_policy",))
    assert row["message"] == text
    assert new.relevance(json.loads(row["classification_json"]), "USDRUB")["tier"] == "direct"
