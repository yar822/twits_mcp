import importlib.util
import json
from pathlib import Path
import pytest
from llm_backend.files import save
from worldview_judge.unattended_state_v2 import State
from worldview_judge.transport_reconcile_v2 import reconcile_unsent

spec=importlib.util.spec_from_file_location('owned_recovery_fixtures',Path(__file__).with_name('test_transport_recovery.py'))
helper=importlib.util.module_from_spec(spec);spec.loader.exec_module(helper)


@pytest.fixture
def job(tmp_path):
    save(tmp_path/'protocol.json',dict(effective_settings=dict(max_correction_rounds=3)))
    state=State(tmp_path);state.initialize([dict(source_id=i,text=f'News{i}')for i in range(1,4)])
    yield tmp_path,state
    state.close()


def held(run,state,ids,phase='initial',number=0,kind='presend',scope='backend_stop'):
    token=state.claim(ids,phase,number)
    request=next(q for q in state.requests()if q['token']==token)
    state.commit_outcome(request,dict(valid=[],errors={},held={i:dict(scope=scope,reason='test')for i in ids},backend_stop=True))
    helper.execution(run,token,ids,kind)
    return token


def test_repeated_calls_release_each_correction_once(job):
    run,s=job
    with s.db:s.db.execute("UPDATE sources SET status='technical',initial_done=1,corrections=1,last_pass=1 WHERE id=1")
    first=held(run,s,[1],'correction',2)
    assert reconcile_unsent(run,s)['released_sources']==1
    assert reconcile_unsent(run,s)['released_sources']==0
    assert s.all_sources()[0]['corrections']==1
    second=held(run,s,[1],'correction',2)
    assert reconcile_unsent(run,s)['released_sources']==1
    assert reconcile_unsent(run,s)['released_sources']==0
    assert s.all_sources()[0]['corrections']==1
    assert set(s.get('transport_released_requests'))=={first,second}
    assert len(s.get('transport_release_ledger'))==2


@pytest.mark.parametrize('kind',['unknown','partial','auth'])
def test_old_unsent_proof_cannot_release_newer_unproven_hold(job,kind):
    run,s=job
    old=held(run,s,[1])
    # Reproduce a legacy checkpoint with an older safe request not recorded released.
    with s.db:s.db.execute("UPDATE sources SET status='untouched' WHERE id=1")
    latest=held(run,s,[1],kind=kind)
    assert reconcile_unsent(run,s)['released_sources']==0
    assert s.all_sources()[0]['status']=='held'
    assert old not in s.get('transport_released_requests',[])
    assert latest not in s.get('transport_released_requests',[])


def test_latest_request_owns_only_its_sources_and_releases_are_unique(job):
    run,s=job;old=held(run,s,[1,2])
    with s.db:s.db.execute("UPDATE sources SET status='untouched' WHERE id=2")
    latest=held(run,s,[2],kind='unknown')
    assert reconcile_unsent(run,s)['released_sources']==1
    assert [x['status']for x in s.all_sources()]==['untouched','held','untouched']
    assert s.get('transport_release_ledger')[0]['source_ids']==[1]
    assert reconcile_unsent(run,s)['released_sources']==0


def test_rejections_and_accepted_outputs_are_never_released(job):
    run,s=job;held(run,s,[1],scope='request_rejected')
    with s.db:s.db.execute("UPDATE sources SET status='accepted',judgment=? WHERE id=2",(json.dumps(dict(source_id=2,text='News2')),))
    assert reconcile_unsent(run,s)['released_sources']==0
    assert [x['status']for x in s.all_sources()]==['held','accepted','untouched']


def test_counter_ownership_mismatch_does_not_clamp_or_retry(job):
    run,s=job
    with s.db:s.db.execute("UPDATE sources SET status='technical',initial_done=1 WHERE id=1")
    held(run,s,[1],'correction',1)
    with s.db:s.db.execute('UPDATE sources SET last_pass=2 WHERE id=1')
    result=reconcile_unsent(run,s)
    assert result['released_sources']==0
    assert result['evidence'][0]['reason']=='correction_counter_owner_mismatch'
    assert s.all_sources()[0]['corrections']==1


def test_release_and_ledger_roll_back_together_on_failure(job,monkeypatch):
    run,s=job;held(run,s,[1])
    original=s.set
    def broken(key,value):
        if key=='transport_release_ledger':raise RuntimeError('Simulated interruption')
        return original(key,value)
    monkeypatch.setattr(s,'set',broken)
    with pytest.raises(RuntimeError):reconcile_unsent(run,s)
    assert s.all_sources()[0]['status']=='held'
    assert s.get('transport_released_requests',[])==[]
