import copy

import pytest

from worldview_create import grouping_audit_v1 as contract
from worldview_create.grouping_recovery_v1 import normalize
from test_worldview_grouping_audit_v1 import sample


def test_observed_private_variants_preserve_decisions_and_originals():
    original = sample()
    original['candidates'][0]['trigger_types'] = 'Data; guidance'
    orphan = {'evidence_ids': [1], 'topic_ids': [], 'attribution_limit': 'Omitted-candidate overlap.'}
    original['shared_episodes'].append(orphan)
    before = copy.deepcopy(original)
    value, log = normalize(original)
    contract.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1})
    assert original == before
    assert value['candidates'][0]['trigger_types'] == ['Data; guidance']
    assert value['candidates'][0]['disposition'] == 'standalone'
    assert log['repairs'][1]['original'] == orphan
    assert normalize(value)[1]['repairs'] == []


def test_unknown_evidence_is_never_repaired_into_eligibility():
    original = sample()
    original['candidates'][0]['evidence_ids'] = [999]
    value, _ = normalize(original)
    with pytest.raises(ValueError, match='evidence'):
        contract.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1})


def test_recovery_does_not_invent_card_associations():
    original = sample()
    original['candidates'][0].update(disposition='gap', topic_ids=[])
    value, _ = normalize(original)
    with pytest.raises(ValueError, match='standalone'):
        contract.validate_audit(value, {'topics': [{'id': 'rates'}]}, {1})
