import copy
import json
from pathlib import Path

import pytest
from twits_mcp.search_normalization import manifest
from worldview_create import event_vocabulary_v1 as vocab
from worldview_create import construction_v27 as runner

CATALOGUE = Path('config/worldview_construction/shared_event_vocabulary_v1.json')


@pytest.fixture
def catalogue():
    return json.loads(CATALOGUE.read_text(encoding='utf-8'))


def evidence(text='BOJ RATE DECISION ACTUAL 0.5%'):
    return {'include': [{'source_id': 1, 'text': text}], 'uncertain': []}


def test_all_catalogue_scope_controls(catalogue):
    rows = vocab.controls(catalogue, normalizer_id=manifest()['normalizer_id'])
    assert rows and all(row['passed'] for row in rows), [r for r in rows if not r['passed']]


def test_background_selects_pack_without_any_draft_topic(catalogue):
    source = evidence()
    original = copy.deepcopy(source)
    draft = {'result': {'topics': []}}
    out = vocab.recommend(catalogue, source, draft, normalizer_id=manifest()['normalizer_id'])
    packs = {p['id']: p for p in out['recommended_packs']}
    assert packs['central_bank_policy']['background_evidence_ids'] == [1]
    assert packs['central_bank_policy']['draft_topic_hints'] == []
    assert 'trade_policy' in {e['id'] for e in out['catalogue_index']}
    assert 'trade_policy' not in packs
    assert draft == {'result': {'topics': []}} and source == original


def test_draft_hints_are_not_reported_as_source_support(catalogue):
    draft = {'topics': [{'id': 'trade', 'name': 'US tariff policy', 'mechanism': ''}]}
    out = vocab.recommend(catalogue, evidence('A quiet day.'), draft,
                          normalizer_id=manifest()['normalizer_id'])
    pack = next(p for p in out['recommended_packs'] if p['id'] == 'trade_policy')
    assert pack['background_evidence_ids'] == [] and pack['draft_topic_hints'] == ['trade']


def test_duplicate_ids_and_unsupported_regex_fail(catalogue):
    data = evidence(); data['uncertain'] = copy.deepcopy(data['include'])
    with pytest.raises(ValueError, match='Unique numeric'):
        vocab.recommend(catalogue, data, {}, normalizer_id=manifest()['normalizer_id'])
    catalogue['entries'][0]['keyword_rules'] = [[[
        {'kind': 'regex', 'pattern': '.*', 'field': 'original'}]]]
    with pytest.raises(ValueError):
        vocab.validate(catalogue)


def test_frozen_harness_input_context_and_tamper(catalogue, tmp_path):
    inputs = tmp_path/'inputs'; inputs.mkdir()
    runner.save(inputs/'event_vocabulary.json', catalogue)
    runner.save(inputs/'evidence_payload.json', evidence())
    runner.save(inputs/'normalization_manifest.json', manifest())
    runner.save(tmp_path/'protocol.json', {'event_vocabulary': {
        'sha256': runner.sha(inputs/'event_vocabulary.json')}})
    context = runner.vocabulary_for(tmp_path, {'topics': []})
    audit = runner.load(tmp_path/'outputs/refinement_vocabulary_recommendations.json')
    assert audit['evidence_payload_sha256'] and audit['draft_sha256']
    assert set(context) == {'catalogue_index', 'recommended_packs', 'instructions'}
    assert 'normalizer_id' not in context and 'catalogue_sha256' not in context
    assert context['recommended_packs'][0]['background_evidence_ids'] == [1]
    catalogue['purpose'] = 'tampered'
    runner.save(inputs/'event_vocabulary.json', catalogue)
    with pytest.raises(ValueError, match='Frozen event vocabulary mismatch'):
        runner.vocabulary_for(tmp_path, {})


def test_frozen_runtime_dependency_closure_contains_catalogue_logic():
    closure = runner.dependencies(Path.cwd(), ['worldview_create/construction_v27.py',
                                               'worldview_create/universal_inputs_v7.py'])
    assert 'worldview_create/event_vocabulary_v1.py' in closure
    assert 'src/twits_mcp/message_matching_v2.py' in closure
