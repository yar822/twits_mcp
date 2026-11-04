from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from twits_mcp.models import ChannelMessage
from twits_mcp.relevance import TopicClassifier
from twits_mcp.storage import MessageStorage


ROOT = Path(__file__).resolve().parents[1]
AT = datetime(2026, 10, 16, 12, tzinfo=timezone.utc)


@pytest.fixture
def classifier():
    return TopicClassifier(ROOT)


@pytest.mark.parametrize("headline,tag,asset,tier", [
    ("Iran launches missiles at Israel", "#iran_conflict", "BRN1!", "direct"),
    ("No agreement on Iran ceasefire talks", "#iran_conflict", "BRN1!", "direct"),
    ("Hormuz closed to tanker passage", "#hormuz_shipping", "BRN1!", "direct"),
    ("Vessels targeted by explosions in Hormuz", "#hormuz_shipping", "BRN1!", "direct"),
    ("US naval blockade prevents Iran exports", "#iran_conflict", "BRN1!", "direct"),
    ("Trump says no troops on the ground in Iran", "#iran_conflict", "BRN1!", "direct"),
    ("US to release 17 million barrels from SPR", "#strategic_reserve_release", "BRN1!", "direct"),
    ("IEA announces emergency reserve release", "#strategic_reserve_release", "BRN1!", "direct"),
    ("US offers as much as 17M BBL crude from strategic reserve", "#strategic_reserve_release", "BRN1!", "direct"),
    ("US Dept of Energy soliciting exchange of crude oil from SPOR", "#strategic_reserve_release", "BRN1!", "direct"),
    ("Saudi Arabia cuts oil production", "#oil_supply", "BRN1!", "direct"),
    ("OPEC agrees output cuts", "#opec_supply", "BRN1!", "direct"),
    ("Drone attack damages refinery", "#energy_disruption", "BRN1!", "direct"),
    ("US and Austria to work on peace in Ukraine", "#russia_ukraine_peace", "MX1!", "direct"),
    ("EU lifts sanctions against Russia", "#russia_sanctions", "MX1!", "direct"),
    ("Russia rejects ceasefire proposal", "#russia_ukraine_peace", "MX1!", "direct"),
    ("CoreWeave five-year CDS hit record", "#ai_credit", "NQ1!", "direct"),
    ("Oracle faces debt refinancing concerns", "#ai_credit", "NQ1!", "direct"),
    ("Federal Reserve holds interest rates", "#fed_policy", "NQ1!", "macro"),
    ("US CPI exceeds estimates", "#us_macro", "GC1!", "macro"),
    ("Bitcoin ETF inflows rise", "#crypto", "BTCUSD", "direct"),
    ("Central bank increases gold reserves", "#central_bank_gold", "GC1!", "direct"),
    ("Bank of Russia changes interest rates", "#ruble_policy", "USDRUB", "direct"),
    ("Russia introduces capital controls", "#russia_currency_controls", "USDRUB", "direct"),
])
def test_topics_and_asset_links(classifier, headline, tag, asset, tier):
    classification = classifier.classify(headline)
    assert tag in classification["topic_tags"]
    assert classifier.relevance(classification, asset)["tier"] == tier
    assert next(t for t in classification["topic_matches"] if t["tag"] == tag)["evidence"]


@pytest.mark.parametrize("headline,asset", [
    ("Iran wins international football tournament", "BRN1!"),
    ("Russia announces new football stadium", "MX1!"),
    ("Saudi Arabia hosts film festival", "BRN1!"),
    ("Australia signs education agreement with US", "NQ1!"),
    ("AI writes a poem", "NQ1!"),
    ("Ukraine peace talks resume", "BRN1!"),
    ("Italy CPI rose above expectations", "NQ1!"),
    ("Bank increases cash reserves", "BRN1!"),
    ("Russia and China hold trade talks", "MX1!"),
    ("North Korea: AI tech used for target detection and guidance in new torpedo", "NQ1!"),
])
def test_noise_does_not_enter_default_asset_results(classifier, headline, asset):
    assert classifier.relevance(classifier.classify(headline), asset) is None


