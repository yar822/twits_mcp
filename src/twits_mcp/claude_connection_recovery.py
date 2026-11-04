"""Explicit, audited recovery of legacy CLI transport stops; never sends requests."""
import time
from pathlib import Path

from . import worldview_harness as h
from .cli_rate_limit import claude_failure, claude_transport_code, RATE_POLICY, scoped_rate_directory
from .gold_role_pilot import file_hash


def recover(root):
    root=Path(root)
    state_file=scoped_rate_directory('claude_cli',root/'run')/'state.json'
    state=h.load(state_file)
    if not state.get('fatal'):
        return None
    execution=h.load(root/'execution.json')
    if execution.get('status') not in ('stopped_on_failure','stopped_on_connection_failure'):
        raise ValueError('Recovery requires a stopped run, with no active workers')
    if state['fatal'].get('status') is not None or state['fatal']['code'] not in ('cli_failure','backend_failure'):
        raise ValueError('Cannot clear authentication/quota/exhausted or unknown fatal stop')
    pending=[];dropped=0
    for journal in (root/'run/requests').glob('*/*.journal.json'):
        if not journal.with_name(journal.name.replace('.journal','')).exists():
            raise ValueError('Unresolved in-flight journal; do not reset the gate')
    for path in (root/'run/requests').glob('*/1.json'):
        response=h.load(path)
        if not response.get('fatal_backend'):
            continue
        if response.get('backend')!='claude_cli' or response.get('http_status') is not None or response.get('raw') is not None:
            raise ValueError('Unexpected fatal response; no automatic recovery')
        code=None
        if response.get('inference_attempts')==1:
            reply=h.load(path.with_suffix('')/'cli_result.json')
            failure,retryable,_=claude_failure(reply)
            if failure!='connection' or not retryable:
                raise ValueError('Only an explicit cached connection error can be recovered')
            code=claude_transport_code(reply);dropped+=1
        elif response.get('inference_attempts') is not None or response.get('error')!='Selected backend stopped; no further request sent':
            raise ValueError('Unrecognized pre-inference failure')
        pending.append((path,response,code))
    if not dropped:
        raise ValueError('No audited legacy connection failure to recover')
    when=h.now();archive=root/'connection_recovery'/when.replace(':','').replace('.','')
    archive.mkdir(parents=True)
    h.save(archive/'controller_before.json',state)
    h.save(archive/'execution_before.json',execution)
    checkpoints={str(p.resolve()):file_hash(p) for p in (root/'run/batches').glob('*/*.json')}
    h.save(archive/'checkpoints_before.json',checkpoints)
    for path,response,code in pending:
        h.save(archive/(path.parent.name+'.json'),response)
        response.update(retryable=True,fatal_backend=False,transport_error_code=code,
            recovery_authorized_at_utc=when,recovery_reason='User-authorized legacy transport recovery; no resend of this attempt')
        h.save(path,response)
    current=int(time.time()*1000)
    state.update(fatal=None,transportFailures=0,cleanSuccesses=0,degraded=True,
        lastRateLimitMs=current,blockedUntilMs=max(state['blockedUntilMs'],current+RATE_POLICY['transportPauseMs']))
    result=dict(available_at_utc=when,preserved_checkpoints=len(checkpoints),migrated_failed_records=len(pending),
        audited_connection_failures=dropped,new_inference_calls=0,successful_batches_replayed=False,
        failed_attempt_handling='Checkpoint failed main attempts; at most one failed-only review',archive=str(archive))
    h.save(archive/'recovery.json',result)
    h.save(state_file,state)
    return result
