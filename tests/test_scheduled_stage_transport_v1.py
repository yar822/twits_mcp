from pathlib import Path
import json
import subprocess
from llm_backend import rate_limit
from llm_backend.scheduled_stage_transport_v1 import ZCodeCLI

ROOT=Path(__file__).resolve().parents[1]

def test_one_connection_guard_releases_slot_before_local_repair():
    p=subprocess.run([rate_limit.NODE,str(Path(__file__).with_name('test_scheduled_guard_v1.cjs'))],capture_output=True,text=True,timeout=30)
    assert p.returncode==0,p.stderr

def test_constructor_stage_waits_outside_api_then_executes_once(tmp_path,monkeypatch):
    import llm_backend.scheduled_stage_transport_v1 as m
    events=[]
    class Scheduler:
        def __init__(self,*a):self.waits=0
        def call(self,op,*a):
            events.append(op)
            if op=='admit':
                self.waits+=1
                return dict(status='waiting_capacity')if self.waits<3 else dict(status='admitted',lease={'id':'lease'})
            return {}
    class Executor:
        def __init__(self,**kw):assert kw['max_connect_attempts']==1 and kw['scheduler_lease']=='lease'
        def __call__(self,args):
            events.append('execute');folder=Path(args[3]).with_suffix('');folder.mkdir()
            (folder/'audit.jsonl').write_text(json.dumps(dict(event='model_response',status=200))+'\n')
            (folder/'response_metadata.json').write_text(json.dumps(dict(stop_reason='end_turn')))
            return dict(raw={'ok':True},http_status=200,delivery_status='http_response_received',connection_attempts=1,inference_requests=1)
    monkeypatch.setattr(m,'Scheduler',Scheduler);monkeypatch.setattr(m,'Executor',Executor);monkeypatch.setattr(m.time,'sleep',lambda x:None)
    monkeypatch.setattr(m.rate_limit,'api_key_rate_directory',lambda *a:tmp_path/'gate')
    key=tmp_path/'dummy.txt';key.write_text('offline_dummy_key_0123456789')
    profile=json.loads((ROOT/'config/backend_scheduler_v1.json').read_bytes())
    output=tmp_path/'attempt.json'
    result=ZCodeCLI(profile,'constructor')(({},None,key,output,1200,0,dict(task_hash='task')))
    assert result['raw']=={'ok':True}and events.count('execute')==1 and events.index('execute')>events.index('admit')
    assert events[-1]=='healthy'
