import copy

from research.llm_benchmarks.worldview_refinement_presend_continuation_v1 import owns_transport_stop


def fixture():
    audit = []
    for i in range(3):
        audit += [{'event': 'rate_slot', 'startedMs': i + 1},
                  {'event': 'transport_cooldown', 'atUtc': '1970-01-01T00:00:01.001Z',
                   'fatal': i == 2, 'pauseMs': 30000},
                  {'event': 'transport_error', 'safePreSend': True}]
    state = {'lastStartMs': 3, 'transportFailures': 3, 'lastRateLimitMs': 1000,
             'blockedUntilMs': 31000, 'fatal': {'atMs': 1000, 'code': 'transport_exhausted', 'status': None}}
    return state, audit


def test_exact_owned_stop_allows_state_to_audit_write_latency():
    state, audit = fixture()
    assert owns_transport_stop(state, audit)
    assert state == fixture()[0]


def test_other_slot_auth_stop_or_unproven_delivery_is_never_owned():
    state, audit = fixture()
    for field, value in [('lastStartMs', 4), ('transportFailures', 4), ('lastRateLimitMs', 999), ('blockedUntilMs', 31001)]:
        changed = {**state, field: value}
        assert not owns_transport_stop(changed, audit)
    changed = copy.deepcopy(state)
    changed['fatal']['code'] = 'authentication_error'
    assert not owns_transport_stop(changed, audit)
    audit[-1]['safePreSend'] = False
    assert not owns_transport_stop(state, audit)
