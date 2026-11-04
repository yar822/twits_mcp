from copy import deepcopy
import pytest
from worldview_judge.light_candidate_test import partition,reference,FIELDS

def source():return {'source_id':'marketfeed:1','text':'US data\nBelow forecast.'}
def row():return dict(source_id=1,text=source()['text'],topics=['Monetary'],reason='Data surprise through rate expectations.',direction='positive',kind='driver_information',strength='medium')
def test_exact_identity_and_contract():
    good,errors,extra=partition({'results':[row()]},[source()],{'Monetary'})
    assert not errors and not extra and list(good[0]['judgment'])==FIELDS
    assert good[0]['judgment']['source_id']==1
def test_whitespace_only_restore_is_audited():
    r=row();r['text']='US data Below forecast.'
    good,errors,_=partition({'results':[r]},[source()],{'Monetary'})
    assert not errors and good[0]['text_echo_recovery']['model_text']==r['text']
    assert good[0]['judgment']['text']==source()['text']
@pytest.mark.parametrize('key,value',[('text','US data; below forecast.'),('topics',['2']),('source_id','1'),('strength','strong'),('reason','')])
def test_no_word_topic_or_grade_guessing(key,value):
    r=row();r[key]=value
    good,errors,_=partition({'results':[r]},[source()],{'Monetary'})
    assert not good and errors
def test_price_only_high_rejected_null_accepted():
    r=row();r.update(kind='price_only',topics=[],direction='unclear',strength='high')
    assert partition({'results':[r]},[source()],{'Monetary'})[1]
    r['strength']=None
    good,errors,_=partition({'results':[r]},[source()],{'Monetary'})
    assert good and not errors
def test_unknown_direction_does_not_lower_high():
    r=row();r.update(direction='unclear',strength='high')
    assert partition({'results':[r]},[source()],{'Monetary'})[0]
def test_uncertain_kind_requires_pending():
    r=row();r['kind']='uncertain'
    assert partition({'results':[r]},[source()],{'Monetary'})[1]
    r['strength']='pending';assert partition({'results':[r]},[source()],{'Monetary'})[0]
def test_duplicate_response_not_accepted():
    assert partition({'results':[row(),row()]},[source()],{'Monetary'})[1]
def test_reference_keeps_all_bands_without_audit_ids():
    names=('id','name','scope','subtopics','mechanism','positive_change','negative_change','business_as_usual','ambiguity','high_importance_when','medium_importance_when','low_importance_when')
    t={k:k for k in names};t.update(importance_evidence={'summary':'Reported association;not a threshold.','evidence_ids':[123]},keyword_rules=['local'],evidence_ids=[123])
    r=reference({'result':{'summary':'Gold','topics':[t],'coverage_gaps':[]}})['topics'][0]
    assert r['medium_importance_when']=='medium_importance_when'
    assert r['importance_evidence']=={'summary':'Reported association;not a threshold.'}
    assert 'keyword_rules' not in r and 'evidence_ids' not in r
