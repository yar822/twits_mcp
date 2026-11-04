import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from llm_backend.relay_backend_v5 import freeze,verify,execution_kwargs
from llm_backend.adapters.openrouter_relay_v4 import OpenRouter
from llm_backend.execution_v4 import ExecutionConfig,build_body
from tests.test_python_api_relay_v1 import Relay,Response,Connection
from tests.test_mcp_relay_lifecycle_v1 import installed

ROOT=Path(__file__).resolve().parents[1]
SETTINGS=json.loads((ROOT/'config/openrouter_model_routes_v4.json').read_bytes())

@pytest.mark.parametrize('model',list(SETTINGS['models']))
@pytest.mark.parametrize('secondary',[False,True])
def test_ordered_primary_and_backup_wire_and_acceptance(tmp_path,model,secondary):
    entry=SETTINGS['models'][model];order=entry['provider']['order'];names=entry['provider_response_names']
    c=dict(backend='openrouter',model=model,provider_slug=order[0],provider_response_name=names[0],reasoning='low',max_output_tokens=32768)
    binding=freeze(c,openrouter_policy=SETTINGS);verify(binding)
    config=ExecutionConfig(backend='openrouter',model=model,provider_slug=order[0],provider_response_name=names[0],**execution_kwargs(binding))
    body=build_body(config,[dict(role='system',content='Return JSON'),dict(role='user',content='Tiny test')])
    original=copy.deepcopy(body)
    reply=dict(model=model,provider=names[int(secondary)],choices=[dict(finish_reason='stop',message={'content':'{"ok":true}'})])
    connection=Connection(Response(text=json.dumps(reply)));relay=Relay()
    key=tmp_path/'fake_key';key.write_text('fake-key-not-a-real-credential-12345')
    result=OpenRouter(binding,relay,'lease',connection_factory=lambda *a,**k:connection)((body,SimpleNamespace(slug=order[0]),key,tmp_path/'result.json',10,0,{}))
    assert result['completion_confirmed'] and result['raw']=={'ok':True}
    wire=json.loads(connection.requests[0][1]['body'])
    assert wire['provider']['order']==order and wire['provider']['only']==order
    assert wire['provider']['allow_fallbacks']is True and 'quantizations'not in wire['provider']
    assert 'max_price'not in wire['provider']
    assert wire['reasoning']=={'effort':'low'}
    assert not {'reasoning_effort','thinking'} & set(wire)
    assert result['requested_provider_order']==order and body==original
    assert [x[0]for x in relay.calls]==['begin','release']

def test_frozen_binding_tamper_refused():
    model=next(iter(SETTINGS['models']));entry=SETTINGS['models'][model]
    c=dict(backend='openrouter',model=model,provider_slug=entry['provider']['order'][0],provider_response_name=entry['provider_response_names'][0],reasoning='low',max_output_tokens=32768)
    b=freeze(c,openrouter_policy=SETTINGS);b['profile']['provider_order'].reverse()
    with pytest.raises(ValueError):verify(b)
    c['model']='unapproved'
    with pytest.raises(ValueError):freeze(c,openrouter_policy=SETTINGS)

def test_construction_executor_omits_price_and_sends_low_reasoning():
    from research.llm_benchmarks.worldview_budget_execution_v3 import ExecutionConfig,build_body
    config=ExecutionConfig(backend='openrouter',model='deepseek/deepseek-v4-pro-0813',
                           provider_slug='deepseek',provider_response_name='DeepSeek',
                           reasoning_effort='low',max_output_tokens=65536)
    wire=build_body(config,[dict(role='system',content='Instructions'),dict(role='user',content='Evidence')])
    assert 'max_price'not in wire['provider']
    assert wire['reasoning']=={'effort':'low'}
    assert not {'reasoning_effort','thinking'} & set(wire)
    assert wire['max_tokens']==65536

