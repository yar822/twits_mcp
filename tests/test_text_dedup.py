from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from twits_mcp.text_dedup import deduplicate_sources, text_key


def source(ident, text, hours=0, channel="marketfeed"):
    return {"source_id": f"{channel}:{ident}", "text": text,
            "publication_time": (datetime(2026, 1, 30, tzinfo=timezone.utc)
                                 + timedelta(hours=hours)).isoformat()}


def test_case_punctuation_keeps_first_original_and_skips_nominee_copy():
    first = source(878029, "*SPOT GOLD DROPS BY 5% AS REPORTS ON FED NOMINEE BOOST DOLLAR ...")
    second = source(878030, "spot gold drops by 5% as reports on fed nominee boost dollar!", .04)
    original = deepcopy([second, first])
    kept, skipped = deduplicate_sources([second, first])
    assert kept == [first]
    assert skipped == [{**second, "duplicate_of": first["source_id"]}]
    assert original == [second, first]


@pytest.mark.parametrize("left,right", [
    ("Gold drops 5%", "Gold drops 6%"),
    ("Gold drops 5%", "Gold drops 5"),
    ("Gold moves +5%", "Gold moves -5%"),
    ("Gold at $5000", "Gold at €5000"),
    ("Gold at ₹5000", "Gold at $5000"),
    ("Gold up 5.0%", "Gold up 50%"),
    ("Gold rises", "Gold falls"),
    ("Gold rises on confirmed nomination", "Gold rises on rumored nomination"),
    ("Gold rises after rate cut", "Gold rises before rate cut"),
    ("Gold rises after remarks", "Gold does not rise after remarks"),
    ("Gold rises after remarks", "BREAKING: Gold rises after remarks"),
    ("Золото выросло", "Золото упало"),
])
def test_changed_facts_and_words_are_not_merged(left, right):
    kept, skipped = deduplicate_sources([source(1, left), source(2, right, 1)])
    assert len(kept) == 2 and not skipped


def test_fixed_48h_window_inclusive_boundary_no_sliding_chain_and_channel_isolation():
    messages = [source(1, "Gold rises 5%"), source(2, "Gold rises 5%", 24),
                source(3, "Gold rises 5%", 48), source(4, "Gold rises 5%", 48.001),
                source(5, "Gold rises 5%", 49), source(6, "Gold rises 5%", 1, "other")]
    kept, skipped = deduplicate_sources(messages)
    assert [s["source_id"] for s in kept] == ["marketfeed:1", "other:6", "marketfeed:4"]
    assert {s["source_id"]: s["duplicate_of"] for s in skipped} == {
        "marketfeed:2": "marketfeed:1", "marketfeed:3": "marketfeed:1", "marketfeed:5": "marketfeed:4"}


def test_numeric_id_tie_break_unicode_and_empty_keys():
    kept, skipped = deduplicate_sources([source(10, "ЗОЛОТО выросло!"), source(2, "золото выросло.")])
    assert kept[0]["source_id"] == "marketfeed:2"
    assert skipped[0]["duplicate_of"] == "marketfeed:2"
    assert text_key("Gold moves − 5%") == text_key("GOLD moves -5 %")
    assert len(deduplicate_sources([source(1, "..."), source(2, "!!!")])[0]) == 2


def test_invalid_window_and_naive_timestamp():
    with pytest.raises(ValueError, match="positive"):
        deduplicate_sources([], window_hours=0)
    with pytest.raises(ValueError, match="timezone"):
        deduplicate_sources([{"source_id": "marketfeed:1", "text": "Gold rises", "publication_time": "2026-01-30"}])
