"""Finite, persistent construction recovery. No inference on import/preparation."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import time

VERSION='construction-transport-supervisor-v1.0'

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
    from llm_backend import rate_limit
    effective=protocol['effective_settings'];runtime=Path(protocol['shared_rate_runtime_directory'])
    rate_limit.RUNTIME_DIRECTORY=runtime
    gate=rate_limit.api_key_rate_directory('zcode_cli',Path(key_file).read_text(encoding='utf-8-sig').strip())
    node=protocol['external_dependencies']['node']['path']
    module=Path(node).parents[1]/'node_modules/pnpm/dist/node_modules/undici'
    spec=dict(directory=str(gate),maxAttempts=3,delayMs=effective['transport_recovery_delay_seconds']*1000,
        probeTimeoutMs=effective['transport_probe_timeout_seconds']*1000,
        cycleWaitMs=effective['transport_cycle_wait_seconds']*1000,noProgressDeadlineMs=deadline*1000,
        budgetKind='transport',requireProbe=False,undiciModule=str(module))
    allowed={'PATH','SYSTEMROOT','WINDIR','COMSPEC','PATHEXT','TEMP','TMP','USERNAME','USERDOMAIN'}
    env={k:v for k,v in os.environ.items()if k.upper()in allowed};env['ZCODE_NO_PROXY']='*'
    result=subprocess.run([node,str(Path(run)/'runtime/llm_backend/transport_recovery_v3.cjs')],
        input=json.dumps(spec),capture_output=True,text=True,env=env,timeout=max(1,deadline-time.time()+1))
    try:return json.loads(result.stdout)
    except ValueError:return dict(status='recovery_error',error_type='missing_helper_result')

def supervise(run,stage,key_file,once,*,resume=False,clock=time.time,sleep=time.sleep,recover=None,execute=None):
    from research.llm_benchmarks.worldview_budget_execution_v1 import execute as native,ExecutionFailure,UnresolvedRequest
    from worldview_create.presend_continuation_v1 import prove_absent
    run=Path(run);protocol=read(run/'protocol.json');effective=protocol['effective_settings']
    path=run/'outputs/transport_supervisor.json';recover=recover or health;execute=execute or native
    with owner(run):
        if path.exists():state=read(path)
        else:
            parent=run/'continuation_parent.json'
            deadline=read(parent)['no_progress_deadline']if parent.exists()else clock()+effective['transport_no_progress_seconds']
            state=dict(version=VERSION,no_progress_deadline=deadline,stages={},events=[])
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
        if step['phase'] in ('held_uncertain_delivery','protected_stop','content_or_schema_failure','no_progress_timeout'):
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
                try:
                    proof=prove_absent(exc.record,[json.loads(s)for s in (folder/'audit.jsonl').read_text().splitlines()if s],
                        (folder/'response_text.txt').read_text(),read(folder/'response_metadata.json'),(folder/'stderr.redacted.txt').read_text())
                except (ValueError,OSError):return terminal('held_uncertain_delivery')
                step['generation']+=1;step['cycle_attempts']+=1;step['phase']='ready'
                record('proven_unsent',request_id=exc.request_id,proof=proof)
                if step['cycle_attempts']>=3:wait_until(clock()+effective['transport_cycle_wait_seconds'])
                continue
            except UnresolvedRequest:return terminal('held_uncertain_delivery')
            except Exception:
                step['phase']='content_or_schema_failure';record('content_or_schema_failure');raise
            step['phase']='completed';state['no_progress_deadline']=clock()+effective['transport_no_progress_seconds']
            record('native_completed',result=result);return result
        return terminal('no_progress_timeout')