@pytest.mark.parametrize('override',[{'reasoning':{'enabled':False}}, {'reasoning_effort':'low'}, {'reasoning':{'effort':'high'}}])
def test_reasoning_override_refused_before_key_or_admission(tmp_path,override):
    model=next(iter(SETTINGS['models']));entry=SETTINGS['models'][model]
    c=dict(backend='openrouter',model=model,provider_slug=entry['provider']['order'][0],
           provider_response_name=entry['provider_response_names'][0],reasoning='low',max_output_tokens=32768)
    binding=freeze(c,openrouter_policy=SETTINGS)
    config=ExecutionConfig(backend='openrouter',model=model,provider_slug=c['provider_slug'],provider_response_name=c['provider_response_name'])
    body=build_body(config,[dict(role='system',content='Instructions'),dict(role='user',content='Evidence')]);body.update(override)
    relay=Relay()
    with pytest.raises(ValueError):
        OpenRouter(binding,relay,'lease')((body,SimpleNamespace(slug=c['provider_slug']),tmp_path/'missing-key',tmp_path/'result.json',10,0,{}))
    assert relay.calls==[]

def stage(root):
    path=root/'config/relay.json'
    data=dict(schema='relay-pending-release-v1',release='relay-1.4.0',expected_selector_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),reason='Explicit test installation')
    (root/'config/relay_pending_release.json').write_text(json.dumps(data))
    return data

def test_pending_selection_only_once_and_preserves_previous_profile(installed):
    import shutil
    from llm_backend.relay.startup_selection import apply_pending
    root=installed;(root/'_journal').mkdir()
    shutil.copytree(ROOT/'llm_backend/relay/releases/relay-1.4.0',root/'llm_backend/relay/releases/relay-1.4.0')
    shutil.copyfile(ROOT/'config/relay_provider_policies_v2.json',root/'config/relay_provider_policies_v2.json')
    old=(root/'config/relay_provider_policies.json').read_bytes();stage(root)
    assert apply_pending(root) and not apply_pending(root)
    assert json.loads((root/'config/relay.json').read_bytes())['active_release']=='relay-1.4.0'
    assert (root/'config/relay_provider_policies.json').read_bytes()==old
    assert (root/'config/relay_pending_release.applied.json').exists()

def test_pending_hash_change_fails_closed(installed):
    from llm_backend.relay.startup_selection import apply_pending
    stage(installed);path=installed/'config/relay.json';path.write_bytes(path.read_bytes()+b'\n')
    with pytest.raises(ValueError,match='changed after staging'):apply_pending(installed)

def test_pending_never_replaces_live_endpoint(installed):
    from llm_backend.relay.startup_selection import apply_pending
    stage(installed);runtime=installed/'llm_backend/runtime/relay';runtime.mkdir(parents=True)
    (runtime/'endpoint.json').write_text('{}')
    with pytest.raises(ValueError,match='endpoint exists'):apply_pending(installed)

def test_mcp_start_applies_pending_before_spawning_ready_child(installed,capsys):
    import shutil
    from tests.test_mcp_relay_lifecycle_v1 import fake
    (installed/'_journal').mkdir()
    shutil.copytree(ROOT/'llm_backend/relay/releases/relay-1.4.0',installed/'llm_backend/relay/releases/relay-1.4.0')
    shutil.copyfile(ROOT/'config/relay_provider_policies_v2.json',installed/'config/relay_provider_policies_v2.json')
    stage(installed);manager,child,state=fake(installed);original=manager._injected_control
    def control(action):
        result=original(action)
        config=json.loads((installed/'config/relay.json').read_bytes())
        result['release']=config['active_release']
        result['provider_policy_sha256']=hashlib.sha256((installed/config['provider_policies']).read_bytes()).hexdigest()
        result['provider_policies']=json.loads((installed/config['provider_policies']).read_bytes())['providers']
        return result
    manager._injected_control=control
    with manager:
        assert 'relay-1.4.0' in state['command'][1]
    output=capsys.readouterr()
    assert output.out=='' and 'Relay running: relay-1.4.0' in output.err
    assert 'openrouter' in output.err
