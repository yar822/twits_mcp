"""Bounded durable recovery fixtures. Socket, services and real delivery forbidden."""
from dataclasses import asdict
import json
from pathlib import Path
import shutil
import socket
from types import SimpleNamespace

import pytest

from twits_mcp import external_jobs as jobs
from twits_mcp import external_background_recovery_v1 as recovery
from llm_backend.execution import ExecutionConfig, execute, ExecutionFailure
from llm_backend.adapters.python_api_relay_v1 import wire_body
from worldview_create import background_job, evidence_selection as selection
from worldview_create.background_recovery_v1 import CORRECTION_INSTRUCTIONS, recover_completed

AT='2026-12-01T10:00:00Z'


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Network/model/service delivery disabled')
    monkeypatch.setattr(socket.socket,'connect',forbidden)
    monkeypatch.setattr(recovery.subprocess,'run',forbidden)
    monkeypatch.setattr(jobs.settings,'mark_run_used',forbidden)


def transport(mode='pre_send',count=3):
    def fake(args):
        body,provider,key,path,timeout,reserve,context=args
        root=path.with_suffix('');root.mkdir(parents=True)
        rid=context['task_hash']; events=[]
        if mode in ('pre_send','unknown'):
            for n in range(1,count+1):
                child=root/f'connection_{n:02}';child.mkdir()
                audit=[dict(event='model_request',model='GLM-5.3',effort='low'),dict(event='transport_error',phase='connect',safePreSend=mode=='pre_send')]
                events.extend(audit)
                selection.write_rows(child/'audit.jsonl',audit)
                jobs.write(child/'outbound_body.json',wire_body(body))
                (child/'response_text.txt').write_text('')
                jobs.write(root/f'connection_{n:02}.json',dict(task_hash=rid,body=body,connection_attempts=1,http_status=None,delivery_status='not_sent',retryable=True))
            selection.write_rows(root/'audit.jsonl',events)
            (root/'response_text.txt').write_text('')
            api=dict(raw=None,error='TimeoutError',http_status=None,delivery_status='not_sent',retryable=True,connection_attempts=count,available_at_utc=AT)
        elif mode in ('protected','rejected'):
            api=dict(raw=None,error='stop',http_status=401 if mode=='protected' else 400,connection_attempts=1,delivery_status='http_response_received',available_at_utc=AT)
        else:
            payload=json.loads(body['messages'][1]['content'])['sources']
            text=json.dumps(dict(results=[dict(id=r['source_id'],reason='Reported evidence.',decision='include') for r in payload]))
            (root/'response_text.txt').write_text(text)
            api=dict(raw=dict(content=text),http_status=200,connection_attempts=1,delivery_status='http_response_received',available_at_utc=AT)
        jobs.write(path,api)
        return api
    return fake


def fake_executor(mode='success',count=1):
    def call(config,messages,**kwargs):
        kwargs['transport']=transport(mode,count)
        return execute(config,messages,**kwargs)
    return call


