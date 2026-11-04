import json
from pathlib import Path
import pytest
from llm_backend.files import save
from worldview_judge.unattended_state_v2 import State
from worldview_judge.transport_recovery_v2 import supervise
from worldview_judge import unattended_v7


@pytest.fixture
def job(tmp_path,monkeypatch):
    config=dict(max_correction_rounds=3,max_transport_recoveries=3,
        transport_cycle_wait_seconds=10,transport_no_progress_seconds=60)
    protocol=dict(effective_settings=config)
    save(tmp_path/'protocol.json',protocol)
    state=State(tmp_path);state.initialize([dict(source_id=1,text='News')]);state.close()
    monkeypatch.setattr(unattended_v7,'report',lambda run,state,status,error:dict(status=status,error=error))
    return tmp_path,protocol


def test_failed_cycles_wait_and_stop_without_progress(job):
    run,p=job;at=[1000.];calls=[]
    def recover(*a,**kw):calls.append(at[0]);return dict(status='cycle_exhausted')
    result=supervise(run,run/'dummy',lambda *a,**k:dict(status='blocked_backend',error='transport'),
        lambda _:p,recover=recover,clock=lambda:at[0],sleep=lambda seconds:at.__setitem__(0,at[0]+seconds))
    assert result['status']=='blocked_backend'and 'no_progress_timeout'in result['error']
    assert calls==[1000.,1010.,1020.,1030.,1040.,1050.]
    state=State(run,readonly=True)
    try:assert state.get('recovery_last_progress_at')==1000.
    finally:state.close()


def test_probe_success_does_not_reset_no_progress_clock(job):
    run,p=job;at=[1000.];calls=[]
    def engine(*a,**k):at[0]+=20;calls.append(1);return dict(status='blocked_backend',error='transport')
    result=supervise(run,run/'dummy',engine,lambda _:p,recover=lambda *a,**k:dict(status='not_stopped'),
        clock=lambda:at[0],sleep=lambda seconds:at.__setitem__(0,at[0]+seconds))
    assert len(calls)==3 and 'no_progress_timeout'in result['error']


def test_progress_resets_clock_and_allows_later_cycle(job):
    run,p=job;at=[1000.];calls=[]
    def engine(*a,**k):
        calls.append(1);at[0]+=40
        if len(calls)==1:
            state=State(run)
            try:
                with state.db:state.set('recovery_last_progress_at',at[0])
            finally:state.close()
            return dict(status='blocked_backend',error='transport')
        return dict(status='completed')
    result=supervise(run,run/'dummy',engine,lambda _:p,recover=lambda *a,**k:dict(status='not_stopped'),clock=lambda:at[0])
    assert result['status']=='completed'and len(calls)==2


def test_resume_does_not_reset_expired_timer(job):
    run,p=job;state=State(run)
    with state.db:state.set('recovery_last_progress_at',1)
    state.close()
    def forbidden(*a,**k):raise AssertionError('Expired resume sent work')
    result=supervise(run,run/'dummy',forbidden,lambda _:p,recover=forbidden,clock=lambda:1000)
    assert 'no_progress_timeout'in result['error']


def test_protected_stop_is_terminal_without_sleep(job):
    run,p=job
    result=supervise(run,run/'dummy',lambda *a,**k:dict(status='blocked_backend',error='transport'),lambda _:p,
        recover=lambda *a,**k:dict(status='protected_stop'))
    assert 'protected_stop'in result['error']
