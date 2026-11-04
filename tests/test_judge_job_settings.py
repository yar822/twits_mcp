from copy import deepcopy
from pathlib import Path
import json
import pytest

from twits_mcp import workflow_settings as settings
from worldview_judge import job as launcher
from tests.test_unattended_judge_v3 import project,prepared,install_fake,run_fake,judgment
from worldview_judge import unattended_v3 as runner
from worldview_judge.unattended_state_v2 import State


def test_one_worker_batch_size_and_byte_limit_are_applied(project,monkeypatch):
    run=prepared(project,7,overrides={'concurrency':1,'batch_size':2,'batch_max_bytes':500})
    fake,key=install_fake(project,monkeypatch)
    summary=run_fake(run,key)
    assert summary['accepted']==7 and fake.maximum==1
    assert [len(c['sources'])for c in fake.calls]==[2,2,2,1]
    assert summary['applied_settings']['concurrency']==1 and summary['applied_settings']['batch_max_bytes']==500
    assert summary['peak_dispatched_requests']==1
    assert summary['effective_overrides']=={'concurrency':1,'batch_size':2,'batch_max_bytes':500}
    assert summary['settings_revision'] and summary['resource_hashes']['judge_unattended_runner']
    assert '| concurrency | 1 |'in(run/'REPORT.md').read_text()


def test_payload_limit_changes_batches_without_truncation(project,monkeypatch):
    run=prepared(project,3,texts=['a'*60,'b'*60,'c'*60],overrides={'batch_max_bytes':120})
    fake,key=install_fake(project,monkeypatch)
    assert run_fake(run,key)['accepted']==3
    assert [len(c['sources'])for c in fake.calls]==[1,1,1]
    assert all(len(s['text'])==60 for c in fake.calls for s in c['sources'])


def test_active_parameters_without_overrides_control_the_job(project,monkeypatch):
    active=settings.load_active(project=project)
    configured=dict(concurrency=1,batch_size=3,batch_max_bytes=800,max_correction_rounds=1)
    active['instruments']['gold']['workflows']['worldview_judging']['defaults'].update(configured)
    settings.promote(active,instrument='gold',reason='Configured runtime values',
        expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=project)),project=project)
    run=prepared(project,5)
    def behavior(sources,phase,index):
        rows=[judgment(source)for source in sources]
        for row in rows:
            if row['source_id']==1:row.pop('direction')
        return dict(rows=rows)
    fake,key=install_fake(project,monkeypatch,behavior);result=run_fake(run,key)
    assert result['accepted']==4 and result['exhausted']==1 and fake.maximum==1
    assert [len(call['sources'])for call in fake.calls]==[3,2,1]
    assert result['effective_overrides']=={}
    assert all(result['applied_settings'][key]==value for key,value in configured.items())


@pytest.mark.parametrize('override',[
    {'concurrency':3},{'batch_max_bytes':0},{'batch_max_bytes':True},
    {'normal_interval_ms':10001},{'max_connect_attempts':9},{'max_output_tokens':100},
    {'model':'Another model'},{'input_layout':'full_database_row'},
    {'worldview_selection':'unimplemented_lookup'},{'lookback_calendar_months':6},
    {'request_schedule':'immediate_parallel'},{'provider_slug':'another-provider'}])
def test_unsupported_values_fail_before_execution(project,override):
    with pytest.raises(ValueError):prepared(project,overrides=override)
    assert not list(project.glob('run_*/requests/*'))


def test_missing_configured_parameter_never_uses_a_hidden_default(project):
    active=settings.load_active(project=project)
    active['instruments']['gold']['workflows']['worldview_judging']['defaults'].pop('batch_max_bytes')
    settings.promote(active,instrument='gold',reason='Missing parameter fixture',
        expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=project)),project=project)
    with pytest.raises(ValueError,match='batch_max_bytes'):prepared(project)


def test_checkpoint_uses_lower_frozen_budget_even_for_direct_claim(project,monkeypatch):
    run=prepared(project,overrides={'max_correction_rounds':1})
    fake,key=install_fake(project,monkeypatch,lambda *args:dict(text='invalid'))
    assert run_fake(run,key)['exhausted']==1 and len(fake.calls)==2
    state=State(run)
    with state.db:state.db.execute("UPDATE sources SET status='technical' WHERE id=1")
    with pytest.raises(ValueError,match='budget'):state.claim([1],'correction',2)
    state.close()


