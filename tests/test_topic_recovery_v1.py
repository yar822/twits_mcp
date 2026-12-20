"""No inference, message delivery or job mutation in topic recovery tests."""
from copy import deepcopy
import json
import socket
import subprocess
import pytest
from worldview_judge import topic_recovery_v1 as recovery,light_contract_v291 as contract


@pytest.fixture(autouse=True)
def no_delivery(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Network/model/process delivery disabled')
    monkeypatch.setattr(socket.socket,'connect',forbidden);monkeypatch.setattr(subprocess,'run',forbidden)


def packet(topics=None):
    row=dict(source_id=42,text='Original news',topics=topics or ['Haven','Equity stress'],
        reason='Original model assessment',direction='positive',kind='driver_information',strength='medium')
    reference=dict(topics=[dict(name='Haven',subtopics=['Equity stress']),dict(name='Rates',subtopics=['Fed guidance'])])
    return row,reference,[dict(source_id=42,text='Original news')]


def run(row,reference,sources):return recovery.recover(json.dumps(dict(results=[row])),sources,reference,contract)


def test_redundant_exact_child_is_removed_without_rejudging():
    row,ref,sources=packet();before=deepcopy(row);result=run(row,ref,sources)
    fixed=result['valid'][0]['judgment']
    assert fixed==dict(before,topics=['Haven']) and row==before
    assert result['recovery']['locally_recovered_ids']==[42]
    assert result['recovery']['model_calls']==0 and result['errors']=={}


@pytest.mark.parametrize('topics',[['Equity stress'],['Haven','Equity strains'],['Haven','equity stress'],['Haven','Equity stress '],['Haven','Haven'],['Haven','Equity stress','Equity stress']])
def test_semantic_guessing_or_unapproved_normalization_is_not_allowed(topics):
    row,ref,sources=packet(topics);result=run(row,ref,sources)
    assert result['valid']==[] and result['recovery']['edits']==[]
    assert result['errors']=={42:'Invalid topic names'}


def test_ambiguous_subtopic_is_held_even_if_one_parent_is_selected():
    row,ref,sources=packet();ref['topics'][1]['subtopics'].append('Equity stress')
    result=run(row,ref,sources);assert not result['valid'] and result['errors']


def test_valid_neighbor_is_identical_and_other_errors_are_not_hidden():
    row,ref,sources=packet();neighbor=dict(row,source_id=43,topics=['Rates'])
    sources.append(dict(source_id=43,text='Original news'))
    result=recovery.recover(json.dumps(dict(results=[neighbor,row])),sources,ref,contract)
    assert result['valid'][0]['judgment']==neighbor
    assert result['recovery']['accepted_original_ids']==[43]
    invalid=dict(row,direction='up')
    result=run(invalid,ref,sources[:1]);assert not result['valid']
    assert not result['recovery']['edits'] and result['errors']


def test_duplicate_ids_cannot_be_repaired_into_acceptance():
    row,ref,sources=packet()
    result=recovery.recover(json.dumps(dict(results=[row,row])),sources,ref,contract)
    assert result['errors']=={42:'Missing/duplicate source ID'} and not result['valid']


def test_duplicate_json_keys_and_nonfinite_data_fail_closed():
    row,ref,sources=packet()
    for text in ['{"results":[],"results":[]}','{"results":[NaN]}']:
        with pytest.raises(ValueError):recovery.recover(text,sources,ref,contract)


def test_feedback_contains_actual_invalid_label_and_exact_allowed_topics():
    row,ref,sources=packet(['Haven','New invented topic'])
    feedback=recovery.correction_feedback(json.dumps(dict(results=[row])),sources,ref,contract)
    assert feedback['unresolved_source_ids']==[42]
    assert feedback['errors'][0]['rejected_outputs']==[row]
    detail=feedback['topic_diagnostics'][0]
    assert detail['invalid_topics']==['New invented topic'] and detail['allowed_topics']==['Haven','Rates']


def test_real_1087635_regression_preserves_grade_and_original_response():
    from pathlib import Path
    fixture=json.loads((Path(__file__).parent/'fixtures/external_jobs_v1/topic_hierarchy_recovery.json').read_text(encoding='utf-8'))
    original=json.loads(fixture['raw_response'])['results'][0]
    result=recovery.recover(fixture['raw_response'],[fixture['source']],fixture['reference'],contract)
    assert result['errors']=={} and result['valid'][0]['judgment']==dict(original,topics=fixture['expected_topics'])
    assert result['recovery']['original_response_sha256']==fixture['original_response_sha256']
    assert result['recovery']['model_calls']==0 and fixture['corrections_consumed']==3


def test_valid_new_worldview_with_the_child_as_top_level_is_not_rewritten():
    row,ref,sources=packet();ref['topics'].append(dict(name='Equity stress',subtopics=[]))
    result=run(row,ref,sources)
    assert result['valid'][0]['judgment']==row and result['recovery']['edits']==[]
