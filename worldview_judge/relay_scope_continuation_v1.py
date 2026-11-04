"""Offline audited continuation preparation; never invokes a model or launcher."""
from collections import defaultdict
from copy import deepcopy
import json
from pathlib import Path
import shutil

from llm_backend.files import save,now
from twits_mcp import workflow_settings as settings
from . import job
from .unattended_state_v2 import State,run_lock
from .transport_recovery_v1 import no_delivery

VERSION='light-relay-continuation-v1.1-scope-extension'
PROJECT=Path(__file__).resolve().parents[1]


def validate_extension(parent,run,before,after):
    from datetime import datetime
    stamp=lambda t:datetime.fromisoformat(t.replace('Z','+00:00'))
    if stamp(after['end_exclusive_utc'])<stamp(before['end_exclusive_utc']):raise ValueError('Scope shrank')
    load=lambda folder:[json.loads(l)for l in(Path(folder)/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()if l.strip()]
    original,new=load(parent),load(run)
    if len(new)<len(original)or new[:len(original)]!=original:raise ValueError('Parent source IDs/text/metadata/order changed')
    seen={r['source_id']for r in original}
    for row in new[len(original):]:
        if row['source_id']in seen:raise ValueError('Duplicate extension source')
        seen.add(row['source_id']);at=row['metadata'].get('publication_time')
        if not at or not stamp(before['end_exclusive_utc'])<=stamp(at)<stamp(after['end_exclusive_utc']):raise ValueError('Extension source outside added interval')
    if len(new)!=after['total_sources']:raise ValueError('Extended count mismatch')



def sha(p):return settings.digest(Path(p).read_bytes())


def migrate(parent,run):
    from .unattended_v12 import report
    import importlib
    parent,run=Path(parent).resolve(),Path(run).resolve()
    with run_lock(parent),run_lock(run):
        before,after=job.frozen_protocol(parent),job.frozen_protocol(run)
        with __import__('sqlite3').connect((parent/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as check:
            if check.execute("SELECT 1 FROM sqlite_master WHERE type='table'AND name='workflow_tasks'").fetchone():raise ValueError('Scope extension requires legacy parent; task-table migration must be implemented explicitly')
        for k in ['asset','workflow_version','validator_version','validator_module','worldview_version',
                  'worldview_sha256','cutoff_exclusive_utc','worldview_available_at_utc','start_utc']:
            if before[k]!=after[k]:raise ValueError('Changed semantic binding: '+k)
        allowed={'concurrency','concurrency_cap','max_transport_recoveries','transport_recovery_delay_seconds','transport_probe_timeout_seconds'}
        changed={k for k in before['effective_settings'] if before['effective_settings'][k]!=after['effective_settings'].get(k)}
        if not changed<=allowed:raise ValueError('Changed parameters beyond concurrency: '+str(changed))
        contract=importlib.import_module(after['validator_module'])
        for k in ['reference','system_prefix']:
            if (parent/before[k]).read_bytes()!=(run/after[k]).read_bytes():raise ValueError('Changed '+k)
        if before['resource_hashes']['judge_validator']!=after['resource_hashes']['judge_validator']:raise ValueError('Changed validator')
        validate_extension(parent,run,before,after)
        hashes={str(p.relative_to(parent)):sha(p)for p in parent.rglob('*')if p.is_file()and p.name not in
                ['.runner.lock','checkpoint.sqlite3-wal','checkpoint.sqlite3-shm']}
        src,dest=State(parent,readonly=True),State(run)
        try:
            if dest.requests()or any(r['status']!='untouched'for r in dest.all_sources()):raise ValueError('Continuation already imported or processed')
            history=defaultdict(list);proofs=[]
            requests=[dict(r)for r in src.db.execute('SELECT rowid,* FROM requests ORDER BY rowid')]
            for q in requests:
                if q['status']=='not_submitted':continue
                if q['status']!='done':raise ValueError('Parent still has an active request; reconcile process ownership first')
                ids=json.loads(q['sources']);out=json.loads(q['outcome'])if q['outcome']else{}
                paths=list((parent/'requests'/q['token']/'execution/requests').glob('*/result.json'))
                safe,reason=no_delivery(paths[0],q['token'],ids)if len(paths)==1 else(False,'missing_unique_execution_record')
                item=dict(token=q['token'],phase=q['phase'],pass_no=q['pass'],safe_unsent=safe,reason=reason,
                    rate_limited=bool(out.get('rate_limited')),source_ids=ids,
                    result_sha256=sha(paths[0])if len(paths)==1 else None,outcome=out)
                proofs.append(item)
                for sid in ids:history[sid].append(item)
            names={t['name']for t in settings.read(run/after['reference'])['topics']}
            inherited=src.get('imported_correction_attempts',{});imported_budget={};transitions=[];violations=[]
            with dest.db:
                for r in src.all_sources():
                    sid=r['id'];events=history[sid]
                    corrections=inherited.get(str(sid),0)+sum(e['phase']=='correction'and not e['safe_unsent']and not e['rate_limited']for e in events)
                    if corrections>dest.maximum:raise ValueError('Historical correction budget exceeded; explicit overspend audit required')
                    if corrections:imported_budget[str(sid)]=corrections
                    blocked=[]
                    for i,e in enumerate(events):
                        hold=e['outcome'].get('held',{}).get(str(sid))
                        if hold and (hold['scope']!='backend_stop'or not e['safe_unsent']):
                            blocked.append(dict(token=e['token'],scope=hold['scope'],reason=e['reason']))
                            if i+1<len(events):violations.append(dict(source_id=sid,held_token=e['token'],later_tokens=[x['token']for x in events[i+1:]]))
                    provenance=dict(parent_run=str(parent),parent_status=r['status'],parent_provenance=json.loads(r['provenance'])if r['provenance']else None)
                    scope,error=r['scope'],r['error'];status=r['status']
                    if status=='accepted':
                        judgment=json.loads(r['judgment'])
                        good,errors,extra=contract.partition({'results':[judgment]},[dict(source_id=str(sid),text=r['text'])],names)
                        if errors or extra or len(good)!=1 or good[0]['judgment']!=judgment:raise ValueError('Invalid imported judgment')
                        provenance.update(phase='imported_accepted',available_at_utc=(provenance['parent_provenance']or{}).get('available_at_utc'))
                        dest.db.execute("UPDATE sources SET status='accepted',initial_done=1,judgment=?,provenance=?,corrections=?WHERE id=?",
                            (r['judgment'],json.dumps(provenance),corrections,sid));target='accepted'
                    else:
                        if status=='running':raise ValueError('Parent has an active source')
                        if blocked or status=='held'and scope in('uncertain_delivery','request_rejected'):
                            target='held';scope='request_rejected'if scope=='request_rejected'or any(x['scope']=='request_rejected'for x in blocked)else'uncertain_delivery'
                            error='Historical delivery/rejection hold retained; no replay authorized by older proof'
                        elif status=='held':
                            latest=events[-1]if events else None
                            if scope=='backend_stop'and latest and latest['safe_unsent']:
                                target='technical'if latest['phase']=='correction'else'untouched';scope=None
                                error='Latest owning request positively proven unsent'
                            else:target='held';scope='uncertain_delivery';error='No current owning no-delivery proof'
                        elif status in('untouched','technical','exhausted'):target=status
                        else:raise ValueError('Unknown parent status')
                        if target=='technical'and corrections>=dest.maximum:target='exhausted'
                        dest.db.execute('UPDATE sources SET status=?,initial_done=?,corrections=?,last_pass=0,error=?,scope=?,provenance=?WHERE id=?',
                            (target,int(target!='untouched'),corrections,error,scope,json.dumps(provenance),sid))
                    transitions.append(dict(source_id=sid,parent_status=status,parent_counter=r['corrections'],
                        actual_consumed_corrections=corrections,target=target,scope=scope,blocked_history=blocked))
                dest.set('imported_correction_attempts',imported_budget)
                dest.set('imported_accepted',sum(t['target']=='accepted'for t in transitions))
                dest.set('imported_safe_transport_sources',sum(t['parent_status']=='held'and t['target']in('untouched','technical')for t in transitions))
                dest.set('continuation_parent',str(parent))
                # These are new continuation round labels; consumed attempts are never reset.
                dest.set('correction_pass',1)
                from .seed_validation_v1 import binding as seed_binding,inspect as inspect_seed
                receipt=src.get('validated_seed')
                if not receipt:
                    for request in src.requests():
                        receipt=inspect_seed(parent,before,request)
                        if receipt:break
                if receipt and receipt['binding']==seed_binding(run,after):dest.set('validated_seed',receipt)
                for k in ['capacity_learning','capacity_retry_until','capacity_episode_started','recovery_last_progress_at','recovery_next_attempt_at']:
                    value=src.get(k)
                    if value is not None:dest.set(k,value)
            result=dict(version=VERSION,at_utc=now(),parent=str(parent),parent_files=hashes,
                parent_audit=settings.read(parent/'FINAL_AUDIT.json')if(parent/'FINAL_AUDIT.json').exists()else None,
                counts=dest.counts(),proofs=proofs,transitions=transitions,historical_unproven_replays=violations,
                new_model_calls=0,progress_timer='Preserved parent native-progress deadline; no timer or delivery budget reset',changed_parameters={k:{'before':before['effective_settings'][k],'after':after['effective_settings'].get(k)}for k in changed})
            save(run/'inputs/continuation_migration.json',result)
            shutil.copyfile(__file__,run/'inputs/frozen_continuation.py')
            after['continuation_parent']=str(parent);after['historical_audit_disclosed']=True
            for name in ['continuation_migration.json','frozen_continuation.py']:
                after['frozen_files']['inputs/'+name]=sha(run/'inputs'/name)
            save(run/'protocol.json',after);(run/'protocol.sha256').write_text(sha(run/'protocol.json'))
            summary=report(run,dest,'prepared_continuation')
            if not all(summary['audit'].values()):raise ValueError('Imported continuation audit failed')
        finally:src.close();dest.close()
        if not all(sha(parent/name)==h for name,h in hashes.items()):raise ValueError('Parent changed during migration')
    # Preserve pending task eligibility and network-cycle counters across this handoff.
    src,dest=State(parent,readonly=True),State(run)
    try:
        with dest.db:
            for row in src.db.execute("SELECT key,value FROM meta WHERE key LIKE 'rate_rejections:%'"):dest.set(row['key'],json.loads(row['value']))
        exists=src.db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='workflow_tasks'").fetchone()
        if exists:
            pending=[dict(r)for r in src.db.execute('SELECT *FROM workflow_tasks ORDER BY rowid')]
            if any(t['status']in('executing','local_recovery')for t in pending):raise ValueError('Parent workflow has not drained')
            with dest.db:
                dest.db.execute(exists[0])
                for t in pending:
                    if t['status']not in('done','held'):t.update(status='ready',scheduler_id=None,request_token=None)
                    keys=list(t)
                    dest.db.execute('INSERT INTO workflow_tasks('+','.join(keys)+')VALUES('+','.join('?'for _ in keys)+')',[t[k]for k in keys])
                dest.set('workflow_tasks_initialized',True)
                dest.set('correction_pass',src.get('correction_pass',1))
                for row in src.db.execute("SELECT key,value FROM meta WHERE key LIKE 'rate_rejections:%'"):dest.set(row['key'],json.loads(row['value']))
                for row in src.all_sources():dest.db.execute('UPDATE sources SET last_pass=?WHERE id=?',(row['last_pass'],row['id']))
            proof=dict(version=VERSION,at_utc=now(),tasks=pending,correction_pass=src.get('correction_pass',1),native_progress_deadline_preserved=True)
            save(run/'inputs/task_continuation.json',proof)
            protocol=job.frozen_protocol(run);protocol['frozen_files']['inputs/task_continuation.json']=sha(run/'inputs/task_continuation.json')
            save(run/'protocol.json',protocol);(run/'protocol.sha256').write_text(sha(run/'protocol.json'))
    finally:src.close();dest.close()
    job.frozen_protocol(run)
    return result

