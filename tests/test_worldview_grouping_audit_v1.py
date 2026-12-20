import copy
import json

import pytest

from worldview_create import grouping_audit_v1 as audit


def sample():
    return {'families': [{'family_id': 'rate_path', 'label': 'Rate path',
        'topic_ids': ['rates'], 'grouping_reason': 'Shared primary repricing process.'}],
        'candidates': [{'candidate_id': 'rates', 'family_id': 'rate_path',
        'primary_process': 'Expected rates change opportunity cost.', 'trigger_types': ['data', 'guidance'],
        'disposition': 'standalone', 'topic_ids': ['rates'], 'evidence_ids': [1],
        'reaction_evidence': 'material', 'reason': 'Source attributes a sharp reaction; window unknown.'}],
        'shared_episodes': []}


def test_unknown_evidence_and_unqualified_standalone_fail():
    value = sample()
    assert audit.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1}) is value
    for edit in ({'evidence_ids': [2]}, {'evidence_ids': [True]}, {'reaction_evidence': 'indeterminate'},
                 {'disposition': 'gap'}, {'family_id': 'unknown'}):
        changed = copy.deepcopy(value)
        changed['candidates'][0].update(edit)
        with pytest.raises(ValueError):
            audit.validate_audit(changed, {'topics': [{'id': 'rates'}]}, {1})


def test_double_counted_card_family_and_missing_standalone_fail():
    value = sample()
    value['families'].append({**value['families'][0], 'family_id': 'other'})
    with pytest.raises(ValueError, match='exactly one family'):
        audit.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1})
    value = sample()
    value['candidates'][0]['disposition'] = 'subtopic'
    with pytest.raises(ValueError, match='exactly one standalone'):
        audit.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1})


def test_shared_evidence_flags_are_nonbinding_and_require_exact_text():
    previous = sample()
    current = copy.deepcopy(previous)
    current['candidates'][0].update(disposition='gap', topic_ids=[], reaction_evidence='indeterminate')
    rows = [{'source_id': 'channel:1', 'text': 'Original evidence'}]
    report = audit.compare_shared(current, rows, previous, rows)
    assert len(report['eligibility_flags']) == 1
    assert 'previous acceptance is not binding' in report['eligibility_flags'][0]['finding']
    changed = [{'source_id': 'channel:1', 'text': 'Different evidence'}]
    assert not audit.compare_shared(current, rows, previous, changed)['eligibility_flags']


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')


def prepare(run, cutoff):
    write(run / 'protocol.json', {'asset': 'gold', 'cutoff_exclusive_utc': cutoff})
    write(run / 'outputs/draft.json', {'topics': [{'id': 'rates'}]})
    write(run / 'outputs/draft_grouping_audit.json', sample())
    write(run / 'outputs/refined.json', {'topics': [{'id': 'rates'}]})
    write(run / 'outputs/refined_grouping_audit.json', sample())
    write(run / 'inputs/local_sources.json', [{'source_id': 'channel:1', 'text': 'Original evidence'}])
    write(run / 'inputs/evidence_payload.json', {'include': [{'source_id': 1, 'text': 'Original evidence'}]})


def test_future_equal_cutoff_and_cross_asset_continuity_forbidden(tmp_path):
    current, previous = tmp_path / 'current', tmp_path / 'previous'
    prepare(current, '2024-01-01T00:00:00Z')
    for cutoff in ('2024-01-01T00:00:00Z', '2024-02-01T00:00:00Z'):
        prepare(previous, cutoff)
        with pytest.raises(ValueError, match='Future or equal'):
            audit.build_continuity(current, previous)
    prepare(previous, '2023-12-01T00:00:00Z')
    write(previous / 'protocol.json', {'asset': 'oil', 'cutoff_exclusive_utc': '2023-12-01T00:00:00Z'})
    with pytest.raises(ValueError, match='instrument mismatch'):
        audit.build_continuity(current, previous)


def test_continuity_binds_prior_and_current_files_and_finalization(tmp_path):
    current, previous = tmp_path / 'current', tmp_path / 'previous'
    prepare(current, '2024-01-01T00:00:00Z')
    prepare(previous, '2023-12-01T00:00:00Z')
    write(current / 'outputs/consistency_review.json', audit.build_continuity(current, previous))
    assert audit.refinement_context(current)['shared_exact_source_count'] == 1
    with pytest.raises(FileNotFoundError):
        audit.validate_final_review(current)
    write(previous / 'outputs/refined_grouping_audit.json', {'changed': True})
    with pytest.raises(ValueError, match='Changed preceding'):
        audit.refinement_context(current)
