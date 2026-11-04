"""ID-authoritative local text joining; no judgment-value or ID repairs."""
import copy
from . import light_output_recovery_v1 as syntax
from . import light_contract_v27 as contract

VERSION = 'light-seven-field-recovery-v2.0'


def partition(raw, sources, names):
    expected = {int(s['source_id'].split(':')[-1]): s['text'] for s in sources}
    if len(expected) != len(sources):
        raise ValueError('Duplicate input source ID')
    candidate = copy.deepcopy(raw)
    echoes = {}
    if isinstance(candidate, dict) and isinstance(candidate.get('results'), list):
        for row in candidate['results']:
            if not isinstance(row, dict) or type(row.get('source_id')) is not int:
                continue
            sid = row['source_id']
            if sid not in expected:
                continue
            if row.get('text') != expected[sid]:
                echoes[sid] = {'kind': 'original_text_joined_by_numeric_id',
                               'model_text_present': 'text' in row,
                               'model_text': row.get('text'),
                               'note': 'Source text is local canonical data; not a retry criterion.'}
            row['text'] = expected[sid]
    good, errors, extras = contract.partition(candidate, sources, names)
    for item in good:
        item['text_echo_recovery'] = echoes.get(item['judgment']['source_id'])
    return good, errors, extras


def recover(text, sources, names):
    raw, proof = syntax.decode(text)
    good, errors, extras = partition(raw, sources, names)
    proof.update(version=VERSION, text_authority='local_original_by_unique_expected_numeric_id')
    return dict(valid=good, errors=errors, extras=extras, recovery=proof)
