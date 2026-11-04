import pytest
from llm_backend.adapters.zcode import ZCodeCLI
from worldview_create.evidence_selection import transport_recovery_policy,TRANSPORT_RECOVERY


def test_defaults_unchanged_and_extended_policy_explicit():
    assert transport_recovery_policy()=={'max_connect_attempts':3,'retry_only':'proven_pre_send'}
    assert ZCodeCLI().max_transport_failures is None
    policy={'max_connect_attempts':6,'retry_only':'proven_pre_send','max_transport_failures':12}
    assert transport_recovery_policy(policy)==policy
    assert ZCodeCLI(max_connect_attempts=6,max_transport_failures=12).max_connect_attempts==6


@pytest.mark.parametrize('change',[
    {'max_connect_attempts':9}, {'max_connect_attempts':True},
    {'retry_only':'any_failure'}, {'max_transport_failures':0},
    {'max_transport_failures':25}, {'unknown':1},
])
def test_unsafe_or_unbounded_policy_rejected(change):
    with pytest.raises(ValueError):transport_recovery_policy({**TRANSPORT_RECOVERY,**change})


@pytest.mark.parametrize('limit',[True,0,25,'12'])
def test_invalid_shared_failure_limit_rejected(limit):
    with pytest.raises(ValueError):ZCodeCLI(max_transport_failures=limit)
