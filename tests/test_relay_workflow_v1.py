import importlib.util
import json
from pathlib import Path
import pytest
import subprocess
from twits_mcp import workflow_settings as settings
from research.llm_benchmarks.register_relay_v1 import candidate
from worldview_judge import unattended_v12 as driver
from llm_backend import rate_limit

ROOT=Path(__file__).resolve().parents[1]

def test_shared_scheduler_policy_and_fairness():
    p=subprocess.run([rate_limit.NODE,str(Path(__file__).with_name('test_task_scheduler_v1.cjs'))],capture_output=True,text=True)
    assert p.returncode==0,p.stderr

def test_three_processes_share_one_api_budget():
    p=subprocess.run([rate_limit.NODE,str(Path(__file__).with_name('test_scheduler_multiprocess_v1.cjs'))],capture_output=True,text=True,timeout=30)
    assert p.returncode==0,p.stderr

def test_large_plan_prefetch_is_bounded_and_does_not_occupy_api(tmp_path):
    from worldview_judge.unattended_state_v2 import State
    from worldview_judge.scheduled_tasks_v2 import Tasks
    from llm_backend.files import save
    save(tmp_path/'protocol.json',dict(effective_settings={'max_correction_rounds':3}))
    state=State(tmp_path);sources=[dict(source_id=i,text='Original',metadata={})for i in range(1,1001)];state.initialize(sources)
    config=dict(batch_size=20,batch_max_bytes=50000,concurrency_cap=10)
    manager=Tasks(state,{r['id']:r for r in state.all_sources()},config,driver.batch_ids);scheduler=FakeScheduler()
    manager.queue(scheduler,'job',lambda:1000)
    assert len(scheduler.tasks)==20 and len(manager.all())==50 and not scheduler.leases
    state.close()

def test_stop_arriving_during_queueing_prevents_any_new_admission(prepared):
    run,_=prepared;flag=[False]
    class StopScheduler(FakeScheduler):
        def call(self,op,*args):
            if op=='enqueue':flag[0]=True
            return super().call(op,*args)
    scheduler=StopScheduler()
    result=driver.run_engine(run,scheduler=scheduler,stop_requested=lambda:flag[0],send=lambda *a:(_ for _ in()).throw(AssertionError('No executor allowed')))
    assert result['status']=='stopped_after_active'and scheduler.counter==0

