"""Durable local recovery with synthetic jobs; all delivery is disabled."""
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

from twits_mcp import external_jobs as jobs
from twits_mcp import external_headline_recovery_v1 as recovery
from worldview_judge.unattended_state_v2 import State
from llm_backend.adapters.python_api_relay_v1 import wire_body

AT='2026-12-01T15:58:33.253903Z'


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Network/model/process delivery disabled')
    monkeypatch.setattr(socket.socket,'connect',forbidden);monkeypatch.setattr(subprocess,'run',forbidden)
    for name in ('execution','execution_v5'):
        module=__import__('llm_backend.'+name,fromlist=['execute']);monkeypatch.setattr(module,'execute',forbidden)
    monkeypatch.setattr(jobs.settings,'mark_run_used',forbidden)


def write_rows(path,values):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values),encoding='utf8')


@pytest.fixture
def parent(tmp_path,monkeypatch,request):
    extra_hold=bool(getattr(request,'param',False))
    project=tmp_path/'project';registry=project/'registry';entry=jobs.folder('headlines',registry);run=entry/'run';run.mkdir(parents=True)
    (run/'inputs').mkdir();(run/'processing_owner').mkdir()
    for p in (entry/'.external-owner.lock',run/'.runner.lock',run/'processing_owner/.runner.lock'):p.write_bytes(b'0')
    sources=[dict(source_id=sid,text='Original Gold news '+str(sid),metadata=dict(publication_time='2026-11-30T12:00:00Z',judge_week='2026-11-30')) for sid in range(1,92 if extra_hold else 91)]
    write_rows(run/'inputs/sources.jsonl',sources)
    jobs.write(run/'inputs/reference.json',dict(topics=[dict(name='Haven',subtopics=['Equity stress']),dict(name='Rates',subtopics=['Policy'])]))
    (run/'inputs/prefix.txt').write_text('Frozen Gold judge prompt and exact reference.',encoding='utf8')
    effective=dict(backend='zcode_cli',model='GLM-5.3',reasoning='low',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI',
        timeout_seconds=1200,max_output_tokens=32768,max_correction_rounds=3)
    frozen={}
    dependencies=('worldview_judge/light_contract_v291.py','worldview_judge/light_contract_v27.py','worldview_judge/light_output_recovery_v1.py',
        'worldview_judge/unattended_recovery_v1.py','worldview_create/digest_filter_v3.py','worldview_create/digest_filter.py')
    for name in dependencies:
        dest=run/'runtime'/name;dest.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(jobs.PROJECT/name,dest);frozen['runtime/'+name]=jobs.sha(dest)
    for p in (run/'inputs').iterdir():frozen[p.relative_to(run).as_posix()]=jobs.sha(p)
    protocol=dict(version='light-unattended-runner-v2.18-reference-background',effective_settings=effective,api_transport='python_api',
        total_sources=len(sources),frozen_files=frozen,reference='inputs/reference.json',validator_module='worldview_judge.light_contract_v291',
        validator_version='light-seven-field-contract-v2.9.1-digest-v3',workflow_version='light-worldview-judge-v2.9.16-draft',
        worldview_sha256='4'*64,start_utc='2026-11-30T00:00:00Z',end_exclusive_utc='2026-12-01T00:00:00Z',cutoff_exclusive_utc='2026-06-20T00:00:00Z',
        weekly_context=dict(source_weeks={str(s['source_id']):'2026-11-30' for s in sources},weeks={'2026-11-30':dict(prefix='inputs/prefix.txt')}))
    jobs.write(run/'protocol.json',protocol);(run/'protocol.sha256').write_text(jobs.sha(run/'protocol.json'))
    state=State(run);state.initialize(sources)
    original=[];provenance=[]
    for source in sources[:89]:
        sid=source['source_id'];judgment=dict(source_id=sid,text=source['text'],topics=['Haven'],reason='Reported evidence.',direction='positive',kind='driver_information',strength='medium')
        prov=dict(phase='initial',request_token='accepted-original',request_id='a'*64,available_at_utc=AT,text_echo_recovery=None)
        with state.db:state.db.execute("UPDATE sources SET status='accepted',initial_done=1,judgment=?,provenance=? WHERE id=?",(json.dumps(judgment),json.dumps(prov),sid))
        original.append(judgment);provenance.append(dict(source_id=sid,**prov))
    raw=dict(results=[dict(source_id=90,text=sources[89]['text'],topics=['Haven','Equity stress'],reason='Reported conditional evidence.',direction='positive',kind='driver_information',strength='medium')])
    token='correction-3';body=dict(model='GLM-5.3',messages=[dict(role='system',content='Frozen Gold judge prompt and exact reference.'),dict(role='user',content=recovery.CORRECTION_PREFIX+json.dumps(dict(sources=[dict(source_id=90,text=sources[89]['text'])]),ensure_ascii=False,separators=(',',':')))],max_tokens=32768,thinking=dict(type='enabled'),reasoning_effort='low')
    config={k:effective[k] for k in ('backend','model','provider_slug','provider_response_name','timeout_seconds','max_output_tokens')};config['reasoning_effort']='low'
    spec=dict(executor_version='shared-llm-execution/v5-codex-judge',config=config,body=body,provenance=dict(protocol_sha256=jobs.sha(run/'protocol.json'),request_token=token,phase='correction'),injected_transport=True)
    rid=jobs.identity(spec);folder=run/'requests'/token/'execution/requests'/rid
    folder.mkdir(parents=True)
    jobs.write(folder/'request.json',dict(request_id=rid,request=spec))
    raw_text=json.dumps(raw,ensure_ascii=False)
    (folder/'attempt').mkdir();(folder/'attempt/response_text.txt').write_text(raw_text,encoding='utf8')
    api=dict(task_hash=rid,body=body,raw=raw,http_status=200,delivery_status='http_response_received',available_at_utc=AT)
    jobs.write(folder/'attempt.json',api);jobs.write(folder/'attempt/response_metadata.json',dict(stop_reason='end_turn'))
    jobs.write(folder/'attempt/outbound_body.json',wire_body(body));write_rows(folder/'attempt/audit.jsonl',[dict(event='model_response',status=200),dict(event='response_finished')])
    record=dict(request_id=rid,request=spec,attempt=api,status='completed',available_at_utc=AT);jobs.write(folder/'result.json',dict(record,record_hash=jobs.identity(record)))
    outcome=dict(valid=[],errors={'90':'Invalid topic names'},held={},extras=[],request_id=rid,available_at_utc=AT,native_completion=True,backend_stop=False,recovery=dict(original_response_sha256=jobs.sha(folder/'attempt/response_text.txt')))
    jobs.write(run/'requests'/token/'outcome.json',outcome)
    with state.db:
        state.db.execute("UPDATE sources SET status='exhausted',initial_done=1,corrections=3,last_pass=3,error='Invalid topic names' WHERE id=90")
        if extra_hold:state.db.execute("UPDATE sources SET status='held',initial_done=1,scope='uncertain_delivery',error='unknown' WHERE id=91")
        for n in range(4):
            state.db.execute('INSERT INTO requests(token,phase,pass,sources,status,created,request_id,outcome) VALUES(?,?,?,?,?,?,?,?)',
                (token if n==3 else 'attempt-'+str(n),'correction' if n else 'initial',n,'[90]','done',f'2026-12-01T15:58:{20+n:02}Z',rid if n==3 else 'b'*64,json.dumps(outcome)))
    state.close()
    write_rows(run/'judgments.jsonl',original);write_rows(run/'judgment_provenance.jsonl',provenance);write_rows(run/'pending.jsonl',[dict(source_id=90)])
    jobs.write(run/'summary.json',dict(status='completed',accepted=89,pending=len(sources)-89));jobs.write(run/'FINAL_AUDIT.json',dict(status='passed',checks=dict(full_accounting=True)))
    request=dict(workflow='worldview_judging',instrument='gold',request_id='headlines',start_utc=protocol['start_utc'],end_exclusive_utc=protocol['end_exclusive_utc'],evidence_cutoff_exclusive_utc=protocol['cutoff_exclusive_utc'],expected_configuration_sha256='c'*64)
    receipt=dict(state='prepared',request_sha256='d'*64)
    resolved=dict(asset_settings={},configuration_sha256='c'*64,workflow_version=protocol['workflow_version'],effective_settings=effective)
    def load(*args,**kwargs):
        p=jobs.read(run/'protocol.json')
        if jobs.sha(run/'protocol.json')!=(run/'protocol.sha256').read_text():raise ValueError('Frozen protocol changed')
        for name,h in p['frozen_files'].items():
            if jobs.sha(run/name)!=h:raise ValueError('Frozen file changed')
        return entry,request,receipt,run,resolved
    monkeypatch.setattr(jobs,'load_job',load)
    return SimpleNamespace(project=project,registry=registry,entry=entry,run=run,folder=folder,token=token,rid=rid,protocol=protocol)


