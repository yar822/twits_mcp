import copy
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp import worldview_story_protocol as p
from twits_mcp import gold_story_judge as g
from twits_mcp.topic_router_benchmark import digest as artifact_hash


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def forbidden(*a,**k): pytest.fail('No network is permitted in tests')
    monkeypatch.setattr(h.urllib.request,'urlopen',forbidden)


def topic(ident='rates', hypothetical=False):
    mechanic='yield_opportunity_cost'
    pos={'pattern_id':ident+'_positive','direction':'positive','mechanic_id':mechanic,
         'opposite_pattern_id':ident+'_negative','basis':'hypothesis' if hypothetical else 'observed_generalization',
         'text':'Conditional positive pattern.','evidence_ids':['marketfeed:1'],'inferred_from_pattern_id':None}
    neg={**pos,'pattern_id':ident+'_negative','direction':'negative','opposite_pattern_id':ident+'_positive',
         'basis':'inferred_opposite' if hypothetical else 'observed_generalization',
         'inferred_from_pattern_id':ident+'_positive' if hypothetical else None}
    pair={'pair_id':ident+'_pair','mechanic_id':mechanic,'positive_pattern_id':pos['pattern_id'],
          'negative_pattern_id':neg['pattern_id'],'magnitude_symmetry':'not_assumed','expected_return_percent':None,
          'conditions':['Material surprise and unchanged mechanism.'],'invalid_when':['Opposing funding stress.'],
          'confidence':{d:{'level':'low' if hypothetical else 'medium','reason':'Conditional evidence.'}
                        for d in ('positive_to_negative','negative_to_positive')}}
    ex={'publication_time_utc':'2026-09-01T00:00:00Z','reported_move':None,'lesson':'Context only.',
        'limitation':'No isolated cause.','observation_id':'same_observation'}
    return {'id':ident,'name':ident,'hypothesis':'Conditional gold mechanism.','boundary':'Only this mechanic.',
            'mechanic_ids':[mechanic],'semantic_checks':['Check expectations.'],
            'high_positive_patterns':[pos],'high_negative_patterns':[neg],'opposite_pattern_links':[pair],
            'influence_guidance':{'confidence':{'isolated_magnitude':'not_estimated'},'expected_return_percent':None},
            'historical_reactions':[ex],'counterexamples':[ex]}


def framework(tmp_path):
    root=tmp_path/'worldview'
    topics=[topic(),topic('haven',True)]
    document={'schema_version':'story-worldview-v2','available_at_utc':'2026-10-22T00:00:00Z',
              'source_cutoff_exclusive_utc':'2026-10-12T00:00:00Z','influence_enrichment':{'version':'test'},
              'opposite_pattern_enrichment':{'version':'test'},'evidence':{'marketfeed:1':{}},
              'result':{'asset':'GD','summary':'Synthetic fixture.', 'stories':topics,
                        'mechanics':[{'id':'yield_opportunity_cost'}],'event_policy':['Count once.'],
                        'opposite_inference_policy':['No symmetric magnitudes.'],'influence_guidance_policy':['No expected return.']}}
    cards={'schema_version':'story-topic-cards-v2','asset':'GD','worldview_hash':artifact_hash(document),
           'term_groups':{'gold':['gold'],'action':['rises','falls']},'topics':[]}
    for t in topics:
        t['retrieval']={'any_of':[{'id':'direct','all_of':['gold','action'],'route':'direct_asset','max_span_words':40}]}
        cards['topics'].append({k:t[k] for k in ('id','name','hypothesis','mechanic_ids','semantic_checks','retrieval','opposite_pattern_links')})
    cards['worldview_hash']=artifact_hash(document)
    h.save(root/'worldview.json',document);h.save(root/'topic_cards.json',cards)
    return root


def payload():
    return {'worldview':{'topics':[topic(),topic('haven',True)]},
            'targets':[{'i':0,'at':'2026-10-12T12:00:00Z','text':'Gold rises on unexpected monetary easing.','earlier':[]}]}


