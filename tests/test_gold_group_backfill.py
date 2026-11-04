from twits_mcp.gold_group_backfill import family, clusters, skipped


def source(n, at, text):
    return {'id': 'marketfeed:' + str(n), 'at': at, 'text': text}


def test_packet_candidates_do_not_merge_release_reactions_or_mixed_prints():
    assert family('US CPI MOM ACTUAL 0.4% (EST 0.3%)') == 'us-cpi'
    assert family('US RETAIL SALES MOM ACTUAL 0.8% (EST 0.3%)') == 'us-retail-sales'
    assert family('US CORE PCE ACTUAL 3.0% (EST 3.3%)') == 'us-pce'
    assert family('US GOLD FALLS AFTER CPI 3.7% (EST 3.6%)') is None
    assert family('US CPI MOM 0.4% EST 0.3%; RETAIL SALES 0.8% EST 0.3%') is None
    assert family('FED\'S WALLER: RATE HIKES NEEDED; FED\'S DALY: WAIT ON RATES') is None


def test_source_clustering_preserves_separate_days_and_sessions():
    text = "FED'S WARSH: FINANCIAL CONDITIONS NOT RESTRICTIVE"
    rows = [source(1, '2026-08-28T14:00:00Z', text), source(2, '2026-08-28T14:01:00Z', text),
            source(3, '2026-08-28T15:00:00Z', text), source(4, '2026-08-29T14:00:00Z', text)]
    groups = clusters(rows)
    assert [len(members) for _, members in groups] == [2, 1, 1]


def test_completed_october_week_is_excluded_at_exact_boundaries():
    assert skipped('2026-10-12T00:00:00Z')
    assert skipped('2026-10-18T23:59:59Z')
    assert not skipped('2026-10-19T00:00:00Z')
    assert not skipped('2026-10-11T23:59:59Z')


def test_weekly_report_uses_utc_monday_buckets():
    from twits_mcp.gold_group_backfill_report import week_of
    assert week_of('2026-08-03T00:00:00Z') == '2026-08-03'
    assert week_of('2026-08-09T23:59:59Z') == '2026-08-03'
    assert week_of('2026-08-10T00:00:00Z') == '2026-08-10'
