"""Synthetic data + mocked transports only: no headlines or API keys are used."""
import copy
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime,timedelta,timezone
import io
import json
import os
from pathlib import Path
import time

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp import worldview_protocol as p


@pytest.fixture(autouse=True)
def forbid_network(monkeypatch):
    def forbidden(*a,**k):pytest.fail('Tests must never make a network request')
    monkeypatch.setattr(h.urllib.request,'urlopen',forbidden)


def source(texts=('KEEP synthetic A','KEEP synthetic B'),nweeks=1):
    weeks=[]
    for w in range(nweeks):
        at=datetime(2026,1,1,tzinfo=timezone.utc)+timedelta(days=7*w)
        weeks.append({'id':f'w{w}','start_utc':at.isoformat(),'end_exclusive_utc':(at+timedelta(days=7)).isoformat(),
            'history':[],'messages':[{'id':f'test:{w*100+i}','text':text,
                'publication_time':(at+timedelta(minutes=i+1)).isoformat()} for i,text in enumerate(texts)]})
    return {'instrument':'TEST!','channel':'synthetic',
        'worldview':{'state_as_of_utc':'2026-01-01T00:00:00Z',
                     'topics':[{'id':'test_driver','hypothesis':'Synthetic test hypothesis'}]},
        'criteria':{s:'Synthetic fixture criteria, no market analysis.' for s in p.STAGES},'weeks':weeks}


def row(stage,t):
    if stage=='selection':
        a='Q' if 'UNCERTAIN' in t['text'] else 'C' if 'CONTEXT' in t['text'] else 'D' if 'SKIP' in t['text'] else 'K'
        return {'i':t['i'],'a':a,'t':[0],**({'why':'Synthetic relevance uncertainty'} if a=='Q' else {})}
    if stage=='dedup':
        return {'i':t['i'],'n':'Q' if 'NOVELTY_Q' in t['text'] else 'N','p':None}
    pending='IMPACT_PENDING' in t['text']
    low='LOW' in t['text']
    return {'i':t['i'],'s':'P' if pending else 'L' if low else 'H','t':0,'d':'U','r':'U','k':'F','n':'N','c':'R','p':[],
        **({'why':'Synthetic impact uncertainty'} if pending else {'e':t['text'][:140],'why':'Synthetic impact'} if not low else {})}


class FakeTransport:
    def __init__(self):self.calls=[]
    def __call__(self,job):
        body,provider,key,output,timeout,reserve,context=job
        payload=json.loads(body['messages'][1]['content'])
        self.calls.append((context.copy(),copy.deepcopy(payload),copy.deepcopy(body)))
        results=[]
        for t in payload['targets']:
            text=t['text'];stage=context['stage'];phase=context['phase']
            if stage=='selection' and ('FAIL_SELECTION_ALWAYS' in text or 'FAIL_SELECTION_MAIN' in text and phase=='main'):continue
            if stage=='judge' and ('FAIL_JUDGE_ALWAYS' in text or 'FAIL_JUDGE_MAIN' in text and phase=='main'):continue
            if stage=='dedup' and 'FAIL_DEDUP_MAIN' in text and phase=='main':continue
            r=row(stage,t)
            if stage=='dedup' and 'FAIL_DEDUP_MAIN' in text:
                r={'i':t['i'],'n':'R','p':0,'q':['fact','fact']}
            results.append(r)
        result={**context,'raw':{'r':results},'body':body,'requested_provider':provider.slug,
            'actual_provider':provider.response_name,'advertised_quantization':provider.quantization or 'unknown',
            'started_at_utc':h.now(),'available_at_utc':h.now(),'worker_pid':os.getpid(),
            'usage':{'cost':.001,'cost_basis':'reported'}}
        h.save(Path(output),result)
        return result


class SlowFakeTransport(FakeTransport):
    def __call__(self,job):
        time.sleep(.03)
        return super().__call__(job)


def execute(tmp_path,data,transport=None,policy=None):
    fake=transport or FakeTransport()
    summary=h.run(data,tmp_path/'run','unused-private-key-path',policy or h.Policy(),execute=True,
        executor_factory=ThreadPoolExecutor,transport=fake)
    return summary,fake


def test_plan_only_never_reads_a_key_or_starts_an_executor(tmp_path):
    def forbidden(**k):pytest.fail('Plan must never create a pool')
    result=h.run(source(),tmp_path/'plan',None,execute=False,executor_factory=forbidden)
    assert result['LLM_calls']==0 and result['global_workers']==20
    recipe=h.load(tmp_path/'plan/recipe.json')
    assert recipe['passes']==['main','review'] and not recipe['review_of_review']
    assert not recipe['automatic_financing_review']
    assert not (tmp_path/'plan/requests').exists()
    assert h.Policy().max_transport_attempts==2


