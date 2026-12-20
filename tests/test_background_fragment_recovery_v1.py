import json

import pytest

from worldview_create.background_fragment_recovery_v1 import recover


def sources():return [dict(source_id='marketfeed:101',text='BTC report'),dict(source_id='marketfeed:102',text='BTC other report')]


def response(fragment):
    a=json.dumps(dict(id=101,reason='No catalyst',decision='exclude'))
    b=json.dumps(dict(id=102,reason='Reported move',decision='include'))
    return '{"results":['+a+','+fragment+','+b+']}'


def test_recovers_exact_intact_rows_without_fixing_placeholder():
    result=recover(response('{"id":999_placeholder_check":null,"decision":"exclude"}'),sources())
    assert [r['source_id'] for r in result['valid']]==['marketfeed:101','marketfeed:102']
    assert result['valid'][0]['reason']=='No catalyst'
    assert result['proof']['quarantined_non_source_fragments'][0]['original_text'].startswith('{"id":999_')
    assert not result['proof']['values_changed'] and not result['proof']['guessed_ids']


def test_expected_id_in_bad_fragment_and_duplicate_ids_fail_closed():
    with pytest.raises(ValueError,match='expected ID'):
        recover(response('{"id":101_placeholder":null}'),sources())
    text=response('{"id":999_placeholder":null}').replace('"id": 102','"id": 101')
    with pytest.raises(ValueError,match='expected ID once'):
        recover(text,sources())


def test_missing_or_changed_schema_is_not_recovered():
    text=response('{"id":999_placeholder":null}').replace('"include"','"invalid"')
    with pytest.raises(ValueError,match='schema'):
        recover(text,sources())