def test_launcher_resolves_selected_role_instead_of_a_fixed_module(project):
    first=launcher.selected_runner('gold',project=project)
    assert first.VERSION=='light-unattended-runner-v1.2'
    active=settings.load_active(project=project)
    path=project/'worldview_judge/alternative_fixture.py'
    path.write_text("VERSION='alternative-offline-fixture'\ndef prepare(*a,**k):return 'prepared'\ndef launch(*a,**k):return 0\ndef status(*a,**k):return {}\n")
    active['resources']['gold_alternative_runner']=dict(path='worldview_judge/alternative_fixture.py',
        sha256=launcher.sha(path),snapshot='copy')
    workflow=active['instruments']['gold']['workflows']['worldview_judging']
    workflow['runner_resource']='gold_alternative_runner';workflow['resources'].append('gold_alternative_runner')
    settings.promote(active,instrument='gold',reason='Offline driver selection',
        expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=project)),project=project)
    assert launcher.selected_runner('gold',project=project).VERSION=='alternative-offline-fixture'


def test_unknown_instrument_does_not_inherit_gold(project):
    with pytest.raises(ValueError,match='No judging settings'):launcher.selected_runner('oil',project=project)


def test_status_and_resume_ignore_changed_active_choices(project,monkeypatch):
    run=prepared(project,texts=['Market News Digest: one; two'])
    (project/'config/active_workflows.json').write_text('{}')
    monkeypatch.setattr(settings,'load_active',lambda **kw: (_ for _ in ()).throw(AssertionError('Active lookup forbidden')))
    assert launcher.status(run)['counts']=={'untouched':1}
    assert launcher.resume(run)==0
    assert launcher.status(run)['counts']=={'accepted':1}
    assert runner.read(run/'summary.json')['logical_requests']==0


def test_new_active_parameters_do_not_rebase_frozen_resume(project,monkeypatch):
    run=prepared(project,3,overrides={'concurrency':1,'batch_size':1,'max_correction_rounds':1,'batch_max_bytes':500})
    fake,key=install_fake(project,monkeypatch)
    (run/'stop_after_active.json').write_text('{}')
    assert run_fake(run,key)['status']=='stopped_after_active'
    active=settings.load_active(project=project)
    active['instruments']['gold']['workflows']['worldview_judging']['defaults'].update(concurrency=2,batch_size=20,batch_max_bytes=99999)
    settings.promote(active,instrument='gold',reason='New jobs only',
        expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=project)),project=project)
    (run/'stop_after_active.json').unlink()
    result=run_fake(run,key)
    assert result['applied_settings']['concurrency']==1 and result['applied_settings']['batch_size']==1
    assert result['applied_settings']['batch_max_bytes']==500 and fake.maximum==1
    assert [len(call['sources'])for call in fake.calls]==[1,1,1]


def test_stable_prepare_uses_configuration_and_never_launches_worker(project,monkeypatch):
    sources=project/'launcher_sources.jsonl';runner.write_rows(sources,[dict(source_id=1,text='Original')])
    run=project/'launcher_job'
    driver=launcher.selected_runner('gold',project=project);original=driver.prepare
    driver.prepare=lambda *args,**kwargs:original(*args,**kwargs,project=project)
    monkeypatch.setattr(launcher,'selected_runner',lambda instrument:driver)
    assert launcher.main(['prepare','--run',str(run),'--instrument','gold','--sources',str(sources),
        '--start-utc','2025-10-20T00:00:00Z','--end-exclusive-utc','2025-10-21T00:00:00Z'])==0
    assert launcher.status(run)['counts']=={'untouched':1}and not(run/'requests').exists()


def test_stable_launcher_resumes_a_parent_runner_without_new_parameters(project):
    from worldview_judge import unattended_v2 as parent
    active=settings.load_active(project=project)
    for name,path in {'judge_unattended_runner':'worldview_judge/unattended_v2.py',
        'judge_unattended_state':'worldview_judge/unattended_state_v1.py'}.items():
        source=parent.PROJECT/path;target=project/path;target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(source.read_bytes())
        active['resources'][name].update(path=path,sha256=launcher.sha(target))
    active['instruments']['gold']['workflows']['worldview_judging']['defaults'].pop('batch_max_bytes')
    settings.promote(active,instrument='gold',reason='Parent job fixture',
        expected_configuration_sha256=settings.configuration_digest(settings.load_active(project=project)),project=project)
    source=project/'legacy.jsonl';parent.write_rows(source,[dict(source_id=1,text='Market News Digest: one; two')])
    run=project/'legacy_job'
    parent.prepare(run,'gold',source,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    assert 'batch_max_bytes'not in launcher.frozen_protocol(run)['effective_settings']
    (project/'config/active_workflows.json').write_text('{}')
    assert launcher.resume(run)==0
    assert launcher.status(run)['counts']=={'accepted':1}
    assert parent.read(run/'summary.json')['logical_requests']==0
