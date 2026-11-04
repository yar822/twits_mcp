from copy import deepcopy
from pathlib import Path
from threading import Lock
import json
import sqlite3
import subprocess
import sys
import time

import pytest

from llm_backend.files import save, now
from llm_backend import rate_limit
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v1 as job
from worldview_judge.unattended_state_v1 import State, run_lock
from worldview_judge import light_contract_v29 as contract
def candidate(project):
    current = settings.read(Path(project) / settings.ACTIVE)
    if current['schema_version'] == settings.LEGACY_SCHEMA:
        return current
    entry = current['instruments']['gold']
    workflows = deepcopy(entry['workflows'])
    for workflow in workflows.values():
        workflow['assets'] = {'gold': {**workflow.pop('asset_settings'), 'resources': []}}
    result = dict(schema_version=settings.LEGACY_SCHEMA, revision=1,
                  promoted_at_utc=current['last_updated_at_utc'], resources=deepcopy(current['resources']), workflows=workflows)
    for name, path in {
        'judge_unattended_runner': 'worldview_judge/unattended_v1.py',
        'judge_unattended_manifest': 'config/worldview_judging/light_unattended_workflow_v1.json',
        'judge_unattended_document': 'docs/light_unattended_workflow_v1.md',
    }.items():
        result['resources'][name].update(path=path, sha256=settings.digest((Path(project) / path).read_bytes()))
    return result


@pytest.fixture
def project(tmp_path, monkeypatch):
    root=tmp_path/'project'; root.mkdir()
    config=candidate(job.PROJECT)
    if 'instruments'in config:
        workflows={}
        for name,value in config['instruments']['gold']['workflows'].items():
            value=deepcopy(value);asset=value.pop('asset_settings')
            value['assets']={'gold':{**asset,'resources':[]}};workflows[name]=value
        config=dict(schema_version=getattr(settings,'LEGACY_SCHEMA',settings.SCHEMA),revision=1,
            promoted_at_utc='fixture',resources=config['resources'],workflows=workflows)
    # Mirror the concurrently developed resolver into the isolated test project;
    # production promotions still validate and preserve its separately pinned hash.
    config['resources']['settings_resolver']['sha256']=job.sha(job.PROJECT/'src/twits_mcp/workflow_settings.py')
    for resource in config['resources'].values():
        src=job.PROJECT/resource['path'];target=root/resource['path']
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(src.read_bytes())
    settings.promote(config,reason='Offline fixture',project=root)
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',rate_limit.RUNTIME_DIRECTORY)
    return root


def prepared(project,count=1, *, texts=None, overrides=None):
    source=project/f'sources_{len(list(project.glob("sources_*.jsonl")))}.jsonl'
    rows=[dict(source_id=i+1,text=texts[i]if texts else f'Original headline {i+1}',
               publication_time='2025-10-20T01:00:00Z',channel_name='LOCAL ONLY')for i in range(count)]
    job.write_rows(source,rows)
    run=project/f'run_{len(list(project.glob("run_*")))}'
    job.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',overrides=overrides,project=project)
    return run


def judgment(source, *, kind='driver_information',strength='medium'):
    return dict(source_id=source['source_id'],text=source['text'],topics=[],reason='Test judgment',
                direction='unclear',kind=kind,strength=strength)