def judgment():
    return {'i':0,'s':'H','t':0,'d':'P','r':'S','k':'F','n':'N','c':'R','p':[],
            'why':'New material policy surprise.','e':'Gold rises on unexpected monetary easing.',
            'ts':[0], 'x':[{'t':0,'p':'rates_positive','d':'P','b':'O','c':'M','z':'A','src':None}]}


def test_rich_judge_decodes_channels_and_has_no_return_or_event_claim():
    good,errors=p.decode('judge',{'r':[judgment()]},payload())
    assert not errors and good[0]['related_stories']==['rates']
    assert good[0]['channels'][0]['pattern_id']=='rates_positive'
    assert good[0]['canonical_event_id'] is None and good[0]['expected_return_percent'] is None


@pytest.mark.parametrize('bad', ['invented_pattern','unlinked_opposite','overconfident','fake_observed','uncertain_direction','size_forecast','hypothesis_overconfident'])
def test_bad_story_judgments_fail_explicitly(bad):
    row=judgment()
    if bad=='size_forecast': row['return_percent']=3.6
    else:
        row.update(t=1,ts=[1],d='N')
        row['x']=[{'t':1,'p':'haven_negative','d':'N','b':'I','c':'L','z':'A','src':'haven_positive'}]
        if bad=='invented_pattern':row['x'][0]['p']='missing'
        elif bad=='unlinked_opposite':row['x'][0]['src']='rates_positive'
        elif bad=='overconfident':row['x'][0]['c']='M'
        elif bad=='fake_observed':row['x'][0].update(b='O',src=None)
        elif bad=='uncertain_direction':row['x'][0].update(z='U',b='U',src=None)
        elif bad=='hypothesis_overconfident':row['x'][0].update(p='haven_positive',d='P',b='O',c='M',src=None)
    good,errors=p.decode('judge',{'r':[row]},payload())
    assert not good and 0 in errors


def test_opposing_channels_survive_without_forcing_equal_net_effects():
    row=judgment();row.update(ts=[0,1],d='U')
    row['x'].append({'t':1,'p':'haven_negative','d':'N','b':'I','c':'L','z':'A','src':'haven_positive'})
    good,errors=p.decode('judge',{'r':[row]},payload())
    assert not errors and good[0]['direction']=='unclear'
    assert [c['direction'] for c in good[0]['channels']]==['positive','negative']


def test_semantic_pending_is_not_a_schema_failure():
    row=judgment();row.update(s='P',d='U',why='Mechanism conditions are unresolved.')
    row.pop('e')
    row['x'][0].update(d='U',b='U',c='L',z='U')
    good,errors=p.decode('judge',{'r':[row]},payload())
    assert not errors and good[0]['strength']=='pending'
    assert good[0]['channels'][0]['applicability']=='uncertain'


def test_preparation_routes_utc_no_new_worldview_and_plan_only(tmp_path):
    root=framework(tmp_path)
    records=[{'id':'marketfeed:12','text':'Gold rises on unexpected monetary easing.','publication_time':'2026-10-12T15:00:00+03:00'},
             {'id':'marketfeed:13','text':'Gold mining supply disrupted.','publication_time':'2026-10-12T15:01:00+03:00'}]
    data,routes=g.prepare(records,profile_path=Path('config/worldview_judging/gold_story_v2.json'),worldview_root=root)
    assert data['wire_protocol']=='story-v2' and data['instrument']=='GC1!'
    assert data['judge_uses_dedup_context'] is True
    assert data['weeks'][0]['messages'][0]['publication_time']=='2026-10-12T12:00:00.000000Z'
    assert routes[1]['route']=='unmatched_gold_semantic_review'
    before=(root/'worldview.json').read_bytes()
    plan=h.run(data,tmp_path/'plan',None,execute=False)
    assert plan['LLM_calls']==0 and h.load(tmp_path/'plan/recipe.json')['protocol_version']==p.VERSION
    assert (root/'worldview.json').read_bytes()==before
    with pytest.raises(ValueError,match='Market Feed'):
        g.prepare([{**records[0],'id':'markettwits:12'}],worldview_root=root)
    with pytest.raises(ValueError,match='cutoff'):
        g.prepare([{**records[0],'publication_time':'2026-10-11T12:00:00Z'}],worldview_root=root)


