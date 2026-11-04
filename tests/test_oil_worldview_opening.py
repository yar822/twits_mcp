import sqlite3

import pytest

from twits_mcp import oil_worldview_opening as oil


def test_cached_selection_is_six_months_strictly_before_cutoff(tmp_path):
    db = tmp_path / 'cache.sqlite3'
    with sqlite3.connect(db) as connection:
        connection.execute('CREATE TABLE messages(message_id, message_datetime, message, channel_id)')
        connection.executemany('INSERT INTO messages VALUES(?,?,?,?)', [
            (1, '2026-04-11T23:59:59Z', 'Oil too early', -1001263412188),
            (2, '2026-04-12T00:00:00Z', 'Brent rises', -1001263412188),
            (3, '2026-04-12T00:00:01Z', 'Brent rises', -1001263412188),
            (4, '2026-10-11T23:59:59Z', 'Crude falls', -1001263412188),
            (5, '2026-10-12T00:00:00Z', 'Oil future leak', -1001263412188),
            (6, '2026-10-11T12:00:00Z', 'No direct asset mention', -1001263412188),
            (7, '2026-10-11T12:00:00Z', 'Oil other channel', 999),
        ])
    result = oil.freeze(tmp_path / 'out', db)
    assert result['raw_cached_period_count'] == 4
    assert [r['id'] for r in result['direct_mentions']] == ['2', '3', '4']
    assert len(result['daily_unique_evidence']) == 2
    assert result['daily_unique_evidence'][0]['occurrence_ids'] == ['2', '3']
    assert oil.freeze(tmp_path / 'out', db) == result


def test_evidence_retains_commodity_kinds_and_validates_exact_sources():
    source = {'1': {'text': 'Brent rises as exports stop', 'publication_time': '2026-10-11T12:00:00Z', 'permalink': 'link'}}
    raw = {'drivers': [{'name': 'Supply', 'mechanism': 'Less supply', 'prominence': 'active',
                       'evidence': [{'source_id': '1', 'quote': 'Brent rises as exports stop',
                                     'kind': 'asset_attribution', 'direction': 'positive'}]}]}
    assert oil.validate(raw, source, '2026-10-12T00:00:00Z')['drivers'][0]['evidence'][0]['kind'] == 'asset_attribution'
    raw['drivers'][0]['evidence'][0]['quote'] = 'Brent falls as exports stop'
    with pytest.raises(ValueError, match='quote'):
        oil.validate(raw, source, '2026-10-12T00:00:00Z')


def test_unknown_commodity_evidence_kind_is_not_silently_reinterpreted():
    raw = {'drivers': [{'evidence': [{'kind': 'index_leadership'}]}]}
    with pytest.raises(ValueError, match='kind'):
        oil.validate(raw, {}, '2026-10-12T00:00:00Z')


def test_missing_pattern_prefix_keeps_uncertainty_without_another_paid_call(tmp_path, monkeypatch):
    cutoff = '2026-10-12T00:00:00Z'
    source = {'1': {'text': 'Oil exports stop', 'publication_time': '2026-10-11T12:00:00Z', 'permalink': 'link'}}
    raw = {'asset': oil.ASSET, 'as_of_utc': cutoff, 'summary': 'Supply risk', 'drivers': [{
        'id': 'supply', 'name': 'Supply', 'mechanism': 'Export access', 'prominence': 'active',
        'sensitivity': 'high', 'state': 'uncertain', 'why_now': 'Reported interruption',
        'evidence': [{'source_id': '1', 'quote': 'Oil exports stop', 'kind': 'fundamental_fact', 'direction': 'positive'}],
        'high_positive_patterns': [{'pattern': 'Material exports are interrupted', 'evidence_ids': ['1']}],
        'high_negative_patterns': [], 'high_market_reaction_patterns': [], 'keywords': ['exports'],
    }]}
    calls = []

    def request(*args):
        calls.append(args)
        return {'raw': raw}

    monkeypatch.setattr(oil.base, 'request', request)
    result = oil.assess((str(tmp_path), 'unused-private-key', 'prompt', {}, source, cutoff, oil.ASSET))
    assert len(calls) == 1
    assert result['validation_errors'] == []
    assert result['result']['drivers'][0]['high_positive_patterns'][0]['pattern_basis'] == 'unspecified_requires_source_review'