class FakeTransport:
    def __init__(self,behavior):
        self.behavior=behavior; self.calls=[]; self.lock=Lock(); self.active=0;self.maximum=0

    def __call__(self,execution):
        body,provider,key_file,output,timeout,reserve,context=execution
        user=body['messages'][1]['content'];payload=json.loads(user.split('\n\n')[-1])
        sources=payload['sources'];phase='correction'if user.startswith('The prior')else'initial'
        with self.lock:
            self.calls.append(dict(phase=phase,sources=deepcopy(sources),system=body['messages'][0]['content'],
                                   started=now()))
            index=len(self.calls);self.active+=1;self.maximum=max(self.maximum,self.active)
        try:
            response=self.behavior(sources,phase,index)
            time.sleep(.01)
            status=response.get('http_status',200);code=response.get('code')
            text=response.get('text')
            if text is None:text=json.dumps({'results':response.get('rows',[judgment(s)for s in sources])})
            folder=Path(output).with_suffix('');folder.mkdir(parents=True)
            (folder/'response_text.txt').write_text(text,encoding='utf8')
            stop=response.get('stop_reason','end_turn')
            save(folder/'response_metadata.json',dict(stop_reason=stop))
            (folder/'audit.jsonl').write_text(json.dumps(dict(event='model_response',status=status,code=code))+'\n')
            try:raw=json.loads(text)
            except ValueError:raw=None
            return dict(raw=raw,http_status=status,code=code,available_at_utc=now(),started_at_utc=now(),
                fatal_backend=status!=200,timed_out=False,connection_attempts=1,
                delivery_status='http_response_received',
                cache_metrics=dict(cache_hit=True,cache_read_tokens=100,raw_usage=dict(input_tokens=10,output_tokens=20)))
        finally:
            with self.lock:self.active-=1


def install_fake(project,monkeypatch,behavior=lambda *args:{}):
    fake=FakeTransport(behavior)
    import llm_backend.adapters.zcode as transport
    monkeypatch.setattr(transport,'ZCodeCLI',lambda **kwargs:fake)
    key=project/'test_credential.txt';key.write_text('offline_dummy_key_0123456789')
    return fake,key


def run_fake(run,key):
    return job.run_engine(run,key_file=key,contract=contract)


def test_batch20_two_workers_stable_prefix_minimal_payload(project,monkeypatch):
    run=prepared(project,45);fake,key=install_fake(project,monkeypatch)
    result=run_fake(run,key)
    assert result['accepted']==45 and result['pending']==0
    assert sorted(len(c['sources'])for c in fake.calls)==[5,20,20]
    assert fake.maximum==2 and len({c['system']for c in fake.calls})==1
    assert all(set(s)=={'source_id','text'}for c in fake.calls for s in c['sources'])
    assert result['audit']['full_accounting'] and result['audit']['no_accepted_retry']


def test_changed_missing_echoes_never_trigger_correction(project,monkeypatch):
    run=prepared(project,2)
    def behavior(sources,*args):
        a,b=[judgment(s)for s in sources];a['text']='rewritten';b.pop('text')
        return dict(rows=[a,b])
    fake,key=install_fake(project,monkeypatch,behavior);result=run_fake(run,key)
    assert result['accepted']==2 and len(fake.calls)==1
    rows=[json.loads(line)for line in(run/'judgments.jsonl').read_text().splitlines()]
    assert [r['text']for r in rows]==['Original headline 1','Original headline 2']
    provenance=[json.loads(line)for line in(run/'judgment_provenance.jsonl').read_text().splitlines()]
    assert provenance[1]['text_echo_recovery']['model_text_present']is False


def test_full_initial_pass_before_failed_ids_only_corrections(project,monkeypatch):
    run=prepared(project,45)
    def behavior(sources,phase,index):
        if index==1:return dict(text='{broken JSON')
        return {}
    fake,key=install_fake(project,monkeypatch,behavior);result=run_fake(run,key)
    assert result['accepted']==45
    assert [c['phase']for c in fake.calls]==['initial','initial','initial','correction']
    assert [s['source_id']for s in fake.calls[-1]['sources']]==list(range(1,21))


def test_partial_batch_accepts_good_rows_unknown_id_is_not_guessed(project,monkeypatch):
    run=prepared(project,20)
    def behavior(sources,phase,index):
        rows=[judgment(s)for s in sources]
        if phase=='initial':rows[0]['source_id']=999999
        return dict(rows=rows)
    fake,key=install_fake(project,monkeypatch,behavior);result=run_fake(run,key)
    assert result['accepted']==20 and len(fake.calls)==2
    assert fake.calls[-1]['sources']==[{'source_id':1,'text':'Original headline 1'}]


