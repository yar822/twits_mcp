import json
from pathlib import Path
import pytest
from worldview_create.transport_supervisor_v1 import supervise,save,read
from research.llm_benchmarks.worldview_budget_execution_v1 import ExecutionFailure

@pytest.fixture
def job(tmp_path):
    save(tmp_path/'protocol.json',{'effective_settings':{'transport_no_progress_seconds':60,'transport_cycle_wait_seconds':10}})
    return tmp_path

def test_cycles_retain_deadline_and_wait_automatically(job):
    at=[1000.];calls=[]
    def recovery(*a):calls.append(at[0]);return {'status':'cycle_exhausted'}
    result=supervise(job,'construct',None,lambda *a,**k:pytest.fail('No inference'),clock=lambda:at[0],sleep=lambda s:at.__setitem__(0,at[0]+s),recover=recovery)
    assert result['status']=='no_progress_timeout'and calls==[1000,1010,1020,1030,1040,1050]
    assert read(job/'outputs/transport_supervisor.json')['no_progress_deadline']==1060
    assert supervise(job,'construct',None,lambda *a,**k:pytest.fail('Expired'),clock=lambda:at[0],recover=recovery)['status']=='no_progress_timeout'

def test_parent_deadline_and_protected_stop(job):
    save(job/'continuation_parent.json',{'no_progress_deadline':1001})
    result=supervise(job,'construct',None,lambda *a,**k:pytest.fail('Protected'),clock=lambda:1000,recover=lambda *a:{'status':'protected_stop'})
    assert result['status']=='protected_stop'
    assert read(job/'outputs/transport_supervisor.json')['no_progress_deadline']==1001

@pytest.mark.parametrize('safe',[True,False])
def test_only_proven_unsent_is_retried(job,safe):
    calls=[]
    def execute(config,messages,**kw):
        calls.append(1)
        if len(calls)>1:return {'status':'draft_saved'}
        folder=kw['root']/'requests'/'request1'/'attempt';folder.mkdir(parents=True)
        (folder/'audit.jsonl').write_text('\n'.join(json.dumps(e)for e in [{'event':'guard_installed'},{'event':'rate_slot'},{'event':'model_request'},{'event':'transport_error','safePreSend':safe}]))
        (folder/'response_text.txt').write_text('');save(folder/'response_metadata.json',{});(folder/'stderr.redacted.txt').write_text('presend')
        raise ExecutionFailure('request1',{'status':'failed','attempt':{'delivery_status':'not_sent'if safe else'unknown'}})
    def once(run,stage,key,**kw):return kw['execute_fn'](None,None,provenance={})
    result=supervise(job,'construct',None,once,clock=lambda:1000,recover=lambda *a:{'status':'not_stopped'},execute=execute)
    assert len(calls)==(2 if safe else 1)
    assert result['status']==('draft_saved'if safe else'held_uncertain_delivery')
    if safe:
        again=supervise(job,'construct',None,lambda *a,**k:pytest.fail('Already completed'),clock=lambda:1000)
        assert again==result