@pytest.fixture
def parent(tmp_path,monkeypatch):
    project=tmp_path/'project';project.mkdir();registry=project/'registry';entry=jobs.folder('background',registry);run=entry/'run';run.mkdir(parents=True)
    for folder in ('selection','processing','execution/attempts'): (run/folder).mkdir(parents=True)
    config=ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI')
    jobs.write(run/'selection/execution_config.json',asdict(config));(run/'selection/selection_prompt.txt').write_text('Frozen Gold selection.')
    sources=[dict(source_id=f'marketfeed:{n}',text=f'Gold evidence {n}',source_text_sha256=jobs.hashlib.sha256(f'Gold evidence {n}'.encode()).hexdigest(),publication_time='2026-01-01T00:00:00Z') for n in range(1,44)]
    jobs.write(run/'selection/inputs.json',dict(sources=sources))
    frozen={}
    for rel in ('worldview_create/evidence_selection.py','worldview_create/background_recovery_v1.py','llm_backend/execution.py','llm_backend/adapters/python_api_relay_v1.py',
                'worldview_judge/light_output_recovery_v1.py','worldview_judge/light_contract_v27.py','llm_backend/parsing.py'):
        path=project/rel;path.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(jobs.PROJECT/rel,path);frozen['runtime/'+rel]=jobs.sha(path)
    protocol=dict(version=background_job.VERSION,api_transport='python_api',effective_settings=dict(max_connect_attempts=3),frozen_files=frozen,
        max_corrections=3,project=str(project),relay_backend=dict(backend='zcode_cli'),scheduler_policy=dict(),total_sources=43,
        start_utc='2025-12-20T00:00:00Z',end_exclusive_utc='2026-12-01T08:00:00Z')
    jobs.write(run/'protocol.json',protocol);(run/'protocol.sha256').write_text(jobs.sha(run/'protocol.json'))
    jobs.write(run/'processing/asset_profile.json',dict(instrument='gold',channel='marketfeed',channel_id=1));jobs.write(run/'processing/filter_provenance.json',dict(frozen=True))
    source_map={r['source_id']:r for r in sources}
    accepted=[];pending=[]
    def make_batch(label,batch,mode,phase,index):
        messages=[dict(role='system',content='Frozen Gold selection.'+(CORRECTION_INSTRUCTIONS if phase.endswith('correction') else '')),
                  dict(role='user',content=jobs.settings.encoded(selection.headline_payload(batch)).decode())]
        provenance=dict(phase=phase,round=1 if phase=='correction' else 0,batch=index)
        try:record=fake_executor(mode,3 if mode=='pre_send' else 1)(config,messages,root=run/'execution/requests',provenance=provenance).record
        except ExecutionFailure as exc:record=exc.record
        valid=[]
        if mode=='success':
            text=run/'execution/requests/requests'/record['request_id']/'attempt/response_text.txt'
            valid=[dict(row,execution_request_id=record['request_id'],selection_available_at_utc=AT) for row in recover_completed(text.read_text(),batch)['valid']]
        ids=[r['source_id'] for r in batch]
        outcome=dict(source_ids=ids,valid=valid,pending=[],held=[] if valid else [dict(source_id=sid,processing_status='unknown_delivery') for sid in ids],
            request_id=record['request_id'],correction_submitted=False,protected_stop=False)
        jobs.write(run/f'execution/attempts/{label}.intent.json',dict(source_ids=ids,phase=phase,round=provenance['round'],at_utc=AT))
        jobs.write(run/f'execution/attempts/{label}.outcome.json',dict(outcome,outcome_sha256=jobs.identity(outcome)))
        accepted.extend(dict(source_map[r['source_id']],**r) for r in valid)
        if not valid:pending.extend(dict(r,processing_status='unknown_delivery',correction_attempts=0) for r in batch)
    make_batch('seed_0_00000',sources[:3],'success','seed',0)
    make_batch('correction_1_00006',sources[3:23],'pre_send','correction',6)
    make_batch('correction_1_00007',sources[23:],'pre_send','correction',7)
    selection.write_rows(run/'decisions.jsonl',accepted);selection.write_rows(run/'pending.jsonl',pending)
    summary=dict(status='completed_with_unresolved',pending=40,accepted=3,candidate_count=43,counts=dict(include=3),scope=dict(start_utc=protocol['start_utc'],end_exclusive_utc=protocol['end_exclusive_utc']),
        available_at_utc=AT,files={n:jobs.sha(run/n) for n in ('decisions.jsonl','pending.jsonl')})
    jobs.write(run/'summary.json',summary)
    request=dict(workflow='asset_background',request_id='background',instrument='gold')
    receipt=dict(effective_request_sha256='e'*64,request_sha256='a'*64)
    def load(*args,**kwargs):
        assert jobs.sha(run/'protocol.json')==(run/'protocol.sha256').read_text()
        return entry,request,receipt,run,{}
    monkeypatch.setattr(jobs,'load_job',load)
    monkeypatch.setattr(background_job,'verify',lambda r:protocol)
    monkeypatch.setattr(selection,'verified',lambda r:(r,{},dict(sources=sources),config))
    monkeypatch.setattr('llm_backend.relay_backend_v5.key_path',lambda *a:project/'no-key')
    return SimpleNamespace(project=project,registry=registry,entry=entry,run=run,sources=sources,protocol=protocol)


def plan(parent):return recovery.plan('background',registry=parent.registry,project=parent.project)['result']


def action(parent,name='recover-1',inference=True):
    p=plan(parent)
    return dict(schema_version=jobs.VERSION,recovery_version=recovery.VERSION,action_id=name,request_sha256=p['request_sha256'],plan_sha256=p['plan_sha256'],
        additional_connections={t['task_id']:t['proposed_additional_connections'] for t in p['tasks'] if t['proposed_additional_connections']},
        authorization=dict(inference=inference,authorized_by='fixture only',authorized_at_utc=AT))


def recover(parent,a,mode='success',worker=None):
    return recovery.recover('background',a,authorize_inference=True,registry=parent.registry,project=parent.project,
        worker=worker or (lambda path:recovery.run_worker(path,execute_fn=fake_executor(mode))))


