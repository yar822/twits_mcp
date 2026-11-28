from datetime import timedelta
import json

import pytest

from tests.test_message_filter_pipeline import BASE, CHANNEL, HEADLINE, baseline, msg, upgrade
from twits_mcp import gold_story_archive_index as index
from twits_mcp import message_filter_pipeline_v1 as filters


def test_index_refresh_respects_eligible_originals_and_time_bounds(baseline, tmp_path, monkeypatch):
    db, storage, _ = upgrade(baseline)
    monkeypatch.setattr(index, 'INDEX_PATH', 'search.sqlite3')
    monkeypatch.setattr(index, 'PROFILE_PATH', 'source.json')
    profile = dict(source='marketfeed', channel_id=CHANNEL, archive_path=db.name)
    (tmp_path/'source.json').write_text(json.dumps(profile), encoding='utf8')
    end = BASE + timedelta(days=1)

    initial = index.refresh(tmp_path, profile)
    assert (initial['refresh_mode'], initial['count']) == ('rebuild', 1)
    assert index.refresh(tmp_path, profile)['revision'] == initial['revision']

    def search(start, stop, terms):
        with index.reader(tmp_path, profile, start, stop) as (conn, info):
            return [r for r, _ in index.search(conn, profile['source'], start, stop, terms)]

    matched = search(BASE, end, [['gold', 'bullion'], ['seek safety']])
    assert [r['source_id'] for r in matched] == ['marketfeed:2']
    assert matched[0]['text'] == HEADLINE
    assert search(BASE, BASE + timedelta(minutes=1), [['gold']]) == []
    assert search(BASE, end, [['gold'], ['bitcoin']]) == []

    storage.upsert_messages([msg(4, 'Gold futures margin requirements rise after an exchange decision.', 180)])
    with pytest.raises(ValueError, match='pending'):
        search(BASE, end, [['gold']])
    assert storage.process_duplicate_pending(CHANNEL)['processed_total'] == 1
    with pytest.raises(ValueError, match='needs refresh'):
        search(BASE, end, [['gold']])
    refreshed = index.refresh_if_present(tmp_path, db, CHANNEL)
    assert (refreshed['refresh_mode'], refreshed['count']) == ('append', 2)
    assert refreshed['revision'] != initial['revision']
    assert {r['source_id'] for r in search(BASE, end, [['gold']])} == {'marketfeed:2', 'marketfeed:4'}
    new_filter = tmp_path/'new-filter-build'
    filters.prepare(db, new_filter)
    filters.install(db, new_filter)
    with pytest.raises(ValueError, match='needs refresh'):
        search(BASE, end, [['gold']])
    assert index.refresh_if_present(tmp_path, db, CHANNEL)['refresh_mode'] == 'rebuild'
