import hashlib
import json
import sqlite3

import pytest

from worldview_create.evidence_candidates import DEFAULT_PROFILE, candidate_reason, prepare_candidates


@pytest.fixture
def profile():
    return json.loads(DEFAULT_PROFILE.read_text(encoding="utf8"))


@pytest.mark.parametrize("text", [
    "Gold fell 3%.",
    "Gold could fall because of higher yields.",
    "Gold holds near highs on fiscal worries.",
    "Gold surpasses $4,650.",
    "Gold edged higher after buyback measures.",
    "Gold Fields earnings jump.\nSpot gold falls after hot inflation.",
    "Gold remained flat despite higher yields.",
    "Higher yields pressured bullion.",
    "Softer U.S. dollar and hints of rate cuts push gold above $4,000.",
    "Gold & silver dump after Trump cancels EU tariffs.",
    "Gold stabilized after reports of a tentative U.S.-Iran ceasefire extension.",
    "Gold flat amid renewed Mideast fighting, Fed minutes.",
    "Gold consolidates as traders digest FOMC decision.",
    "Gold eased as geopolitical tensions lifted oil prices and reinforced rate-hike bets.",
    "Bessent cited Chinese traders as a reason behind last week's wild swings in the Gold market.",
    "Gold hovered near $5,000 as policy comments kept traders balancing risks.",
    "Precious metals climb as Trump plans tariffs on European countries over Greenland.",
    "GLD fell after hawkish policy comments.",
    "Singapore debuts gold ETF amid Iran war-driven price downturn.",
])
def test_broad_filter_preserves_asset_report_semantic_decisions(profile, text):
    assert candidate_reason(text, profile) == "candidate"


@pytest.mark.parametrize("text,expected", [
    ("Oil fell because of higher production.", "no_asset_mention"),
    ("Gold Fields returns cash as earnings jump.", "non_price_subject"),
    ("Harmony Gold’s earnings rise on higher gold prices.", "non_price_subject"),
    ("CHINA’S LAOPU GOLD MISSES EARNINGS AS DEMAND WEAKENS", "non_price_subject"),
    ("Star Entertainment reports Gold Coast revenue higher.", "non_price_subject"),
    ("Treasury targets gold among five sectors for sanctions.", "no_movement_or_price_state_cue"),
    ("UK trade balance ex precious metals actual -20088M vs -18944M previous.", "non_price_subject"),
])
def test_candidate_exclusion_reasons(profile, text, expected):
    assert candidate_reason(text, profile) == expected


def test_previous_profile_is_preserved():
    previous = json.loads(DEFAULT_PROFILE.with_name("gold_evidence_candidates_v1.json").read_text(encoding="utf8"))
    assert previous["version"] == "gold-evidence-candidates-v1"
    assert candidate_reason("Gold dump after Trump cancels EU tariffs.", previous) == "no_movement_or_price_state_cue"


def test_readonly_window_batching_provenance_and_no_overwrite(tmp_path):
    database = tmp_path / "archive.sqlite3"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        rows = [(i, "2026-08-24T00:00:00Z", f"Gold fell {i}%.", -1001263412188) for i in range(21)]
        rows += [(30, "2026-08-31T00:00:00Z", "Gold fell.", -1001263412188),
                 (31, "2026-08-23T23:59:59Z", "Gold fell.", -1001263412188),
                 (32, "2026-08-24T00:00:00Z", "Gold fell.", 999),
                 (33, "2026-08-24T01:00:00+00:00", "Gold Fields earnings rose.", -1001263412188)]
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", rows)
    original = database.read_bytes()
    output = tmp_path / "run"
    summary = prepare_candidates(database, "24.08.2026", "2026-08-31T03:00:00+03:00", output)
    assert summary["archive_rows_in_window"] == 22
    assert summary["candidate_count"] == 21
    assert summary["batch_sizes"] == [20, 1]
    assert summary["new_model_calls"] == 0
    assert database.read_bytes() == original
    manifest = json.loads((output / "manifest.json").read_text())
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == expected
    selected = [json.loads(line) for line in (output / "candidates.jsonl").read_text().splitlines()]
    assert selected[0]["text"] == "Gold fell 0%."
    assert len(json.loads((output / "batches.json").read_text())) == 2
    with pytest.raises(ValueError, match="new output"):
        prepare_candidates(database, "2026-08-24", "2026-08-31", output)


def test_invalid_window_does_not_create_output(tmp_path):
    with pytest.raises(ValueError, match="start must precede"):
        prepare_candidates(tmp_path / "missing.sqlite3", "2026-08-31", "2026-08-24", tmp_path / "run")
    assert not (tmp_path / "run").exists()


def test_duplicates_are_skipped_before_batching_with_full_local_audit(tmp_path):
    database = tmp_path / "archive.sqlite3"
    first = "*SPOT GOLD DROPS BY 5% AS REPORTS ON FED NOMINEE BOOST DOLLAR ..."
    copy = "spot gold drops by 5% as reports on fed nominee boost dollar!"
    with sqlite3.connect(database) as c:
        c.execute("CREATE TABLE messages(message_id INTEGER,message_datetime TEXT,message TEXT,channel_id INTEGER)")
        c.executemany("INSERT INTO messages VALUES(?,?,?,?)", [
            (878029, "2026-01-30T08:35:06Z", first, -1001263412188),
            (878030, "2026-01-30T08:37:35Z", copy, -1001263412188),
            (878031, "2026-02-01T08:35:07Z", copy, -1001263412188)])
    before = database.read_bytes()
    output = tmp_path / "run"
    summary = prepare_candidates(database, "2026-01-30", "2026-02-02", output)
    assert summary["candidate_count_before_dedup"] == 3
    assert summary["candidate_count"] == 2 and summary["duplicate_count"] == 1
    assert summary["decision_counts"] == {"candidate": 2, "duplicate_within_48h": 1}
    assert summary["batch_sizes"] == [2] and summary["new_model_calls"] == 0
    kept = [json.loads(s) for s in (output / "candidates.jsonl").read_text().splitlines()]
    assert [r["source_id"] for r in kept] == ["marketfeed:878029", "marketfeed:878031"]
    assert kept[0]["text"] == first
    skipped = json.loads((output / "duplicates.jsonl").read_text())
    assert skipped["source_id"] == "marketfeed:878030" and skipped["duplicate_of"] == "marketfeed:878029"
    assert skipped["text"] == copy and database.read_bytes() == before
    manifest = json.loads((output / "manifest.json").read_text())
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((output / name).read_bytes()).hexdigest() == expected
