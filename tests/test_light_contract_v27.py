"""Contract checks only; no inference or claims of semantic accuracy."""
from pathlib import Path
import json
import re
import pytest
from worldview_judge.light_contract_v27 import partition, FIELDS, KINDS
from worldview_judge.light_candidate_test import partition as legacy_partition


def source():
    return {'source_id':'marketfeed:123','text':'Original source\nFull text.'}


def row(**updates):
    item=dict(source_id=123,text=source()['text'],topics=['Monetary'],
              reason='Reported fact and conditional mechanism.',direction='positive',
              kind='driver_information',strength='medium')
    item.update(updates)
    return item


def check(item):
    return partition({'results':[item]},[source()],{'Monetary'})


def test_unrelated_rejection_is_valid_without_driver_grade():
    good,errors,extra=check(row(kind='unrelated',topics=[],direction='unclear',strength=None))
    assert not errors and not extra
    assert list(good[0]['judgment'])==FIELDS


@pytest.mark.parametrize('updates',[
    {'strength':'low'}, {'strength':'high'}, {'direction':'positive'}, {'topics':['Monetary']},
])
def test_unrelated_cannot_masquerade_as_driver(updates):
    item=row(kind='unrelated',topics=[],direction='unclear',strength=None)
    item.update(updates)
    assert check(item)[1]


def test_missing_coverage_can_remain_uncertain_without_topic():
    good,errors,_=check(row(kind='uncertain',topics=[],direction='unclear',strength='pending'))
    assert good and not errors
    assert check(row(kind='uncertain',topics=[],strength=None))[1]


def test_legacy_other_not_silently_accepted_or_migrated():
    item=row(kind='other',topics=[],direction='unclear',strength=None)
    assert check(item)[1]
    assert legacy_partition({'results':[item]},[source()],{'Monetary'})[0]
    assert 'other' not in KINDS


def test_gold_price_observation_can_remain_price_only():
    assert check(row(kind='price_only',topics=[],direction='unclear',strength=None))[0]
    assert check(row(kind='price_only',topics=[],direction='unclear',strength='high'))[1]


@pytest.mark.parametrize('strength',['high','medium','low','pending'])
def test_driver_grades_not_changed_by_escape_class(strength):
    assert check(row(strength=strength))[0]


def test_high_can_have_mixed_or_unclear_direction():
    for direction in ['mixed','unclear']:
        assert check(row(strength='high',direction=direction))[0]


def test_full_text_preservation_and_audited_whitespace_policy():
    good,errors,_=check(row(text='Original source Full text.'))
    assert good and not errors and good[0]['text_echo_recovery']
    assert good[0]['judgment']['text']==source()['text']
    assert check(row(text='Original source; Full text.'))[1]


def test_duplicate_unknown_or_string_ids_not_guessed():
    assert partition({'results':[row(),row()]},[source()],{'Monetary'})[1]
    good,errors,extra=check(row(source_id=124))
    assert not good and errors and extra
    assert check(row(source_id='123'))[1]


def test_saved_prompt_preserves_calibration_and_field_contract():
    folder=Path(__file__).resolve().parents[1]/'config/worldview_judging'
    previous=(folder/'light_worldview_judge_v2_6_draft.txt').read_text(encoding='utf8')
    candidate=(folder/'light_worldview_judge_v2_7_draft.txt').read_text(encoding='utf8')
    high=lambda s:s.split('\nHigh:\n',1)[1].split('\nMedium:\n',1)[0]
    assert high(previous)==high(candidate)
    assert previous.split('Preserve meaningful Medium information',1)[1].split('Apply these distinctions consistently:',1)[0] == candidate.split('Preserve meaningful Medium information',1)[1].split('Apply these distinctions consistently:',1)[0]
    example=json.loads(re.search(r'\{\s*"results".*?\n\}',candidate,re.S).group())
    assert list(example['results'][0])==FIELDS
    assert 'kind: driver_information / price_only / unrelated / uncertain.' in candidate
