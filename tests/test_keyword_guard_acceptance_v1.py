import copy,json
from pathlib import Path
import pytest
from worldview_create import review_acceptance_keyword_guards_v1 as guard
from twits_mcp.search_normalization import manifest

P=Path(__file__).resolve().parents[1]
load=lambda p:json.loads(p.read_text(encoding='utf-8-sig'))

def test_new_direct_routes_reject_bond_indices_and_preserve_mixed_equity():
    c=P/'config/worldview_construction'
    policy=load(c/'mx_keyword_guard_policy_v1.json')
    policy['cases']=[x for x in policy['cases']if x['route']=='direct']
    result=guard.controls({'topics':[]},load(c/'mx_direct_retrieval_v5_equity_guards.json'),policy,manifest()['normalizer_id'])
    assert len(result)==9 and all(x['passed']for x in result)

@pytest.mark.parametrize('text,expected',[
    ('The S&P equity index rose. The MOEX government bond index fell.',False),
    ('Индекс акций США вырос. Индекс государственных облигаций Мосбиржи снизился.',False),
    ('The MOEX equity index rose, while the government bond index fell.',True),
    ('Индекс акций Мосбиржи вырос, а индекс гособлигаций снизился.',True)])
def test_direct_phrase_binds_exchange_to_equity_object(text,expected):
    direct=load(P/'config/worldview_construction/mx_direct_retrieval_v5_1_equity_phrases.json')
    policy={'cases':[{'id':'cross_claim','text':text,'route':'direct','expected_match':expected}]}
    assert guard.controls({'topics':[]},direct,policy,manifest()['normalizer_id'])[0]['passed']

def test_old_mx_rules_fail_the_new_semantic_controls():
    a=P/'research/worldview_construction/mx/mx_v6_20251020_glm_max_20261205_v1/run/outputs/reviewed_v1/worldview.json'
    doc=load(a)
    policy=load(P/'config/worldview_construction/mx_keyword_guard_policy_v1.json')
    result=guard.controls(doc['result'],doc['retrieval_config'],policy,manifest()['normalizer_id'])
    failed={x['id']for x in result if not x['passed']}
    assert {'palm','steel','coupon','exchange','bond_index'}<=failed

def test_exclusion_is_branch_local_and_mixed_positive_survives():
    view={'topics':[{'id':'petroleum','keyword_rules':[
        {'include':[['oil'],['prices','production']], 'exclude':[[['palm oil','cooking oil']]]},
        {'include':[['Brent','WTI','crude oil']]}]}]}
    direct={'direct_asset_retrieval':{'keyword_rules':[[['IMOEX']]]}}
    policy={'cases':[
        {'id':'p','text':'Palm oil prices rise.','route':'topics','expected_match':False},
        {'id':'m','text':'Palm oil prices fall while Brent crude oil rises.','route':'topics','expected_match':True},
        {'id':'future','text':'Oil production increases next month; no price response yet.','route':'topics','expected_match':True}]}
    assert all(x['passed']for x in guard.controls(view,direct,policy,manifest()['normalizer_id']))

@pytest.fixture
def review_case():
    view={'topics':[{'id':'t','keyword_rules':[[['IMOEX']]]}]}
    direct={'direct_asset_retrieval':{'keyword_rules':[[['IMOEX']]]}}
    policy={'cases':[{'id':'p','text':'IMOEX rose.','route':'topics','expected_match':True}]}
    identity=manifest()['normalizer_id']
    report={'source_id':1,'source_text_sha256':'abc','assessment':'include','reason':'Explicit equity-index claim.','unresolved_lost_evidence':False}
    review={'decision':'accept','blocking_issues':[],'worldview_content_sha256':guard.canonical_hash(view),
        'direct_policy_sha256':guard.canonical_hash(direct),'controls':guard.controls(view,direct,policy,identity),
        'rule_reviews':[{'topic_id':'t','rule_index':0,'exclusion_decision':'no_known_ambiguity','reason':'Named target index.'}],
        'retained_reports':[report], 'removed_reports':[{**report,'assessment':'exclude','reason':'Unrelated claim.'}],
        'limits_acknowledged':True}
    return view,direct,policy,review,{1:{'source_text_sha256':'abc'}},identity

def test_bound_both_sided_review_accepted(review_case):
    assert guard.validate_review(*review_case)['retained_reports_reviewed']==1

@pytest.mark.parametrize('bad',['changed_content','changed_direct','changed_controls','missing_branch',
    'missing_retained','missing_removed','changed_original','unresolved_loss','unknown_assessment','no_limits'])
def test_review_rejects_missing_or_unbound_checks(review_case,bad):
    view,direct,policy,r,archive,identity=copy.deepcopy(review_case)
    if bad=='changed_content':view['topics'][0]['keyword_rules']=[[['rate']]]
    elif bad=='changed_direct':direct['direct_asset_retrieval']['keyword_rules']=[[['MOEX']]]
    elif bad=='changed_controls':r['controls'][0]['passed']=False
    elif bad=='missing_branch':r['rule_reviews']=[]
    elif bad=='missing_retained':r['retained_reports']=[]
    elif bad=='missing_removed':r['removed_reports']=[]
    elif bad=='changed_original':r['removed_reports'][0]['source_text_sha256']='bad'
    elif bad=='unresolved_loss':r['removed_reports'][0]['unresolved_lost_evidence']=True
    elif bad=='unknown_assessment':r['retained_reports'][0]['assessment']='Low'
    elif bad=='no_limits':r['limits_acknowledged']=False
    with pytest.raises(ValueError):guard.validate_review(view,direct,policy,r,archive,identity)

def test_versioned_prompt_and_bundle_pins():
    c=P/'config/worldview_construction';bundle=load(c/'universal_worldview_v6_1_keyword_guards.json')
    assert bundle['version']=='universal-worldview-v6.1-keyword-guards'
    for phase in ('construction','refinement'):
        path=c/bundle['prompts'][phase]['path'];text=path.read_text(encoding='utf-8')
        assert guard.runner.sha(path)==bundle['prompts'][phase]['sha256']
        assert 'v6.1 KEYWORD GUARDS'in text.splitlines()[0]
        assert 'KEYWORD DEFINITION AND EXCLUSION REVIEW'in text
        assert 'Return exactly the existing envelope'in text
