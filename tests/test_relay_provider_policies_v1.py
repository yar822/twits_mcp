import copy
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import pytest
from llm_backend.relay.provider_policy import resolve,migrate,identity
from tests.test_relay_release_selection_v1 import installation

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def configured(installation):
    root,selector,expected=installation
    for name in ('relay_policy.json','relay_provider_policies.json'):
        shutil.copyfile(ROOT/'config'/name,root/'config'/name)
    shutil.copytree(ROOT/'llm_backend/relay/releases/relay-1.2.0',root/'llm_backend/relay/releases/relay-1.2.0')
    return root,selector,expected

def profiles(root,**changes):
    path=root/'config/relay_provider_policies.json'
    data=json.loads(path.read_bytes());data['providers']['claude_cli'].update(changes)
    path.write_text(json.dumps(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()

def gate(root,name='a'):
    path=root/'llm_backend/runtime/claude_cli/accounts'/(name*64)/'task_scheduler.sqlite3'
    path.parent.mkdir(parents=True)
    policy=resolve(root,'claude_cli')
    state=dict(fatal={'code':'quota','status':429},blockedUntilMs=98765,
        taskSchedulerV1=dict(policy=policy,policyId=identity(policy),current=7,confirmed=7,
            freezeUntil=9999,lastRateIncident=500,healthy=2,blockedUntil=9000,
            leases={},jobs={'job':{'pid':123,'limit':10}},tasks={'task':{'status':'queued','eligibleAt':123456}},events=[]))
    with sqlite3.connect(path)as db:
        db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY,value TEXT)')
        db.execute('INSERT INTO state VALUES(1,?)',(json.dumps(state),))
        db.execute('CREATE TABLE relay_receipts(id TEXT PRIMARY KEY,payload_hash TEXT,result TEXT,at INTEGER)')
        db.execute('INSERT INTO relay_receipts VALUES(?,?,?,?)',('rpc','hash','preserved',123))
    return path,state

def read(path):
    with sqlite3.connect(path)as db:return json.loads(db.execute('SELECT value FROM state').fetchone()[0])

def test_profiles_are_exactly_three_settings_and_preserve_current_values(configured):
    root,_,_=configured
    base=json.loads((root/'config/relay_policy.json').read_bytes())
    assert resolve(root,'zcode_cli')==resolve(root,'claude_cli')==base
    with pytest.raises(ValueError):resolve(root,'unknown')

def test_changed_start_does_not_reset_learning_or_cooldowns(configured):
    root,_,_=configured;path,before=gate(root)
    expected=profiles(root,startConcurrency=4)
    assert migrate('claude_cli',expected,'Explicit offline profile change',root=root)['gates']==1
    after=read(path)
    for field in ('current','confirmed','freezeUntil','lastRateIncident','healthy','blockedUntil','leases','jobs','tasks'):
        assert after['taskSchedulerV1'][field]==before['taskSchedulerV1'][field]
    assert after['fatal']==before['fatal'] and after['blockedUntilMs']==before['blockedUntilMs']
    with sqlite3.connect(path)as db:assert db.execute('SELECT result FROM relay_receipts').fetchone()[0]=='preserved'
    assert migrate('claude_cli',expected,'Idempotent retry',root=root)['gates']==0

def test_migrated_state_is_accepted_by_real_node_scheduler(configured):
    from llm_backend.rate_limit import NODE
    root,_,_=configured;path,_=gate(root)
    expected=profiles(root,startConcurrency=4)
    migrate('claude_cli',expected,'Cross-language migration verification',root=root)
    source="const {create}=require(process.argv[1]);create(process.argv[2],JSON.parse(process.argv[3])).snapshot().then(x=>process.stdout.write(JSON.stringify(x))).catch(e=>{console.error(e);process.exitCode=1;});"
    run=subprocess.run([NODE,'-e',source,str(ROOT/'llm_backend/relay/releases/relay-1.2.0/scheduler.cjs'),
        str(path.parent),json.dumps(resolve(root,'claude_cli'))],capture_output=True,text=True,timeout=15)
    assert run.returncode==0,run.stderr
    snapshot=json.loads(run.stdout)
    assert snapshot['current']==7 and snapshot['protectedStop']['code']=='quota'

def test_lower_max_clamps_current_but_preserves_historical_confirmed(configured):
    root,_,_=configured;path,_=gate(root)
    expected=profiles(root,startConcurrency=4,maxConcurrency=6)
    migrate('claude_cli',expected,'Lower admission ceiling',root=root)
    state=read(path)['taskSchedulerV1']
    assert state['current']==6 and state['confirmed']==7
    assert state['events'][-1]['previous_current']==7

def test_stop_and_profile_cas_guards(configured):
    root,_,_=configured;path,before=gate(root)
    expected=profiles(root,startConcurrency=4)
    with pytest.raises(ValueError,match='profiles changed'):migrate('claude_cli','0'*64,'test',root=root)
    endpoint=root/'llm_backend/runtime/relay/endpoint.json';endpoint.parent.mkdir();endpoint.write_text('running')
    with pytest.raises(ValueError,match='drain/stop'):migrate('claude_cli',expected,'test',root=root)
    assert read(path)==before

def test_active_lease_in_any_gate_blocks_all_migrations(configured):
    root,_,_=configured;first,before=gate(root);second,state=gate(root,'b')
    state['taskSchedulerV1']['leases']['lease']={'active':True}
    with sqlite3.connect(second)as db:db.execute('UPDATE state SET value=?',(json.dumps(state),))
    expected=profiles(root,startConcurrency=4)
    with pytest.raises(ValueError,match='active leases'):migrate('claude_cli',expected,'test',root=root)
    assert read(first)==before

def test_only_provider_fields_can_migrate(configured):
    root,_,_=configured;path,before=gate(root)
    basepath=root/'config/relay_policy.json';base=json.loads(basepath.read_bytes());base['leaseTtlMs']+=1;basepath.write_text(json.dumps(base))
    expected=profiles(root,startConcurrency=4)
    with pytest.raises(ValueError,match='only the three'):migrate('claude_cli',expected,'test',root=root)
    assert read(path)==before

def test_release_selection_records_profile_file_and_removes_it_on_rollback(configured):
    from llm_backend.relay.select_release import select
    root,selector,expected=configured
    selected=select('relay-1.2.0',expected,root=root)
    assert selected['provider_policies']=='config/relay_provider_policies.json'
    selected=select('relay-1.1.0',hashlib.sha256(selector.read_bytes()).hexdigest(),root=root)
    assert 'provider_policies'not in selected

@pytest.mark.parametrize('changes',[{'startConcurrency':0},{'maxConcurrency':11},{'normalIntervalMs':0},{'startConcurrency':True},{'maxConcurrency':2}])
def test_invalid_profiles_rejected(configured,changes):
    root,_,_=configured;profiles(root,**changes)
    with pytest.raises(ValueError,match='Invalid'):resolve(root,'claude_cli')
