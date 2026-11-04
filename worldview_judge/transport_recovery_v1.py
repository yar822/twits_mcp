"""Bounded recovery supervisor for a frozen headline job; no blind request replay."""
import json
import os
from pathlib import Path
import subprocess

from llm_backend.files import save,now,digest
from .unattended_state_v2 import State,run_lock

VERSION='light-transport-recovery-supervisor-v1.0'


def read(path):return json.loads(Path(path).read_bytes())


def no_delivery(record_path,expected_token=None,expected_ids=None):
    """Require persisted, complete positive evidence. Absence of a response is insufficient."""
    record_path=Path(record_path)
    try:record=read(record_path)
    except (OSError,ValueError):return False,'missing_or_invalid_execution_record'
    if record.get('record_hash')!=digest({k:v for k,v in record.items()if k!='record_hash'}):
        return False,'execution_record_hash_mismatch'
    spec=record.get('request')
    if not isinstance(spec,dict)or record.get('request_id')!=digest(spec):return False,'request_identity_mismatch'
    if expected_token is not None:
        try:
            ids=[r['source_id']for r in json.loads(spec['body']['messages'][1]['content'].split('\n\n')[-1])['sources']]
            if spec['provenance']['request_token']!=expected_token or ids!=expected_ids:
                return False,'request_source_binding_mismatch'
        except (KeyError,TypeError,ValueError,IndexError):return False,'request_source_binding_missing'
    a=record.get('attempt',{});folder=record_path.parent/'attempt'
    if a.get('timed_out')or a.get('http_status')is not None or a.get('raw'):
        return False,'response_timeout_or_delivery_possible'
    if (folder/'response_text.txt').exists()and(folder/'response_text.txt').read_text(encoding='utf8').strip():
        return False,'partial_output_present'
    try:
        events=[json.loads(s)for s in(folder/'audit.jsonl').read_text().splitlines()if s.strip()]
    except (OSError,ValueError):return False,'incomplete_attempt_audit'
    if any(e.get('event')in('model_response','response_finished')for e in events):
        return False,'http_or_completion_evidence'
    errors=[e for e in events if e.get('event')=='transport_error']
    sends=[e for e in events if e.get('event')=='model_request']
    if(a.get('delivery_status')=='not_sent'and errors and len(errors)==len(sends)
            and all(e.get('safePreSend')is True for e in errors)):
        return True,'all_connections_proven_pre_delivery'
    stderr=folder/'stderr.redacted.txt'
    if(a.get('inference_requests')==0 and a.get('connection_attempts')==0 and not sends
            and any(e.get('event')=='guard_installed'for e in events)and stderr.exists()
            and 'Selected backend stopped; no further request sent'in stderr.read_text(errors='replace')):
        return True,'explicit_gate_rejection_before_any_connection'
    return False,'delivery_not_proven_absent'


def shared_recovery(run,protocol,key_file,require_probe=False):
    from llm_backend import rate_limit
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime'])
    key=Path(key_file).read_text(encoding='utf-8-sig').strip()
    directory=rate_limit.api_key_rate_directory('zcode_cli',key)
    config=protocol['effective_settings']
    spec=dict(directory=str(directory),maxAttempts=config['max_transport_recoveries'],
        delayMs=config['transport_recovery_delay_seconds']*1000,
        probeTimeoutMs=config['transport_probe_timeout_seconds']*1000,requireProbe=require_probe,
        stopFile=str(Path(run)/'stop_after_active.json'))
    helper=Path(__file__).resolve().parents[1]/'llm_backend/transport_recovery_v1.cjs'
    env={k:v for k,v in os.environ.items()if k.upper()not in
         {'NODE_OPTIONS','TWITS_ZCODE_SPEC','HTTP_PROXY','HTTPS_PROXY','ALL_PROXY'}}
    result=subprocess.run([rate_limit.NODE,str(helper)],input=json.dumps(spec),text=True,capture_output=True,
        env=env,timeout=7*config['transport_recovery_delay_seconds']+3*config['transport_probe_timeout_seconds']+150)
    try:value=json.loads(result.stdout)
    except ValueError:value=dict(status='recovery_helper_failed',returncode=result.returncode)
    return value