@pytest.fixture
def prepared(tmp_path):
    project=tmp_path/'project';project.mkdir();config=candidate()
    for entry in config['resources'].values():
        source=ROOT/entry['path'];target=project/entry['path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    settings.promote(config,instrument='gold',reason='Offline scheduler fixture',project=project)
    source=project/'sources.jsonl'
    driver.write_rows(source,[dict(source_id=i,text=f'Original event {i}',publication_time='2025-10-20T12:00:00Z')for i in range(1,62)])
    run=project/'run';driver.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    return run,project

class FakeScheduler:
    def __init__(self,clock=None):self.tasks={};self.leases={};self.limit=1;self.counter=0;self.peak=0;self.clock=clock or __import__('time').time
    def call(self,op,*a):
        if op=='register':self.limit=a[2];return {}
        if op=='enqueue':self.tasks.setdefault(a[0]['id'],dict(a[0],status='queued'));return {}
        if op=='admit':
            active=sum(l['active']for l in self.leases.values())
            if active>=self.limit:return dict(status='waiting_capacity')
            t=next((t for t in self.tasks.values()if t['status']=='queued'and t['eligibleAt']<=self.clock()*1000),None)
            if not t:return dict(status='no_eligible_task')
            self.counter+=1;lease=dict(id=str(self.counter),taskId=t['id'],active=True);self.leases[lease['id']]=lease;t['status']='admitted';self.peak=max(self.peak,active+1)
            return dict(status='admitted',lease=lease)
        if op=='release':self.leases[a[0]]['active']=False;return {}
        if op=='healthy':return {}
        if op=='cancel':self.tasks[a[0]]['status']='cancelled';return {}
        if op=='snapshot':return dict(leases=[l for l in self.leases.values()if l['active']])
        if op=='task':return dict(task=self.tasks.get(a[0]))
        raise AssertionError(op)

def test_json_recovery_creates_postpass_tasks_outside_api_capacity(prepared):
    run,project=prepared;scheduler=FakeScheduler()
    spec=importlib.util.spec_from_file_location('scheduled_fake',Path(__file__).with_name('test_unattended_judge_v3.py'));h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    from threading import Barrier
    barrier=Barrier(2)
    def response(sources,phase,n):
        if phase=='initial'and sources[0]['source_id']in(21,41):barrier.wait(timeout=10)
        return dict(text='{"results":[')if phase=='initial'and any(s['source_id']==21 for s in sources)else{}
    fake=h.FakeTransport(response)
    def send(run,p,token,phase,sources,key,admission):
        from llm_backend.execution import execute,ExecutionConfig,ExecutionFailure
        c=p['effective_settings'];config=ExecutionConfig(backend=c['backend'],model=c['model'],provider_slug=c['provider_slug'],provider_response_name=c['provider_response_name'])
        user=('The prior technical validation failed.\n\n'if phase=='correction'else'')+json.dumps(dict(sources=sources))
        try:return execute(config,[dict(role='system',content=(run/p['system_prefix']).read_text(encoding='utf8')),dict(role='user',content=user)],root=run/'requests'/token/'execution',provenance=dict(protocol_sha256=driver.sha(run/'protocol.json'),request_token=token,phase=phase),transport=fake)
        except ExecutionFailure as e:return e.record
        finally:scheduler.call('release',admission['id'],{})
    result=driver.run_engine(run,send=send,scheduler=scheduler)
    assert result['accepted']==61 and result['pending']==0 and all(result['audit'].values())
    phases=[r['phase']for r in fake.calls];assert phases[-1]=='correction'and phases.count('correction')==1
    assert scheduler.peak>=2
    calls=len(fake.calls);assert driver.run_engine(run,send=send,scheduler=scheduler)['accepted']==61;assert len(fake.calls)==calls
    assert not any(l['active']for l in scheduler.leases.values())

@pytest.mark.parametrize('safe',[True,False])
def test_retry_delay_does_not_block_other_initial_tasks_and_unknown_is_held(prepared,safe):
    import time
    from llm_backend.files import save,now
    run,project=prepared;clock=[time.time()];scheduler=FakeScheduler(lambda:clock[0])
    spec=importlib.util.spec_from_file_location('scheduled_retry_fake',Path(__file__).with_name('test_unattended_judge_v3.py'));h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    normal=h.FakeTransport(lambda *a:{});calls=[]
    def transport(args):
        body,provider,key,output,timeout,reserve,context=args;sources=json.loads(body['messages'][1]['content'].split('\n\n')[-1])['sources'];calls.append(sources[0]['source_id'])
        if len(calls)>1:return normal(args)
        f=Path(output).with_suffix('');f.mkdir(parents=True);(f/'response_text.txt').write_text('');save(f/'response_metadata.json',dict(stop_reason=None))
        (f/'audit.jsonl').write_text('\n'.join(json.dumps(e)for e in [dict(event='guard_installed'),dict(event='model_request'),dict(event='transport_error',safePreSend=safe)])+'\n')
        return dict(raw=None,http_status=None,delivery_status='not_sent'if safe else'unknown',timed_out=False,available_at_utc=now(),inference_requests=1,connection_attempts=1,fatal_backend=True)
    def send(run,p,token,phase,sources,key,lease):
        from llm_backend.execution import execute,ExecutionConfig,ExecutionFailure
        config=ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI')
        try:return execute(config,[dict(role='system',content=(run/p['system_prefix']).read_text(encoding='utf8')),dict(role='user',content=json.dumps(dict(sources=sources)))],root=run/'requests'/token/'execution',provenance=dict(protocol_sha256=driver.sha(run/'protocol.json'),request_token=token,phase=phase),transport=transport)
        except ExecutionFailure as e:return e.record
        finally:scheduler.call('release',lease['id'],{})
    result=driver.run_engine(run,send=send,scheduler=scheduler,clock=lambda:clock[0],sleep=lambda sec:clock.__setitem__(0,clock[0]+sec))
    assert all(result['audit'].values())
    if safe:
        assert result['accepted']==61 and calls[0]==1 and calls[-1]==1
        assert 21 in calls[1:-1]and 41 in calls[1:-1]
    else:assert result['accepted']==41 and result['held']==20 and calls.count(1)==1
