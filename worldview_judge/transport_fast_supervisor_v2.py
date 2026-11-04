"""Request-local transport recovery; real eligible work replaces health probes."""
from pathlib import Path
import time
from llm_backend.files import save,now
from .unattended_state_v2 import State,run_lock
from .transport_reconcile_v2 import reconcile_unsent

VERSION='light-request-local-supervisor-v1.1-durable-seed'

def supervise(run,key_file,engine,verify,clock=time.time,sleep=time.sleep):
    run=Path(run).resolve();p=verify(run);c=p['effective_settings']
    owner=run/'recovery_owner';owner.mkdir(exist_ok=True)
    with run_lock(owner):
        while True:
            state=State(run)
            try:
                with state.db:
                    if state.get('recovery_last_progress_at')is None:state.set('recovery_last_progress_at',clock())
                deadline=state.get('recovery_last_progress_at')+c['transport_no_progress_seconds']
                due=state.get('recovery_next_attempt_at',0)
                pending=any(r['status']in('untouched','technical','running')for r in state.all_sources())
            finally:state.close()
            if (run/'stop_after_active.json').exists():return terminal(run,'stopped_after_active','User-requested drained stop')
            if pending and clock()>=deadline:return terminal(run,'blocked_backend','no_progress_timeout')
            if pending and clock()<due:
                sleep(max(.01,min(1,due-clock(),deadline-clock())));continue
            summary=engine(run,key_file=key_file)
            if summary['status']in('failed','stopped_after_active'):return summary
            state=State(run)
            try:
                evidence=reconcile_unsent(run,state)
                save(run/'transport_reconciliation'/f'{len(state.requests()):05}.json',evidence)
                eligible=any(r['status']in('untouched','technical')for r in state.all_sources())
                streak=state.get('local_transport_streak',0)
                # Protected failures remain key-wide; do not repeat requests after them.
                protected=any(r['status']=='held'and any('HTTP '+str(n)in(r['error']or'')for n in [401,402,403,429,500,502,503,504])for r in state.all_sources())
                if protected or ('Shared backend fatal stop retained'in(summary.get('error')or'')):return summary
                if not eligible:return summary
                # Recovered transport sources get a bounded new cycle, not a health call.
                if evidence.get('released_sources',0)or streak>=p['transport_policy']['transport_failures_before_cycle_wait']:
                    due=clock()+c['transport_cycle_wait_seconds']
                    with state.db:
                        state.set('recovery_next_attempt_at',due)
                        state.set('local_transport_streak',0)
                    save(run/'transport_recovery_status.json',dict(at_utc=now(),status='waiting_next_cycle',retry_not_before_epoch=due,
                        no_progress_deadline_epoch=state.get('recovery_last_progress_at')+c['transport_no_progress_seconds'],health_probes=0))
                elif summary['status']=='blocked_backend':return summary
                else:
                    with state.db:state.set('recovery_next_attempt_at',0)
            finally:state.close()

def terminal(run,status,reason):
    from .unattended_flash_fast_v2 import report
    s=State(run)
    try:return report(run,s,status,'Recovery stopped: '+reason+'; prior native-progress deadline and delivery holds preserved')
    finally:s.close()
