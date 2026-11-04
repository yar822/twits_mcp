import json
from pathlib import Path
import pytest
from worldview_create.transport_supervisor_v2 import supervise,save,read
from research.llm_benchmarks.worldview_budget_execution_v1 import ExecutionFailure

@pytest.fixture
def job(tmp_path):
    save(tmp_path/'protocol.json',{'effective_settings':{'transport_no_progress_seconds':60,'transport_cycle_wait_seconds':10,'max_transport_recoveries':3}})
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

def test_inherits_failed_cycle_wait_before_direct_dispatch(job):
    save(job/'continuation_parent.json',{'no_progress_deadline':1060,'retry_state':{
        'generation':4,'phase':'waiting_next_cycle','cycle_attempts':3,'next_cycle_at':1010}})
    at=[1000.];starts=[]
    def once(*a,**kw):starts.append(at[0]);return {'status':'draft_saved'}
    result=supervise(job,'construct',None,once,clock=lambda:at[0],sleep=lambda s:at.__setitem__(0,at[0]+s),recover=lambda *a:{'status':'not_stopped'})
    assert result['status']=='draft_saved'and starts==[1010]
    assert read(job/'outputs/transport_supervisor.json')['stages']['construct']['imported_generations']==3

@pytest.mark.parametrize('fatal,expected',[(None,'not_stopped'),({'code':'transport_exhausted','status':None},'not_stopped'),({'code':'quota','status':429},'protected_stop')])
def test_direct_gate_does_not_probe_or_change_shared_stop(job,fatal,expected):
    from worldview_create.transport_supervisor_v2 import health
    from llm_backend import rate_limit
    runtime=job/'rate';rate_limit.RUNTIME_DIRECTORY=runtime
    key=job/'dummy.txt';key.write_text('offline_dummy_0123456789')
    directory=rate_limit.api_key_rate_directory('zcode_cli',key.read_text());directory.mkdir(parents=True)
    save(directory/'state.json',{'fatal':fatal});before=(directory/'state.json').read_bytes()
    assert health(job,key,{'shared_rate_runtime_directory':str(runtime)},1060)['status']==expected
    assert (directory/'state.json').read_bytes()==before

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