def test_weak_opt_in_multi_asset_and_commentary(classifier):
    iran = classifier.classify("Iran wins a football tournament")
    assert classifier.relevance(iran, "BRN1!") is None
    assert classifier.relevance(iran, "BRN1!", "weak")["tier"] == "weak"
    macro = classifier.classify("US CPI rose above expectations")
    for asset in ("NQ1!", "BTCUSD", "GC1!"):
        assert classifier.relevance(macro, asset)["tier"] == "macro"
        assert classifier.relevance(macro, asset, "direct") is None
    assert classifier.classify("Market wrap: Nasdaq falls on AI debt fears")["message_kind"] == "commentary"
    assert classifier.classify("Iran peace talks resume")["message_kind"] == "headline"


def test_context_window_does_not_combine_distant_stories(classifier):
    text = "Iran hosts a sports event. " + "Unrelated economic news. " * 30 + "France announces a military attack."
    assert "#iran_conflict" not in classifier.classify(text)["topic_tags"]


def test_reserve_inventory_level_is_not_a_release(classifier):
    result = classifier.classify("SPR stockpile totals 400 million barrels")
    assert "#strategic_reserve_release" not in result["topic_tags"]


def test_cache_reclassification_edits_and_mapping_changes(tmp_path, classifier):
    storage = MessageStorage(tmp_path / "cache.sqlite3")
    def put(text):
        storage.upsert_messages([ChannelMessage(1, 42, AT, text, 1, ())])
    put("Iran attacks oil refinery")
    assert storage.ensure_topics(1, AT, AT, classifier) == 1
    assert storage.ensure_topics(1, AT, AT, classifier) == 0
    assert len(storage.window_messages(1, AT, AT, topics=("#iran_conflict",))) == 1
    put("Russia agrees to Ukraine peace talks")
    assert storage.ensure_topics(1, AT, AT, classifier) == 1
    assert storage.window_messages(1, AT, AT, topics=("#iran_conflict",)) == []
    assert len(storage.window_messages(1, AT, AT, topics=("#russia_ukraine_peace",))) == 1
    for name in ("topic_rules.json", "instrument_topics.csv"):
        shutil.copyfile(ROOT / name, tmp_path / name)
    mapping = tmp_path / "instrument_topics.csv"
    mapping.write_text(mapping.read_text().replace("MX1!,#russia_ukraine_peace,direct",
                                                   "MX1!,#russia_ukraine_peace,macro"))
    updated = TopicClassifier(tmp_path)
    assert updated.fingerprint != classifier.fingerprint
    assert storage.ensure_topics(1, AT, AT, updated) == 1
    row = storage.window_messages(1, AT, AT)[0]
    result = updated.relevance(json.loads(row["classification_json"]), "MX1!")
    assert result["tier"] == "macro"
    assert row["message"] == "Russia agrees to Ukraine peace talks"
    assert storage.window_messages(2, AT, AT, topics=("#russia_ukraine_peace",)) == []


def test_mapping_errors_are_explicit(classifier):
    with pytest.raises(ValueError, match="no topic mapping"):
        classifier.links_for("UNKNOWN")
    with pytest.raises(ValueError, match="min_relevance"):
        classifier.links_for("NQ1!", "invalid")


REVIEW_CASES = json.loads((Path(__file__).parent / "fixtures" / "marketfeed_relevance_review.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", REVIEW_CASES, ids=lambda case: str(case["message_id"]))
def test_reviewed_archive_headlines(classifier, case):
    result = classifier.classify(case["text"])
    tags = set(result["topic_tags"])
    assert set(case["expected_topics"]) <= tags
    assert not set(case["absent_topics"]) & tags
    for asset, expected_tier in case["assets"].items():
        relevance = classifier.relevance(result, asset)
        assert (relevance["tier"] if relevance else None) == expected_tier


def test_credit_and_energy_contexts_remain_distinct(classifier):
    assert "#ai_credit" not in classifier.classify("NVIDIA investment receives tax credits")["topic_tags"]
    assert "#ai_credit" in classifier.classify("Amazon cloud credit rating downgraded")["topic_tags"]
    assert "#oil_market" in classifier.classify("Palm oil output rises while Brent crude falls")["topic_tags"]
    assert "#gold" in classifier.classify("XAU/USD trades at a new high")["topic_tags"]
    assert classifier.relevance(classifier.classify("USD/RUB at 80.20"), "USDRUB")["tier"] == "direct"
    assert classifier.relevance(classifier.classify("Samsung recalls washing machines"), "NQ1!") is None
    assert classifier.relevance(classifier.classify("Army plans to arm units with AI guidance"), "NQ1!") is None