def test_two_batches_preserve_originals_complete_and_deduplicate(parent):
    originals={p:p.read_bytes() for p in parent.run.rglob('*') if p.is_file()}
    p=plan(parent)
    assert len(p['tasks'])==2 and p['unresolved']==40 and not p['blockers']
    assert all(t['classification']=='proven_pre_send' and t['connections_consumed']==3 and t['connection_allowance_remaining']==0 for t in p['tasks'])
    a=action(parent); result=recover(parent,a)
    assert result['result']['plan']['computation_complete']
    assert recover(parent,a,worker=lambda p:pytest.fail('duplicate dispatched'))==result
    assert all(path.read_bytes()==raw for path,raw in originals.items())
    output=Path(result['result']['plan']['output']['path'])
    from worldview_create.background_inputs import read_snapshot
    descriptor,summary,decisions=read_snapshot(dict(path=output.relative_to(parent.project).as_posix(),sha256=jobs.sha(output)),project=parent.project)
    assert len(decisions)==43 and decisions[:3]==recovery.rows(parent.run/'decisions.jsonl')
    assert descriptor['published'] is False and descriptor['lineage']['parent_protocol_sha256']==p['parent_protocol_sha256']
    assert descriptor['available_at_utc']>AT


@pytest.mark.parametrize('which',['authorization','allowance','plan','request'])
def test_requires_exact_authorization_and_identity(parent,which):
    a=action(parent)
    if which=='authorization':a['authorization']['inference']=False
    elif which=='allowance':a['additional_connections']={}
    else:a[which+'_sha256']='f'*64
    with pytest.raises(ValueError):recover(parent,a)
    assert not (parent.entry/recovery.VERSION).exists()


def test_cumulative_pre_send_budget_requires_new_allowance(parent):
    recover(parent,action(parent),mode='pre_send')
    p=plan(parent)
    assert all(t['connections_consumed']==4 and t['proposed_additional_connections']==1 for t in p['tasks'])
    assert all(set(t['correction_attempts'].values())=={0} for t in p['tasks'])
    recover(parent,action(parent,'recover-2'))
    assert plan(parent)['computation_complete']


@pytest.mark.parametrize('mode',['unknown','protected','rejected'])
def test_holds_and_protected_stops_are_not_replayed(parent,mode):
    recover(parent,action(parent),mode=mode)
    p=plan(parent)
    assert p['unresolved'] and p['next_allowed_action']=='none'
    if mode=='protected':assert p['protected_stop']
    with pytest.raises(ValueError,match='No eligible'):recover(parent,action(parent,'cannot-retry'))


@pytest.mark.parametrize('stage',['before_dispatch','after_saved_response'])
def test_crash_holds_or_adopts_saved_response_without_dispatch(parent,stage,monkeypatch):
    a=action(parent)
    def crash(root):
        if stage=='after_saved_response':
            original=jobs.write
            def write(path,value):
                if path.name.endswith('.result.json'):raise RuntimeError('crash after executor save')
                return original(path,value)
            with monkeypatch.context() as m:
                m.setattr(jobs,'write',write)
                recovery.run_worker(root,execute_fn=fake_executor())
        raise RuntimeError('crash before dispatch')
    with pytest.raises(RuntimeError):recover(parent,a,worker=crash)
    with pytest.raises(ValueError,match='delivery unknown'):recover(parent,a)
    p=plan(parent)
    if stage=='before_dispatch':assert all(t['classification']=='recovery_action_delivery_unknown' for t in p['tasks'])
    else:
        assert p['tasks'][0]['next_action']=='recover_saved_response'
        # Other batch has no delivery proof and stays held; only local work runs.
        recover(parent,action(parent,'local-adoption',False),worker=lambda root:recovery.run_worker(root,execute_fn=lambda *a,**k:pytest.fail('local recovery dispatched')))
        assert plan(parent)['recovered_accepted']==20


def test_source_and_outbound_hash_mismatch(parent):
    p=plan(parent); request=Path(p['tasks'][0]['request_folder'])
    child=request/'attempt/connection_01/outbound_body.json';body=jobs.read(child);body['model']='different';jobs.write(child,body)
    with pytest.raises(ValueError,match='binding mismatch'):plan(parent)


def test_missing_or_contradictory_evidence_is_unknown(parent):
    p=plan(parent);folder=Path(p['tasks'][0]['request_folder'])
    (folder/'attempt/connection_01/response_text.txt').write_text('partial response')
    assert plan(parent)['tasks'][0]['classification']=='unknown_delivery'


