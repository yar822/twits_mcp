import copy
import hashlib
import json

import pytest

from twits_mcp.worldview_builder import load, save
from twits_mcp.topic_router_benchmark import digest
from twits_mcp.worldview_influence import enrich, validate_example


START = '2026-04-12T00:00:00Z'
END = '2026-10-12T00:00:00Z'


def example():
    return {'observation_id': 'one', 'headline_id': 'marketfeed:1', 'context_headline_ids': [],
            'direction': 'positive', 'attribution': 'explicit_reported_link',
            'reported_move': {'value': 1.3, 'unit': 'percent', 'period': 'session_settlement',
                              'source_phrase': 'Gold settled 1.3% higher', 'event_window_return': False},
            'lesson': 'Conditional rate surprise.', 'limitation': 'No isolated event return.'}


def source():
    return {'id': 'marketfeed:1', 'channel': 'marketfeed', 'publication_time': '2026-07-14T22:28:14Z',
            'text': 'Gold settled 1.3% higher as inflation eased.', 'permalink': 'https://t.me/marketfeed/1'}


def test_rejects_wrong_magnitude_sign_and_future_sources():
    sources = {'marketfeed:1': source()}
    validate_example(example(), sources, START, END)
    bad = example()
    bad['reported_move']['value'] = 3.6
    with pytest.raises(ValueError, match='Numerical'):
        validate_example(bad, sources, START, END)
    bad = example()
    bad['direction'] = 'negative'
    with pytest.raises(ValueError, match='sign'):
        validate_example(bad, sources, START, END)
    future = copy.deepcopy(sources)
    future['marketfeed:1']['publication_time'] = END
    with pytest.raises(ValueError, match='out-of-window'):
        validate_example(example(), future, START, END)


def test_enrichment_backs_up_previous_artifact_and_preserves_retrieval(tmp_path):
    root, cache = tmp_path / 'artifact', tmp_path / 'cache'
    root.mkdir()
    cache.mkdir()
    original = {'schema_version': 'story-worldview-v2', 'source_cutoff_exclusive_utc': END,
                'available_at_utc': '2026-10-22T00:00:00Z', 'evidence': {},
                'result': {'stories': [{'id': 'rates', 'name': 'Rates', 'retrieval': {'any_of': ['keep']}}]}}
    save(root / 'worldview.json', original)
    cards = {'worldview_hash': digest(original), 'topics': [{'id': 'rates', 'retrieval': {'any_of': ['keep']}}]}
    save(root / 'topic_cards.json', cards)
    save(root / 'summary.json', {})
    (root / 'report.md').write_text('Original report\n', encoding='utf8')
    preview = b'unchanged preview'
    (root / 'retrieval_preview.json').write_bytes(preview)
    audit = cache / 'candidate_audit.jsonl'
    audit.write_text(json.dumps(source()) + '\n', encoding='utf8')
    save(cache / 'preparation_summary.json', {'candidate_audit_sha256': hashlib.sha256(audit.read_bytes()).hexdigest()})
    save(cache / 'recipe.json', {'start_utc': START, 'cutoff_exclusive_utc': END})
    guide = {'potential_power': 'high_conditional', 'guideline': 'Only with new surprise.',
             'expected_return_percent': None, 'confidence': {'mechanism': 'medium', 'relative_power': 'medium',
             'isolated_magnitude': 'low', 'reason': 'Joint causes.'},
             'high_power_conditions': ['Surprise'], 'reduce_power_when': ['Already expected']}
    spec = tmp_path / 'influence.json'
    save(spec, {'version': 'test', 'policy': ['No price confirmation gate.'], 'stories': {'rates': {
        'influence_guidance': guide, 'historical_reactions': [example()], 'counterexamples': [example()]}}})
    enrich(root, cache, spec)
    after = load(root / 'worldview.json')
    assert after['influence_enrichment']['previous_worldview_hash'] == digest(original)
    assert after['influence_enrichment']['unique_observations'] == 1
    assert after['result']['stories'][0]['retrieval'] == original['result']['stories'][0]['retrieval']
    assert load(root / 'topic_cards.json')['worldview_hash'] == digest(after)
    assert (root / 'retrieval_preview.json').read_bytes() == preview
    backups = list((root / 'history').glob('before_influence_*/worldview.json'))
    assert len(backups) == 1 and load(backups[0]) == original
    assert after['result']['stories'][0]['historical_reactions'][0]['event_time_utc'] is None
    with pytest.raises(ValueError, match='Already enriched'):
        enrich(root, cache, spec)
