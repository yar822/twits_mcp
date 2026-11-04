"""Offline frozen preparation and workflow tests. No service or model startup."""
import json
from pathlib import Path
import shutil
import importlib.util
import pytest
from research.llm_benchmarks.register_claude_relay_v1 import candidate, ROOT
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v14 as judge
from worldview_create import construction_v9 as constructor
from llm_backend import relay_backend_v1 as backend
from tests.test_claude_relay_v1 import fixture

OVERRIDES=dict(backend='claude_cli',model='claude-sonnet-4-6',reasoning='low',
               provider_slug='claude-cli',provider_response_name='Anthropic Claude subscription')

@pytest.fixture
def configured(tmp_path,monkeypatch,fixture):
    project=tmp_path/'project';project.mkdir();cfg=candidate()
    paths={entry['path']for entry in cfg['resources'].values()}
    paths.update(constructor.dependencies(ROOT,['worldview_create/construction_v9.py']))
    paths.add('worldview_create/construction_bootstrap_v9.py')
    paths.add('src/twits_mcp/__init__.py')
    for path in paths:
        target=project/path;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/path,target)
    evidence=cfg['resources'][cfg['instruments']['gold']['workflows']['worldview_creation']['asset_settings']['construction_bindings']['evidence']]['path']
    manifest=json.loads((ROOT/evidence).read_bytes())
    for name in manifest['files']:
        target=(project/evidence).parent/name;target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile((ROOT/evidence).parent/name,target)
    decisions=(project/evidence).parent/'decisions.jsonl'
    rows=[json.loads(line)for line in decisions.read_text(encoding='utf8').splitlines()if line]
    monkeypatch.setattr(constructor,'archive_rows',lambda *args:[dict(source_id=int(r['source_id'].rsplit(':',1)[1]),text=r['text'],publication_time=r['publication_time']) for r in rows if constructor.instant(args[-2])<=constructor.instant(r['publication_time'])<constructor.instant(args[-1])])
    original_freeze=backend.freeze;original_verify=backend.verify
    monkeypatch.setattr(backend,'freeze',lambda config,**kw:original_freeze(config,cli=fixture[0]['cli_executable'],account_file=fixture[1]))
    monkeypatch.setattr(backend,'verify',lambda binding,**kw:original_verify(binding,account_file=fixture[1]))
    settings.promote(cfg,instrument='gold',reason='Offline Claude Relay test fixture',project=project)
    return project

def prepare_judge(project,*,claude=True,n=1):
    sources=project/'sources.jsonl'
    judge.write_rows(sources,[dict(source_id=i+1,text='Original complete event',publication_time='2025-10-20T12:00:00Z')for i in range(n)])
    run=project/'run'
    p=judge.prepare(run,'gold',sources,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project,overrides=OVERRIDES if claude else None)
    return run,p

def test_claude_judging_snapshot_complete_and_minimal(configured):
    run,p=prepare_judge(configured)
    assert p['api_transport']=='claude_cli' and p['relay_backend']['backend']=='claude_cli'
    assert p['effective_settings']['concurrency']==8 and p['effective_settings']['concurrency_cap']==10
    assert (run/'runtime/llm_backend/adapters/claude_relay_v1.py').exists()
    assert (run/'runtime/worldview_judge/relay_engine_v2.py').exists()
    assert judge.verify(run)['relay_backend']==p['relay_backend']
    assert not (run/'requests').exists()
    text=(run/'protocol.json').read_text()
    assert 'hasExtraUsageEnabled' not in text and 'organizationUuid' not in text

def test_zcode_preparation_and_parent_immutability(configured):
    run,p=prepare_judge(configured,claude=False)
    assert p['api_transport']=='python_api' and p['relay_backend']=={'backend':'zcode_cli'}
    assert judge.verify(run)['version']=='light-unattended-runner-v2.4-backend-relay'

def test_constructor_prepares_claude_without_zcode_key(configured):
    run=configured/'construction'
    constructor.prepare(run,'gold','2025-10-20T00:00:00Z',project=configured,
        overrides={**OVERRIDES,'max_output_tokens':32768})
    p=json.loads((run/'protocol.json').read_bytes())
    assert p['api_transport']=='claude_cli'
    assert set(p['external_dependencies'])=={'cli','python'}
    assert (run/'runtime/llm_backend/relay_transport_v2.py').exists()
    assert (run/'runtime/llm_backend/adapters/claude_relay_v1.py').exists()
    assert constructor.verify(run)['sources']>0

def test_factory_cannot_mix_bindings():
    from llm_backend.relay_transport_v2 import make_executor
    with pytest.raises(ValueError):make_executor(binding={'backend':'zcode_cli'},transport='claude_cli')
    with pytest.raises(ValueError):make_executor(binding={'backend':'claude_cli'},transport='python_api')

def test_claude_account_gate_does_not_need_key(tmp_path):
    client=backend.scheduler(dict(backend='claude_cli',account_id='b'*64),tmp_path)
    assert Path(client.directory)==tmp_path/'claude_cli/accounts'/('b'*64)
    assert client.endpoint==tmp_path/'relay/endpoint.json'