def test_narrow_json_repair_is_local(project,monkeypatch):
    run=prepared(project)
    def behavior(sources,*args):
        text=json.dumps([judgment(sources[0])]).replace('"text":','" "text":')
        return dict(text='```json\n'+text+'\n```')
    fake,key=install_fake(project,monkeypatch,behavior)
    assert run_fake(run,key)['accepted']==1 and len(fake.calls)==1


def test_semantic_pending_and_excluded_never_retried(project,monkeypatch):
    digest = 'Market News Digest\n\n' + '\n\n'.join('- ' + topic + ' development reported today. ' * 30 for topic in ['Stocks', 'Earnings', 'Iran tariffs', 'Fed inflation'])
    run=prepared(project,2,texts=[digest,'Original standalone news'])
    fake,key=install_fake(project,monkeypatch,lambda sources,*args:dict(rows=[judgment(s,kind='uncertain',strength='pending')for s in sources]))
    result=run_fake(run,key)
    assert result['kinds']=={'excluded':1,'uncertain':1} and result['pending']==0
    assert len(fake.calls)==1 and len(fake.calls[0]['sources'])==1


def test_rejected_batch_held_untouched_continues(project,monkeypatch):
    run=prepared(project,45)
    fake,key=install_fake(project,monkeypatch,lambda sources,phase,index:dict(http_status=400,code=1301)if index==1 else{})
    result=run_fake(run,key)
    assert result['accepted']==25 and result['held']==20 and result['exhausted']==0
    assert len(fake.calls)==3 and all(c['phase']=='initial'for c in fake.calls)


def test_partial_delivery_held_without_replay(project,monkeypatch):
    run=prepared(project,21)
    fake,key=install_fake(project,monkeypatch,lambda sources,phase,index:dict(stop_reason=None)if index==1 else{})
    result=run_fake(run,key)
    assert result['accepted']==1 and result['held']==20 and len(fake.calls)==2


def test_max_three_corrections_and_persistent_exhaustion(project,monkeypatch):
    run=prepared(project)
    fake,key=install_fake(project,monkeypatch,lambda *args:dict(text='invalid'))
    result=run_fake(run,key)
    assert result['exhausted']==1 and len(fake.calls)==4
    assert run_fake(run,key)['exhausted']==1 and len(fake.calls)==4


def test_backend_failure_reports_untouched_and_does_not_loop(project,monkeypatch):
    run=prepared(project,45)
    fake,key=install_fake(project,monkeypatch,lambda *args:dict(http_status=401))
    result=run_fake(run,key)
    assert result['status']=='blocked_backend' and result['held']==20 and result['untouched']==25
    assert len(fake.calls)==1 and (run/'REPORT.md').exists()


