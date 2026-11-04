"""Domain-neutral invocation/checkpoint checks; never sends model requests."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import threading
import pytest
from twits_mcp import llm_execution as e
from twits_mcp.prompt_layout import reference_messages,prefix_hash

def config():
    return e.ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',provider_response_name='Z.ai')

def messages(n=1):return reference_messages('Interpret supplied evidence only',{'asset':'gold'},{'state':n})

def test_headline_transport_remains_compatible_alias():
    from twits_mcp import worldview_harness,llm_transport
    assert worldview_harness.http_once is llm_transport.http_once


def invoke(tmp_path,transport,**kwargs):
    return e.execute(kwargs.pop('config',config()),kwargs.pop('messages',messages()),
        root=tmp_path,provenance={'schema':'synthetic/v1'},rate_controller_directory=tmp_path/'shared_rate',
        transport=transport,**kwargs)

class Fake:
    def __init__(self,fail=False):self.calls=[];self.fail=fail
    def __call__(self,job):
        self.calls.append(job)
        assert job[6]['rate_controller_directory'].endswith('shared_rate')
        return dict(raw=None if self.fail else {'wind':'UP'},error='Synthetic failure' if self.fail else None,
            available_at_utc='2026-10-24T01:00:00Z',usage={'cost':0})

def test_neutral_prompt_accepts_state_without_headline_targets():
    assert prefix_hash(messages())==prefix_hash(messages(2))
    assert messages()[1]!=messages(2)[1]
    assert 'targets' not in json.loads(messages()[1]['content'])

def test_exact_checkpoint_reuse_preserves_availability(tmp_path):
    fake=Fake();a=invoke(tmp_path,fake);b=invoke(tmp_path,fake)
    assert len(fake.calls)==1 and not a.reused and b.reused
    assert a.record==b.record and b.record['available_at_utc']=='2026-10-24T01:00:00Z'
    assert json.loads((tmp_path/'requests'/a.request_id/'request.json').read_text())['request']==a.record['request']

def test_context_and_model_change_identity_not_prefix(tmp_path):
    fake=Fake();a=invoke(tmp_path,fake);b=invoke(tmp_path,fake,messages=messages(2))
    c=invoke(tmp_path,fake,config=replace(config(),model='GLM-5.3-Flash'))
    assert len({a.request_id,b.request_id,c.request_id})==3 and len(fake.calls)==3

def test_failure_is_saved_not_retried_or_fallback(tmp_path):
    fake=Fake(fail=True)
    for _ in range(2):
        with pytest.raises(e.ExecutionFailure) as failure:invoke(tmp_path,fake)
        assert failure.value.record['status']=='failed'
    assert len(fake.calls)==1

def test_uncertain_transport_exception_does_not_leak_message_or_resend(tmp_path):
    calls=[]
    def broken(job):calls.append(job);raise RuntimeError('SECRET-DO-NOT-PERSIST')
    for _ in range(2):
        with pytest.raises(e.ExecutionFailure) as error:invoke(tmp_path,broken)
    assert len(calls)==1
    assert error.value.record['attempt']['delivery_status']=='unknown'
    assert 'SECRET-DO-NOT-PERSIST' not in ''.join(p.read_text() for p in tmp_path.rglob('*.json'))

def test_unresolved_owner_blocks_duplicate_send(tmp_path):
    entered=threading.Event();finish=threading.Event()
    def blocked(job):entered.set();assert finish.wait(5);return dict(raw={'wind':'DOWN'},available_at_utc=e.now())
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(invoke,tmp_path,blocked)
        assert entered.wait(5)
        try:
            with pytest.raises(e.UnresolvedRequest):invoke(tmp_path,blocked)
        finally:finish.set()
        assert future.result().record['status']=='completed'

def test_interrupted_directory_not_reissued(tmp_path):
    fake=Fake();a=invoke(tmp_path,fake)
    (tmp_path/'requests'/a.request_id/'result.json').unlink()
    with pytest.raises(e.UnresolvedRequest):invoke(tmp_path,fake)
    assert len(fake.calls)==1

def test_corrupt_result_refused(tmp_path):
    fake=Fake();a=invoke(tmp_path,fake);path=tmp_path/'requests'/a.request_id/'result.json'
    value=json.loads(path.read_text());value['attempt']['raw']={'wind':'TAMPERED'};path.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='Corrupt'):invoke(tmp_path,fake)
    assert len(fake.calls)==1

def test_saved_fake_never_reused_for_real_transport(tmp_path,monkeypatch):
    fake=Fake();a=invoke(tmp_path,fake)
    monkeypatch.setattr('twits_mcp.zcode_adapter.ZCodeCLI',lambda:fake)
    real=e.execute(config(),messages(),root=tmp_path,provenance={'schema':'synthetic/v1'},
        rate_controller_directory=tmp_path/'shared_rate',key_file='not-read-by-fake')
    assert a.request_id!=real.request_id and len(fake.calls)==2

def test_selected_backend_dispatch_and_no_fallback(tmp_path,monkeypatch):
    fake=Fake()
    monkeypatch.setattr('twits_mcp.claude_adapter.ClaudeCLI',lambda:fake)
    monkeypatch.setattr('twits_mcp.zcode_adapter.ZCodeCLI',lambda:pytest.fail('Wrong backend'))
    monkeypatch.setattr('twits_mcp.llm_transport.http_once',lambda *a:pytest.fail('No fallback'))
    cfg=e.ExecutionConfig(backend='claude_cli',model='claude-sonnet-4-6',provider_slug='claude-cli',provider_response_name='Anthropic')
    result=e.execute(cfg,messages(),root=tmp_path,provenance={},rate_controller_directory=tmp_path/'shared_rate')
    assert result.record['attempt']['raw']=={'wind':'UP'}

def test_openrouter_request_requires_explicit_route_and_caps():
    with pytest.raises(ValueError,match='caps'):e.ExecutionConfig('openrouter','test/model','route','Route')
    cfg=e.ExecutionConfig('openrouter','test/model','route','Route',input_price_cap_per_million=.1,output_price_cap_per_million=.2,max_output_tokens=500)
    body=e.build_body(cfg,messages())
    assert body['provider']['only']==['route'] and body['provider']['allow_fallbacks'] is False
    assert body['max_tokens']==500

@pytest.mark.parametrize('kwargs',[{'backend':'unknown'},{'model':'auto'},{'reasoning_effort':'unknown'},{'max_output_tokens':99}])
def test_invalid_cli_settings_refused(kwargs):
    with pytest.raises(ValueError):replace(config(),**kwargs)

def test_missing_key_refused_before_creating_job(tmp_path):
    with pytest.raises(ValueError,match='key file'):e.execute(config(),messages(),root=tmp_path,provenance={})
    assert not list(tmp_path.iterdir())

def test_nonobject_output_refused(tmp_path):
    with pytest.raises(e.ExecutionFailure):invoke(tmp_path,lambda job:{'raw':['not-a-state']})

@pytest.mark.parametrize('flags',[{'fatal_backend':True},{'http_status':429}])
def test_backend_failure_flags_override_json(tmp_path,flags):
    with pytest.raises(e.ExecutionFailure):invoke(tmp_path,lambda job:dict(raw={'wind':'UP'},**flags))


def test_json_normalized_provenance_reuses_checkpoint(tmp_path):
    fake=Fake();kwargs=dict(root=tmp_path,provenance={'tuple':('a','b')},rate_controller_directory=tmp_path/'shared_rate',transport=fake)
    a=e.execute(config(),messages(),**kwargs);b=e.execute(config(),messages(),**kwargs)
    assert a.record==b.record and b.reused and len(fake.calls)==1


@pytest.mark.parametrize('explicit',[True,False])
@pytest.mark.parametrize('normal_interval_ms',[None,1000])
def test_zcode_controller_directory(tmp_path,monkeypatch,explicit,normal_interval_ms):
    from twits_mcp.zcode_adapter import ZCodeCLI
    key=tmp_path/'key';key.write_text('synthetic-test-key-value')
    def fail_after_guard(*args,**kwargs):raise OSError('finite synthetic failure')
    monkeypatch.setattr('twits_mcp.zcode_adapter.subprocess.run',fail_after_guard)
    fake=Fake();body=e.build_body(config(),messages());output=tmp_path/'requests'/'sample'/'attempt.json'
    context={'prompt_layout':'fixed_system_v1','request_preamble':'Generic judgment; not headline classification.'}
    if explicit:context['rate_controller_directory']=str(tmp_path/'shared_rate')
    result=ZCodeCLI(normal_interval_ms=normal_interval_ms)((body,e.Provider('zcode-cli','Z.ai'),key,output,30,0,context))
    assert result['raw'] is None
    guard=json.loads((output.with_suffix('')/'guard.json').read_text())
    from llm_backend.rate_limit import api_key_rate_directory
    assert guard['controller']==str(api_key_rate_directory('zcode_cli','synthetic-test-key-value'))
    from llm_backend.rate_limit import RATE_POLICY
    expected={**RATE_POLICY,'normalMs':normal_interval_ms or RATE_POLICY['normalMs']}
    assert guard['policy']==expected
    assert RATE_POLICY['normalMs']==10000
    assert (output.with_suffix('')/'prompt.txt').read_text().startswith('Generic judgment; not headline classification.')
