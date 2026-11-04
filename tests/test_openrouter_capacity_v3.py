import copy
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import pytest
from tests.test_mcp_relay_lifecycle_v1 import installed
from llm_backend.relay.provider_policy import migrate,resolve,identity
from llm_backend.relay.startup_selection import apply_pending

ROOT=Path(__file__).resolve().parents[1]
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
@pytest.fixture
def project(installed):
    (installed/'_journal').mkdir()
    for version in ('1.4.0','1.5.0'):
        shutil.copytree(ROOT/f'llm_backend/relay/releases/relay-{version}',installed/f'llm_backend/relay/releases/relay-{version}')
    for version in ('2','3'):
        shutil.copyfile(ROOT/f'config/relay_provider_policies_v{version}.json',installed/f'config/relay_provider_policies_v{version}.json')
    return installed

def gate(root,letter='a',active=False):
    p=root/'llm_backend/runtime/openrouter/credentials'/(letter*64)/'task_scheduler.sqlite3';p.parent.mkdir(parents=True)
    policy=resolve(root,'openrouter',document=json.loads((root/'config/relay_provider_policies_v2.json').read_bytes()))
    state=dict(fatal={'code':'retained'},blockedUntilMs=987654,
        taskSchedulerV1=dict(policy=policy,policyId=identity(policy),current=10,confirmed=10,
          freezeUntil=999999,lastRateIncident=123,blockedUntil=222,healthy=4,lastStart=44,lastJob='job',
          leases={'saved':{'active':active,'status':'held'}},jobs={'job':{'pid':123,'limit':10}},
          tasks={'source':{'status':'uncertain','delivery':'unknown'}},events=[{'event':'history'}]))
    with sqlite3.connect(p)as db:
        db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY,value TEXT)');db.execute('INSERT INTO state VALUES(1,?)',(json.dumps(state),))
        db.execute('CREATE TABLE relay_receipts(id TEXT PRIMARY KEY,result TEXT)');db.execute('INSERT INTO relay_receipts VALUES(?,?)',('saved','retained'))
    return p,state

def read(p):
    with sqlite3.connect(p)as db:return json.loads(db.execute('SELECT value FROM state WHERE id=1').fetchone()[0])
def migration(root):
    return dict(backend='openrouter',profile_file='config/relay_provider_policies_v3.json',
                expected_sha256=sha(root/'config/relay_provider_policies_v3.json'),start_at_initial=True)
def stage(root):
    data=dict(schema='relay-pending-release-v2',release='relay-1.5.0',expected_selector_sha256=sha(root/'config/relay.json'),
              reason='User requested starting15/cap20',provider_migrations=[migration(root)])
    (root/'config/relay_pending_release.json').write_text(json.dumps(data))

def test_audited_rebaseline_preserves_all_noncapacity_state_and_receipts(project):
    p,before=gate(project);change=migration(project)
    assert migrate(reason='Explicit user capacity change',root=project,**change)['gates']==1
    after=read(p);assert after['fatal']==before['fatal'] and after['blockedUntilMs']==before['blockedUntilMs']
    s=after['taskSchedulerV1'];assert s['current']==15 and s['policy']['maxConcurrency']==20
    for k in before['taskSchedulerV1']:
        if k not in ('policy','policyId','current','events'):assert s[k]==before['taskSchedulerV1'][k]
    assert s['events'][:-1]==before['taskSchedulerV1']['events']
    with sqlite3.connect(p)as db:assert db.execute('SELECT result FROM relay_receipts').fetchone()[0]=='retained'
    assert migrate(reason='Idempotent replay',root=project,**change)['gates']==0

def test_startup_migrates_before_selection_once(project):
    p,_=gate(project);stage(project)
    assert apply_pending(project) and not apply_pending(project)
    selector=json.loads((project/'config/relay.json').read_bytes())
    assert selector['active_release']=='relay-1.5.0'
    assert selector['provider_policies']=='config/relay_provider_policies_v3.json'
    assert read(p)['taskSchedulerV1']['current']==15

def test_active_lease_blocks_every_gate_and_release_selection(project):
    p,before=gate(project);gate(project,'b',active=True);stage(project)
    selector=(project/'config/relay.json').read_bytes()
    with pytest.raises(ValueError,match='active leases'):apply_pending(project)
    assert read(p)==before and (project/'config/relay.json').read_bytes()==selector
    assert (project/'config/relay_pending_release.json').exists()

def test_migration_refuses_running_endpoint(project):
    p,before=gate(project);runtime=project/'llm_backend/runtime/relay';runtime.mkdir(parents=True)
    (runtime/'endpoint.json').write_text('{}')
    with pytest.raises(ValueError,match='drain/stop'):migrate(reason='test',root=project,**migration(project))
    assert read(p)==before

def test_profile20_only_allowed_for_openrouter_new_schema(project):
    doc=json.loads((project/'config/relay_provider_policies_v3.json').read_bytes())
    assert resolve(project,'openrouter',document=doc)['maxConcurrency']==20
    bad=copy.deepcopy(doc);bad['providers']['zcode_cli']['maxConcurrency']=11
    with pytest.raises(ValueError):resolve(project,'openrouter',document=bad)
    bad=copy.deepcopy(doc);bad['providers']['openrouter']['maxConcurrency']=21
    with pytest.raises(ValueError):resolve(project,'openrouter',document=bad)

def test_real_finite_node_scheduler_grows15_to20_without_service():
    from llm_backend.rate_limit import NODE
    result=subprocess.run([NODE,str(ROOT/'tests/test_openrouter_capacity_v3.cjs')],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert json.loads(result.stdout)['status']=='passed'

def test_corrupt_target_blocks_before_any_gate_change(project):
    p,before=gate(project);stage(project)
    (project/'llm_backend/relay/releases/relay-1.5.0/scheduler.cjs').write_text('corrupt')
    with pytest.raises(ValueError,match='before migration'):apply_pending(project)
    assert read(p)==before

def test_mcp_start_migrates_and_starts_only_new_owned_release(project,capsys):
    from tests.test_mcp_relay_lifecycle_v1 import fake
    p,_=gate(project);stage(project)
    manager,child,state=fake(project);original=manager._injected_control
    def control(action):
        result=original(action)
        config=json.loads((project/'config/relay.json').read_bytes())
        result['release']=config['active_release']
        result['provider_policy_sha256']=sha(project/config['provider_policies'])
        result['provider_policies']=json.loads((project/config['provider_policies']).read_bytes())['providers']
        return result
    manager._injected_control=control
    with manager:
        assert 'relay-1.5.0' in state['command'][1]
        assert read(p)['taskSchedulerV1']['current']==15
    output=capsys.readouterr()
    assert output.out=='' and 'Relay running: relay-1.5.0' in output.err
    assert 'openrouter' in output.err and not child.terminated