def test_compact_selection_projection_keeps_full_impact_patterns_for_judge(tmp_path):
    data=source()
    data['selection_worldview']=copy.deepcopy(data['worldview'])
    data['worldview']['topics'][0]['high_negative_patterns']=[{'text':'Synthetic broad economic shock'}]
    _,fake=execute(tmp_path,data)
    selection=next(payload for context,payload,_ in fake.calls if context['stage']=='selection')
    judge=next(payload for context,payload,_ in fake.calls if context['stage']=='judge')
    assert 'high_negative_patterns' not in selection['worldview']['topics'][0]
    assert judge['worldview']['topics'][0]['high_negative_patterns']==[{'text':'Synthetic broad economic shock'}]
    for field,value in [('state_as_of_utc','2026-01-02T00:00:00Z'),('instrument','WRONG!')]:
        changed=copy.deepcopy(data);changed['selection_worldview'][field]=value
        with pytest.raises(ValueError,match='Selection worldview'):h.freeze(changed,tmp_path/field,h.Policy())
    changed=copy.deepcopy(data);changed['selection_worldview']['topics'][0]['hypothesis']='Different hypothesis'
    with pytest.raises(ValueError,match='Selection worldview'):h.freeze(changed,tmp_path/'changed',h.Policy())


def test_one_main_then_one_failed_only_review_and_no_recursive_review(tmp_path):
    texts=['KEEP ok','KEEP FAIL_SELECTION_MAIN','KEEP FAIL_JUDGE_MAIN',
           'KEEP FAIL_JUDGE_ALWAYS','UNCERTAIN semantic','KEEP IMPACT_PENDING','KEEP NOVELTY_Q']
    result,fake=execute(tmp_path,source(texts))
    phases=[c[0]['phase'] for c in fake.calls]
    assert phases==sorted(phases,key=lambda x:('main','review').index(x))
    assert result['classification_counts']=={'high':4,'pending':2}
    assert result['topic_pending']==1 and result['dedup_pending_retained']==1
    assert not result['automatic_financing_review'] and not result['review_of_review']
    calls_for=lambda ident,stage:[c for c in fake.calls if c[0]['stage']==stage and ident in c[0]['source_ids'].values()]
    assert len(calls_for('test:0','selection'))==len(calls_for('test:0','judge'))==1
    assert [c[0]['phase'] for c in calls_for('test:1','selection')]==['main','review']
    assert [c[0]['phase'] for c in calls_for('test:1','dedup')]==['review']
    assert [c[0]['phase'] for c in calls_for('test:1','judge')]==['review']
    assert len(calls_for('test:3','judge'))==2
    assert len(calls_for('test:4','selection'))==1
    assert len(calls_for('test:5','judge'))==1
    repaired_selection=next(c for c in fake.calls if c[0]['phase']=='review' and c[0]['stage']=='selection')
    assert [t['i'] for t in repaired_selection[1]['targets']]==[1]
    assert all(c[0]['stage'] in p.STAGES for c in fake.calls)
    pending=[json.loads(s) for s in (tmp_path/'run/pending.jsonl').read_text().splitlines()]
    assert all(r['classification'] is None and r['pending'] for r in pending)
    failed=next(r for r in pending if r['id']=='test:3')
    assert failed['processing_status']=='processing_failed' and failed['processing_error']['phase']=='review'


def test_review_uses_original_earlier_context_and_only_failed_ids(tmp_path):
    _,fake=execute(tmp_path,source(['KEEP ok','KEEP FAIL_JUDGE_MAIN','KEEP later']))
    main=next(c for c in fake.calls if c[0]['stage']=='judge' and c[0]['phase']=='main')
    review=next(c for c in fake.calls if c[0]['stage']=='judge' and c[0]['phase']=='review')
    assert [t['i'] for t in review[1]['targets']]==[1]
    assert review[1]['targets']==[main[1]['targets'][1]]
    assert review[1]['earlier_evidence_updates']==main[1]['earlier_evidence_updates']
    assert review[2]['messages'][0]==main[2]['messages'][0]
    assert review[0]['source_ids']=={1:'test:1'}


def test_dedup_recovery_keeps_old_judgment_for_audit_promotes_earlier_root(tmp_path):
    result,fake=execute(tmp_path,source(['CONTEXT fact','KEEP fact FAIL_DEDUP_MAIN']))
    assert result['classification_counts']=={'high':1}
    output=[json.loads(s) for s in (tmp_path/'run/weeks/w0/judge.jsonl').read_text().splitlines()]
    assert next(r for r in output if r['id']=='test:1')['suppressed_after_dedup_review']
    assert not next(r for r in output if r['id']=='test:0')['suppressed_after_dedup_review']
    assert len([c for c in fake.calls if c[0]['stage']=='judge' and 'test:1' in c[0]['source_ids'].values()])==1


