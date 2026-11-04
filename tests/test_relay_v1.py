"""Real local RPC tests with synthetic tasks; no external/model requests."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import urllib.request
import uuid
import pytest
from llm_backend.rate_limit import NODE
from llm_backend.relay.client import Scheduler
from hashlib import sha256

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def relay(tmp_path):
    for name in ['server.cjs','scheduler.cjs','manifest.json']:
        target=tmp_path/'llm_backend/relay/releases/relay-1.0.0'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'llm_backend/relay/releases/relay-1.0.0'/name,target)
    (tmp_path/'config').mkdir();config=json.loads((ROOT/'config/relay.json').read_bytes())
    (tmp_path/'config/relay.json').write_text(json.dumps(config))
    policy=json.loads((ROOT/'config/relay_policy.json').read_bytes());policy.update(startConcurrency=2,maxConcurrency=2,normalIntervalMs=1)
    (tmp_path/'config/relay_policy.json').write_text(json.dumps(policy))
    gate=tmp_path/'llm_backend/runtime/zcode_cli/credentials'/('a'*64);gate.mkdir(parents=True)
    command=[NODE,str(tmp_path/'llm_backend/relay/releases/relay-1.0.0/server.cjs'),str(tmp_path/'config/relay.json')]
    proc=subprocess.Popen(command,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    endpoint=tmp_path/'llm_backend/runtime/relay/endpoint.json'
    for _ in range(100):
        if endpoint.exists():break
        if proc.poll()is not None:raise AssertionError(proc.communicate()[1].decode())
        time.sleep(.03)
    assert endpoint.exists()
    yield Scheduler(gate,endpoint=endpoint),proc,command,endpoint
    proc.kill();proc.communicate(timeout=10)

def raw(endpoint,payload):
    ep=json.loads(endpoint.read_bytes());request=urllib.request.Request(f"http://127.0.0.1:{ep['port']}/rpc",data=json.dumps(payload).encode(),headers={'Authorization':'Bearer '+ep['token']})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=10)as response:return json.load(response)

def test_singleton_and_atomic_rpc_replay(relay):
    client,proc,command,endpoint=relay
    duplicate=subprocess.run(command,capture_output=True,timeout=10)
    assert duplicate.returncode!=0 and b'live owner'in duplicate.stderr
    client.call('register','judge',os.getpid(),2)
    for i in range(3):client.call('enqueue',dict(id=str(i),jobId='judge',eligibleAt=0))
    payload=dict(contract='relay-rpc-v1',request_id=str(uuid.uuid4()),directory=client.directory,operation='admit',args=['judge'])
    first=raw(endpoint,payload);second=raw(endpoint,payload)
    assert first==second and first['status']=='admitted'
    assert first['lease']['relay']['release']=='relay-1.0.0'
    assert len(client.call('snapshot')['leases'])==1
    payload['operation']='snapshot';payload['args']=[]
    assert raw(endpoint,payload)['status']=='relay_error'

def test_global_budget_shared_across_jobs_and_release_before_repair(relay):
    client,_,_,_=relay
    for name in ['judge','construction']:
        client.call('register',name,os.getpid(),2)
        client.call('enqueue',dict(id=name,jobId=name,eligibleAt=0))
    a=client.call('admit','judge');b=client.call('admit','construction')
    assert a['status']==b['status']=='admitted'
    assert client.call('admit','judge')['status']=='waiting_capacity'
    assert client.call('begin',a['lease']['id'],os.getpid())['status']=='started'
    client.call('release',a['lease']['id'],dict(kind='http_complete'))
    assert len(client.call('snapshot')['leases'])==1

def test_client_fails_closed_without_service(tmp_path):
    with pytest.raises(RuntimeError,match='no local scheduler fallback'):
        Scheduler(tmp_path,endpoint=tmp_path/'missing.json').call('snapshot')

def test_real_node_guard_uses_rpc_and_records_release(relay):
    client,_,_,_=relay
    result=subprocess.run([NODE,str(ROOT/'tests/test_relay_guard_v1.cjs'),client.directory],capture_output=True,text=True,timeout=20)
    assert result.returncode==0,result.stderr
    events=[json.loads(line)for line in(Path(client.directory)/'audit.jsonl').read_text().splitlines()]
    sent=next(e for e in events if e['event']=='model_request')
    assert sent['relay']['release']=='relay-1.0.0'
    assert not client.call('snapshot')['leases']

def test_new_snapshots_freeze_clients_not_server():
    from research.llm_benchmarks.register_relay_v1 import candidate
    active=candidate()
    for name in ['worldview_judging','worldview_creation']:
        workflow=active['instruments']['gold']['workflows'][name]
        paths=[active['resources'][r]['path']for r in workflow['resources']]
        assert 'llm_backend/relay/client.py'in paths
        assert not any('/releases/'in p or p.endswith('task_scheduler_v1.cjs')or p=='config/relay.json'for p in paths)