def test_shared_fatal_not_cleared(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    rate_limit.RUNTIME_DIRECTORY=project/'llm_backend/runtime'
    path=rate_limit.api_key_rate_directory('zcode_cli',key.read_text())/'state.json'
    save(path,dict(fatal=dict(code='quota')));before=path.read_bytes()
    result=run_fake(run,key)
    assert result['status']=='blocked_backend' and result['untouched']==1 and not fake.calls
    assert path.read_bytes()==before and 'Shared backend fatal stop' in result['error']


def test_completed_saved_response_recovered_before_any_recall(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    state=State(run);token=state.claim([1],'initial',0);state.close()
    job.send_zcode(run,job.verify(run),token,'initial',[dict(source_id=1,text='Original headline 1')],key)
    assert run_fake(run,key)['accepted']==1 and len(fake.calls)==1


def test_claim_before_request_envelope_is_released(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    state=State(run);state.claim([1],'initial',0);state.close()
    assert run_fake(run,key)['accepted']==1 and len(fake.calls)==1


def test_envelope_without_completion_held_and_other_sources_continue(project,monkeypatch):
    run=prepared(project,2);fake,key=install_fake(project,monkeypatch)
    state=State(run);token=state.claim([1],'initial',0);state.close()
    folder=run/'requests'/token/'execution/requests/unknown'
    save(folder/'request.json',dict(request_id='unknown'))
    (folder/'attempt').mkdir();(folder/'attempt/audit.jsonl').write_text('{partial')
    result=run_fake(run,key)
    assert result['held']==1 and result['accepted']==1
    assert [s['source_id']for c in fake.calls for s in c['sources']]==[2]


def test_saved_complete_adapter_response_without_result_record_is_recovered(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    state=State(run);token=state.claim([1],'initial',0);state.close()
    job.send_zcode(run,job.verify(run),token,'initial',[dict(source_id=1,text='Original headline 1')],key)
    next((run/'requests').glob('*/execution/requests/*/result.json')).unlink()
    result=run_fake(run,key)
    assert result['accepted']==1 and len(fake.calls)==1
    assert result['usage_unreported_requests']==1


def test_stop_drains_and_resume_does_not_repeat_completed_rows(project,monkeypatch):
    run=prepared(project,45)
    def behavior(sources,phase,index):
        if index==1:(run/'stop_after_active.json').write_text('{}')
        return {}
    fake,key=install_fake(project,monkeypatch,behavior)
    first=run_fake(run,key)
    assert first['status']=='stopped_after_active' and first['accepted']==20 and first['untouched']==25
    before=(run/'judgments.jsonl').read_text();(run/'stop_after_active.json').unlink()
    final=run_fake(run,key)
    assert final['accepted']==45 and len(fake.calls)==3
    assert (run/'judgments.jsonl').read_text().startswith(before)
    ids=[s['source_id']for c in fake.calls for s in c['sources']]
    assert len(ids)==len(set(ids))==45


def test_frozen_contract_hash_mismatch_fails_before_model(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    path=run/'runtime/worldview_judge/light_contract_v29.py';path.write_text('# changed')
    with pytest.raises(ValueError,match='hash mismatch'):run_fake(run,key)
    assert not fake.calls


def test_unknown_asset_and_future_cutoff_fail_before_processing(project):
    source=project/'source.jsonl';job.write_rows(source,[dict(source_id=1,text='source')])
    with pytest.raises(ValueError,match='No active workflow'):
        job.prepare(project/'unknown','unknown',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    with pytest.raises(ValueError,match='Future-cutoff'):
        job.prepare(project/'future','gold',source,'2025-10-19T00:00:00Z','2025-10-21T00:00:00Z',project=project)


def test_incorrect_prefix_pair_fails_offline(project):
    a=settings.load_active(project=project);entry=a['resources']['gold_judge_prepared_prefix']
    path=project/entry['path'];path.write_text('Wrong pairing')
    entry['sha256']=settings.digest(path.read_bytes());settings.promote(a,reason='Broken test pairing',
        expected_sha256=settings.digest((project/settings.ACTIVE).read_bytes()),project=project)
    with pytest.raises(ValueError):prepared(project)


def test_validator_version_mismatch_fails_before_calls(project,monkeypatch):
    from worldview_judge import light_contract_v27
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    with pytest.raises(ValueError,match='validator'):job.run_engine(run,key_file=key,contract=light_contract_v27)
    assert not fake.calls


def test_duplicate_inputs_and_outside_window_fail_offline(project):
    path=project/'duplicate.jsonl';job.write_rows(path,[dict(source_id=1,text='a'),dict(source_id=1,text='b')])
    with pytest.raises(ValueError,match='unique'):job.normalized_sources(path,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z')
    job.write_rows(path,[dict(source_id=1,text='a',publication_time='2025-10-19T23:59:59Z')])
    with pytest.raises(ValueError,match='outside'):job.normalized_sources(path,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z')


def test_run_lock_excludes_second_owner_and_releases(project):
    with run_lock(project):
        with pytest.raises(ValueError,match='running owner'):
            with run_lock(project):pass
    with run_lock(project):pass


def test_checkpoint_prevents_accepted_mutation(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch);run_fake(run,key)
    state=State(run)
    with pytest.raises(sqlite3.IntegrityError,match='immutable'):
        state.db.execute('UPDATE sources SET judgment=NULL WHERE id=1')
    state.close()


def test_status_is_readonly_and_copied_worker_survives_live_changes(project):
    text = 'Market News Digest\n\n' + '\n\n'.join('- ' + topic + ' development reported today. ' * 30 for topic in ['Stocks', 'Earnings', 'Iran tariffs', 'Fed inflation'])
    run=prepared(project,texts=[text])
    before=(run/'checkpoint.sqlite3').read_bytes();assert job.status(run)['new_model_calls']==0
    assert before==(run/'checkpoint.sqlite3').read_bytes()
    (project/'config/active_workflows.json').write_text('{}')
    (project/'worldview_judge/light_contract_v29.py').write_text('raise RuntimeError("Changed live file")')
    # Digest-only job exercises the real copied worker and resolver, without any model call or key.
    assert job.launch(run)==0
    summary=job.read(run/'summary.json')
    assert summary['kinds']=={'excluded':1} and summary['logical_requests']==0


def test_correction_round_resume_preserves_attempts_and_pass_barrier(project,monkeypatch):
    run=prepared(project,21)
    def behavior(sources,phase,index):
        rows=[judgment(s)for s in sources]
        if phase=='initial':
            for row in rows:
                if row['source_id']==1:row.pop('reason')
        elif index==3:
            (run/'stop_after_active.json').write_text('{}')
            return dict(text='invalid')
        return dict(rows=rows)
    fake,key=install_fake(project,monkeypatch,behavior)
    first=run_fake(run,key)
    assert first['accepted']==20 and first['technical']==1 and first['status']=='stopped_after_active'
    state=State(run)
    assert state.all_sources()[0]['corrections']==1 and state.get('correction_pass')==1
    state.close();(run/'stop_after_active.json').unlink()
    final=run_fake(run,key)
    assert final['accepted']==21 and len(fake.calls)==4
    assert all(c['sources']==[{'source_id':1,'text':'Original headline 1'}]for c in fake.calls[2:])
    state=State(run);assert state.all_sources()[0]['corrections']==2;state.close()


def test_maximum_override_is_enforced_without_extra_calls(project,monkeypatch):
    run=prepared(project,overrides={'max_correction_rounds':1})
    fake,key=install_fake(project,monkeypatch,lambda *args:dict(text='invalid'))
    assert run_fake(run,key)['exhausted']==1 and len(fake.calls)==2


def test_large_sources_are_not_truncated(project,monkeypatch):
    texts=['X'*30000,'Y'*30000];run=prepared(project,2,texts=texts)
    fake,key=install_fake(project,monkeypatch)
    assert run_fake(run,key)['accepted']==2
    assert [len(s['text'])for c in fake.calls for s in c['sources']]==[30000,30000]


def test_duplicate_model_ids_remain_pending_instead_of_guessing(project,monkeypatch):
    run=prepared(project,2)
    def behavior(sources,phase,index):
        if phase=='initial':return dict(rows=[judgment(sources[0]),judgment(sources[0]),judgment(sources[1])])
        return {}
    fake,key=install_fake(project,monkeypatch,behavior)
    assert run_fake(run,key)['accepted']==2
    assert [s['source_id']for s in fake.calls[-1]['sources']]==[1]


def test_checkpoint_text_corruption_fails_audit_without_calling_model(project,monkeypatch):
    run=prepared(project);fake,key=install_fake(project,monkeypatch)
    state=State(run)
    with state.db:state.db.execute("UPDATE sources SET text='Corrupt local data' WHERE id=1")
    state.close()
    result=run_fake(run,key)
    assert result['status']=='failed' and not result['audit']['frozen_input_match']
    assert not fake.calls and job.read(run/'FINAL_AUDIT.json')['status']=='failed'
    assert not(run/'judgments.jsonl').exists()


def test_cli_preflight_failure_retains_diagnostic_and_old_exports(project):
    run=prepared(project)
    (run/'judgments.jsonl').write_text('existing export')
    (run/'runtime/worldview_judge/light_contract_v29.py').write_text('corrupt')
    assert job.launch(run)==3
    assert job.read(run/'preflight_failure.json')['new_model_calls']==0
    assert (run/'judgments.jsonl').read_text()=='existing export'


def test_os_releases_run_lock_after_owner_process_loss(project):
    code=('from pathlib import Path; import sys; '
          'from worldview_judge.unattended_state_v1 import run_lock; '
          'lock=run_lock(Path(sys.argv[1])); lock.__enter__(); print("locked",flush=True); sys.stdin.read()')
    # Windows venv python.exe can be a launcher with a separate owning child.
    # Kill the actual interpreter, not a wrapper that leaves the owner alive.
    process=subprocess.Popen([sys._base_executable,'-c',code,str(project)],cwd=job.PROJECT,
                             stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert process.stdout.readline().strip()=='locked'
        with pytest.raises(ValueError,match='running owner'):
            with run_lock(project):pass
        process.terminate();process.wait(timeout=10)
        with run_lock(project):pass
    finally:
        if process.poll()is None:process.kill();process.wait(timeout=10)
        process.stdin.close();process.stdout.close()


def test_credentials_and_shared_runtime_cannot_enter_snapshot(project):
    config=settings.load_active(project=project)
    secret=project/'_secrets/fixture.txt';secret.parent.mkdir();secret.write_text('Do not copy')
    config['resources']['bad_secret']=dict(path='_secrets/fixture.txt',sha256=job.sha(secret),snapshot='copy')
    config['workflows']['worldview_judging']['resources'].append('bad_secret')
    settings.promote(config,reason='Unsafe fixture resource',
        expected_sha256=settings.digest((project/settings.ACTIVE).read_bytes()),project=project)
    with pytest.raises(ValueError,match='Credential/runtime'):
        prepared(project)
    assert not list(project.glob('run_*'))


def test_backend_failure_drains_active_requests_and_leaves_untouched_pending(project,monkeypatch):
    run=prepared(project,61)
    def behavior(sources,phase,index):
        if index==2:return dict(http_status=401)
        if index==3:time.sleep(.05)
        return {}
    fake,key=install_fake(project,monkeypatch,behavior)
    result=run_fake(run,key)
    assert result['status']=='blocked_backend'
    assert result['accepted']==40 and result['held']==20 and result['untouched']==1
    assert len(fake.calls)==3 and 'HTTP 401' in result['error']


def test_original_input_bytes_and_local_id_mapping_are_frozen(project,monkeypatch):
    path=project/'qualified.jsonl'
    path.write_bytes(b'{ "source_id": "marketfeed:876651", "text": "Original source" }\r\n')
    original=path.read_bytes();run=project/'qualified_run'
    p=job.prepare(run,'gold',path,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    assert (run/'inputs/original_sources.jsonl').read_bytes()==original
    assert job.sha(run/'inputs/original_sources.jsonl')==p['original_input_sha256']
    path.write_text('Changed live input file')
    fake,key=install_fake(project,monkeypatch)
    assert run_fake(run,key)['accepted']==1
    assert fake.calls[0]['sources']==[{'source_id':876651,'text':'Original source'}]
    state=State(run);row=state.all_sources()[0];state.close()
    assert json.loads(row['metadata'])['original_local_source_id']=='marketfeed:876651'


def test_instrument_settings_v2_preparation_and_resume(project,monkeypatch):
    legacy=settings.load_active(project=project)
    converted=settings.to_instrument_settings(legacy)
    settings.promote(converted,reason='Fixture instrument schema migration',instrument='gold',
        expected_sha256=settings.digest((project/settings.ACTIVE).read_bytes()),project=project)
    run=prepared(project,2);fake,key=install_fake(project,monkeypatch)
    assert run_fake(run,key)['accepted']==2 and len(fake.calls)==1
    assert job.verify(run)['asset']=='gold'
    assert settings.verify_snapshot(run,project=project)['schema_version']==settings.SNAPSHOT
