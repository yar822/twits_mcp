import copy
from pathlib import Path

import pytest

from twits_mcp.topic_router_benchmark import digest
from twits_mcp.worldview_builder import load, save
from twits_mcp.worldview_opposites import validate_links, apply_revision


SPEC = Path('config/worldview_construction/gold_opposite_patterns_v2.json')


def fixture_story():
    s = copy.deepcopy(load(SPEC)['stories']['us_rates_treasury_yields'])
    s.update(id='us_rates_treasury_yields', name='US rates and Treasury yields',
             mechanic_ids=['yield_opportunity_cost', 'usd_pricing_funding'])
    evidence = {i for f in ('high_positive_patterns', 'high_negative_patterns') for p in s[f] for i in p['evidence_ids']}
    return s, set(s['mechanic_ids']), evidence


def test_all_seven_pairs_are_conditional_and_evidence_grounded():
    spec = load(SPEC)
    count = 0
    ids = set()
    for story in spec['stories'].values():
        s = copy.deepcopy(story)
        ps = [p for f in ('high_positive_patterns', 'high_negative_patterns') for p in s[f]]
        s['mechanic_ids'] = list({p['mechanic_id'] for p in ps})
        evidence = {i for p in ps for i in p['evidence_ids']}
        assert validate_links(s, set(s['mechanic_ids']), evidence)
        assert all(p['pattern_id'] not in ids for p in ps)
        ids.update(p['pattern_id'] for p in ps)
        count += len(s['opposite_pattern_links'])
    assert count == 7 and len(ids) == 14


@pytest.mark.parametrize('change', ['dangling', 'same_direction', 'different_mechanic', 'equal_size', 'numeric_return', 'missing_conditions', 'circular_inference'])
def test_rejects_invalid_inversion_claims(change):
    s, mechanics, evidence = fixture_story()
    pos, neg, pair = s['high_positive_patterns'][0], s['high_negative_patterns'][0], s['opposite_pattern_links'][0]
    if change == 'dangling':
        pair['negative_pattern_id'] = 'missing'
    elif change == 'same_direction':
        neg['direction'] = 'positive'
    elif change == 'different_mechanic':
        neg['mechanic_id'] = 'usd_pricing_funding'
    elif change == 'equal_size':
        pair['magnitude_symmetry'] = 'equal_and_opposite'
    elif change == 'numeric_return':
        pair['expected_return_percent'] = -3.6
    elif change == 'missing_conditions':
        pair['conditions'] = []
    elif change == 'circular_inference':
        pos.update(basis='inferred_opposite', inferred_from_pattern_id=neg['pattern_id'])
        neg.update(basis='inferred_opposite', inferred_from_pattern_id=pos['pattern_id'])
    with pytest.raises(ValueError):
        validate_links(s, mechanics, evidence)


def test_revision_preserves_examples_and_retrieval_and_backs_up(tmp_path):
    story, mechanics, evidence = fixture_story()
    old_story = {'id': story['id'], 'name': story['name'], 'mechanic_ids': story['mechanic_ids'],
                 'retrieval': {'keep': True}, 'historical_reactions': [{'headline_id': 'unchanged'}],
                 'counterexamples': [{'reported_move': None}], 'influence_guidance': {'expected_return_percent': None}}
    before = {'schema_version': 'story-worldview-v2', 'available_at_utc': '2026-10-22T00:00:00Z',
              'source_cutoff_exclusive_utc': '2026-10-12T00:00:00Z',
              'evidence': {i: {} for i in evidence}, 'result': {'stories': [old_story],
              'mechanics': [{'id': i} for i in mechanics]}}
    root = tmp_path / 'artifact'
    root.mkdir()
    save(root / 'worldview.json', before)
    save(root / 'topic_cards.json', {'worldview_hash': digest(before), 'topics': [{'id': story['id'], 'retrieval': {'keep': True}}]})
    save(root / 'summary.json', {})
    (root / 'report.md').write_text('Before\n', encoding='utf8')
    (root / 'retrieval_preview.json').write_bytes(b'unchanged')
    spec = load(SPEC)
    spec['source_worldview_hash'] = digest(before)
    spec['stories'] = {story['id']: spec['stories'][story['id']]}
    path = tmp_path / 'opposites.json'
    save(path, spec)
    result = apply_revision(root, path)
    after = load(root / 'worldview.json')
    assert result['pattern_pairs'] == 1
    assert after['result']['stories'][0]['historical_reactions'] == old_story['historical_reactions']
    assert after['result']['stories'][0]['counterexamples'] == old_story['counterexamples']
    assert after['result']['stories'][0]['retrieval'] == old_story['retrieval']
    assert after['source_cutoff_exclusive_utc'] == before['source_cutoff_exclusive_utc']
    assert load(root / 'topic_cards.json')['worldview_hash'] == digest(after)
    assert load(next((root / 'history').glob('*/worldview.json'))) == before
    assert (root / 'retrieval_preview.json').read_bytes() == b'unchanged'
    with pytest.raises(ValueError, match='already added'):
        apply_revision(root, path)
