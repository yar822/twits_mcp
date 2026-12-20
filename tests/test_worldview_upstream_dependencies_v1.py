import copy
import pytest
from worldview_create.upstream_dependencies_v1 import project, validate_projection, dependency_hits
from research.llm_benchmarks.worldview_retrieval_v2 import matches


def fixture():
    base = {'summary': 'ETF mechanism', 'coverage_gaps': [], 'topics': [{
        'id': 'flows', 'name': 'ETF flows', 'mechanism': 'Flows can affect price. Reaction strength: two-sided.',
        'keyword_rules': [[['BTC'], ['ETF']]], 'observed_strength': [{'reported_response': 'Prior BTC rise.'}]}]}
    dep = {'dependency_id': 'policy-flow', 'parent_topic_id': 'flows', 'name': 'Policy backdrop',
           'event_class': 'Central authority guidance', 'support_type': 'association',
           'reported_intermediate': 'Outflows accompanied tighter guidance.',
           'conditional_transmission': 'Guidance may affect allocations and conditional price pressure.',
           'inferred_links_and_unknowns': 'Causality and target-price response unestablished.',
           'target_price_response_status': 'not_reported', 'evidence_ids': [7],
           'scope_terms': ['Authority A'], 'retrieval_rules': [[['Authority A'], ['rate decision', 'guidance']]]}
    accounting = [{'factor': 'Policy backdrop', 'disposition': 'dependency', 'topic_ids': ['flows'],
                   'dependency_ids': ['policy-flow'], 'reason': 'Reported intermediate association.', 'evidence_ids': [7]}]
    return base, [dep], accounting


def test_upstream_headline_reaches_parent_without_target_or_vehicle_words():
    base, deps, account = fixture(); original = copy.deepcopy(base)
    view, log = project(base, deps, account, {7})
    assert matches('Authority A rate decision', view['topics'][0]['keyword_rules'])
    assert not matches('Authority B rate decision', view['topics'][0]['keyword_rules'])
    assert not matches('rate decision', view['topics'][0]['keyword_rules'])
    assert matches('BTC ETF rises', view['topics'][0]['keyword_rules'])
    assert dependency_hits('Authority A guidance', deps)[0]['parent_topic_id'] == 'flows'
    assert base == original and len(view['topics']) == 1
    assert view['topics'][0]['observed_strength'] == base['topics'][0]['observed_strength']
    assert not log['reaction_observations_changed'] and not log['grade_assigned']


def test_name_mechanism_projection_preserves_status_and_qualifications():
    base, deps, account = fixture(); view, _ = project(base, deps, account, {7})
    text = view['topics'][0]['mechanism']
    assert 'association' in text and 'Target price response: not reported' in text
    assert "parent's reaction strength does not calibrate" in text
    assert text.index('Qualified upstream context') < text.index('Reaction strength:')
    damaged = copy.deepcopy(view); damaged['topics'][0]['mechanism'] = base['topics'][0]['mechanism']
    with pytest.raises(ValueError, match='qualification lost'):
        validate_projection(damaged, deps, account, {7})


@pytest.mark.parametrize('bad', ['parent', 'source', 'unscoped_branch', 'response', 'accounting'])
def test_unknown_or_unbound_dependencies_fail_closed(bad):
    base, deps, account = fixture()
    if bad == 'parent': deps[0]['parent_topic_id'] = 'missing'
    elif bad == 'source': deps[0]['evidence_ids'] = [99]
    elif bad == 'unscoped_branch': deps[0]['retrieval_rules'].append([['rate decision']])
    elif bad == 'response': deps[0]['target_price_response_status'] = 'same as parent +5%'
    else: account = []
    with pytest.raises(ValueError): project(base, deps, account, {7})


def test_lost_retrieval_branch_is_detected_and_empty_dependencies_do_not_force_topics():
    base, deps, account = fixture(); view, _ = project(base, deps, account, {7})
    view['topics'][0]['keyword_rules'] = base['topics'][0]['keyword_rules']
    with pytest.raises(ValueError, match='retrieval branch lost'):
        validate_projection(view, deps, account, {7})
    plain, log = project(base, [], [], {7})
    assert plain == base and log['dependencies'] == 0
