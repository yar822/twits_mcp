"""Offline OpenRouter workflow coverage: no credentials or paid requests."""
import importlib.util
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import pytest
from research.llm_benchmarks.register_openrouter_low_v4 import candidate,ROOT
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v18 as judge
from worldview_create import construction_v13 as constructor
from llm_backend import relay_backend_v5 as backend,relay_transport_v6
from tests.test_python_api_relay_v1 import Relay,Response,Connection
from llm_backend.adapters.openrouter_relay_v4 import OpenRouter

OVERRIDES=json.loads((ROOT/'config/workflow_overrides/openrouter_deepseek_flash_v4.json').read_bytes())


def pin_parent_preparation_versions(cfg,judge_manifest='config/worldview_judging/light_unattended_workflow_v18.json'):
    # These tests exercise the preserved parent versions, independently of which
    # newer preparation is selected in the user's live active settings.
    for name,path,version in [
        ('judge_unattended_runner','worldview_judge/unattended_v18.py',judge.VERSION),
        ('judge_unattended_manifest',judge_manifest,None),
        ('construction_runner','worldview_create/construction_v13.py',constructor.VERSION),
        ('construction_bootstrap','worldview_create/construction_bootstrap_v13.py',None),
        ('construction_runner_manifest','config/worldview_construction/construction_runner_v13.json',constructor.VERSION),
    ]:
        cfg['resources'][name].update(path=path,sha256=constructor.sha(ROOT/path))
        if version:cfg['resources'][name]['version']=version
    return cfg


@pytest.fixture
def configured(tmp_path,monkeypatch):
    project=tmp_path/'project';project.mkdir();cfg=pin_parent_preparation_versions(candidate())
    paths={v['path']for v in cfg['resources'].values()}
    paths.update(constructor.dependencies(ROOT,['worldview_create/construction_v13.py']))
    paths.update(['worldview_create/construction_bootstrap_v13.py','src/twits_mcp/__init__.py'])
    for name in paths:
        path=project/name;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,path)
    evidence=cfg['resources'][cfg['instruments']['gold']['workflows']['worldview_creation']['asset_settings']['construction_bindings']['evidence']]['path']
    manifest=json.loads((ROOT/evidence).read_bytes())
    for name in manifest['files']:
        target=(project/evidence).parent/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile((ROOT/evidence).parent/name,target)
    rows=[json.loads(line)for line in ((project/evidence).parent/'decisions.jsonl').read_text(encoding='utf8').splitlines()if line]
    monkeypatch.setattr(constructor,'archive_rows',lambda *args:[dict(source_id=int(r['source_id'].rsplit(':',1)[1]),text=r['text'],publication_time=r['publication_time'])for r in rows if constructor.instant(args[-2])<=constructor.instant(r['publication_time'])<constructor.instant(args[-1])])
    settings.promote(cfg,instrument='gold',reason='Offline OpenRouter fixture',project=project)
    return project

def prepare(project,openrouter=True,n=1):
    sources=project/'sources.jsonl';judge.write_rows(sources,[dict(source_id=i+1,text='Original complete event',publication_time='2025-10-20T12:00:00Z')for i in range(n)])
    run=project/'run';p=judge.prepare(run,'gold',sources,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project,overrides=OVERRIDES if openrouter else None)
    return run,p

def test_preparation_freezes_route_caps_code_but_never_reads_or_copies_key(configured):
    assert not(configured/'_secrets').exists()
    run,p=prepare(configured)
    assert p['api_transport']=='openrouter_python'and p['relay_backend']['backend']=='openrouter'
    assert 'input_price_cap_per_million'not in p['relay_backend']['profile']
    assert p['effective_settings']['reasoning']=='low'
    assert (run/'runtime/llm_backend/adapters/openrouter_relay_v4.py').exists()
    assert judge.verify(run)['relay_backend']==p['relay_backend']
    assert not(run/'requests').exists()and not(configured/'_secrets').exists()
    assert not any(path.name=='openrouter_api.txt'for path in run.rglob('*'))

def test_constructor_prepares_with_python_only_dependency(configured):
    run=configured/'constructor';constructor.prepare(run,'gold','2025-10-20T00:00:00Z',project=configured,overrides=OVERRIDES)
    p=json.loads((run/'protocol.json').read_bytes())
    assert p['api_transport']=='openrouter_python'and set(p['external_dependencies'])=={'python'}
    assert p['context_window_from_installed_metadata']==1040000
    assert (run/'runtime/llm_backend/relay_transport_v6.py').exists()
    assert constructor.verify(run)['sources']>0

def test_zcode_default_remains_python_glm(configured):
    run,p=prepare(configured,openrouter=False)
    assert p['effective_settings']['model']=='GLM-5.3'and p['api_transport']=='python_api'
    assert judge.verify(run)['version']=='light-unattended-runner-v2.8-openrouter-low'