def plan(p):return recovery.plan('headlines',registry=p.registry,project=p.project)['result']


def action(p,name='local-repair-1'):
    value=plan(p)
    return dict(schema_version=jobs.VERSION,recovery_version=recovery.VERSION,action_id=name,request_sha256=value['request_sha256'],plan_sha256=value['plan_sha256'],
        authorization=dict(inference=False,authorized_by='offline fixture only',authorized_at_utc=AT))


def apply(p,a,after=None):return recovery.apply('headlines',a,registry=p.registry,project=p.project,after=after)


def mutate_record(p,change):
    record=jobs.read(p.folder/'result.json');record.pop('record_hash');change(record);record['record_hash']=jobs.identity(record);jobs.write(p.folder/'result.json',record)
    jobs.write(p.folder/'attempt.json',record['attempt'])


def test_complete_revision_preserves_89_originals_and_budgets(parent):
    original={p:p.read_bytes() for p in parent.run.rglob('*') if p.is_file()}
    p=plan(parent);assert len(p['candidates'])==1 and p['candidates'][0]['corrections_consumed']==3 and p['new_model_calls']==0
    a=action(parent);response=apply(parent,a);receipt=response['result']
    assert receipt['effective_counts']==dict(total=90,accepted=90,unresolved=0)
    assert receipt['available_at_utc']>AT and receipt['computation_complete']
    assert all(p.read_bytes()==raw for p,raw in original.items())
    assert apply(parent,a)==response
    output=Path(receipt['outputs'][0]['path']);assert output.is_relative_to(parent.run)
    assert recovery.rows(output)[:89]==recovery.rows(parent.run/'judgments.jsonl')
    status=jobs.inspect_job('headlines',registry=parent.registry,project=parent.project)['result']
    assert status['computation_complete'] and status['counts']['accepted']==90
    assert status['headline_recovery']['forensic']['counts']['accepted']==89
    assert status['headline_recovery']['forensic']['failures'][0]['corrections']==3


