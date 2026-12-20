import copy
import pytest
from worldview_create.construction_rate_continuation_v1 import prove_rate_rejection


def pair():
    return ({'status': 'failed', 'attempt': {'http_status': 429, 'code': '1302',
        'delivery_status': 'http_response_received', 'timed_out': False, 'raw': None}},
        {'type': 'error', 'error': {'type': 'rate_limit_error', 'code': '1302',
        'message': '[1302][Rate limit reached for requests]'}, 'request_id': 'provider-request'})


def test_complete_rate_rejection_is_reconcilable():
    a, b = pair()
    assert prove_rate_rejection(a, b)['provider_request_id'] == 'provider-request'


@pytest.mark.parametrize('field,value', [('http_status', 200), ('timed_out', True),
    ('delivery_status', 'unknown'), ('delivery_status', 'not_sent'), ('raw', {'partial': 'answer'})])
def test_uncertain_and_other_failures_never_qualify(field, value):
    a, b = pair(); a['attempt'][field] = value
    with pytest.raises(ValueError, match='hold uncertain'):
        prove_rate_rejection(a, b)


def test_account_or_content_error_is_not_rate_recovery():
    a, b = pair(); b['error']['type'] = 'authentication_error'
    with pytest.raises(ValueError): prove_rate_rejection(a, b)
    a, b = pair(); b['error']['code'] = '1301'
    with pytest.raises(ValueError): prove_rate_rejection(a, b)