def test_twenty_global_workers_fairly_share_weeks_not_twenty_per_week(tmp_path):
    submitted=[]
    class SpyPool(ThreadPoolExecutor):
        def __init__(self,**kwargs):
            assert kwargs['max_workers']==20
            super().__init__(**kwargs)
        def submit(self,fn,job):
            submitted.append(job[-1].copy())
            return super().submit(fn,job)
    fake=FakeTransport()
    summary=h.run(source(['KEEP one'],nweeks=20),tmp_path/'run',None,execute=True,
        executor_factory=SpyPool,transport=fake)
    assert len({c['week'] for c in submitted[:20]})==20
    assert summary['global_peak_requests_this_invocation']==20
    assert all(v<=next(p.concurrency for p in h.Policy().providers if p.slug==k)
               for k,v in summary['provider_peak_this_invocation'].items())
    assert summary['classification_counts']=={'high':20}


def test_resume_completed_run_makes_no_more_calls_and_rejects_changed_recipe(tmp_path):
    data=source();summary,fake=execute(tmp_path,data)
    count=len(fake.calls)
    again=h.run(data,tmp_path/'run',None,execute=True,executor_factory=ThreadPoolExecutor,transport=fake)
    assert again==summary and len(fake.calls)==count
    changed=copy.deepcopy(data);changed['criteria']['judge']+=' changed'
    with pytest.raises(ValueError,match='Frozen run differs'):
        h.run(changed,tmp_path/'run',None,execute=False)
    saved=h.load(tmp_path/'run/summary.json');saved['raw_messages']=999;h.save(tmp_path/'run/summary.json',saved)
    with pytest.raises(ValueError,match='Corrupt completed'):
        h.run(data,tmp_path/'run',None,execute=True,transport=fake)


def test_unknown_interrupted_delivery_is_not_resent_on_resume(tmp_path):
    data,_=h.freeze(source(['KEEP one']),tmp_path/'run',h.Policy())
    week=h.Week(data['weeks'][0]);task=h.make_tasks(week,'selection','main',week.unique,data,h.Policy())[0]
    provider=h.Policy().providers[0];body=h.request_body(task,data,provider,h.Policy())
    h.save(tmp_path/'run/requests'/task.identity/'1.journal.json',
        {'provider':h.asdict(provider),'body':body,'task_hash':task.identity,'phase':'main'})
    fake=FakeTransport();dispatcher=h.Dispatcher(tmp_path/'run',data,h.Policy(),None,transport=fake)
    with ThreadPoolExecutor(max_workers=20) as pool:out=dispatcher.run([task],pool)[0]
    assert not fake.calls and out['errors'] and 'Interrupted request' in out['errors']['0']


def test_429_moves_attempt_to_another_provider_with_bounded_transport(tmp_path):
    class RateLimited(FakeTransport):
        def __call__(self,job):
            body,provider,key,output,timeout,reserve,context=job
            if context['stage']=='selection' and context['phase']=='main' and not self.calls:
                self.calls.append((context.copy(),json.loads(body['messages'][1]['content']),body))
                result={**context,'raw':None,'http_status':429,'retry_after_seconds':1,'error':'HTTP_429',
                    'requested_provider':provider.slug,'available_at_utc':h.now(),
                    'usage':{'cost':reserve,'cost_basis':'unknown_charge_reserve'}}
                h.save(Path(output),result);return result
            return super().__call__(job)
    result,fake=execute(tmp_path,source(['KEEP one']),RateLimited())
    first,second=fake.calls[:2]
    assert first[2]['provider']['only']!=second[2]['provider']['only']
    assert first[2]['messages']==second[2]['messages']
    assert result['classification_counts']=={'high':1} and result['unknown_charge_reserve_usd']==.02
    assert len([c for c in fake.calls if c[0]['phase']=='review'])==0


def test_transport_attempts_are_bounded_even_when_every_provider_fails(tmp_path):
    class Failed(FakeTransport):
        def __call__(self,job):
            body,provider,key,output,timeout,reserve,context=job
            self.calls.append((context.copy(),{},body))
            result={**context,'raw':None,'transient':True,'error':'URLError','available_at_utc':h.now(),
                    'usage':{'cost':reserve,'cost_basis':'unknown_charge_reserve'}}
            h.save(Path(output),result);return result
    result,fake=execute(tmp_path,source(['KEEP one']),Failed())
    assert len(fake.calls)==4  # two transport attempts in main, two in the sole review
    assert [c[0]['phase'] for c in fake.calls]==['main','main','review','review']
    assert result['topic_pending']==1 and not result['classification_counts']


