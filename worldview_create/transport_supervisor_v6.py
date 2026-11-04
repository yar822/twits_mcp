"""Finite, persistent construction recovery. No inference on import/preparation."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import time

VERSION='construction-transport-supervisor-v1.5-openrouter-defaults-direct-key'

def read(p):return json.loads(Path(p).read_text(encoding='utf8'))
def save(p,v):
    p=Path(p);p.parent.mkdir(parents=True,exist_ok=True)
    temp=p.with_name(p.name+'.'+str(os.getpid())+'.tmp');temp.write_text(json.dumps(v,indent=2)+'\n',encoding='utf8');temp.replace(p)

@contextmanager
def owner(run):
    with (Path(run)/'.construction.lock').open('a+b')as f:
        f.seek(0,2)
        if not f.tell():f.write(b'0');f.flush()
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
        yield

def health(run,key_file,protocol,deadline):
    # No health request: known transport-only stops are historical request failures.
    # The model guard retains pacing and checks auth/quota under the canonical lock.
    if protocol['relay_backend']['backend']in('claude_cli','openrouter'):
        from llm_backend.relay_backend_v4 import scheduler
        snapshot=scheduler(protocol['relay_backend'],protocol['shared_rate_runtime_directory'],key_file=key_file).call('snapshot')
        return dict(status='protected_stop' if snapshot.get('protectedStop') else 'not_stopped',fatal=snapshot.get('protectedStop'))
    from llm_backend import rate_limit
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime_directory'])
    gate=rate_limit.api_key_rate_directory('zcode_cli',Path(key_file).read_text(encoding='utf-8-sig').strip())
    state=read(gate/'state.json')if (gate/'state.json').exists()else {}
    fatal=state.get('fatal')
    if fatal and not(fatal.get('code')=='transport_exhausted'and fatal.get('status')is None):
        return dict(status='protected_stop',fatal=fatal)
    return dict(status='not_stopped',mode='direct_key_local_transport_retries',shared_transport_stop_preserved=bool(fatal))


def supervise(run,stage,key_file,once,*,resume=False,clock=time.time,sleep=time.sleep,recover=None,execute=None):
    from research.llm_benchmarks.worldview_budget_execution_v2 import execute as native,ExecutionFailure,UnresolvedRequest
    from worldview_create.presend_continuation_v1 import prove_absent
    run=Path(run);protocol=read(run/'protocol.json');effective=protocol['effective_settings']
    path=run/'outputs/transport_supervisor.json';recover=recover or health;execute=execute or native
    with owner(run):
        if path.exists():state=read(path)
        else:
            parent=run/'continuation_parent.json'
            deadline=read(parent)['no_progress_deadline']if parent.exists()else clock()+effective['transport_no_progress_seconds']
            state=dict(version=VERSION,no_progress_deadline=deadline,stages={},events=[])
            if parent.exists()and read(parent).get('retry_state'):
                prior=read(parent)['retry_state']
                state['stages']['construct']=dict(generation=1,phase=prior['phase'],cycle_attempts=prior['cycle_attempts'],next_cycle_at=prior.get('next_cycle_at',0),imported_generations=prior['generation']-1)
        step=state['stages'].setdefault(stage,dict(generation=1,phase='ready',cycle_attempts=0))
        if step['phase']=='completed':
            return next(e['result']for e in reversed(state['events'])if e['event']=='native_completed'and e['stage']==stage)
        if (run/'outputs'/f'{stage}_intent.json').exists()and not resume and step['phase']!='ready':
            raise ValueError('Existing construction requires explicit resume')
        def record(event,**details):
            state['events'].append(dict(at=clock(),event=event,stage=stage,**details));state['owner_pid']=os.getpid();save(path,state)
        def terminal(reason):
            step['phase']=reason;record('stopped',reason=reason);return dict(status=reason,stage=stage,checkpoint=str(path))
        def wait_until(due):
            step['phase']='waiting_next_cycle';step['next_cycle_at']=due;record('waiting_next_cycle',until=due)
            while clock()<min(due,state['no_progress_deadline']):sleep(min(1,min(due,state['no_progress_deadline'])-clock()))
        record('supervisor_started')
        if step['phase'] in ('held_uncertain_delivery','protected_stop','content_or_schema_failure','no_progress_timeout','rate_budget_exhausted'):
            return terminal(step['phase'])
        while clock()<state['no_progress_deadline']:
            if step.get('next_cycle_at',0)>clock():wait_until(step['next_cycle_at'])
            if clock()>=state['no_progress_deadline']:break
            if step.get('next_cycle_at',0):step.update(next_cycle_at=0,cycle_attempts=0)
            gate=recover(run,key_file,protocol,state['no_progress_deadline']);record('health_result',result=gate)
            if gate['status']=='protected_stop':return terminal('protected_stop')
            if gate['status']in ('cycle_exhausted','cooldown_exceeds_recovery_budget'):
                due=gate.get('retryNotBeforeMs',(clock()+effective['transport_cycle_wait_seconds'])*1000)/1000
                if due<=clock():due=clock()+effective['transport_cycle_wait_seconds']
                wait_until(due);continue
            if gate['status']=='no_progress_timeout':break
            if gate['status']not in ('not_stopped','recovered','connectivity_verified'):
                return terminal('recovery_error')
            root=run/'outputs'/f'{stage}_supervised'/f"{step['generation']:03d}"
            step['phase']='dispatch_or_reconcile';record('attempt',generation=step['generation'])
            def attempt(config,messages,**kwargs):
                kwargs['root']=root
                kwargs['provenance']={**kwargs['provenance'],'transport_supervisor':VERSION,'generation':step['generation']}
                return execute(config,messages,**kwargs)
            try:
                result=once(run,stage,key_file,resume=(run/'outputs'/f'{stage}_intent.json').exists(),execute_fn=attempt)
            except ExecutionFailure as exc:
                request=root/'requests'/exc.request_id;folder=request/'attempt'
                attempt=exc.record.get('attempt',{})
                if protocol['relay_backend']['backend']in('claude_cli','openrouter'):
                    if protocol['relay_backend']['backend']=='openrouter' and attempt.get('delivery_status')=='not_sent' and not attempt.get('preflight_failed'):
                        from worldview_judge.transport_recovery_v1 import no_delivery
                        safe,proof=no_delivery(request/'result.json')
                        if safe:
                            step['generation']+=1;step['cycle_attempts']+=1;step['phase']='ready'
                            record('proven_unsent',request_id=exc.request_id,proof=proof)
                            if step['cycle_attempts']>=effective['max_transport_recoveries']:wait_until(clock()+effective['transport_cycle_wait_seconds'])
                            continue
                    if attempt.get('relay_outcome',{}).get('kind')=='rate_limited':
                        step['rate_attempts']=step.get('rate_attempts',0)+1
                        if step['rate_attempts']>=effective['max_transport_recoveries']:return terminal('rate_budget_exhausted')
                        step['generation']+=1;step['phase']='ready'
                        record('rate_limited',request_id=exc.request_id,consumed=step['rate_attempts'])
                        wait_until(clock()+max(1,attempt.get('retry_after_seconds')or 0));continue
                    if attempt.get('fatal_backend'):return terminal('protected_stop')
                    return terminal('held_uncertain_delivery' if attempt.get('delivery_status')!='http_response_received' else 'content_or_schema_failure')
                try:
                    proof=prove_absent(exc.record,[json.loads(s)for s in (folder/'audit.jsonl').read_text().splitlines()if s],
                        (folder/'response_text.txt').read_text(),read(folder/'response_metadata.json'),(folder/'stderr.redacted.txt').read_text())
                except (ValueError,OSError):return terminal('held_uncertain_delivery')
                step['generation']+=1;step['cycle_attempts']+=1;step['phase']='ready'
                record('proven_unsent',request_id=exc.request_id,proof=proof)
                if step['cycle_attempts']>=effective['max_transport_recoveries']:wait_until(clock()+effective['transport_cycle_wait_seconds'])
                continue
            except UnresolvedRequest:return terminal('held_uncertain_delivery')
            except Exception:
                step['phase']='content_or_schema_failure';record('content_or_schema_failure');raise
            step['phase']='completed';state['no_progress_deadline']=clock()+effective['transport_no_progress_seconds']
            record('native_completed',result=result);return result
        return terminal('no_progress_timeout')