def test_v2_judge_has_bounded_multi_channel_completion_allowance():
    target=payload()['targets'][0]
    task=h.Task('week','judge','main',payload(),{0:'marketfeed:12'},{0:{}})
    provider=h.Policy().providers[0]
    body=h.request_body(task,{'instrument':'GC1!','wire_protocol':'story-v2','criteria':{'judge':'Fixture.'}},provider,h.Policy())
    assert body['max_tokens']==512 and body['reasoning']=={'enabled':False}
    assert 'equal strength or move size' in body['messages'][0]['content']


def test_full_mocked_execution_exports_v2_fields(tmp_path):
    root=framework(tmp_path)
    records=[{'id':'marketfeed:12','text':'Gold rises on unexpected monetary easing.','publication_time':'2026-10-12T12:00:00Z'}]
    data,_=g.prepare(records,profile_path=Path('config/worldview_judging/gold_story_v2.json'),worldview_root=root)
    calls=[]
    def fake(job):
        body,provider,key,output,timeout,reserve,context=job
        calls.append(context['stage'])
        wire=json.loads(body['messages'][1]['content'])
        result=[]
        for t in wire['targets']:
            if context['stage']=='selection': row={'i':t['i'],'a':'K','t':[0]}
            elif context['stage']=='dedup': row={'i':t['i'],'n':'N','p':None}
            else: row={**judgment(),'i':t['i']}
            result.append(row)
        response={**context,'body':body,'raw':{'r':result},'actual_provider':provider.response_name,
            'requested_provider':provider.slug,'advertised_quantization':provider.quantization or 'unknown',
            'started_at_utc':h.now(),'available_at_utc':h.now(),'worker_pid':1,'usage':{'cost':0,'cost_basis':'reported'}}
        h.save(Path(output),response)
        return response
    h.run(data,tmp_path/'mock',None,execute=True,executor_factory=ThreadPoolExecutor,transport=fake)
    assert calls==['selection','dedup','judge']
    rows=g.read_jsonl(tmp_path/'mock/judgments.jsonl')
    assert len(rows)==1 and rows[0]['channels'][0]['pattern_id']=='rates_positive'
    assert rows[0]['prompt_version']==p.VERSION and rows[0]['canonical_event_id'] is None


@pytest.mark.parametrize('headline,story', [
    ('IRGC NAVY: THIRD SUPERTANKER HIT IN STRAIT OF HORMUZ', 'iran_war_hormuz'),
    ('IRAN CLAIMS THIRD SUPERTANKER STRUCK IN STRAIT OF HORMUZ', 'iran_war_hormuz'),
    ('US CENTRAL COMMAND: PROJECTILE SANK VESSEL IN HORMUZ', 'iran_war_hormuz'),
    ('U.S. CPI: +3.7% YEAR-OVER-YEAR (EST. +3.6%)', 'us_rates_treasury_yields'),
    ('US FISCAL 2026 BUDGET DEFICIT RISES TO $1.99 TRILLION', 'fiscal_currency_confidence'),
    ('US TREASURY: INTEREST ON DEBT SETS RECORD', 'fiscal_currency_confidence'),
    ('US 10YR YIELD FALLS OVER 28BPS SINCE YESTERDAY', 'us_rates_treasury_yields'),
    ('TREASURY 5- AND 7-YEAR YIELDS FALL 15 BASIS POINTS', 'us_rates_treasury_yields'),
    ("FED'S DALY: MORE RATE HIKES LIKELY", 'us_rates_treasury_yields'),
    ('IEA AGREES TO ACCELERATE RELEASE OF REMAINING VOLUMES', 'iran_war_hormuz'),
])
def test_v21_routes_specific_missed_macro_bridges(headline, story):
    assert story in [r['story_id'] for r in g.bridge_matches(headline)]


@pytest.mark.parametrize('headline', [
    'CHINA RETAIL INVESTMENT INFLOWS INCREASE',
    'FED OFFICIAL ATTENDS CONFERENCE',
    'IRAN FOREIGN MINISTER GREETS DELEGATES',
    'SAUDI FOOTBALL CLUB ANNOUNCES DEAL',
    'US COMPANY CUSTOMER COUNT RISES',
])
def test_v21_does_not_open_generic_country_flow_or_actor_gate(headline):
    assert not g.bridge_matches(headline)


