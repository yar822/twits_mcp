from worldview_judge.light_v23_same600 import cards,TOPIC_MAP
from worldview_judge.light_pipeline import partition,minimal
from tests.test_light_judge_pipeline import result,source

def test_new_strength_fields_retained_without_audit_lists():
    t={k:k for k in ('id','name','scope','subtopics','mechanism','positive_change','negative_change',
        'business_as_usual','ambiguity','potentially_strong_when','usually_weak_when')}
    t.update(keyword_rules=['local'],evidence_ids=[999],strength_evidence={
        'summary':'source-explicit calibration note','strong_basis':'observed','weak_basis':'insufficient','evidence_ids':[999]})
    w={'result':{'topics':[t],'summary':'Gold','coverage_gaps':[]}}
    r=cards(w)['topics'][0]
    assert r['potentially_strong_when']=='potentially_strong_when'
    assert r['strength_evidence']['weak_basis']=='insufficient'
    assert 'evidence_ids' not in r and 'keyword_rules' not in r and 'evidence_ids' not in r['strength_evidence']

def test_numeric_string_topic_ids_are_not_numeric_source_ids():
    r=result();r['topics']=['2']
    good,errors,extras=partition({'results':[r]},[source()],{'1','2','4','5','6'})
    assert good and not errors and not extras
    assert minimal([source()])['sources'][0]['source_id']==7

def test_aggregated_topic_mapping_does_not_sum_votes():
    assert {TOPIC_MAP[i] for i in ['fed_independence','fed_policy_us_data']}=={'2'}