def test_legacy_claude_protected_stop_and_cooldown_preserved(tmp_path):
    path=tmp_path/'claude_cli/state.json';path.parent.mkdir()
    legacy=dict(fatal=dict(status=429,code='quota'),blockedUntilMs=123456,lastStartMs=100)
    path.write_text(json.dumps(legacy))
    client=backend.scheduler(dict(backend='claude_cli',account_id='b'*64),tmp_path)
    imported=json.loads((Path(client.directory)/'state.json').read_bytes())
    assert imported['fatal']==legacy['fatal'] and imported['blockedUntilMs']==123456
    assert json.loads(path.read_bytes())==legacy

@pytest.mark.parametrize('backend_stop',[False,True])
def test_engine_preserves_seed_gate_and_local_recovery(configured,monkeypatch,backend_stop):
    run,p=prepare_judge(configured,n=41)
    from tests.test_relay_workflow_v1 import FakeScheduler
    scheduler=FakeScheduler();observed=[]
    spec=importlib.util.spec_from_file_location('fixture_transport',ROOT/'tests/test_unattended_judge_v3.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    transport=module.FakeTransport(lambda sources,phase,n:dict(http_status=403,text='') if backend_stop else {})
    def send(run,p,token,phase,sources,key,lease):
        from llm_backend.execution import execute,ExecutionConfig,ExecutionFailure
        c=p['effective_settings'];observed.append((sources[0]['source_id'],scheduler.limit))
        cfg=ExecutionConfig(backend=c['backend'],model=c['model'],provider_slug=c['provider_slug'],provider_response_name=c['provider_response_name'])
        def mock(job):
            result=transport(job)
            scheduler.call('release',lease['id'],{'kind':'http_complete'})
            return result
        try:return execute(cfg,[dict(role='system',content=(run/p['system_prefix']).read_text()),dict(role='user',content=json.dumps({'sources':sources}))],root=run/'requests'/token/'execution',
            provenance=dict(protocol_sha256=judge.sha(run/'protocol.json'),request_token=token,phase=phase),
            rate_controller_directory=run/'unused_legacy_gate',transport=mock)
        except ExecutionFailure as exc:return exc.record
    result=judge.run_engine(run,send=send,scheduler=scheduler)
    if backend_stop:
        assert result['accepted']==0 and result['held']==20 and result['untouched']==21
        assert len(observed)==1
    else:
        assert result['accepted']==41 and result['held']==0
        assert observed[0][1]==1 and all(limit==10 for sid,limit in observed[1:])
    from worldview_judge.unattended_state_v2 import State
    state=State(run)
    try:assert (state.get('validated_seed')is None)==backend_stop
    finally:state.close()

@pytest.mark.parametrize('kind',['completed','rate_limited','malformed','timeout'])
def test_real_sender_uses_claude_adapter_and_local_recovery_without_key(configured,monkeypatch,fixture,kind):
    from llm_backend.adapters.claude_relay_v1 import ClaudeCLI
    from tests.test_claude_relay_v1 import Relay
    from types import SimpleNamespace
    import subprocess
    from llm_backend import relay_transport_v2
    run,p=prepare_judge(configured)
    relay=Relay();relay.directory=str(configured/'account_gate')
    monkeypatch.setattr(backend,'scheduler',lambda *a,**kw:relay)
    spec=importlib.util.spec_from_file_location('sender_judgments',ROOT/'tests/test_unattended_judge_v3.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sources=[dict(source_id=1,text='Original complete event')]
    answer=json.dumps({'results':[module.judgment(sources[0])]})
    def native(command,**kwargs):
        if command[1:]==['auth','status']:
            return SimpleNamespace(returncode=0,stdout=json.dumps(dict(loggedIn=True,authMethod='claude.ai',apiProvider='firstParty',subscriptionType='pro')))
        if kind=='timeout':raise subprocess.TimeoutExpired('mock',1,output=b'partial')
        reply=dict(result=answer if kind!='malformed' else 'complete malformed JSON',stop_reason='end_turn',num_turns=1,modelUsage={p['effective_settings']['model']:{}})
        if kind=='rate_limited':reply=dict(result='busy',is_error=True,api_error_status=429,retry_after_seconds=2)
        return SimpleNamespace(returncode=0,stdout=json.dumps(reply))
    monkeypatch.setattr(relay_transport_v2,'make_executor',lambda **kw:ClaudeCLI(kw['binding'],kw['scheduler'],kw['scheduler_lease'],run_cli=native,account_file=fixture[1]))
    judge.send_zcode(run,p,'test_token','initial',sources,None,{'id':'lease'})
    contract=__import__(p['validator_module'],fromlist=['VERSION'])
    outcome=judge.completed_outcome(run,dict(token='test_token',sources='[1]'),{1:sources[0]},
        {t['name']for t in judge.read(run/p['reference'])['topics']},contract)
    if kind=='completed':assert len(outcome['valid'])==1 and outcome['native_completion']
    elif kind=='malformed':assert outcome['errors'] and not outcome['held'] and outcome['native_completion']
    elif kind=='rate_limited':assert outcome['rate_limited'] and not outcome['held']
    else:assert outcome['held'][1]['scope']=='uncertain_delivery' and not outcome.get('local_transport_failure')