def test_body_compact_no_reasoning_seed_or_hidden_fallback_and_price_capped(tmp_path):
    data,_=h.freeze(source(),tmp_path/'plan',h.Policy())
    week=h.Week(data['weeks'][0]);task=h.make_tasks(week,'selection','main',week.unique,data,h.Policy())[0]
    policy=h.Policy();provider=policy.providers[1];body=h.request_body(task,data,provider,policy)
    assert body['reasoning']=={'enabled':False} and 'seed' not in body
    assert body['provider']['only']==['relace'] and not body['provider']['allow_fallbacks']
    assert 'quantizations' not in body['provider']
    assert body['provider']['max_price']=={'prompt':.2,'completion':.6}
    assert body['max_tokens']==224 and body['max_tokens']<4000


@pytest.mark.parametrize('change',[
    {'workers':21},{'workers':1.5},{'batch_size':40},{'max_transport_attempts':3},{'timeout_seconds':120},
    {'providers':()},{'max_cost_usd':0},
])
def test_invalid_unbounded_policy_is_rejected(change):
    with pytest.raises(ValueError):replace(h.Policy(),**change)


def test_frozen_input_validation_and_existing_publication_guard(tmp_path):
    data=source();bad=copy.deepcopy(data)
    bad['weeks'][0]['messages'][0]['earlier_ids']=['test:1']
    with pytest.raises(ValueError,match='earlier candidates'):h.freeze(bad,tmp_path/'bad',h.Policy())
    root=tmp_path/'published';root.mkdir();(root/'manifest.json').write_text('{"preserve":true}')
    with pytest.raises(ValueError,match='non-harness'):h.freeze(data,root,h.Policy())
    assert (root/'manifest.json').read_text()=='{"preserve":true}'
    bad=copy.deepcopy(data);bad['worldview']['instrument']='OTHER!'
    with pytest.raises(ValueError,match='worldview'):h.freeze(bad,tmp_path/'other',h.Policy())


def test_real_transport_rejects_wrong_provider_and_never_records_secret(tmp_path,monkeypatch):
    key=tmp_path/'key.txt';key.write_text('unit-secret-do-not-log')
    response={'provider':'Wrong provider','usage':{'cost':.003},
        'choices':[{'finish_reason':'stop','message':{'content':'{"r":[]}'}}]}
    def fake(req,timeout):
        assert req.get_header('Authorization')=='Bearer unit-secret-do-not-log'
        return io.BytesIO(json.dumps(response).encode())
    monkeypatch.setattr(h.urllib.request,'urlopen',fake)
    provider=h.Policy().providers[0]
    record=h.http_once(({},provider,str(key),str(tmp_path/'response.json'),30,.02,{'phase':'main'}))
    assert record['raw'] is None and record['error']=='Unexpected provider; result refused'
    assert record['usage']['cost_basis']=='reported'
    assert 'unit-secret-do-not-log' not in (tmp_path/'response.json').read_text()


def test_judge_waves_remain_chronological_while_weeks_share_the_pool(tmp_path):
    texts=[f'KEEP synthetic {i}' for i in range(81)]
    _,fake=execute(tmp_path,source(texts))
    jobs=[c for c in fake.calls if c[0]['stage']=='judge']
    assert len(jobs)==5
    final=next(c for c in jobs if len(c[1]['targets'])==1)
    first_at=final[1]['targets'][0]['at']
    assert final[1]['earlier_evidence_updates']
    assert all(r['at']<first_at for r in final[1]['earlier_evidence_updates'])
    assert all(not c[1]['earlier_evidence_updates'] for c in jobs if c is not final)
    assert all(p['at']<=t['at'] for c in jobs for t in c[1]['targets'] for p in t['earlier'])


def test_same_day_raw_copies_inherit_relevance_without_extra_model_targets(tmp_path):
    data=source(['KEEP synthetic same','KEEP  synthetic SAME'])
    result,fake=execute(tmp_path,data)
    selections=[c for c in fake.calls if c[0]['stage']=='selection']
    assert len(selections)==1 and len(selections[0][1]['targets'])==1
    raw=[json.loads(s) for s in (tmp_path/'run/weeks/w0/routes.jsonl').read_text().splitlines()]
    assert raw[1]['exact_text_relevance_inherited'] and raw[1]['selection_input_id']=='test:0'
    assert result['raw_messages']==2 and result['classification_counts']=={'high':1}


def test_spawned_processes_use_independent_mock_request_streams(tmp_path):
    summary=h.run(source(['KEEP synthetic'],nweeks=20),tmp_path/'run',None,h.Policy(workers=2),
        execute=True,transport=SlowFakeTransport())
    ledger=[h.load(p) for p in (tmp_path/'run/requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    assert len({r['worker_pid'] for r in ledger})==2
    assert os.getpid() not in {r['worker_pid'] for r in ledger}
    assert summary['global_peak_requests_this_invocation']==2 and summary['requests']==60
