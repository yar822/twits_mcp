"""Shared scheduler tests: no provider requests or real headline classification."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import importlib
import json
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

from llm_backend.pool import PoolPolicy, ProviderRoute, Request, RequestDispatcher, worker_pool, digest
from llm_backend.files import save
from llm_backend.prompt_layout import FIXED


def policy(**kwargs):
    return PoolPolicy('zcode_cli','GLM-5.3',(ProviderRoute('zcode-cli','Z.ai',2),),**kwargs)


def request(index,group=None):
    return Request(digest({'synthetic':index}),group or str(index),context={'index':index})


def body(task,provider):
    return {'model':'GLM-5.3','max_tokens':100,'messages':[
        {'role':'system','content':'Shared synthetic instructions.'},
        {'role':'user','content':json.dumps(task.context)}]}


class FakeTransport:
    def __init__(self,fail=False):self.calls=[];self.events=[];self.lock=threading.Lock();self.fail=fail
    def __call__(self,job):
        prepared,provider,_key,path,_timeout,_reserve,context=job
        with self.lock:self.calls.append(job);self.events.append(('start',context['task_hash']))
        time.sleep(.02)
        response={**context,'body':prepared,'requested_provider':provider.slug,
                  'actual_provider':provider.response_name,'http_status':200,
                  'raw':None if self.fail else {'ok':True},'error':'Synthetic failure' if self.fail else None,
                  'available_at_utc':'2026-10-24T00:00:00Z','usage':{'cost':0}}
        save(Path(path),response)
        with self.lock:self.events.append(('end',context['task_hash']))
        return response


def test_canonical_worldview_import_and_inheritance():
    old=importlib.import_module('twits_mcp.worldview_harness')
    new=importlib.import_module('worldview_judge.harness')
    assert old is new
    assert issubclass(new.Dispatcher,RequestDispatcher)
    assert new.Provider is ProviderRoute


def test_direct_request_pool_caps_order_and_no_domain_schema(tmp_path):
    fake=FakeTransport();tasks=[request(i) for i in range(6)]
    dispatcher=RequestDispatcher(tmp_path,policy(workers=3),None,body_factory=body,transport=fake)
    with worker_pool(3,executor_factory=ThreadPoolExecutor) as pool:out=dispatcher.run(tasks,pool)
    assert [o['task_hash'] for o in out]==[t.identity for t in tasks]
    assert all(o['status']=='completed' for o in out)
    assert dispatcher.peak==2 and dispatcher.provider_peak['zcode-cli']==2
    assert all('week' not in j[-1] and 'stage' not in j[-1] and 'source_ids' not in j[-1] for j in fake.calls)
    assert dispatcher.requests==6


def test_shared_prefix_warms_once_and_resume_reuses_original_outcomes(tmp_path):
    fake=FakeTransport();tasks=[request(i) for i in range(4)];p=policy(prompt_layout=FIXED)
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        first=RequestDispatcher(tmp_path,p,None,body_factory=body,transport=fake).run(tasks,pool)
    assert fake.events[:2]==[('start',tasks[0].identity),('end',tasks[0].identity)]
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        second=RequestDispatcher(tmp_path,p,None,body_factory=body,transport=fake).run(tasks,pool)
    assert first==second and len(fake.calls)==4


def test_finite_budget_is_reserved_before_transport(tmp_path):
    fake=FakeTransport();d=RequestDispatcher(tmp_path,policy(max_cost_usd=.01),None,body_factory=body,transport=fake)
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        with pytest.raises(RuntimeError,match='budget'):d.run([request(1)],pool)
    assert not fake.calls


def test_interrupted_journal_is_pending_without_resend(tmp_path):
    fake=FakeTransport();task=request(1);p=policy()
    save(tmp_path/'requests'/task.identity/'1.journal.json',
         {'task_hash':task.identity,'provider':{'slug':'zcode-cli','response_name':'Z.ai','concurrency':2,'quantization':None},
          'body':body(task,p.providers[0]),'phase':'main'})
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        result=RequestDispatcher(tmp_path,p,None,body_factory=body,transport=fake).run([task],pool)[0]
    assert result['status']=='pending' and 'Interrupted request' in result['error'] and not fake.calls


def test_pending_result_does_not_implicitly_create_a_review(tmp_path):
    fake=FakeTransport(fail=True);tasks=[request(1)]
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        out=RequestDispatcher(tmp_path,policy(),None,body_factory=body,transport=fake).run(tasks,pool)
    assert out[0]['status']=='pending' and len(fake.calls)==1
    assert not list((tmp_path/'batches').glob('*/review.json'))


def test_duplicate_requests_rejected_before_any_send(tmp_path):
    fake=FakeTransport();task=request(1)
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        with pytest.raises(ValueError,match='Unique Request'):
            RequestDispatcher(tmp_path,policy(),None,body_factory=body,transport=fake).run([task,task],pool)
    assert not fake.calls and not (tmp_path/'requests').exists()


def test_selected_model_and_route_cannot_be_changed_by_body_builder(tmp_path):
    fake=FakeTransport()
    def wrong(task,provider):return {**body(task,provider),'model':'another-model'}
    with worker_pool(2,executor_factory=ThreadPoolExecutor) as pool:
        with pytest.raises(ValueError,match='selected model'):
            RequestDispatcher(tmp_path,policy(),None,body_factory=wrong,transport=fake).run([request(1)],pool)
    assert not fake.calls
    with pytest.raises(ValueError,match='route differs'):
        replace(policy(),providers=(ProviderRoute('another-provider','Other',2),))


@pytest.mark.parametrize('kwargs',[{'workers':9},{'max_transport_attempts':2},
                                  {'backend':'unknown'},{'max_cost_usd':float('nan')}])
def test_invalid_policy_rejected(kwargs):
    with pytest.raises(ValueError):replace(policy(),**kwargs)


def test_legacy_src_only_import_and_cli_help(tmp_path):
    root=Path(__file__).resolve().parents[1]
    code=f"import sys;sys.path.insert(0,{str(root/'src')!r});import twits_mcp.worldview_harness as old;import worldview_judge.harness as new;assert old is new"
    proc=subprocess.run([sys.executable,'-I','-S','-c',code],cwd=tmp_path,capture_output=True,text=True,timeout=20)
    assert proc.returncode==0,proc.stderr
    proc=subprocess.run([sys.executable,'-m','twits_mcp.worldview_harness','--help'],cwd=root,capture_output=True,text=True,timeout=20)
    assert proc.returncode==0 and '--plan' in proc.stdout,proc.stderr
