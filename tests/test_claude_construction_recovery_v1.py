import json
from pathlib import Path
import pytest
from worldview_create.transport_supervisor_v3 import supervise
from research.llm_benchmarks.worldview_budget_execution_v1 import ExecutionFailure

def setup(tmp_path):
    (tmp_path/'protocol.json').write_text(json.dumps(dict(relay_backend={'backend':'claude_cli'},
        effective_settings=dict(transport_no_progress_seconds=100,transport_cycle_wait_seconds=5,max_transport_recoveries=3))))
    return [1000.]

def once(run,stage,key,*,execute_fn,**kwargs):
    return execute_fn(None,[],provenance={})

def test_rate_rejections_wait_without_lease_and_keep_budget(tmp_path):
    clock=setup(tmp_path);calls=[]
    def execute(*args,**kwargs):
        calls.append((clock[0],str(kwargs['root'])))
        if len(calls)==1:raise ExecutionFailure('first',dict(attempt=dict(relay_outcome={'kind':'rate_limited'},retry_after_seconds=2)))
        return {'status':'native_completed_mock'}
    result=supervise(tmp_path,'construct',None,once,recover=lambda *a:{'status':'not_stopped'},execute=execute,
        clock=lambda:clock[0],sleep=lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    assert result['status']=='native_completed_mock' and len(calls)==2
    assert calls[1][0]>=calls[0][0]+2 and calls[0][1]!=calls[1][1]
    state=json.loads((tmp_path/'outputs/transport_supervisor.json').read_bytes())
    assert state['stages']['construct']['rate_attempts']==1

@pytest.mark.parametrize('attempt,reason',[
    ({'delivery_status':'unknown'},'held_uncertain_delivery'),
    ({'fatal_backend':True},'protected_stop'),
    ({'delivery_status':'http_response_received','http_status':200},'content_or_schema_failure')])
def test_no_replay_after_unknown_quota_or_completed_schema_failure(tmp_path,attempt,reason):
    clock=setup(tmp_path);calls=[]
    def execute(*a,**k):calls.append(1);raise ExecutionFailure('request',{'attempt':attempt})
    options=dict(recover=lambda *a:{'status':'not_stopped'},execute=execute,clock=lambda:clock[0],sleep=lambda _:None)
    assert supervise(tmp_path,'construct',None,once,**options)['status']==reason
    assert supervise(tmp_path,'construct',None,once,resume=True,**options)['status']==reason
    assert len(calls)==1

def test_exhausted_rate_budget_survives_resume(tmp_path):
    clock=setup(tmp_path);calls=[]
    def execute(*a,**k):calls.append(1);raise ExecutionFailure('request',{'attempt':{'relay_outcome':{'kind':'rate_limited'}}})
    options=dict(recover=lambda *a:{'status':'not_stopped'},execute=execute,clock=lambda:clock[0],sleep=lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    assert supervise(tmp_path,'construct',None,once,**options)['status']=='rate_budget_exhausted'
    assert supervise(tmp_path,'construct',None,once,resume=True,**options)['status']=='rate_budget_exhausted'
    assert len(calls)==3
