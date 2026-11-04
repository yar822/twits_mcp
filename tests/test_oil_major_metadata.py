from copy import deepcopy

from twits_mcp.oil_major_metadata import enrich


BASE = "SAUDI ARABIA RESTARTS EAST WEST OIL PIPELINE AND PREPARES TO RESUME CRUDE EXPORTS FROM YANBU PORT"


def headline(i, text=BASE, novelty="new", major=True, **extra):
    return dict(id=f"-1001263412188:{i}", ts=f"2026-09-22T10:{i:02}:00Z",
        evaluation_available_at="2026-09-22T11:00:00Z", text=text,
        context_family="oil:hormuz:access", novelty=novelty, major=major,
        judge_model="cached-model", prompt_version="cached-version", prompt_hash="cached-hash",
        **extra)


def test_preserves_judgments_and_distinguishes_information_cutoff_from_availability():
    rows = [headline(1), headline(2, novelty="meaningful_update", major=None, reason="checks disagree")]
    before = deepcopy(rows)
    enrich(rows)
    for old, row in zip(before, rows):
        assert all(row[k] == v for k, v in old.items())
        assert row["direction"] == "not_assessed" and row["actionable"] is None
        assert row["classification_context_cutoff"] == old["evaluation_available_at"]
        assert row["classification_available_at"] is None
        assert row["classification_prompt_hash"] == "cached-hash"
        assert row["classification_model"] == "cached-model"
    assert rows[0]["classification_status"] == "major" and not rows[0]["pending"]
    assert rows[1]["classification_status"] == "pending" and rows[1]["pending"]
    assert rows[1]["pending_reason"] == "checks disagree"
    assert rows[1]["novelty_status"] == "update"  # pending is independent of novelty


def test_exact_repeat_and_update_link_without_changing_novelty_or_major():
    rows = [headline(1), headline(2, novelty="repeat", major=False, repeat_of="-1001263412188:1"),
            headline(3, text=BASE + " TODAY", novelty="meaningful_update", prior_source_ids=["-1001263412188:1"])]
    enrich(rows)
    assert len({r["event_id"] for r in rows}) == 1
    assert rows[0]["event_link_status"] == "unresolved"
    assert rows[1]["event_link_method"] == "cached_repeat_link"
    assert rows[2]["event_link_method"] == "conservative_prior_text_match"
    assert [r["novelty_status"] for r in rows] == ["new", "repeat", "update"]
    assert rows[2]["event_first_headline_id"] == rows[0]["id"]


def test_topic_or_distinct_new_development_never_merges_and_future_is_ignored():
    rows = [headline(1, prior_source_ids=["-1001263412188:2"]),
            headline(2, text=BASE + " TODAY", prior_source_ids=["-1001263412188:1"]),
            headline(3, text="TANKER HIT IN HORMUZ", novelty="repeat", prior_source_ids=["-1001263412188:1"])]
    enrich(rows)
    assert len({r["event_id"] for r in rows}) == 3
    assert all(r["event_link_status"] == "unresolved" for r in rows)


def test_ambiguous_event_links_and_different_inventory_issuers_stay_separate():
    rows = [headline(1), headline(2, text=BASE + " TODAY"),
            headline(3, text=BASE + " NOW", novelty="repeat", prior_source_ids=["-1001263412188:1", "-1001263412188:2"])]
    enrich(rows)
    assert rows[-1]["event_link_method"] == "ambiguous_candidates"
    assert len({r["event_id"] for r in rows}) == 3
    rows = [headline(1, text="API " + BASE), headline(2, text="EIA " + BASE,
            novelty="meaningful_update", prior_source_ids=["-1001263412188:1"])]
    enrich(rows)
    assert rows[0]["event_id"] != rows[1]["event_id"]


def test_expired_links_unknown_novelty_and_missing_provenance_are_explicit():
    old = headline(1)
    new = headline(2, novelty="unclear", major=None, repeat_of=old["id"])
    new["ts"] = "2026-09-26T10:00:00Z"
    for key in ("judge_model", "prompt_version", "prompt_hash"):
        del new[key]
    enrich([old, new])
    assert old["event_id"] != new["event_id"]
    assert new["novelty_status"] == "unknown"
    assert new["classification_model"] is None
    assert new["classification_prompt_version"] is None


def test_event_ids_are_order_independent_and_append_stable():
    a, b = headline(1), headline(2, novelty="repeat", repeat_of="-1001263412188:1")
    reference = enrich([deepcopy(a), deepcopy(b)])
    reordered = enrich([deepcopy(b), deepcopy(a), headline(3)])
    assert {r["id"]:r["event_id"] for r in reference} == {
        r["id"]:r["event_id"] for r in reordered if r["id"] in (a["id"], b["id"])}
