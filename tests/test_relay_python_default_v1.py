import json
import shutil
from pathlib import Path
import pytest
from llm_backend.relay_transport import make_executor,resolve_transport
from llm_backend.adapters.python_api_relay_v1 import PythonAPI
from llm_backend.adapters.zcode_relay_v1 import ZCodeCLI as NodeAPI
from twits_mcp import workflow_settings as settings
from research.llm_benchmarks.register_python_relay_v1 import candidate

ROOT=Path(__file__).resolve().parents[1]

def test_shared_default_and_explicit_node(tmp_path):
    assert resolve_transport(project=tmp_path)=='python_api'
    assert isinstance(make_executor(scheduler_lease='test',scheduler_policy={}),PythonAPI)
    assert isinstance(make_executor(transport='zcode_node',scheduler_lease='test',scheduler_policy={}),NodeAPI)
    with pytest.raises(ValueError):make_executor(transport='auto')

def test_shared_setting_switch(tmp_path):
    p=tmp_path/'config';p.mkdir();(p/'relay_transport.json').write_text(json.dumps(dict(default_transport='zcode_node')))
    assert resolve_transport(project=tmp_path)=='zcode_node'
    assert resolve_transport('python_api',project=tmp_path)=='python_api'

@pytest.fixture
def configured(tmp_path):
    project=tmp_path/'project';project.mkdir();cfg=candidate()
    for entry in cfg['resources'].values():
        source=ROOT/entry['path'];target=project/entry['path'];target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(source.read_bytes())
    settings.promote(cfg,instrument='gold',reason='Offline Python Relay fixture',project=project)
    return project

def test_headline_new_prepare_freezes_python_and_complete_runtime(configured):
    from worldview_judge import unattended_v13 as driver
    project=configured;source=project/'sources.jsonl'
    driver.write_rows(source,[dict(source_id=76543210,text='Original event',publication_time='2025-10-20T12:00:00Z')])
    run=project/'run';p=driver.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    assert p['api_transport']=='python_api'
    assert (run/'runtime/llm_backend/relay_transport.py').exists()
    assert (run/'runtime/llm_backend/adapters/python_api_relay_v1.py').exists()
    assert 'unattended_v13' in (run/'runtime/bootstrap.py').read_text()
    (project/'config/relay_transport.json').write_text(json.dumps(dict(default_transport='zcode_node')))
    assert json.loads((run/'protocol.json').read_text())['api_transport']=='python_api'

def test_construction_import_closure_includes_python():
    from worldview_create import construction_v8 as driver
    files=driver.dependencies(ROOT,['worldview_create/construction_v8.py'])
    assert 'llm_backend/relay_stage_transport_v2.py' in files
    assert 'llm_backend/relay_transport.py' in files
    assert 'llm_backend/adapters/python_api_relay_v1.py' in files

def test_selected_launchers_resolve_new_runners(configured):
    from worldview_judge.job import selected_runner as judge
    from worldview_create.job import selected_runner as construct
    assert judge('gold',project=configured).VERSION=='light-unattended-runner-v2.3-python-relay'
    assert construct('gold',project=configured).VERSION=='worldview-construction-runner-v1.7-python-relay'


def test_stage_wrapper_uses_shared_default_and_one_admitted_attempt(tmp_path,monkeypatch):
    import llm_backend.relay_stage_transport_v2 as stage
    calls=[]
    class Scheduler:
        def __init__(self,*a):pass
        def call(self,op,*args):
            calls.append(op)
            return dict(status='admitted',lease={'id':'lease'}) if op=='admit' else {}
    def executor(**kw):
        assert kw['transport']=='python_api' and kw['scheduler_lease']=='lease'
        def send(args):
            folder=Path(args[3]).with_suffix('');folder.mkdir()
            (folder/'audit.jsonl').write_text(json.dumps(dict(event='model_response',status=200))+'\n')
            (folder/'response_metadata.json').write_text(json.dumps(dict(stop_reason='end_turn')))
            calls.append('python_send')
            return dict(raw={'ok':True},http_status=200,delivery_status='http_response_received',connection_attempts=1,inference_requests=1)
        return send
    monkeypatch.setattr(stage,'Scheduler',Scheduler);monkeypatch.setattr(stage,'make_executor',executor)
    monkeypatch.setattr(stage.rate_limit,'api_key_rate_directory',lambda *a:tmp_path/'gate')
    key=tmp_path/'dummy';key.write_text('offline_dummy_key_0123456789')
    policy=json.loads((ROOT/'config/workflow_request_recovery_v1.json').read_text())
    r=stage.ZCodeCLI(policy,'constructor')(({},None,key,tmp_path/'attempt.json',20,0,dict(task_hash='test')))
    assert r['raw']=={'ok':True} and calls.count('python_send')==1
    assert calls.index('python_send')>calls.index('admit')