def simple_fixture():
    from twits_mcp import worldview_story_simple as s
    data=payload()
    data['targets'][0]['dedup_assessment']={'novelty':'new','prior_alias':None}
    s.enrich_target(data['targets'][0])
    row={'i':0,'s':'H','t':0,'d':'P','r':'S','k':'F','c':'R',
         'a':[0],'u':[],'e':0,'why':'Material policy surprise.'}
    return s,data,row


def test_v21_expands_immutable_metadata_and_source_span():
    s,data,row=simple_fixture()
    good,errors=s.decode('judge',{'r':[row]},data)
    assert not errors
    result=good[0]
    assert result['evidence']==data['targets'][0]['text']
    assert result['novelty']=='new' and result['prior_aliases']==[]
    assert result['channels'][0]['confidence']=='low'
    assert result['channel_confidence_basis']=='conservative_low_policy_default_not_model_estimate'
    assert result['canonical_event_id'] is None and result['expected_return_percent'] is None


def test_v21_uncertain_inferred_pattern_does_not_invent_applied_direction():
    s,data,row=simple_fixture()
    row.update(s='M',t=1,d='U',a=[],u=[3],e=None)
    good,errors=s.decode('judge',{'r':[row]},data)
    assert not errors and good[0]['channels'][0]['application_basis']=='uncertain'
    assert good[0]['channels'][0]['direction']=='unclear'
    assert good[0]['channels'][0]['inferred_from_pattern_id'] is None


def test_v21_medium_can_select_exact_source_span_without_conditional_schema():
    s,data,row=simple_fixture()
    row['s']='M'
    good,errors=s.decode('judge',{'r':[row]},data)
    assert not errors and good[0]['evidence']==data['targets'][0]['text']


def test_backfill_requires_explicit_retrospective_and_keeps_framework(tmp_path):
    root=framework(tmp_path)
    records=[{'id':'marketfeed:12','text':'Gold rises on unexpected monetary easing.',
              'publication_time':'2026-08-03T12:00:00Z'}]
    with pytest.raises(ValueError,match='cutoff'):
        g.prepare(records,worldview_root=root)
    before=(root/'worldview.json').read_bytes()
    data,_=g.prepare(records,worldview_root=root,retrospective=True)
    assert data['provenance']['worldview_application']=='retrospective_fixed'
    assert data['worldview']['state_as_of_utc']=='2026-10-12T00:00:00Z'
    assert (root/'worldview.json').read_bytes()==before


@pytest.mark.parametrize('issue', ['invented_pattern','invented_span','old_fields','missing_field','unknown_novelty','missing_applicable'])
def test_v21_strict_without_duplicate_model_metadata(issue):
    s,data,row=simple_fixture()
    if issue=='invented_pattern':row['a']=[99]
    if issue=='invented_span':row['e']=99
    if issue=='old_fields':row['p']=[99]
    if issue=='missing_field':row.pop('u')
    if issue=='unknown_novelty':data['targets'][0]['dedup_assessment']['novelty']='uncertain'
    if issue=='missing_applicable':row['a']=[]
    good,errors=s.decode('judge',{'r':[row]},data)
    assert not good and 0 in errors


