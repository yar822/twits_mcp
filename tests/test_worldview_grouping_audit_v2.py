import copy

import pytest

from worldview_create import grouping_audit_v1 as previous
from worldview_create import grouping_audit_v2 as current
from test_worldview_grouping_audit_v1 import sample
from test_worldview_grouping_audit_v1 import prepare, write


def value():
    result = sample()
    result['candidates'][0].update(mechanism_support='supported',
        attribution_clarity='clear', magnitude_status='qualitative', contrary_evidence_ids=[])
    return result


def test_attributed_unmeasured_supported_but_old_contract_stays_strict():
    audit = value()
    audit['candidates'][0].update(reaction_evidence='attributed_unmeasured', magnitude_status='unreported')
    assert current.validate_audit(audit, {'topics': [{'id': 'rates'}]}, {1}) is audit
    legacy = sample()
    legacy['candidates'][0]['reaction_evidence'] = 'attributed_unmeasured'
    with pytest.raises(ValueError):
        previous.validate_audit(legacy, {'topics': [{'id': 'rates'}]}, {1})


@pytest.mark.parametrize('edit', [
    {'attribution_clarity': 'none'}, {'attribution_clarity': 'unclear'},
    {'mechanism_support': 'unclear'}, {'contrary_evidence_ids': [2]},
    {'reaction_evidence': 'material', 'magnitude_status': 'unreported'},
    {'reaction_evidence': 'attributed_unmeasured', 'magnitude_status': 'quantified'},
])
def test_missing_support_cannot_be_repaired_by_unknown_size_label(edit):
    audit = value()
    audit['candidates'][0].update(edit)
    with pytest.raises(ValueError):
        current.validate_audit(audit, {'topics': [{'id': 'rates'}]}, {1})


def test_gap_missing_size_flag_is_nonbinding_and_no_response_is_not_promoted():
    audit = value()
    audit['candidates'][0].update(disposition='gap', topic_ids=[],
        reaction_evidence='indeterminate', magnitude_status='unreported')
    audit['families'][0]['topic_ids'] = []
    report = current.eligibility_review(audit, {'topics': []}, {1})
    assert len(report['omission_flags']) == 1
    assert 'No required disposition' in report['omission_flags'][0]['finding']
    original = copy.deepcopy(audit)
    audit['candidates'][0]['attribution_clarity'] = 'none'
    assert not current.eligibility_review(audit, {'topics': []}, {1})['omission_flags']
    assert original['candidates'][0]['disposition'] == 'gap'


def test_final_gate_binds_eligibility_review_and_rejects_unreviewed_flags(tmp_path):
    run = tmp_path / 'run'
    prepare(run, '2023-07-01T00:00:00Z')
    audit = value()
    write(run / 'outputs/draft_grouping_audit.json', audit)
    write(run / 'outputs/refined_grouping_audit.json', audit)
    write(run / 'outputs/consistency_review.json', current.build_continuity(run))
    review = current.eligibility_review(audit, {'topics': [{'id': 'rates'}]}, {1})
    write(run / 'outputs/refine_eligibility_review.json', review)
    seal = {'decision': 'accept', 'blocking_issues': [], 'reviewed_omission_flag_ids': [],
        **{field: current.sha(run / 'outputs' / path) for field, path in [
            ('worldview_sha256', 'refined.json'), ('audit_sha256', 'refined_grouping_audit.json'),
            ('continuity_sha256', 'consistency_review.json'),
            ('eligibility_review_sha256', 'refine_eligibility_review.json')]}}
    write(run / 'outputs/final_grouping_review.json', seal)
    assert current.validate_final_review(run) == seal
    seal['reviewed_omission_flag_ids'] = ['unreviewed_or_invented']
    write(run / 'outputs/final_grouping_review.json', seal)
    with pytest.raises(ValueError, match='Unreviewed omission'):
        current.validate_final_review(run)
    write(run / 'outputs/final_grouping_review.json', {**seal, 'reviewed_omission_flag_ids': []})
    write(run / 'outputs/refine_eligibility_review.json', {**review, 'instructions': 'Changed'})
    with pytest.raises(ValueError, match='Changed eligibility'):
        current.validate_final_review(run)
