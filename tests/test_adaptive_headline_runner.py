from datetime import datetime,timezone
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import json
import time

import pytest
from twits_mcp import workflow_settings as settings
from worldview_judge import unattended_v5 as job
from worldview_judge.adaptive_capacity_v1 import Controller
from worldview_judge.unattended_state_v2 import State

CANDIDATE=job.PROJECT/'research/reviews/gold/judge294_world257reviewed_capacity_20261101_v1/settings_candidate.json'


@pytest.fixture
def project(tmp_path):
    root=tmp_path/'project';root.mkdir()
    config=json.loads(CANDIDATE.read_bytes())
    for entry in config['resources'].values():
        path=root/entry['path'];path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes((job.PROJECT/entry['path']).read_bytes())
        entry['sha256']=settings.digest(path.read_bytes())
    settings.promote(config,instrument='gold',reason='Offline adaptive fixture',project=root)
    return root


def prepared(project,count=201):
    path=project/'sources.jsonl'
    job.write_rows(path,[dict(source_id=i,text=f'Gold driver {i}',publication_time='2025-10-20T12:00:00Z')for i in range(1,count+1)])
    run=project/'run';job.prepare(run,'gold',path,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',project=project)
    return run


def fake_transport(monkeypatch,behavior):
    path=Path(__file__).with_name('test_unattended_judge_v3.py')
    spec=importlib.util.spec_from_file_location('adaptive_fake_helpers',path);helpers=importlib.util.module_from_spec(spec);spec.loader.exec_module(helpers)
    fake=helpers.FakeTransport(behavior)
    import llm_backend.adapters.zcode as transport
    monkeypatch.setattr(transport,'ZCodeCLI',lambda **kwargs:fake)
    return fake


def run_fake(run,project):
    key=project/'dummy_key.txt';key.write_text('offline_dummy_key_0123456789')
    return job.run_engine(run,key_file=key)


def test_seed_then_eight_workers_hard_cap_and_new_reference_binding(project,monkeypatch):
    run=prepared(project)
    fake=fake_transport(monkeypatch,lambda *args:(time.sleep(.35)or {}))
    result=run_fake(run,project)
    assert result['accepted']==201 and result['pending']==0
    assert result['peak_dispatched_requests']==8 and fake.maximum==8
    assert all(set(s)=={'source_id','text'}for c in fake.calls for s in c['sources'])
    assert len({c['system']for c in fake.calls})==1
    assert result['audit']['peak_within_cap']
    assert result['capacity_learning']['current']==8


def test_ordinary_429_and_invalid_json_have_separate_recovery_paths(project,monkeypatch):
    run=prepared(project)
    def behavior(sources,phase,index):
        time.sleep(.05)
        if index==2:return dict(http_status=429,code='1302',text='')
        if index==3:return dict(text='not JSON')
        return {}
    fake=fake_transport(monkeypatch,behavior)
    result=run_fake(run,project)
    assert result['accepted']==201 and result['pending']==0 and all(result['audit'].values())
    assert result['capacity_learning']['current']==7
    assert any(c['phase']=='correction'for c in fake.calls)
    correction_index=next(i for i,c in enumerate(fake.calls)if c['phase']=='correction')
    assert all(c['phase']=='initial'for c in fake.calls[:correction_index])
    with StateContext(run)as state:
        assert max(r['corrections']for r in state.all_sources())==1


class StateContext:
    def __init__(self,run):self.state=State(run)
    def __enter__(self):return self.state
    def __exit__(self,*args):self.state.close()


def test_quota_429_stops_without_rate_replay(project,monkeypatch):
    run=prepared(project,20)
    fake=fake_transport(monkeypatch,lambda *args:dict(http_status=429,code='1308',text=''))
    result=run_fake(run,project)
    assert result['status']=='blocked_backend' and result['held']==20 and len(fake.calls)==1


def test_restart_retains_limit_and_does_not_credit_downtime(project):
    run=prepared(project,20);clock=[0.]
    with StateContext(run)as state:
        config=job.verify(run)['effective_settings'];c=Controller(state,run,config,clock=lambda:clock[0])
        c.dispatched('seed',1);assert c.capacity.state['level_since']is None
        c.dispatched('eight',8)
        c.capacity.success(dict(learning_generation=0,capacity_limit=8));clock[0]=301
        assert c.tick(True)==9
        clock[0]=10000
        restored=Controller(state,run,config,clock=lambda:clock[0])
        assert restored.capacity.state['current']==9 and restored.capacity.state['level_since']is None
        assert restored.tick(True)==9


def test_growth_requires_saturation_and_stops_at_ten(project):
    run=prepared(project,20);clock=[0.]
    with StateContext(run)as state:
        c=Controller(state,run,job.verify(run)['effective_settings'],clock=lambda:clock[0])
        c.dispatched('one',1);clock[0]=1000
        c.capacity.success(dict(learning_generation=0,capacity_limit=8))
        assert c.tick(True)==8
        c.dispatched('eight',8);c.capacity.success(dict(learning_generation=0,capacity_limit=8))
        clock[0]=1301;assert c.tick(True)==9
        c.dispatched('nine',9);c.capacity.success(dict(learning_generation=1,capacity_limit=9))
        clock[0]=1602;assert c.tick(True)==10
        c.dispatched('ten',10);c.capacity.success(dict(learning_generation=2,capacity_limit=10))
        clock[0]=1903;assert c.tick(True)==10 and c.capacity.state['learned_limit']==10


def test_rate_budget_is_bounded_and_does_not_consume_corrections(project):
    run=prepared(project,20);clock=[0.]
    with StateContext(run)as state:
        c=Controller(state,run,job.verify(run)['effective_settings'],clock=lambda:clock[0])
        for attempt in range(1,5):
            token=state.claim(list(range(1,21)),'initial',0);c.dispatched(token,1)
            request=next(r for r in state.requests('running')if r['token']==token)
            outcome=dict(available_at_utc='2026-11-01T00:00:00Z',request_id=None,retry_after_seconds=0)
            retry=c.rejected(request,outcome);clock[0]+=400
            assert retry==(attempt<4)
        assert state.counts()=={'held':20}
        assert all(r['corrections']==0 for r in state.all_sources())


def test_rate_burst_cuts_once_and_honors_retry_after(project):
    run=prepared(project,40);clock=[0.]
    with StateContext(run)as state:
        config=job.verify(run)['effective_settings'];c=Controller(state,run,config,clock=lambda:clock[0])
        first=state.claim(list(range(1,21)),'initial',0);c.dispatched(first,1)
        second=state.claim(list(range(21,41)),'initial',0);c.dispatched(second,2)
        request=lambda token:next(r for r in state.requests('running')if r['token']==token)
        outcome=lambda:dict(available_at_utc='2026-11-01T00:00:00Z',request_id=None,retry_after_seconds=90)
        clock[0]=10;c.rejected(request(first),outcome());clock[0]=11;c.rejected(request(second),outcome())
        assert c.capacity.state['current']==7 and c.retry_until>=101
        assert c.tick(True)==0
        assert state.counts()=={'untouched':40}


def test_snapshot_resume_does_not_rebind_to_active_settings(project):
    run=prepared(project,20)
    before=job.verify(run)
    active=settings.read(project/settings.ACTIVE);expected=settings.configuration_digest(active)
    active['instruments']['gold']['workflows']['worldview_judging']['defaults']['concurrency']=3
    settings.promote(active,instrument='gold',reason='Offline later selection',project=project,expected_configuration_sha256=expected)
    assert job.verify(run)['effective_settings']['concurrency']==8
    assert before['worldview_sha256']=='546acd6e880383267d2c4a4389a720b7475ad567bb7fe11d8cea7531a97fce41'


def test_effective_override_cannot_put_start_above_cap(project):
    path=project/'sources.jsonl';job.write_rows(path,[dict(source_id=1,text='Gold news')])
    with pytest.raises(ValueError,match='exceeds frozen hard cap'):
        job.prepare(project/'bad','gold',path,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z',overrides={'concurrency_cap':3},project=project)
