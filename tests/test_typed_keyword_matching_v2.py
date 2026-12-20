import copy
import json
from pathlib import Path
import re

import pytest
from twits_mcp import message_matching_v1 as old, message_matching_v2 as matcher
from twits_mcp.keyword_regex_v1 import compile_pattern
from twits_mcp.search_normalization import manifest,normalize_text
from worldview_create import light_contract_v1,light_contract_v3
from worldview_create import normalized_retrieval_v3 as diagnostics
from worldview_create import upstream_dependencies_v2 as upstream
from tests.test_message_filter_pipeline import baseline,upgrade,CHANNEL,HEADLINE
from tests.test_worldview_promotion import accepted

def regex(pattern):return {'kind':'regex','pattern':pattern,'field':'original'}
def record(text):return {'text':text,'normalized_text':normalize_text(text),'normalizer_id':manifest()['normalizer_id']}
def policy(rules):return matcher.compile_rules([{'id':'topic','keyword_rules':rules}])

@pytest.mark.parametrize('pattern,yes,no',[
    (r'\brates?\b','CBR cuts rates.','The company was rated.'),
    (r'\b(?:meet|meets|meeting|meetings|met)\b','The presidents met.','A meetinghouse.'),
    (r'(?<!\w)Набиуллин(?:а|ой|у|ою)(?!\w)','Заявление Набиуллиной.','Набиуллинский район.'),
    (r'(?<!\w)ставк(?:а|и|у|е|ой)(?!\w)','Повысили ставки.','СтавкаХ.'),
    (r'\bmargin[- ]?calls?\b','MARGIN-CALLS reported.','Marginal calls.')])
def test_typed_regex_families(pattern,yes,no):
    c=policy([[[regex(pattern)]]])
    assert matcher.hits(record(yes),c)==['topic']
    assert matcher.hits(record(no),c)==[]
    assert c['topics'][0]['rules'][0]['include'][0][0]['pattern']==pattern

def test_regex_is_never_normalized_and_uses_original(monkeypatch):
    import twits_mcp.search_normalization as n
    original=n.normalize_text;calls=[]
    def literals_only(text,**kwargs):
        assert text=='Russia';calls.append(text);return original(text,**kwargs)
    monkeypatch.setattr(n,'normalize_text',literals_only)
    c=policy([[['Russia'],[regex(r'\bсанкции\b')]]])
    assert calls==['Russia']
    r={'text':'Russia: санкции.','normalized_text':'russia: санкция.','normalizer_id':c['normalizer_id']}
    assert matcher.hits(r,c)==['topic']
    monkeypatch.setattr(n,'normalize_text',lambda *a,**k:pytest.fail('Matching must not normalize'))
    assert matcher.hits(r,json.loads(json.dumps(c)))==['topic']

def test_strings_with_metacharacters_stay_literals():
    c=policy([[[r'\brates?\b']]])
    assert matcher.hits(record('rates'),c)==[]

def test_boolean_scope_with_mixed_exclude_and_unless():
    c=policy([{'include':[['CBR','ЦБ РФ'],[regex(r'\brates?\b'),regex(r'(?<!\w)ставки(?!\w)')]],
        'exclude':[[[regex(r'\b(?:not|no)\b'),'не']]],'unless':[[['confirmed','подтверждено']]]}])
    texts=['CBR changes rates','ЦБ РФ меняет ставки','Japan changes rates','CBR not changing rates',
           'CBR not changing rates; confirmed','Japan not changing rates; confirmed']
    assert [bool(matcher.hits(record(t),c))for t in texts]==[True,True,False,False,True,False]

def test_regex_never_bridges_lines():
    c=policy([[[regex(r'\brate\s{1,3}cut\b')]]])
    assert matcher.hits(record('rate  cut'),c)==['topic']
    assert matcher.hits(record('rate\ncut'),c)==[]

def test_literal_parity_and_or_deduplication():
    topics=[{'id':'a','keyword_rules':[[['санкция','санкции'],['Russia','Россия']]]}]
    a=old.compile_rules(topics);b=matcher.compile_rules(topics)
    assert len(b['topics'][0]['rules'][0]['include'][0])==1
    for text in ['Санкции против России','Russia faces sanctions','Sanctions on Iran','Акции России']:
        assert old.hits(record(text),a)==matcher.hits(record(text),b)

def test_identity_and_required_fields_fail_closed():
    c=policy([[[regex(r'\brates?\b')]]]);r=record('rate')
    with pytest.raises(ValueError,match='Original'):matcher.hits({k:v for k,v in r.items()if k!='text'},c)
    with pytest.raises(ValueError,match='identity'):matcher.hits({**r,'normalizer_id':'bad'},c)
    with pytest.raises(ValueError,match='identity'):matcher.hits(r,old.compile_rules([{'id':'x','keyword_rules':[[['rate']]]}]))
    with pytest.raises(ValueError,match='policy'):matcher.hits(r,{**c,'regex_flags':['DOTALL']})

@pytest.mark.parametrize('pattern',[r'.*',r'(a+)+',r'a{1,100}',r'(?i)rate',r'(rate)',r'(a)\1',
    r'(?=rate)rate',r'(?<!abc)rate',r'(?P<x>rate)',r'(?s:rate)',r'(?:a?){2}',r'a?'*12,
    r'(?:a|ab){2}',r'^$',r'[',r'rate\ncut',r'\b',r'(?:rate)?\b'])
def test_regex_subset_rejects_bad_or_costly_patterns(pattern):
    with pytest.raises(ValueError):compile_pattern(pattern)