@pytest.mark.parametrize('point',['intent','outputs','receipt'])
def test_crash_same_action_finishes_without_changing_originals(parent,point):
    a=action(parent)
    def crash(name):
        if name==point:raise RuntimeError('simulated crash')
    with pytest.raises(RuntimeError):apply(parent,a,crash)
    effective=recovery.effective(parent.run)
    assert bool(effective)==(point=='receipt')
    result=apply(parent,a)
    assert result['result']['computation_complete']
    if point=='receipt':assert {k:v for k,v in result['result'].items() if k!='files'}==effective


@pytest.mark.parametrize('kind',['plan','request','authorization'])
def test_action_cas_and_local_authority(parent,kind):
    a=action(parent)
    if kind=='authorization':a['authorization']['inference']=True
    else:a[kind+'_sha256']='0'*64
    with pytest.raises(ValueError):apply(parent,a)
    assert not (parent.run/recovery.VERSION).exists()


@pytest.mark.parametrize('change',['wrong_source','wrong_model','wrong_prefix','wrong_response','wrong_outcome'])
def test_evidence_tampering_is_rejected(parent,change):
    if change=='wrong_response':(parent.folder/'attempt/response_text.txt').write_text('{"results":[]}')
    elif change=='wrong_outcome':jobs.write(parent.run/'requests'/parent.token/'outcome.json',dict(valid=[]))
    else:
        def mutate(x):
            if change=='wrong_model':x['request']['config']['model']='other'
            elif change=='wrong_prefix':x['request']['body']['messages'][0]['content']='other prefix'
            else:x['request']['body']['messages'][1]['content']='{"sources":[]}'
        mutate_record(parent,mutate)
    with pytest.raises(ValueError):plan(parent)


