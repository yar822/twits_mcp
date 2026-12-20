import copy
import json
from pathlib import Path
import pytest
from worldview_create.compression_review_v1 import validate


def fixture():
    draft = {'topics': [{'id': 'a'}, {'id': 'b'}]}
    final = {'topics': [{'id': 'c'}]}
    review = {
        'draft_accounting': [{'draft_topic_id': x, 'final_topic_ids': ['c'],
                              'disposition': 'subtopic', 'reason': 'Same transmission.'} for x in ('a', 'b')],
        'compact_alternative': [{'member_draft_topic_ids': ['a', 'b'], 'proposed_name': 'Combined',
                                 'tradeoff': 'Preserve trigger differences as subtopics.'}],
        'alternative_decision': 'Accept the compact representation.',
        'retained_splits': [{'topic_id': 'c', 'nearest_topic_id': None, 'distinct_transmission': 'Demand.',
                             'opposing_or_reversal_difference': 'Supply offsets.',
                             'lost_interpretation_if_merged': 'Only remaining process.', 'evidence_ids': [1]}],
        'dependencies': [],
        'benchmark_review': [{'topic_id': 'c', 'response_scope': 'main_target',
                              'main_card_justification': 'Attributed target response.'}]}
    return review, draft, final


def test_complete_compression_passes_and_does_not_change_inputs():
    args = fixture(); original = copy.deepcopy(args)
    assert validate(*args, {1})['final_topics'] == 1
    assert args == original


@pytest.mark.parametrize('kind', ['missing_draft', 'invented_evidence', 'missing_split', 'bad_neighbor', 'missing_benchmark'])
def test_incomplete_or_unbound_review_fails(kind):
    r, d, f = fixture()
    if kind == 'missing_draft': r['draft_accounting'].pop()
    elif kind == 'invented_evidence': r['retained_splits'][0]['evidence_ids'] = [999]
    elif kind == 'missing_split': r['retained_splits'] = []
    elif kind == 'bad_neighbor': r['retained_splits'][0]['nearest_topic_id'] = 'c'
    else: r['benchmark_review'] = []
    with pytest.raises(ValueError): validate(r, d, f, {1})


def test_retaining_two_distinct_topics_is_allowed_without_count_quota():
    r, d, _ = fixture(); f = copy.deepcopy(d)
    for row in r['draft_accounting']:
        row.update(final_topic_ids=[row['draft_topic_id']], disposition='standalone')
    base = r['retained_splits'][0]
    r['retained_splits'] = [{**base, 'topic_id': x, 'nearest_topic_id': y} for x, y in [('a', 'b'), ('b', 'a')]]
    r['benchmark_review'] = [{**r['benchmark_review'][0], 'topic_id': x} for x in ('a', 'b')]
    result = validate(r, d, f, {1})
    assert result['final_topics'] == 2 and not result['topic_count_quota']


def test_bundle_and_envelope_require_the_review():
    root = Path(__file__).resolve().parents[1] / 'config/worldview_construction'
    contract = json.loads((root / 'universal_worldview_contract_v3.json').read_text())
    assert set(contract['refinement_envelope']) == {'worldview', 'construction_audit', 'changes', 'compression_review'}
    import hashlib
    bundle = json.loads((root / 'universal_worldview_v3.json').read_text())
    for entry in bundle['prompts'].values():
        assert hashlib.sha256((root / entry['path']).read_bytes()).hexdigest() == entry['sha256']