@pytest.mark.parametrize('value',[
    {'kind':'regex','pattern':r'\brate\b','field':'normalized_text'},
    {'kind':'regex','pattern':r'\brate\b','field':'original','flags':'DOTALL'},
    {'kind':'literal','text':'rate'}, {'regex':'rate'}, 123, '' ])
def test_explicit_term_contract(value):
    with pytest.raises(ValueError):policy([[[value]]])

def test_shared_retrieval_eligibility_and_no_fts_loss(baseline):
    from twits_mcp import message_search_store_v1 as store
    db,_,_=upgrade(baseline);store.backfill(db,CHANNEL,'marketfeed')
    result=matcher.retrieve_messages(db,channel_id=CHANNEL,source_name='marketfeed',
        start='2026-01-01',end_exclusive='2026-01-02',topics=[{'id':'investor','keyword_rules':[[[regex(r'\binvestors?\b')]]]}])
    assert len(result['all_eligible_messages'])==len(result['messages'])==1
    assert result['messages'][0]['text']==HEADLINE
    assert result['retrieval']['execution_mode']=='eligible_window_scan'
    assert result['retrieval']['fts_prefilter']is False

def test_new_private_schema_and_public_projection(accepted):
    from twits_mcp import worldview_store as store,worldview_promotion as promotion
    root,source=accepted;folder=source.parent;view=store.read(folder/'reviewed.json')
    view['topics'][0]['keyword_rules']=[[['Fed'],[regex(r'\brates?\b')]]]
    light_contract_v3.validate(view,{1})
    with pytest.raises(ValueError):light_contract_v1.validate(view,{1})
    assert 'keyword_rules'not in json.dumps(light_contract_v3.reference_payload(view))
    store.write(folder/'reviewed.json',view);doc=store.read(source)
    doc.update(result=view,schema_version=light_contract_v3.SCHEMA);store.write(source,doc)
    checks=store.read(folder/'checks.json');checks['worldview_sha256']=store.sha(folder/'reviewed.json');store.write(folder/'checks.json',checks)
    review=store.read(folder/'final_review.json');review.update(accepted_sha256=store.sha(folder/'reviewed.json'),diagnostics_sha256=store.sha(folder/'checks.json'));store.write(folder/'final_review.json',review)
    result=promotion.register_accepted('gold',source,keep_default=True,project=root)
    for detail in ('topics','compact','evidence','full'):
        public=store.public_worldview(result['worldview_id'],detail,project=root)
        assert 'keyword_rules'not in json.dumps(public)and 'pattern'not in json.dumps(public)

def test_diagnostics_and_dependency_projection(accepted):
    from twits_mcp import worldview_store as store
    _,source=accepted;view=store.read(source)['result'];view['topics'][0]['mechanism']='Policy may matter. Reaction strength: unmeasured.'
    dep={'dependency_id':'c','parent_topic_id':'policy','name':'Policy context','event_class':'Fed rate actions',
      'support_type':'association','reported_intermediate':'Fed guidance reported.','conditional_transmission':'Could reprice financing.',
      'inferred_links_and_unknowns':'Price attribution unknown.','target_price_response_status':'not_reported',
      'evidence_ids':[1],'scope_terms':['Fed'],'retrieval_rules':[[['Fed'],[regex(r'\brates?\b')]]]}
    account=[{'factor':'Fed context','disposition':'dependency','topic_ids':['policy'],'dependency_ids':['c'],
        'reason':'Associated context.','evidence_ids':[1]}]
    projected,_=upstream.project(view,[dep],account,{1})
    light_contract_v3.validate(projected,{1})
    suite={'panels':{p:[{'text':'Fed discusses rates','expected_match':True,'event_class':'policy'}]for p in ('refinement','confirmation')}}
    report=diagnostics.evaluate(projected,{1},suite,light_contract_v3.validate,include_confirmation=True)
    assert report['schema_valid']and report['panels']['confirmation']['passed']==1
    bad=copy.deepcopy(dep);bad['retrieval_rules']=[[[regex(r'\bFed\b')],[regex(r'\brates?\b')]]]
    with pytest.raises(ValueError,match='scope'):upstream.validate([bad],account,view,{1})

def test_diagnostics_check_the_intended_topic_not_only_any_hit(accepted):
    from twits_mcp import worldview_store as store
    _,source=accepted;view=store.read(source)['result']
    view['topics'][0]['keyword_rules']=[[[regex(r'\brates?\b')]]]
    case={'text':'rates','expected_match':True,'event_class':'wrong_route','expected_topic_ids':['another_topic']}
    report=diagnostics.evaluate(view,{1},{'panels':{'refinement':[case],'confirmation':[]}},light_contract_v3.validate)
    assert report['panels']['refinement']['failed']==1

def test_prompt_regex_example_is_valid_json():
    text=Path('config/worldview_construction/universal_worldview_construction_v6_typed_keywords.txt').read_text(encoding='utf-8')
    line=next(x for x in text.splitlines()if x.startswith('{"kind":"regex"'))
    term=json.loads(line.rstrip('.'))
    assert matcher.hits(record('rates'),policy([[[term]]]))==['topic']

@pytest.mark.parametrize('phase',['construction','refinement'])
def test_reviewed_prompt_header_and_typed_example(phase):
    text=Path('config/worldview_construction/universal_worldview_'+phase+'_v6_typed_keywords_r2.txt').read_text(encoding='utf-8')
    assert 'v6 TYPED KEYWORDS'in text.splitlines()[0]
    assert 'Do not emit regexes'not in text
    line=next(x for x in text.splitlines()if x.startswith('{"kind":"regex"'))
    assert matcher.hits(record('rates'),policy([[[json.loads(line.rstrip('.'))]]]))==['topic']
