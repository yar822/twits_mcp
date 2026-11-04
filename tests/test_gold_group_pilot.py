import copy

import pytest

from twits_mcp import gold_group_pilot as pilot
from twits_mcp import worldview_harness as h
from twits_mcp import worldview_story_grouped as grouped
from twits_mcp import worldview_story_roles_context as previous


def packet():
    sources = {
        '1': {'id': 'marketfeed:1', 'at': '2026-08-28T13:00:00Z', 'text': 'Chair speech preview.'},
        '2': {'id': 'marketfeed:2', 'at': '2026-08-28T14:00:00Z', 'text': 'Conditions are not restrictive.'},
        '3': {'id': 'marketfeed:3', 'at': '2026-08-28T14:01:00Z', 'text': 'Inflation progress insufficient; more work needed.'},
    }
    return pilot.packet_target({'id': 'event:test', 'members': ('2', '3'), 'baseline': ('1',)}, sources, 0)


def test_packet_retains_exact_sources_and_uses_latest_not_first_time():
    t = packet()
    assert t['at'] == '2026-08-28T14:01:00Z'
    assert t['quote_sources'][0]['at'] == '2026-08-28T14:00:00Z'
    assert t['quote_spans'] == [m['text'] for m in t['event_packet']['members']]
    assert t['event_packet']['baseline'][0]['text'] not in t['text']


@pytest.mark.parametrize('issue', ['future', 'late_baseline', 'duplicate', 'cross_day', 'synthesized'])
def test_packet_rejects_leakage_and_unfaithful_members(issue):
    t = packet(); p = t['event_packet']
    if issue == 'future': t['at'] = p['members'][0]['at']
    elif issue == 'late_baseline': p['baseline'][0]['at'] = p['members'][0]['at']
    elif issue == 'duplicate': p['baseline'][0]['id'] = p['members'][0]['id']
    elif issue == 'cross_day': p['members'][0]['at'] = '2026-08-27T14:00:00Z'
    elif issue == 'synthesized': t['text'] += ' Surprise hike confirmed.'
    with pytest.raises(ValueError): grouped.validate_packet(t)


def test_scope_guard_matches_actual_auction_not_calendar_or_yield_tick():
    from test_gold_story_judge import simple_fixture
    _, payload, row = simple_fixture()
    target = payload['targets'][0]
    target['text'] = 'US 20 YR BOND AUCTION\nHIGH YIELD 5.42% (TAIL OF 2 BPS)\nBID-TO-COVER 2.57'
    grouped.enrich_target(target)
    row.update(s='L', er='T', sc='treasury_yields', a=[], e=0)
    good, errors = grouped.decode('judge', {'r': [row]}, payload)
    assert not good and 'sc=treasury_funding' in errors[0]
    row['sc'] = 'treasury_funding'
    good, errors = grouped.decode('judge', {'r': [row]}, payload)
    assert not errors and good[0]['state_scope'] == 'treasury_funding'
    for text in ('Upcoming US 20 YR BOND AUCTION tomorrow', 'US 10-YEAR YIELD RISES TO 5%',
                 'COMPANY BOND AUCTION\nHIGH YIELD 5.42%\nBID-TO-COVER 2.57'):
        assert not grouped.is_treasury_auction(text)


def test_group_decode_attributes_quote_and_does_not_backdate_high():
    from test_gold_story_judge import simple_fixture
    _, payload, row = simple_fixture()
    payload['targets'] = [packet()]; row.update(er='D', sc='fed_policy', e=1)
    good, errors = grouped.decode('judge', {'r': [row]}, payload)
    assert not errors
    result = good[0]
    assert result['judgment_unit'] == 'event_group'
    assert result['evidence_source']['id'] == 'marketfeed:3'
    assert result['classification_context_cutoff_utc'] != result['earliest_publication_time_utc']
    assert result['first_high_available_at_utc'] is None  # No earlier checkpoint has been judged.
    invalid = copy.deepcopy(payload); invalid['targets'][0]['quote_sources'][1]['id'] = 'marketfeed:999'
    assert not grouped.decode('judge', {'r': [row]}, invalid)[0]


def test_group_mode_leaves_nonjudge_and_prior_protocol_unchanged():
    assert h.protocol_for({'wire_protocol': 'story-v2-grouped'}) is grouped
    for stage in ('selection', 'dedup'):
        assert grouped.prompt(stage, 'GC1!', '') == previous.prompt(stage, 'GC1!', '')
    assert grouped.decode is not previous.decode
    assert 'AUCTION SCOPE AND DIRECTION' in grouped.prompt('judge', 'GC1!', '')


def test_semantic_review_only_selects_failed_strength_and_cannot_repeat(tmp_path, monkeypatch):
    from twits_mcp import gold_group_review as review
    monkeypatch.setattr(review, 'guards', lambda root: None)
    targets = [{'i': i, 'at': '2026-08-28T14:00:00Z', 'text': 'Source', 'cached_source_context': []} for i in (0, 1)]
    h.save(tmp_path / 'inputs.json', {'data': {'criteria': {'judge': 'criteria'}, 'wire_protocol': 'story-v2-grouped'},
           'payload': {'targets': targets}, 'source_ids': {0: 'marketfeed:1', 1: 'marketfeed:2'},
           'prior_ids': {0: {}, 1: {}}})
    h.rows(tmp_path / 'refined_forward/judgments.jsonl', [{'id': 'marketfeed:1', 'strength': 'low'}, {'id': 'marketfeed:2', 'strength': 'high'}])
    h.rows(tmp_path / 'refined_reverse/judgments.jsonl', [{'id': 'marketfeed:1', 'strength': 'low'}, {'id': 'marketfeed:2', 'strength': 'medium'}])
    review.prepare(tmp_path)
    prepared = h.load(tmp_path / 'semantic_review/inputs.json')
    assert prepared['source_ids'] == {'1': 'marketfeed:2'}
    assert len(prepared['payload']['targets']) == 1
    with pytest.raises(ValueError, match='Only one'):
        review.prepare(tmp_path)


def test_semantic_review_cannot_add_third_attempt_after_schema_review(tmp_path, monkeypatch):
    from twits_mcp import gold_group_review as review
    monkeypatch.setattr(review, 'guards', lambda root: None)
    h.save(tmp_path / 'refined_forward/batches/task/review.json', {})
    with pytest.raises(ValueError, match='already consumed'):
        review.prepare(tmp_path)


def test_comparison_facts_require_exact_source_citation():
    from twits_mcp.gold_group_review import comparison_claim
    target = packet()
    cited = comparison_claim(target, 'marketfeed:2', 'Conditions are not restrictive.', 'Condition assessment')
    assert cited['source_id'] == 'marketfeed:2'
    with pytest.raises(ValueError, match='exact cached'):
        comparison_claim(target, 'marketfeed:2', 'Rates will rise.', 'Invented promise')


def test_paired_summary_rejects_missing_units():
    from twits_mcp.gold_group_report import paired_summary
    with pytest.raises(ValueError, match='identical'):
        paired_summary({'a': {'strength': 'high'}}, {})
