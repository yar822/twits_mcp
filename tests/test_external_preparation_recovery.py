import json
from pathlib import Path
import pytest
from twits_mcp import external_jobs as jobs, workflow_selection_v2 as selection
from twits_mcp import external_preparation_recovery_v1 as recovery
from test_external_jobs import project,request


@pytest.fixture
def failed(project,monkeypatch):
    req=request(project,workflow='asset_background');req['configuration_id']='windgate-gold-glm-v1'
    registry=project/'registry';entry=jobs.folder(req['request_id'],registry);entry.mkdir(parents=True)
    jobs.write(entry/'request.json',req)
    jobs.write(entry/'receipt.json',dict(request_sha256=jobs.identity(req),state='preparation_failed',error_type='ValueError',error=recovery.ERROR))
    monkeypatch.setattr(selection,'selected',lambda *args,**kwargs:jobs.settings.load_active(project=project))
    def forbidden(*args,**kwargs):pytest.fail('Unexpected inference/delivery')
    monkeypatch.setattr(jobs.subprocess,'run',forbidden)
    return req,entry,registry,project


def test_plan_requires_exact_pre_dispatch_failure(failed):
    req,entry,registry,project=failed
    result=recovery.plan(req['request_id'],registry=registry,project=project)['result']
    assert result['new_model_calls']==0
    (entry/'run').mkdir()
    with pytest.raises(ValueError,match='evidence exists'):
        recovery.plan(req['request_id'],registry=registry,project=project)


def test_recovery_keeps_originals_and_is_idempotent(failed,monkeypatch):
    req,entry,registry,project=failed
    original={p.name:p.read_bytes() for p in entry.iterdir()}
    planned=recovery.plan(req['request_id'],registry=registry,project=project)['result']
    action=dict(version=recovery.VERSION,request_id=req['request_id'],plan_sha256=planned['plan_sha256'])
    calls=[]
    def prepare(value,*,registry,project):
        calls.append(value)
        target=jobs.folder(value['request_id'],registry);target.mkdir(parents=True)
        jobs.write(target/'request.json',value)
        return jobs.envelope('prepare',dict(state='prepared',actions=[],in_flight_or_unknown_deliveries=[]))
    monkeypatch.setattr(jobs,'prepare',prepare)
    monkeypatch.setattr(jobs,'inspect_job',lambda *args,**kwargs:jobs.envelope('status',dict(state='prepared')))
    recovery.apply(req['request_id'],action,registry=registry,project=project)
    recovery.apply(req['request_id'],action,registry=registry,project=project)
    assert calls==[req]
    assert all((entry/name).read_bytes()==value for name,value in original.items())
    target=recovery.recovered_registry(req['request_id'],registry=registry,project=project)
    assert target.is_relative_to(entry)
    proof=jobs.read(entry/'preparation_recovery.json');proof['request_sha256']='changed';jobs.write(entry/'preparation_recovery.json',proof)
    with pytest.raises(ValueError,match='seal'):
        recovery.recovered_registry(req['request_id'],registry=registry,project=project)


@pytest.mark.parametrize('change',['error','request','plan'])
def test_no_blind_replay_or_changed_request(failed,change):
    req,entry,registry,project=failed
    planned=recovery.plan(req['request_id'],registry=registry,project=project)['result']
    if change=='error':
        value=jobs.read(entry/'receipt.json');value['error']='delivery uncertain';jobs.write(entry/'receipt.json',value)
    elif change=='request':
        value=jobs.read(entry/'request.json');value['end_exclusive_utc']='2026-01-03T00:00:00Z';jobs.write(entry/'request.json',value)
    with pytest.raises(ValueError):
        recovery.apply(req['request_id'],dict(version=recovery.VERSION,request_id=req['request_id'],plan_sha256='wrong' if change=='plan' else planned['plan_sha256']),registry=registry,project=project)


def test_new_glm_binding_resolver_uses_same_discovery_table(failed):
    req,entry,registry,project=failed
    from twits_mcp.external_job_bindings_v2 import resolve
    config,effective=resolve(req,entry,registry,project=project)
    assert jobs.settings.configuration_digest(jobs.read(config))==req['expected_configuration_sha256']
    assert effective['input_bindings']==req['input_bindings']


def test_recovery_plan_and_action_follow_shared_schema(failed):
    import jsonschema
    req,_,registry,project=failed
    response=recovery.plan(req['request_id'],registry=registry,project=project)
    schema=jobs.read(jobs.SCHEMA)
    jsonschema.validate(response,schema)
    jsonschema.validate(dict(version=recovery.VERSION,request_id=req['request_id'],plan_sha256=response['result']['plan_sha256']),schema)