@pytest.mark.parametrize('kind',['valid','malformed','rate','moderation','wrong_provider','send_timeout','connect_timeout','timeout_response'])
def test_real_sender_and_recovery_without_real_key_or_http(configured,monkeypatch,kind):
    run,p=prepare(configured)
    key=configured/'_secrets/openrouter_api.txt';key.parent.mkdir();key.write_text('fake-openrouter-secret-1234567890')
    relay=Relay();relay.directory=str(configured/'fake_gate')
    def scheduler(binding,runtime,key_file=None):
        assert key_file==key
        return relay
    monkeypatch.setattr(backend,'scheduler',scheduler)
    spec=importlib.util.spec_from_file_location('or_judgments',ROOT/'tests/test_unattended_judge_v3.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    sources=[dict(source_id=1,text='Original complete event')]
    reply=dict(model=p['effective_settings']['model'],provider='DeepInfra',
        choices=[dict(finish_reason='stop',message={'content':json.dumps({'results':[module.judgment(sources[0])]})})],
        usage=dict(prompt_tokens=5,completion_tokens=7,cost=.000001))
    status=200
    if kind=='malformed':reply['choices'][0]['message']['content']='completed malformed {'
    if kind=='wrong_provider':reply['provider']='unexpected'
    if kind=='rate':status=429;reply={'error':{'code':429}}
    if kind=='moderation':status=403;reply={'error':{'message':'Moderation flagged'}}
    if kind=='timeout_response':status=408;reply={'error':{'message':'timeout'}}
    connection=Connection(Response(status,json.dumps(reply)),
        send_error=TimeoutError()if kind=='send_timeout'else None,
        connect_error=TimeoutError()if kind=='connect_timeout'else None)
    monkeypatch.setattr(relay_transport_v6,'make_executor',lambda **kw:OpenRouter(kw['binding'],kw['scheduler'],kw['scheduler_lease'],connection_factory=lambda *a,**k:connection))
    judge.send_zcode(run,p,'token','initial',sources,None,{'id':'lease'})
    contract=__import__(p['validator_module'],fromlist=['VERSION'])
    outcome=judge.completed_outcome(run,dict(token='token',sources='[1]'),{1:sources[0]},
        {t['name']for t in judge.read(run/p['reference'])['topics']},contract)
    if kind=='valid':assert len(outcome['valid'])==1 and outcome['native_completion']
    elif kind=='malformed':assert outcome['errors']and not outcome['held']and outcome['native_completion']
    elif kind=='rate':assert outcome['rate_limited']and not outcome['held']
    elif kind=='moderation':assert outcome['held'][1]['scope']=='request_rejected'
    elif kind=='wrong_provider':assert outcome['backend_stop']
    elif kind=='connect_timeout':assert outcome['local_transport_failure']
    else:assert outcome['held'][1]['scope']=='uncertain_delivery'

def test_frozen_route_is_independent_of_later_settings(configured):
    run,p=prepare(configured)
    (configured/'config/openrouter_model_routes_v4.json').write_text('{}')
    assert judge.verify(run)['relay_backend']['profile']['provider_slug']=='deepinfra/fp8/priority'

def test_full_engine_seed_accounting_and_reported_cost(configured):
    from tests.test_relay_workflow_v1 import FakeScheduler
    from llm_backend.execution_v4 import execute,ExecutionConfig,ExecutionFailure
    run,p=prepare(configured,n=21);scheduler=FakeScheduler()
    spec=importlib.util.spec_from_file_location('or_engine_judgments',ROOT/'tests/test_unattended_judge_v3.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    native=module.FakeTransport(lambda *args:{})
    def send(run,p,token,phase,sources,key,lease):
        c=p['effective_settings']
        config=ExecutionConfig(backend=c['backend'],model=c['model'],provider_slug=c['provider_slug'],provider_response_name=c['provider_response_name'],reasoning_effort=c['reasoning'],**backend.execution_kwargs(p['relay_backend']))
        def transport(job):
            result=native(job);result['backend']='openrouter'
            result['usage']={'cost':.000001,'cost_basis':'reported'}
            result['cache_metrics']={'raw_usage':{'prompt_tokens':5,'completion_tokens':7},'total_input_tokens':5}
            scheduler.call('release',lease['id'],{'kind':'http_complete'});return result
        try:return execute(config,[dict(role='system',content=(run/p['system_prefix']).read_text()),dict(role='user',content=json.dumps({'sources':sources}))],
            root=run/'requests'/token/'execution',provenance=dict(protocol_sha256=judge.sha(run/'protocol.json'),request_token=token,phase=phase),transport=transport)
        except ExecutionFailure as exc:return exc.record
    result=judge.run_engine(run,send=send,scheduler=scheduler)
    assert result['accepted']==21 and result['held']==0
    assert result['cost_usd']==pytest.approx(.000002)and result['output_tokens']==14


def test_pro_judge_and_constructor_freeze_their_own_route_and_caps(configured):
    override=json.loads((ROOT/'config/workflow_overrides/openrouter_deepseek_pro_v4.json').read_bytes())
    sources=configured/'pro_sources.jsonl'
    judge.write_rows(sources,[dict(source_id=99,text='Original event',publication_time='2025-10-20T12:00:00Z')])
    run=configured/'pro_judge'
    p=judge.prepare(run,'gold',sources,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=configured,overrides=override)
    assert p['relay_backend']['profile']['provider_order']==['deepseek','baidu/fp8']
    assert 'output_price_cap_per_million'not in p['relay_backend']['profile']
    assert p['relay_backend']['profile']['reasoning']=='low'
    assert judge.verify(run)['relay_backend']==p['relay_backend']
    run=configured/'pro_constructor'
    constructor.prepare(run,'gold','2025-10-20T00:00:00Z',project=configured,overrides=override)
    p=json.loads((run/'protocol.json').read_bytes())
    assert p['relay_backend']['profile']['provider_order']==['deepseek','baidu/fp8']
    assert constructor.verify(run)['sources']>0