def test_partial_summary_resume_returns_without_recovery(parent,monkeypatch):
    (parent.run/'execution/started.json').write_text('{}')
    original=(parent.run/'summary.json').read_bytes()
    result=background_job.process(parent.run,resume=True,execute_fn=lambda *a,**k:pytest.fail('ordinary resume dispatched'))
    assert result['pending']==40 and (parent.run/'summary.json').read_bytes()==original


def reseal_summary(parent):
    summary=jobs.read(parent.run/'summary.json')
    summary['files']={name:jobs.sha(parent.run/name) for name in ('decisions.jsonl','pending.jsonl')}
    jobs.write(parent.run/'summary.json',summary)


def test_original_saved_response_recovery_is_local(parent):
    before=plan(parent)
    for task in before['tasks']:
        root=Path(task['request_folder']);record=jobs.read(root/'result.json')
        body=record['request']['body'];payload=json.loads(body['messages'][1]['content'])['sources']
        text=json.dumps(dict(results=[dict(id=r['source_id'],reason='Saved evidence.',decision='exclude') for r in payload]))
        (root/'attempt/response_text.txt').write_text(text)
        api=dict(http_status=200,delivery_status='http_response_received',connection_attempts=1,available_at_utc=AT,raw=dict(text=text))
        jobs.write(root/'attempt.json',api);record.update(attempt=api,status='completed');record.pop('record_hash');record['record_hash']=jobs.identity(record);jobs.write(root/'result.json',record)
        path=parent.run/'execution/attempts'/(task['task_id']+'.outcome.json');outcome=jobs.read(path);outcome.pop('outcome_sha256');outcome['correction_submitted']=True;jobs.write(path,dict(outcome,outcome_sha256=jobs.identity(outcome)))
    pending=recovery.rows(parent.run/'pending.jsonl')
    for row in pending:row['correction_attempts']=1
    selection.write_rows(parent.run/'pending.jsonl',pending);reseal_summary(parent)
    a=action(parent,inference=False)
    result=recover(parent,a,worker=lambda root:recovery.run_worker(root,execute_fn=lambda *a,**k:pytest.fail('saved response sent')))
    assert result['result']['plan']['computation_complete']


def test_exhausted_corrections_never_get_a_fresh_identity(parent):
    parent.protocol['max_corrections']=0
    jobs.write(parent.run/'protocol.json',parent.protocol);(parent.run/'protocol.sha256').write_text(jobs.sha(parent.run/'protocol.json'))
    p=plan(parent)
    assert p['next_allowed_action']=='none' and all(t['next_action']=='held' for t in p['tasks'])
    with pytest.raises(ValueError,match='No eligible'):recover(parent,action(parent,'new-id'))


def test_accepted_decision_and_budget_tampering_fail_closed(parent):
    original=(parent.run/'decisions.jsonl').read_bytes()
    accepted=recovery.rows(parent.run/'decisions.jsonl');accepted[0]['decision']='exclude'
    selection.write_rows(parent.run/'decisions.jsonl',accepted);reseal_summary(parent)
    with pytest.raises(ValueError,match='provenance'):plan(parent)
    (parent.run/'decisions.jsonl').write_bytes(original)
    pending=recovery.rows(parent.run/'pending.jsonl');pending[0]['correction_attempts']=3
    selection.write_rows(parent.run/'pending.jsonl',pending);reseal_summary(parent)
    with pytest.raises(ValueError,match='budget mismatch'):plan(parent)


def test_schema_action_plan_and_receipt(parent):
    from jsonschema import Draft202012Validator
    validator=Draft202012Validator(jobs.read(jobs.SCHEMA));validator.check_schema(validator.schema)
    p=recovery.plan('background',registry=parent.registry,project=parent.project);validator.validate(p)
    a=action(parent);validator.validate(a)
    result=recover(parent,a);validator.validate(result)
    fixture=jobs.read(Path(__file__).parent/'fixtures/external_jobs_v1/background_recovery_v1.json')
    validator.validate(fixture['plan_response']);validator.validate(fixture['action'])


def test_exact_production_plan_is_read_only():
    request_id='gold-jun20-online-v2-background-520793cb8c5cab1efcf4'
    if not jobs.folder(request_id,jobs.REGISTRY).exists():pytest.skip('local production evidence unavailable')
    first=recovery.plan(request_id)['result'];second=recovery.plan(request_id)['result']
    assert first==second and first['original_accepted']==1431 and first['candidate_count']==1471
    # This optional local audit also runs after the operator-authorized recovery.
    assert first['blockers']==[]
    assert (first['unresolved'],len(first['tasks'])) in ((40,2),(0,0))
    assert all(t['connections_consumed']==3 and t['proposed_additional_connections']==1 for t in first['tasks'])
