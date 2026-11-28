import copy
import json
from pathlib import Path
from types import SimpleNamespace
import shutil
import pytest
from tests.test_openrouter_low_workflows_v4 import configured,pin_parent_preparation_versions
from tests.test_python_api_relay_v1 import Relay,Response,Connection
from research.llm_benchmarks.register_openrouter_glm53flash_v1 import candidate,ROOT,MODEL
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v18 as judge
from worldview_create import construction_v13 as constructor
from llm_backend import relay_backend_v5 as backend
from llm_backend.execution_v4 import ExecutionConfig,build_body
from llm_backend.adapters.openrouter_relay_v4 import OpenRouter

PROFILE=json.loads((ROOT/'config/openrouter_model_routes_v5.json').read_bytes())
OVERRIDE=json.loads((ROOT/'config/workflow_overrides/openrouter_glm53_flash_v1.json').read_bytes())

@pytest.fixture
def project(configured):
    cfg=pin_parent_preparation_versions(candidate(),'config/worldview_judging/light_unattended_workflow_v18_glm53flash.json')
    for resource in cfg['resources'].values():
        source=ROOT/resource['path'];target=configured/resource['path']
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(source,target)
    settings.promote(cfg,instrument='gold',reason='Offline explicit OpenRouter GLM fixture',project=configured,
                     expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=configured)))
    return configured

@pytest.mark.parametrize('provider',['Together','BaseTen','Z.AI'])
def test_order_low_reasoning_and_openrouter_key_for_every_upstream(tmp_path,provider):
    binding=backend.freeze({**OVERRIDE,'max_output_tokens':32768},openrouter_policy=PROFILE)
    config=ExecutionConfig(backend='openrouter',model=MODEL,provider_slug='together',provider_response_name='Together',reasoning_effort='low')
    body=build_body(config,[dict(role='system',content='Instructions'),dict(role='user',content='Evidence')])
    reply=dict(model=MODEL,provider=provider,choices=[dict(finish_reason='stop',message={'content':'{"ok":true}'})])
    connection=Connection(Response(text=json.dumps(reply)));relay=Relay()
    key=tmp_path/'openrouter';key.write_text('fake-openrouter-credential-123456789')
    result=OpenRouter(binding,relay,'lease',connection_factory=lambda *a,**kw:connection)(
        (body,SimpleNamespace(slug='together'),key,tmp_path/'result.json',10,0,{}))
    assert result['completion_confirmed'] and result['raw']=={'ok':True}
    args,kwargs=connection.requests[0];wire=json.loads(kwargs['body'])
    assert kwargs['headers']['Authorization']=='Bearer fake-openrouter-credential-123456789'
    assert wire['model']==MODEL and wire['reasoning']=={'effort':'low'}
    assert wire['provider']['order']==wire['provider']['only']==['together','baseten/fp8','z-ai/fp8']
    assert wire['provider']['allow_fallbacks'] is True and 'max_price'not in wire['provider']
    assert result['actual_provider']==provider

def test_credentials_and_relay_namespaces_follow_backend_not_model(tmp_path,monkeypatch):
    import llm_backend.relay.client as client
    from llm_backend import rate_limit
    class Scheduler:
        def __init__(self,directory,endpoint):self.directory=Path(directory);self.endpoint=endpoint
    monkeypatch.setattr(client,'Scheduler',Scheduler)
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',tmp_path/'runtime')
    (tmp_path/'_secrets').mkdir()
    # Even identical fake bytes remain in different backend admission namespaces.
    for name in ('openrouter_api.txt','zcode_api.txt'):
        (tmp_path/'_secrets'/name).write_text('fake-key-for-namespace-testing-123456789')
    router=backend.freeze({**OVERRIDE,'max_output_tokens':32768},openrouter_policy=PROFILE)
    direct=backend.freeze(dict(backend='zcode_cli',model='GLM-5.3-Flash',reasoning='low'))
    or_key=backend.key_path(router,tmp_path);direct_key=backend.key_path(direct,tmp_path)
    assert or_key==tmp_path/'_secrets/openrouter_api.txt'
    assert direct_key==tmp_path/'_secrets/zcode_api.txt'
    or_gate=backend.scheduler(router,tmp_path/'runtime',key_file=or_key)
    direct_gate=backend.scheduler(direct,tmp_path/'runtime',key_file=direct_key)
    assert or_gate.directory!=direct_gate.directory
    assert or_gate.directory.parent.parent.name=='openrouter'
    assert direct_gate.directory.parent.parent.name=='zcode_cli'

def test_judge_preparation_freezes_glm_route_without_any_secret(project):
    source=project/'glm_sources.jsonl'
    judge.write_rows(source,[dict(source_id=888,text='Original event',publication_time='2025-10-20T12:00:00Z')])
    run=project/'glm_judge'
    p=judge.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project,overrides=OVERRIDE)
    assert p['api_transport']=='openrouter_python' and p['relay_backend']['profile']['model']==MODEL
    assert p['relay_backend']['profile']['provider_order']==['together','baseten/fp8','z-ai/fp8']
    assert p['relay_backend']['profile']['key_file']=='_secrets/openrouter_api.txt'
    assert judge.verify(run)['relay_backend']==p['relay_backend']
    assert not (project/'_secrets').exists() and not (run/'requests').exists()
    (project/'config/openrouter_model_routes_v5.json').write_text('{}')
    assert judge.verify(run)['relay_backend']==p['relay_backend']

def test_constructor_preparation_has_same_route_and_python_only(project):
    run=project/'glm_constructor'
    constructor.prepare(run,'gold','2025-10-20T00:00:00Z',project=project,overrides=OVERRIDE)
    p=json.loads((run/'protocol.json').read_bytes())
    assert p['relay_backend']['profile']['model']==MODEL
    assert p['relay_backend']['profile']['provider_order']==['together','baseten/fp8','z-ai/fp8']
    assert set(p['external_dependencies'])=={'python'}
    assert constructor.verify(run)['sources']>0

def test_existing_deepseek_profiles_are_byte_equivalent_data():
    old=json.loads((ROOT/'config/openrouter_model_routes_v4.json').read_bytes())
    for name,profile in old['models'].items():assert PROFILE['models'][name]==profile

def test_workflow_backend_defaults_are_unchanged():
    before=json.loads((ROOT/'config/active_workflows.json').read_bytes());after=candidate()
    for name,workflow in before['instruments']['gold']['workflows'].items():
        assert workflow['defaults']==after['instruments']['gold']['workflows'][name]['defaults']
