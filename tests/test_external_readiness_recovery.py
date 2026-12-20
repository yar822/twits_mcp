"""Finite readiness recovery; network, model and process delivery disabled."""
import json
from pathlib import Path

import pytest

from twits_mcp import external_jobs as jobs, workflow_selection_v2 as selection
from twits_mcp import external_job_bindings_v2 as bindings
from twits_mcp import external_readiness_recovery_v1 as recovery
from test_external_jobs import project,request,no_delivery,fixture_launcher,complete_judge,action


@pytest.fixture
def failed(project,monkeypatch):
    req=request(project);req['configuration_id']='windgate-gold-glm-v1'
    req['input_bindings']['background']=dict(request_id='accepted-background',request_sha256='a'*64,outputs=dict(accepted_background='b'*64))
    req['input_bindings']['worldview']=dict(request_id='accepted-worldview',request_sha256='c'*64,outputs=dict(accepted_worldview='d'*64))
    registry=project/'registry';entry=jobs.folder(req['request_id'],registry);entry.mkdir(parents=True)
    jobs.write(entry/'request.json',req)
    jobs.write(entry/'receipt.json',dict(request_sha256=jobs.identity(req),state='preparation_failed',error_type='ValueError',error='Not a verified empty selection'))
    jobs.write(entry/'selected_configuration.json',jobs.settings.load_active(project=project))
    jobs.write(entry/'effective_request.json',req)
    (entry/'sources.jsonl').write_bytes(Path(req['input_bindings']['sources']['path']).read_bytes())
    (entry/'prepare.stdout.log').write_text('')
    (entry/'prepare.stderr.log').write_text('Traceback\nValueError: Source download incomplete\n')
    run=entry/'run';jobs.settings.snapshot_run(run,'worldview_judging','demo',project=project,
        scope=dict(start_utc=req['start_utc'],end_exclusive_utc=req['end_exclusive_utc'],input_manifest_sha256=req['input_bindings']['sources']['sha256']))
    jobs.write(run/'preparation_failure.json',dict(error_type='ValueError',message='Source download incomplete'))
    (run/'inputs').mkdir();(run/'inputs/original_sources.jsonl').write_bytes((entry/'sources.jsonl').read_bytes())
    jobs.write(run/'inputs/message_filter.json',{})
    monkeypatch.setattr(selection,'selected',lambda *args,**kwargs:jobs.settings.load_active(project=project))
    monkeypatch.setattr(recovery,'_readiness',lambda *args:dict(ready=True,provenance_sha256=jobs.identity({})))
    expected_background=jobs.folder('accepted-background',registry)
    def resolve(value,target,scope,*,project):
        assert scope==registry
        assert jobs.folder('accepted-background',scope)==expected_background
        path=target/'selected_configuration.json';jobs.write(path,jobs.settings.load_active(project=project))
        jobs.write(target/'effective_request.json',value);return path,value
    monkeypatch.setattr(bindings,'resolve',resolve)
    def invoke(module,args,target,label,*,project):
        assert module=='twits_mcp.workflow_selection' and label=='prepare'
        assert target==entry/recovery.DIRECTORY/'prepared'
        args=list(map(str,args))
        names=('--run','--instrument','--sources','--start-utc','--end-exclusive-utc')
        converted=['prepare']
        for name in names:converted.extend((name,args[args.index(name)+1]))
        result=fixture_launcher('worldview_judge.job',converted,target,label,project=project)
        for name in ('original_sources.jsonl','message_filter.json'):
            (target/'run/inputs'/name).write_bytes((run/'inputs'/name).read_bytes())
        return result
    monkeypatch.setattr(jobs,'invoke',invoke)
    return req,entry,registry,project


def test_originals_preserved_same_identity_standard_status_and_no_global_routing_patch(failed):
    req,entry,registry,project=failed
    before={str(p.relative_to(entry)):p.read_bytes() for p in entry.rglob('*') if p.is_file()}
    normal_folder=jobs.folder;normal_prepare=jobs.prepare;normal_load=jobs.load_job
    value=recovery.plan(req['request_id'],registry=registry,project=project)
    view=recovery.apply(value,registry=registry,project=project)
    assert view['result']['state']=='prepared' and view['result']['request_sha256']==jobs.identity(req)
    assert view['result']['actions']==[] and view['result']['in_flight_or_unknown_deliveries']==[]
    assert recovery.apply(value,registry=registry,project=project)==view
    assert jobs.folder is normal_folder and jobs.prepare is normal_prepare and jobs.load_job is normal_load
    assert all((entry/name).read_bytes()==data for name,data in before.items())
    assert jobs.read(entry/'receipt.json')['state']=='preparation_failed'
    assert jobs.inspect_job(req['request_id'],registry=registry,project=project)['result']['state']=='prepared'
    assert recovery.recovered_entry(req['request_id'],registry=registry,project=project)==entry/recovery.DIRECTORY/'prepared'


