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

VERSION='light-owned-recovery-continuation-v1.0'
PROJECT=Path(__file__).resolve().parents[1]


def sha(p):return settings.digest(Path(p).read_bytes())


def migrate(parent,run):
    from .unattended_v8 import report
    from . import light_contract_v29 as contract
    parent,run=Path(parent).resolve(),Path(run).resolve()
    with run_lock(parent),run_lock(run):
        before,after=job.frozen_protocol(parent),job.frozen_protocol(run)
        for k in ['asset','workflow_version','validator_version','validator_module','worldview_version',
                  'worldview_sha256','cutoff_exclusive_utc','worldview_available_at_utc','start_utc','end_exclusive_utc','total_sources']:
            if before[k]!=after[k]:raise ValueError('Changed semantic binding: '+k)
        if before['effective_settings']!=after['effective_settings']:raise ValueError('Changed frozen processing parameters')
        for k in ['reference','system_prefix']:
            if (parent/before[k]).read_bytes()!=(run/after[k]).read_bytes():raise ValueError('Changed '+k)
        if before['resource_hashes']['judge_validator']!=after['resource_hashes']['judge_validator']:raise ValueError('Changed validator')
        if (parent/'inputs/sources.jsonl').read_bytes()!=(run/'inputs/sources.jsonl').read_bytes():raise ValueError('Changed sources')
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
                for k in ['capacity_learning','capacity_retry_until','capacity_episode_started']:
                    value=src.get(k)
                    if value is not None:dest.set(k,value)
            result=dict(version=VERSION,at_utc=now(),parent=str(parent),parent_files=hashes,
                parent_audit=settings.read(parent/'FINAL_AUDIT.json')if(parent/'FINAL_AUDIT.json').exists()else None,
                counts=dest.counts(),proofs=proofs,transitions=transitions,historical_unproven_replays=violations,
                new_model_calls=0,progress_timer='New audited continuation allowance; old deadlines and failed audits remain immutable')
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
    job.frozen_protocol(run)
    return result


def prepare(parent,run):
    parent,run=Path(parent).resolve(),Path(run).resolve()
    if run.exists():raise ValueError('Existing continuation: inspect/resume, do not duplicate')
    before=job.frozen_protocol(parent);project=Path(before['project'])
    review=project/'research/reviews/gold/owned_transport_recovery_20261101_v1'/run.name;review.mkdir(parents=True,exist_ok=False)
    original=[json.loads(line)for line in(parent/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()]
    inputs=review/'sources.jsonl';inputs.write_text(''.join(json.dumps(dict(source_id=r['source_id'],text=r['text'],**r['metadata']),ensure_ascii=False)+'\n'for r in original),encoding='utf8')
    active=settings.load_active(project=project);candidate=deepcopy(active)
    frozen=settings.read(parent/'settings/active_workflows.json')
    keys=['judge_bundle','judge_workflow_bundle','gold_reviewed_worldview','gold_reviewed_reference','gold_reviewed_manifest','gold_judge_prepared_prefix']
    for key in keys:candidate['resources'][key]=deepcopy(frozen['resources'][key])
    asset=candidate['instruments']['gold']['workflows']['worldview_judging']['asset_settings']
    prior_asset=frozen['instruments']['gold']['workflows']['worldview_judging']['asset_settings']
    for key in ['prepared_prefix_worldview_sha256','prepared_prefix_cutoff_exclusive_utc','retrospective_authorization']:
        if key in prior_asset:asset[key]=prior_asset[key]
        else:asset.pop(key,None)
    settings.promote(candidate,instrument='gold',reason='Freeze audited request-owned recovery continuation preserving exact parent worldview and scope',expected_configuration_sha256=settings.configuration_digest(active),project=project)
    try:job.selected_runner('gold',project=project).prepare(run,'gold',inputs,before['start_utc'],before['end_exclusive_utc'],project=project)
    finally:
        current=settings.load_active(project=project);restored=deepcopy(current)
        if all(current['resources'][key]==candidate['resources'][key]for key in keys):
            for key in keys:restored['resources'][key]=active['resources'][key]
            dest_asset=restored['instruments']['gold']['workflows']['worldview_judging']['asset_settings']
            original_asset=active['instruments']['gold']['workflows']['worldview_judging']['asset_settings']
            for key in ['prepared_prefix_worldview_sha256','prepared_prefix_cutoff_exclusive_utc','retrospective_authorization']:
                if key in original_asset:dest_asset[key]=original_asset[key]
                else:dest_asset.pop(key,None)
            settings.promote(restored,instrument='gold',reason='Restore ordinary judging binding after audited continuation snapshot',expected_configuration_sha256=settings.configuration_digest(current),project=project)
    return migrate(parent,run)