def reconcile_unsent(run,state):
    release=[];evidence=[]
    for request in state.requests():
        if request['status']!='done' or not request['outcome']:continue
        outcome=json.loads(request['outcome'])
        if not outcome.get('backend_stop'):continue
        candidates=[]
        for sid in json.loads(request['sources']):
            row=state.db.execute('SELECT status,scope FROM sources WHERE id=?',(sid,)).fetchone()
            if row and row['status']=='held'and row['scope']=='backend_stop':candidates.append(sid)
        if not candidates:continue
        records=list((run/'requests'/request['token']/'execution/requests').glob('*/result.json'))
        if len(records)!=1:continue
        safe,reason=no_delivery(records[0],request['token'],json.loads(request['sources']));evidence.append(dict(request_token=request['token'],safe=safe,reason=reason))
        if safe:release.append((request,candidates))
    previous=set(state.get('transport_released_requests',[]))
    with state.db:
        for request,ids in release:
            for sid in ids:
                if request['phase']=='initial':
                    state.db.execute("UPDATE sources SET status='untouched',initial_done=0,error=NULL,scope=NULL WHERE id=?",(sid,))
                else:
                    state.db.execute("UPDATE sources SET status='technical',error='Proven pre-delivery transport retry',scope=NULL,corrections=corrections-1,last_pass=? WHERE id=?",(request['pass']-1,sid))
            previous.add(request['token'])
        state.set('transport_released_requests',sorted(previous))
    return dict(released_sources=sum(len(ids)for _,ids in release),evidence=evidence)


def supervise(run,key_file,engine,verify,recover=shared_recovery):
    run=Path(run).resolve();protocol=verify(run);config=protocol['effective_settings']
    owner=run/'recovery_owner';owner.mkdir(exist_ok=True)
    with run_lock(owner):
        state=State(run)
        try:initial_probe=bool(state.get('imported_safe_transport_sources',0))and not state.get('recovery_initial_probe_done',False)
        finally:state.close()
        summary=None
        while True:
            if initial_probe or summary is not None:
                state=State(run)
                try:
                    used=state.get('transport_recovery_epochs',0)
                    if used>=config['max_transport_recoveries']:
                        save(run/'transport_recovery_status.json',dict(at_utc=now(),status='job_recovery_budget_exhausted',epochs=used));break
                    with state.db:state.set('transport_recovery_epochs',used+1)
                finally:state.close()
                outcome=recover(run,protocol,key_file,require_probe=initial_probe)
                save(run/'transport_recovery'/f'{used+1:03}.json',dict(at_utc=now(),**outcome))
                if outcome['status']not in('recovered','connectivity_verified','not_stopped'):
                    save(run/'transport_recovery_status.json',dict(at_utc=now(),**outcome));break
                state=State(run)
                try:
                    evidence=reconcile_unsent(run,state)
                    with state.db:state.set('recovery_initial_probe_done',True)
                    save(run/'transport_recovery'/f'{used+1:03}_delivery_reconciliation.json',evidence)
                finally:state.close()
                initial_probe=False
            summary=engine(run,key_file=key_file)
            if summary['status']!='blocked_backend':return summary
            # Account/quota failures are never candidates for this transport supervisor.
            state=State(run,readonly=True)
            try:
                account_failure=any(r['status']=='held'and any('HTTP '+str(code)in(r['error']or'')for code in [401,402,403,429,500,502,503,504])for r in state.all_sources())
            finally:state.close()
            if 'rate-limit retry budget exhausted'in(summary.get('error')or''):return summary
            if account_failure:return summary
        if summary is None:
            # Probe failure before first send: emit a normal audited stop with no new inference.
            from .unattended_v6 import report
            state=State(run)
            try:summary=report(run,state,'blocked_backend','Transport connectivity recovery did not succeed before processing')
            finally:state.close()
        return summary
