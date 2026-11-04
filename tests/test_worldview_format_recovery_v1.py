import json
import pytest
from research.llm_benchmarks.worldview_format_recovery_v1 import recover, FormatRecoveryRejected


GOOD = {'topics': [{'keyword_rules': [[['actor'], ['action']]], 'evidence_ids': [1]}]}
TEXT = json.dumps(GOOD, separators=(',', ':'))
BAD = TEXT.replace(']],"evidence_ids"', '],"evidence_ids"', 1)


def validate(w, ids):
    assert w == GOOD
    if w['topics'][0]['evidence_ids'][0] not in ids:
        raise ValueError('Unknown source ID')


def call(text=BAD, **kwargs):
    flags = {'http_status': 200, 'stop_reason': 'end_turn', 'timed_out': False}
    flags.update(kwargs)
    return recover(text, {1}, validate, **flags)


def test_unique_closing_array_repair_preserves_values():
    w, evidence = call()
    assert w == GOOD
    assert evidence['all_other_characters_identical']
    assert not evidence['semantic_values_changed']


@pytest.mark.parametrize('flags', [{'http_status': 500}, {'stop_reason': 'max_tokens'}, {'timed_out': True}])
def test_incomplete_or_failed_delivery_not_repaired(flags):
    with pytest.raises(FormatRecoveryRejected):
        call(**flags)


def test_valid_json_is_not_schema_recovery():
    with pytest.raises(FormatRecoveryRejected):
        call(TEXT)


def test_truncated_output_not_completed_by_guessing():
    with pytest.raises(FormatRecoveryRejected):
        call(BAD[:-1])


def test_duplicate_keys_not_silently_overwritten():
    text=BAD.replace('"evidence_ids":[1]', '"evidence_ids":[1],"evidence_ids":[1]')
    with pytest.raises(FormatRecoveryRejected):
        call(text)


def test_source_identity_is_not_repaired():
    def wrong_ids(w, ids):
        raise ValueError('Wrong identity')
    with pytest.raises(FormatRecoveryRejected):
        recover(BAD,{2},wrong_ids,http_status=200,stop_reason='end_turn',timed_out=False)