@pytest.mark.parametrize('change',['protocol','checkpoint','actions','requests','failure','input','empty_selection'])
def test_existing_delivery_changed_evidence_and_unproven_failure_fail_closed(failed,change):
    req,entry,registry,project=failed
    if change in ('protocol','checkpoint'):jobs.write(entry/'run'/('protocol.json' if change=='protocol' else 'checkpoint.sqlite3'),{})
    if change in ('actions','requests'):
        (entry/change).mkdir();jobs.write(entry/change/'intent.json',{})
    if change=='failure':jobs.write(entry/'run/preparation_failure.json',dict(error_type='ValueError',message='authentication failed'))
    if change=='input':(entry/'sources.jsonl').write_text('changed')
    if change=='empty_selection':(entry/'run/inputs/original_sources.jsonl').write_text('')
    with pytest.raises(ValueError):recovery.plan(req['request_id'],registry=registry,project=project)


def test_new_download_fence_and_changed_plan_do_not_prepare(failed,monkeypatch):
    req,entry,registry,project=failed;value=recovery.plan(req['request_id'],registry=registry,project=project)
    def fence(*args):raise ValueError('Source download incomplete')
    monkeypatch.setattr(recovery,'_readiness',fence)
    with pytest.raises(ValueError,match='download incomplete'):recovery.apply(value,registry=registry,project=project)
    assert not (entry/recovery.DIRECTORY/'prepared').exists()
    value['request_sha256']='changed'
    with pytest.raises(ValueError,match='seal'):recovery.apply(value,registry=registry,project=project)


def test_changed_link_or_child_request_never_redirects(failed):
    req,entry,registry,project=failed;value=recovery.plan(req['request_id'],registry=registry,project=project)
    recovery.apply(value,registry=registry,project=project)
    target=entry/recovery.DIRECTORY/'prepared';child=jobs.read(target/'request.json');child['request_id']='different';jobs.write(target/'request.json',child)
    with pytest.raises(ValueError,match='identity'):jobs.inspect_job(req['request_id'],registry=registry,project=project)


def test_current_eligibility_cannot_silently_replace_frozen_selection(failed,monkeypatch):
    req,entry,registry,project=failed;value=recovery.plan(req['request_id'],registry=registry,project=project)
    monkeypatch.setattr(recovery,'_readiness',lambda *args:dict(provenance_sha256='different'))
    with pytest.raises(ValueError,match='no rebase'):recovery.apply(value,registry=registry,project=project)
    assert not (entry/recovery.MARKER).exists()


def test_normal_action_and_completed_reads_use_child_without_rechecking_live_fences(failed,monkeypatch):
    req,entry,registry,project=failed;value=recovery.plan(req['request_id'],registry=registry,project=project)
    view=recovery.apply(value,registry=registry,project=project)
    target=entry/recovery.DIRECTORY/'prepared';calls=[]
    def invoke(module,args,where,label,**kwargs):
        assert module=='worldview_judge.job' and args[0]=='resume' and where==target
        calls.append(label);complete_judge(target/'run');return 0
    def fence(*args):raise ValueError('New collection fence must not invalidate a frozen job')
    monkeypatch.setattr(jobs,'invoke',invoke);monkeypatch.setattr(recovery,'_readiness',fence)
    result=jobs.act(req['request_id'],action(req,view),registry=registry,project=project,authorize_inference=True)
    assert result['result']['job']['state']=='completed' and len(calls)==1
    assert not list(entry.glob('action-*')) and len(list(target.glob('action-*.intent.json')))==1
    assert jobs.read(entry/'receipt.json')['state']=='preparation_failed'
    assert jobs.inspect_job(req['request_id'],registry=registry,project=project)['result']['computation_complete']
