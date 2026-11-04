"""Classify saved response evidence without changing transport or provider policy."""
from dataclasses import dataclass

VERSION = 'light-request-failure-scope-v1.0'


@dataclass(frozen=True)
class Held:
    reason: str
    scope: str = 'request_rejected'


def classify(attempt, metadata):
    code = str(attempt.get('code', ''))
    status = attempt.get('http_status')
    if status == 400 and code == '1301':
        return 'request_rejected'
    if status == 200 and not attempt.get('timed_out') and metadata.get('stop_reason') == 'end_turn':
        return 'completed_output'
    if status in (401,403,429) or attempt.get('transport_exhausted'):
        return 'backend_stop'
    if attempt.get('timed_out') or status == 200:
        return 'uncertain_delivery'
    return 'backend_stop'
