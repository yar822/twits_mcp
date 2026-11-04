"""Bounded syntax recovery and ID-authoritative text joining for frozen contracts."""
from copy import deepcopy
from .light_output_recovery_v1 import decode

VERSION = 'light-unattended-recovery-v1.0'


def recover(text, sources, names, contract):
    raw, proof = decode(text)
    expected = {s['source_id']: s['text'] for s in sources}
    if len(expected) != len(sources):
        raise ValueError('Duplicate input IDs')
    candidate = deepcopy(raw)
    echoes = {}
    for row in candidate['results']:
        if not isinstance(row, dict) or type(row.get('source_id')) is not int:
            continue
        sid = row['source_id']
        if sid not in expected:
            continue
        if row.get('text') != expected[sid]:
            echoes[sid] = dict(model_text_present='text' in row, model_text=row.get('text'),
                               action='joined_original_text_by_numeric_id')
        row['text'] = expected[sid]
    local = [{'source_id': f'message:{s["source_id"]}', 'text': s['text']} for s in sources]
    good, errors, extras = contract.partition(candidate, local, names)
    for item in good:
        item['text_echo_recovery'] = echoes.get(item['judgment']['source_id'])
    proof.update(version=VERSION, validator_version=contract.VERSION)
    return dict(valid=good, errors={int(k.split(':')[-1]): v for k, v in errors.items()},
                extras=extras, recovery=proof)