@pytest.mark.parametrize('mode',['unknown','incomplete','protected'])
def test_delivery_proof_and_protected_stops_remain_held(parent,mode):
    if mode=='protected':
        with sqlite3.connect(parent.run/'checkpoint.sqlite3') as db:db.execute('INSERT INTO meta VALUES(?,?)',('backend_fatal','true'))
    elif mode=='unknown':mutate_record(parent,lambda r:r['attempt'].update(delivery_status='unknown'))
    else:jobs.write(parent.folder/'attempt/response_metadata.json',dict(stop_reason='max_tokens'))
    p=plan(parent);assert p['candidates']==[] and p['blockers']
    with pytest.raises(ValueError,match='No eligible'):apply(parent,action(parent))


def test_newer_unknown_owner_cannot_reuse_old_completed_proof(parent):
    with sqlite3.connect(parent.run/'checkpoint.sqlite3') as db:
        db.execute("INSERT INTO requests(token,phase,pass,sources,status,created) VALUES('new-owner','initial',0,'[90]','running','2026-12-02T00:00:00Z')")
    p=plan(parent);assert not p['candidates'] and p['blockers'][0]['reason']=='active_request'


def test_real_lock_conflict_is_rejected_without_new_files(parent):
    with recovery.lock_file(parent.run/'.runner.lock',False):
        with pytest.raises(ValueError,match='live owner'):plan(parent)
        with pytest.raises(ValueError):apply(parent,dict(schema_version=jobs.VERSION,recovery_version=recovery.VERSION,action_id='x',request_sha256='a'*64,plan_sha256='b'*64,authorization=dict(inference=False,authorized_by='fixture',authorized_at_utc=AT)))


def test_stale_plan_accepted_and_budget_mutation_fail(parent):
    a=action(parent)
    with sqlite3.connect(parent.run/'checkpoint.sqlite3') as db:db.execute("UPDATE sources SET corrections=2 WHERE id=90")
    with pytest.raises(ValueError,match='accounting'):apply(parent,a)


def test_committed_output_and_original_evidence_mutations_fail(parent):
    receipt=apply(parent,action(parent))['result'];path=Path(receipt['outputs'][0]['path'])
    raw=path.read_bytes();path.write_bytes(raw+b'\n')
    with pytest.raises(ValueError,match='revision hash'):recovery.effective(parent.run)
    path.write_bytes(raw)
    with sqlite3.connect(parent.run/'checkpoint.sqlite3') as db:db.execute("UPDATE sources SET error='changed' WHERE id=90")
    with pytest.raises(ValueError,match='checkpoint changed'):recovery.effective(parent.run)


def test_duplicate_identity_conflict_and_no_second_revision(parent):
    a=action(parent);apply(parent,a)
    changed=dict(a,plan_sha256='0'*64)
    with pytest.raises(ValueError,match='identity conflict'):apply(parent,changed)
    with pytest.raises(ValueError,match='already committed'):apply(parent,dict(a,action_id='different-id'))


def test_actual_production_plan_read_only():
    request='gold-jun20-reuse-online-v1-headlines-f23929421be2deb56bc1'
    if not jobs.folder(request,jobs.REGISTRY).exists():pytest.skip('local production evidence unavailable')
    p=recovery.plan(request)['result']
    assert p['original_counts']==dict(total=90,accepted=89,unresolved=1) and p['completion_ready']
    assert p['candidates'][0]['source_id']==1087635 and p['candidates'][0]['corrections_remaining']==0
    assert p['new_model_calls']==0


@pytest.mark.parametrize('parent',[True],indirect=True)
def test_partial_local_repair_keeps_other_unknown_hold(parent):
    p=plan(parent);assert not p['completion_ready'] and p['blockers'][0]['source_id']==91
    result=apply(parent,action(parent))['result']
    assert result['effective_counts']==dict(total=91,accepted=90,unresolved=1) and not result['outputs']
    status=jobs.inspect_job('headlines',registry=parent.registry,project=parent.project)['result']
    assert not status['computation_complete'] and status['in_flight_or_unknown_deliveries']
    assert len(status['failures'])==1 and status['failures'][0]['source_id']==91


def test_saved_action_uses_copied_code_after_upgrade(parent,monkeypatch,tmp_path):
    a=action(parent)
    def crash(point):
        if point=='intent':raise RuntimeError('crash')
    with pytest.raises(RuntimeError):apply(parent,a,crash)
    upgraded=tmp_path/'upgraded.py';upgraded.write_bytes(Path(recovery.__file__).read_bytes()+b'\n# checkout upgrade\n')
    monkeypatch.setattr(recovery,'__file__',str(upgraded))
    assert apply(parent,a)['result']['computation_complete']
    # A returned receipt remains readable through the upgraded launcher.
    assert apply(parent,a)['result']['computation_complete']


