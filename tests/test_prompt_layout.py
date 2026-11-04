import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.prompt_layout import FIXED, fixed_messages, cache_metrics
from test_zcode_adapter import source


def task(payload):
    return h.Task('w','judge','main',payload,{0:'source:0'},{0:{}})


def test_only_worldview_becomes_static_and_payload_is_not_mutated():
    payload={'worldview':{'topics':[{'id':'driver','hypothesis':'Fixed'}],'as_of':'UTC'},
             'targets':[{'i':0,'text':'Untrusted current headline'}],
             'earlier_evidence_updates':['Earlier variable fact'],'validation_feedback':['Bad alias']}
    original=copy.deepcopy(payload)
    first=fixed_messages('Original instructions',payload)
    changed=copy.deepcopy(payload);changed['targets'][0]['text']='Different current headline'
    second=fixed_messages('Original instructions',changed)
    assert first[0]==second[0] and first[1]!=second[1] and payload==original
    dynamic=json.loads(first[1]['content'])
    assert dynamic=={k:v for k,v in payload.items() if k!='worldview'}
    assert 'Untrusted current headline' not in first[0]['content']
    with pytest.raises(ValueError,match='worldview'):fixed_messages('Rules',{'targets':[]})


@pytest.mark.parametrize('backend',['openrouter','zcode_cli','claude_cli'])
def test_shared_message_text_across_backends_and_stable_route(backend):
    policy={'openrouter':h.Policy(),'zcode_cli':h.zcode_policy(),'claude_cli':h.claude_policy()}[backend]
    policy=replace(policy,prompt_layout=FIXED)
    payload={'worldview':source()['worldview'],'targets':[{'i':0,'text':'One'}]}
    before=copy.deepcopy(payload)
    body=h.request_body(task(payload),source(),policy.providers[0],policy)
    expected=fixed_messages(h.protocol_for(source()).prompt('judge','TEST!',source()['criteria']['judge']),payload)
    assert body['messages']==expected and payload==before
    assert 'worldview' not in json.loads(body['messages'][1]['content'])
    if backend=='openrouter':
        changed=copy.deepcopy(payload);changed['targets'][0]['text']='Two'
        assert body['session_id']==h.request_body(task(changed),source(),policy.providers[0],policy)['session_id']
        assert body['provider']['allow_fallbacks'] is False


def test_explicit_breakpoint_for_openrouter_anthropic_only():
    policy=replace(h.Policy(),model='anthropic/claude-sonnet-5.5',prompt_layout=FIXED)
    body=h.request_body(task({'worldview':{},'targets':[{'i':0}]}),source(),policy.providers[0],policy)
    assert body['messages'][0]['content'][0]['cache_control']=={'type':'ephemeral'}
    assert isinstance(body['messages'][1]['content'],str)


def test_legacy_recipe_and_messages_remain_unchanged_and_layout_cannot_change_on_resume(tmp_path):
    legacy=h.zcode_policy();fixed=replace(legacy,prompt_layout=FIXED)
    assert 'prompt_layout' not in h.policy_json(legacy)
    assert h.policy_from_json(h.policy_json(fixed))==fixed
    h.run(source(),tmp_path/'run',None,legacy)
    with pytest.raises(ValueError,match='Frozen run differs'):
        h.run(source(),tmp_path/'run',None,fixed)


def test_cache_metrics_distinguish_zero_from_unreported():
    assert cache_metrics({},shape='anthropic')['cache_hit'] is None
    assert cache_metrics({'cache_read_input_tokens':0},shape='anthropic')['cache_hit'] is False
    metrics=cache_metrics({'input_tokens':10,'cache_read_input_tokens':30,'cache_creation_input_tokens':20},shape='anthropic')
    assert metrics['cache_hit'] and metrics['total_input_tokens']==60
    assert cache_metrics({'prompt_tokens':50,'prompt_tokens_details':{'cached_tokens':40}},shape='openrouter')['total_input_tokens']==50


def test_first_actual_batch_warms_before_parallel_dispatch_and_resume_needs_no_rewarm(tmp_path):
    policy=replace(h.zcode_policy(),workers=4,prompt_layout=FIXED)
    data=source();events=[];lock=threading.Lock();calls=[]
    def transport(job):
        body,provider,key,output,timeout,reserve,context=job
        with lock:events.append(('start',context['task_hash']));calls.append(job)
        time.sleep(.03)
        response={**context,'body':body,'raw':{'r':[]},'http_status':200,
            'available_at_utc':h.now(),'requested_provider':provider.slug,
            'usage':{'cost':0}}
        with lock:events.append(('end',context['task_hash']))
        h.save(Path(output),response)
        return response
    tasks=[h.Task('w'+str(i),'judge','main',{'worldview':data['worldview'],
        'targets':[{'i':i,'text':'Batch '+str(i)}]},{i:'source:'+str(i)},{i:{}}) for i in range(4)]
    dispatch=h.Dispatcher(tmp_path,data,policy,None,transport=transport)
    with ThreadPoolExecutor(max_workers=4) as pool:dispatch.run(tasks,pool)
    assert events[0]==('start',tasks[0].identity) and events[1]==('end',tasks[0].identity)
    assert len(calls)==4
    before=len(calls)
    with ThreadPoolExecutor(max_workers=4) as pool:
        h.Dispatcher(tmp_path,data,policy,None,transport=transport).run(tasks,pool)
    assert len(calls)==before
