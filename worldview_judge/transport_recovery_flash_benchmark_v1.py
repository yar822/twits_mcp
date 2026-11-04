"""Durable three-attempt recovery cycles with cooldown and a no-progress deadline."""
import json
import os
from pathlib import Path
import subprocess
import time

from llm_backend.files import save,now
from .unattended_state_v2 import State,run_lock
from .transport_recovery_v1 import no_delivery
from .transport_reconcile_v2 import reconcile_unsent

VERSION='light-transport-recovery-flash-benchmark-v1.0'


def shared_recovery(run,protocol,key_file,require_probe=False):
    from llm_backend import rate_limit
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime'])
    key=Path(key_file).read_text(encoding='utf-8-sig').strip()
    directory=rate_limit.api_key_rate_directory('zcode_cli',key)
    state=State(run,readonly=True)
    try:last=state.get('recovery_last_progress_at')
    finally:state.close()
    c=protocol['effective_settings']
    spec=dict(directory=str(directory),maxAttempts=c['max_transport_recoveries'],
        delayMs=c['transport_recovery_delay_seconds']*1000,
        probeTimeoutMs=c['transport_probe_timeout_seconds']*1000,
        cycleWaitMs=c['transport_cycle_wait_seconds']*1000,
        noProgressDeadlineMs=(last+c['transport_no_progress_seconds'])*1000,
        budgetKind='startup'if require_probe else'transport',requireProbe=require_probe,
        stopFile=str(Path(run)/'stop_after_active.json'))
    helper=Path(__file__).resolve().parents[1]/'llm_backend/transport_recovery_v2.cjs'
    env={k:v for k,v in os.environ.items()if k.upper()not in
         {'NODE_OPTIONS','TWITS_ZCODE_SPEC','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY'}}
    result=subprocess.run([rate_limit.NODE,str(helper)],input=json.dumps(spec),text=True,
        capture_output=True,env=env,timeout=7*c['transport_recovery_delay_seconds']+3*c['transport_probe_timeout_seconds']+150)
    try:return json.loads(result.stdout)
    except ValueError:return dict(status='recovery_helper_failed',returncode=result.returncode)


def supervise(run,key_file,engine,verify,recover=shared_recovery,clock=time.time,sleep=time.sleep):
    run=Path(run).resolve();p=verify(run);c=p['effective_settings']
    owner=run/'recovery_owner';owner.mkdir(exist_ok=True)
    with run_lock(owner):
        state=State(run)
        try:
            initial=bool(state.get('imported_safe_transport_sources',0))and not state.get('recovery_initial_probe_done',False)
            with state.db:
                if state.get('recovery_last_progress_at')is None:state.set('recovery_last_progress_at',clock())
        finally:state.close()
        summary=None;need_recovery=initial;terminal=None
        while True:
            state=State(run)
            try:
                deadline=state.get('recovery_last_progress_at')+c['transport_no_progress_seconds']
                due=state.get('recovery_next_attempt_at',0)
            finally:state.close()
            if (run/'stop_after_active.json').exists():terminal='stopped';break
            if clock()>=deadline:terminal='no_progress_timeout';break
            if need_recovery:
                if clock()<due:
                    sleep(min(1,due-clock(),deadline-clock()));continue
                state=State(run)
                try:
                    epoch=state.get('transport_recovery_epochs',0)+1
                    with state.db:state.set('transport_recovery_epochs',epoch)
                finally:state.close()
                outcome=recover(run,p,key_file,require_probe=initial)
                save(run/'transport_recovery'/f'{epoch:03}.json',dict(at_utc=now(),**outcome))
                status=outcome['status']
                if status in ('recovered','connectivity_verified','not_stopped'):
                    state=State(run)
                    try:
                        evidence=reconcile_unsent(run,state)
                        with state.db:
                            state.set('recovery_initial_probe_done',True)
                            state.set('recovery_next_attempt_at',0)
                        save(run/'transport_recovery'/f'{epoch:03}_delivery_reconciliation.json',evidence)
                    finally:state.close()
                    save(run/'transport_recovery_status.json',dict(at_utc=now(),status='recovered_processing',last_outcome=status))
                    initial=False;need_recovery=False
                elif status in ('protected_stop','stopped','no_progress_timeout','recovery_error','recovery_helper_failed'):
                    terminal=status;break
                else:
                    due=max(clock()+c['transport_cycle_wait_seconds'],outcome.get('retryNotBeforeMs',0)/1000)
                    state=State(run)
                    try:
                        with state.db:state.set('recovery_next_attempt_at',due)
                    finally:state.close()
                    save(run/'transport_recovery_status.json',dict(at_utc=now(),status='waiting_next_cycle',
                        retry_not_before_epoch=due,no_progress_deadline_epoch=deadline,last_outcome=status))
                    continue
            summary=engine(run,key_file=key_file)
            if summary['status']!='blocked_backend':
                if clock()>=deadline and summary['status']=='stopped_after_active':terminal='no_progress_timeout';break
                return summary
            state=State(run,readonly=True)
            try:
                account_failure=any(r['status']=='held'and any('HTTP '+str(code)in(r['error']or'')for code in [401,402,403,429,500,502,503,504])for r in state.all_sources())
            finally:state.close()
            if account_failure or 'rate-limit retry budget exhausted'in(summary.get('error')or''):return summary
            need_recovery=True
        save(run/'transport_recovery_status.json',dict(at_utc=now(),status=terminal))
        from .unattended_flash_benchmark_v1 import report
        state=State(run)
        try:return report(run,state,'stopped_after_active'if terminal=='stopped'else'blocked_backend',
            'Recovery stopped: '+str(terminal)+'; saved outputs and delivery holds preserved')
        finally:state.close()
