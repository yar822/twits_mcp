import json

import pytest

from worldview_judge.btc_weekly_context_v1_1 import bounds, build_prefixes, week_start
from twits_mcp.message_matching_v2 import compile_rules, hits
from twits_mcp.search_normalization import manifest, normalize_text


def test_istanbul_decision_and_calendar_month_boundaries():
    begin, recent, decision = bounds('2024-08-19')
    assert begin.isoformat() == '2024-05-18T21:00:00+00:00'
    assert recent.isoformat() == '2024-08-11T21:00:00+00:00'
    assert decision.isoformat() == '2024-08-18T21:00:00+00:00'
    assert week_start('2024-08-18T20:59:59Z') == '2024-08-19'
    assert week_start('2024-08-18T21:00:00Z') == '2024-08-26'


def test_weekly_prefix_excludes_future_and_recent_observations(tmp_path):
    descriptor = dict(scope=dict(start_utc='2023-01-01T00:00:00Z', end_exclusive_utc='2025-01-01T00:00:00Z'))
    observations = [dict(source_id=str(i), decision='include', publication_time=at, reason=reason)
                    for i, at, reason in [(1, '2024-05-18T20:59:59Z', 'too old'),
                                          (2, '2024-07-02T00:00:00Z', 'historic fact'),
                                          (3, '2024-08-11T21:00:00Z', 'recent fact'),
                                          (4, '2024-08-19T00:00:00Z', 'future fact')]]
    result = build_prefixes(tmp_path, 'frozen reference', [dict(source_id=10)],
                            {10: '2024-08-12T00:00:00Z'}, '2024-07-01T00:00:00Z', descriptor, observations)
    week = result['weeks']['2024-08-19']
    text = (tmp_path / week['prefix']).read_text(encoding='utf-8')
    assert week['observation_count'] == 1 and 'historic fact' in text
    assert '"date":"2024-07-02"' in text
    assert 'worldview_cutoff_exclusive_utc' in text
    assert all(value not in text for value in ('too old', 'recent fact', 'future fact'))
    descriptor['observed_through_exclusive_utc'] = '2024-08-01T00:00:00Z'
    with pytest.raises(ValueError, match='coverage'):
        build_prefixes(tmp_path/'incomplete', 'ref', [dict(source_id=10)],
                       {10: '2024-08-12T00:00:00Z'}, '2024-07-01T00:00:00Z', descriptor, observations)


def test_literals_use_v3_while_regex_reads_original():
    identity = manifest()['normalizer_id']
    typed = dict(kind='regex', pattern=r'\bBTC\b', field='original')
    compiled = compile_rules([dict(id='approval', keyword_rules=[[['approval'], [typed]]])], normalizer_id=identity)
    original = 'BTC ETF approvals'
    record = dict(text=original, normalized_text=normalize_text(original, normalizer_id=identity), normalizer_id=identity)
    assert record['normalized_text'] != original
    assert hits(record, compiled) == ['approval']
    assert hits(dict(record, text='Ether ETF approvals'), compiled) == []
    with pytest.raises(ValueError, match='identity mismatch'):
        hits(dict(record, normalizer_id='different'), compiled)
    with pytest.raises(ValueError, match='normalized text'):
        hits(dict(record, normalized_text=None), compiled)


def test_btc_prompt_preserves_asset_and_stage_distinctions():
    from pathlib import Path
    text = Path('config/worldview_judging/btc_judge_v1_0.txt').read_text(encoding='utf-8')
    assert 'Gold' not in text
    assert 'Bitcoin Cash' in text and 'realized flows' in text and 'creditor distributions' in text
    assert 'ordinary\n  High/Medium/Low criteria' in text
    bundle = json.loads(Path('config/worldview_judging/btc_judge_v1_0.json').read_bytes())
    assert bundle['ordered_fields'] == ['source_id', 'text', 'topics', 'reason', 'direction', 'kind', 'strength']