def test_v21_full_pipeline_mock(tmp_path):
    from twits_mcp import worldview_story_simple as s
    root=framework(tmp_path)
    data,_=g.prepare([{'id':'marketfeed:12','text':'Gold rises on unexpected monetary easing.',
                      'publication_time':'2026-10-12T12:00:00Z'}],worldview_root=root)
    assert data['wire_protocol']=='story-v2-simple'
    calls=[]
    def fake(job):
        body,provider,key,output,timeout,reserve,context=job
        calls.append(context['stage'])
        wire=json.loads(body['messages'][1]['content'])
        rs=[]
        for t in wire['targets']:
            if context['stage']=='selection':r={'i':t['i'],'a':'K','t':[0]}
            elif context['stage']=='dedup':r={'i':t['i'],'n':'N','p':None}
            else:
                assert t['dedup_assessment']['novelty']=='new' and t['quote_spans']
                r={**simple_fixture()[2],'i':t['i']}
            rs.append(r)
        result={**context,'body':body,'raw':{'r':rs},'actual_provider':provider.response_name,
                'requested_provider':provider.slug,'advertised_quantization':provider.quantization or 'unknown',
                'started_at_utc':h.now(),'available_at_utc':h.now(),'worker_pid':1,
                'usage':{'cost':0,'cost_basis':'reported'}}
        h.save(Path(output),result)
        return result
    h.run(data,tmp_path/'mock',None,execute=True,executor_factory=ThreadPoolExecutor,transport=fake)
    result=g.read_jsonl(tmp_path/'mock/judgments.jsonl')[0]
    assert calls==['selection','dedup','judge'] and result['prompt_version']==s.VERSION
    assert result['channels'][0]['pattern_id']=='rates_positive'


def test_v22_roles_do_not_change_legacy_or_selection_dedup_contracts():
    from twits_mcp import worldview_story_roles as r
    from twits_mcp import worldview_story_simple as s
    for stage in ('selection','dedup'):
        assert r.prompt(stage,'GC1!','Frozen criteria')==s.prompt(stage,'GC1!','Frozen criteria')
    _,data,row=simple_fixture()
    row.update(er='D',sc='us_employment')
    good,errors=r.decode('judge',{'r':[row]},data)
    assert not errors and good[0]['evidence_role']=='driver_change'
    assert good[0]['state_scope']=='us_employment'
    assert good[0]['channels'][0]['confidence']=='low'
    assert 'state_scope' not in s.decode('judge',{'r':[simple_fixture()[2]]},data)[0][0]


@pytest.mark.parametrize('issue',['missing_role','unknown_scope','invalid_role','context_high','unknown_driver_scope','extra_trade_field'])
def test_v22_role_schema_is_explicit_not_a_trading_gate(issue):
    from twits_mcp import worldview_story_roles as r
    _,data,row=simple_fixture();row.update(er='D',sc='fed_policy')
    if issue=='missing_role':row.pop('er')
    elif issue=='unknown_scope':row['sc']='invented_scope'
    elif issue=='invalid_role':row['er']='trade'
    elif issue=='context_high':row['er']='C'
    elif issue=='unknown_driver_scope':row['sc']='unknown'
    elif issue=='extra_trade_field':row['allow_long']=True
    good,errors=r.decode('judge',{'r':[row]},data)
    assert not good and 0 in errors


def test_v22_future_runner_preserves_roles_in_exports(tmp_path):
    from twits_mcp import worldview_story_roles as roles
    root=framework(tmp_path)
    data,_=g.prepare([{'id':'marketfeed:12','text':'Gold rises on unexpected monetary easing.',
        'publication_time':'2026-10-12T12:00:00Z'}],profile_path=Path('config/worldview_judging/gold_story_v2_2.json'),worldview_root=root)
    def fake(job):
        body,provider,key,output,timeout,reserve,context=job
        wire=json.loads(body['messages'][1]['content']);rows=[]
        for t in wire['targets']:
            if context['stage']=='selection':r={'i':t['i'],'a':'K','t':[0]}
            elif context['stage']=='dedup':r={'i':t['i'],'n':'N','p':None}
            else:r={**simple_fixture()[2],'i':t['i'],'er':'D','sc':'fed_policy'}
            rows.append(r)
        result={**context,'body':body,'raw':{'r':rows},'actual_provider':provider.response_name,
            'requested_provider':provider.slug,'advertised_quantization':provider.quantization or 'unknown',
            'started_at_utc':h.now(),'available_at_utc':h.now(),'worker_pid':1,'usage':{'cost':0,'cost_basis':'reported'}}
        h.save(Path(output),result);return result
    h.run(data,tmp_path/'mock',None,execute=True,executor_factory=ThreadPoolExecutor,transport=fake)
    row=g.read_jsonl(tmp_path/'mock/judgments.jsonl')[0]
    assert row['evidence_role']=='driver_change' and row['state_scope']=='fed_policy'
    assert row['prompt_version']==roles.VERSION