def test_commit_availability_is_not_backdated_after_crash(parent,monkeypatch):
    a=action(parent);monkeypatch.setattr(jobs.settings,'now',lambda:'2026-12-02T08:00:00Z')
    def crash(point):
        if point=='outputs':raise RuntimeError('crash')
    with pytest.raises(RuntimeError):apply(parent,a,crash)
    monkeypatch.setattr(jobs.settings,'now',lambda:'2026-12-03T08:00:00Z')
    receipt=apply(parent,a)['result'];assert receipt['available_at_utc']=='2026-12-03T08:00:00Z'
    assert all(o['available_at_utc']==receipt['available_at_utc'] for o in receipt['outputs'])


def test_schema_and_cli_read_only_plan(parent,capsys):
    from jsonschema import Draft202012Validator
    validator=Draft202012Validator(jobs.read(jobs.SCHEMA));validator.check_schema(validator.schema)
    p=recovery.plan('headlines',registry=parent.registry,project=parent.project);validator.validate(p)
    a=action(parent);validator.validate(a)
    result=apply(parent,a);validator.validate(result)
    validator.validate(jobs.inspect_job('headlines',registry=parent.registry,project=parent.project))
    assert jobs.main(['--registry',str(parent.registry),'headline-recovery-plan','--request-id','headlines'])==0
    validator.validate(json.loads(capsys.readouterr().out))
    fixture=jobs.read(Path(__file__).parent/'fixtures/external_jobs_v1/headline_recovery_v1.json')
    validator.validate(fixture['plan']);validator.validate(fixture['action'])


def test_exact_production_job_applies_only_in_isolated_clone(tmp_path,monkeypatch):
    request_id='gold-jun20-reuse-online-v1-headlines-f23929421be2deb56bc1'
    source_entry=jobs.folder(request_id,jobs.REGISTRY)
    if not source_entry.exists():pytest.skip('local production evidence unavailable')
    _,request,receipt,source,resolved=jobs.load_job(request_id,jobs.REGISTRY,jobs.PROJECT)
    original={p:p.read_bytes() for p in (source/'checkpoint.sqlite3',source/'judgments.jsonl',source/'judgment_provenance.jsonl',source/'summary.json')}
    project=tmp_path/'clone';registry=project/'registry';entry=jobs.folder(request_id,registry);run=entry/'run'
    shutil.copytree(source,run,ignore=shutil.ignore_patterns('__pycache__',recovery.VERSION))
    from worldview_judge.job import frozen_protocol
    def clone_loader(*args,**kwargs):
        frozen_protocol(run)
        assert jobs.sha(run/'protocol.json')==receipt['preparation_sha256']
        return entry,request,receipt,run,resolved
    monkeypatch.setattr(jobs,'load_job',clone_loader)
    plan=recovery.plan(request_id,registry=registry,project=project)['result']
    action=dict(schema_version=jobs.VERSION,recovery_version=recovery.VERSION,action_id='isolated-exact-snapshot',request_sha256=plan['request_sha256'],plan_sha256=plan['plan_sha256'],
        authorization=dict(inference=False,authorized_by='offline clone only',authorized_at_utc=AT))
    result=recovery.apply(request_id,action,registry=registry,project=project)['result']
    assert result['computation_complete'] and result['effective_counts']['accepted']==90
    original_rows=recovery.rows(source/'judgments.jsonl');original_ids={r['source_id'] for r in original_rows}
    actual=recovery.rows(Path(result['outputs'][0]['path']))
    assert [r for r in actual if r['source_id'] in original_ids]==original_rows
    fixed=next(r for r in actual if r['source_id']==1087635)
    assert fixed['topics']==['Geopolitical escalation and safe-haven flows'] and fixed['strength']=='medium' and fixed['direction']=='positive'
    assert all(p.read_bytes()==raw for p,raw in original.items())
    with sqlite3.connect(run.joinpath('checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        assert db.execute('SELECT status,corrections FROM sources WHERE id=1087635').fetchone()==('exhausted',3)
