"""Validate an explicit full-scope BTC retrospective warmup binding."""
from .weekly_context_v1 import instant

PURPOSE = 'btc_retrospective_warmup'


def validate(value, asset, start, end, worldview_hash, cutoff):
    begin, finish, boundary = map(instant, (start, end, cutoff))
    if begin >= finish:
        raise ValueError('BTC scope start must precede its exclusive end')
    if begin >= boundary:
        if value is not None:
            raise ValueError('Warmup authorization is only for a pre-cutoff start')
        return None
    keys = {'asset', 'start_utc', 'end_exclusive_utc', 'worldview_sha256',
            'risk_accepted', 'purpose', 'authorized_at_utc'}
    if (asset != 'btc' or not isinstance(value, dict) or set(value) != keys
            or value['asset'] != asset or value['purpose'] != PURPOSE
            or value['risk_accepted'] is not True or value['worldview_sha256'] != worldview_hash
            or instant(value['start_utc']) != begin or instant(value['end_exclusive_utc']) != finish):
        raise ValueError('BTC retrospective warmup requires the exact authorized scope and worldview')
    instant(value['authorized_at_utc'])
    return dict(value)
