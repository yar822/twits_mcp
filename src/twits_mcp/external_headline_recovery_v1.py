"""Opt-in, zero-inference recovery revisions for frozen headline jobs.

Original checkpoints and exports are forensic evidence, never repair targets.
Only a sealed receipt makes an additional output revision effective.
"""
from contextlib import contextmanager, ExitStack
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sqlite3

from . import external_jobs as jobs

VERSION = 'external-headline-recovery-v1'
REPAIR_PATH = None
CORRECTION_PREFIX = ('The prior completed outputs for these sources failed technical validation. '
    'Judge each source independently using the system instructions and exact numeric IDs. '
    'Return the agreed results JSON. Do not borrow facts from neighboring sources.\n\n')


def rows(path):
    return [json.loads(line) for line in Path(path).read_bytes().splitlines() if line.strip()]


def local(root, name):
    path = (root / name.replace('\\', '/')).resolve()
    if not path.is_relative_to(root.resolve()):raise ValueError('Recovery path escapes its run')
    return path


@contextmanager
def lock_file(path, create):
    """Probe/acquire existing OS locks without rewriting their contents."""
    if not path.exists() and not create:
        yield; return
    if create:path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b' if create else 'r+b') as handle:
        if create and not path.stat().st_size:handle.write(b'0');handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:raise ValueError('Headline job has a conflicting live owner') from exc
        yield


@contextmanager
def owners(entry, run, *, create=False):
    with ExitStack() as stack:
        for path in (entry/'.external-owner.lock', run/'processing_owner/.runner.lock', run/'.runner.lock'):
            stack.enter_context(lock_file(path, create))
        yield


def checkpoint(run):
    with sqlite3.connect((run/'checkpoint.sqlite3').as_uri()+'?mode=ro', uri=True) as db:
        db.row_factory=sqlite3.Row;db.execute('BEGIN')
        return dict(sources=[dict(r) for r in db.execute('SELECT * FROM sources ORDER BY ordinal')],
                    requests=[dict(r) for r in db.execute('SELECT * FROM requests ORDER BY created,token')],
                    meta={r[0]:json.loads(r[1]) for r in db.execute('SELECT key,value FROM meta ORDER BY key')},
                    tasks=[dict(r) for r in db.execute('SELECT * FROM workflow_tasks ORDER BY id')]
                          if db.execute("SELECT 1 FROM sqlite_master WHERE name='workflow_tasks'").fetchone() else [])


def checked_json(path, evidence):
    evidence[str(path.resolve())]=jobs.sha(path)
    return jobs.read(path)


def sealed(record, key):
    if record.get(key)!=jobs.identity({k:v for k,v in record.items() if k!=key}):raise ValueError('Headline recovery seal mismatch: '+key)
    return record


def tools_for(run, protocol):
    """Use exact frozen validator bytes; require its loaded pure dependencies."""
    repair=repair_module()
    files=('worldview_judge/light_contract_v27.py','worldview_judge/light_output_recovery_v1.py',
           'worldview_judge/unattended_recovery_v1.py','worldview_create/digest_filter_v3.py',
           'worldview_create/digest_filter.py')
    frozen={k.replace('\\','/'):v for k,v in protocol['frozen_files'].items()}
    dependencies={}
    for relative in files:
        spec=importlib.util.find_spec(relative[:-3].replace('/','.'))
        source=Path(spec.origin)
        if jobs.sha(source)!=frozen['runtime/'+relative]:raise ValueError('Unsupported changed frozen recovery dependency: '+relative)
        dependencies[relative]=jobs.sha(source)
    module_name=protocol['validator_module']
    if module_name!='worldview_judge.light_contract_v291':raise ValueError('Unsupported frozen headline contract')
    relative=module_name.replace('.','/')+'.py';path=local(run,'runtime/'+relative)
    if jobs.sha(path)!=frozen['runtime/'+relative]:raise ValueError('Frozen validator mismatch')
    spec=importlib.util.spec_from_file_location('worldview_judge._headline_contract_'+jobs.sha(path),path)
    contract=importlib.util.module_from_spec(spec)
    # Compile directly: no __pycache__ writes in the frozen runtime.
    exec(compile(path.read_bytes(),str(path),'exec'),contract.__dict__)
    if contract.VERSION!=protocol['validator_version']:raise ValueError('Frozen validator version mismatch')
    dependencies[relative]=jobs.sha(path)
    dependencies['worldview_judge/topic_recovery_v1.py']=jobs.sha(repair.__file__)
    return repair,contract,dependencies


def repair_module():
    if REPAIR_PATH is None:
        from worldview_judge import topic_recovery_v1
        return topic_recovery_v1
    spec=importlib.util.spec_from_file_location('worldview_judge._frozen_topic_repair',REPAIR_PATH)
    module=importlib.util.module_from_spec(spec)
    exec(compile(Path(REPAIR_PATH).read_bytes(),str(REPAIR_PATH),'exec'),module.__dict__)
    return module


def request_evidence(run, protocol, owner, source_map, evidence):
    token=jobs.token(owner['token']);rid=owner['request_id']
    if not isinstance(rid,str) or len(rid)!=64 or any(c not in '0123456789abcdef' for c in rid):raise ValueError('Invalid owning request identity')
    folder=run/'requests'/token/'execution/requests'/rid
    request=checked_json(folder/'request.json',evidence);record=sealed(checked_json(folder/'result.json',evidence),'record_hash')
    spec=request['request'];api=record['attempt'];body=spec['body'];config=spec['config'];effective=protocol['effective_settings']
    if (jobs.identity(spec)!=rid or request['request_id']!=rid or record['request_id']!=rid or record['request']!=spec
            or spec['executor_version']!='shared-llm-execution/v5-codex-judge'
            or spec['provenance']!=dict(protocol_sha256=jobs.sha(run/'protocol.json'),request_token=token,phase=owner['phase'])
            or api!=checked_json(folder/'attempt.json',evidence)):
        raise ValueError('Owning request/result/transport binding mismatch')
    for key in ('backend','model','provider_slug','provider_response_name','timeout_seconds','max_output_tokens'):
        if config[key]!=effective[key]:raise ValueError('Saved response model/configuration mismatch')
    if config['reasoning_effort']!=effective['reasoning']:raise ValueError('Saved response reasoning mismatch')
    ids=json.loads(owner['sources'])
    if len(set(ids))!=len(ids) or any(sid not in source_map for sid in ids):raise ValueError('Owning request source mismatch')
    weeks={protocol['weekly_context']['source_weeks'][str(sid)] for sid in ids}
    if len(weeks)!=1:raise ValueError('Owning request mixes frozen prefixes')
    prefix=local(run,protocol['weekly_context']['weeks'][next(iter(weeks))]['prefix'])
    payload=dict(sources=[dict(source_id=sid,text=source_map[sid]['text']) for sid in ids])
    user=(CORRECTION_PREFIX if owner['phase']=='correction' else '')+json.dumps(payload,ensure_ascii=False,separators=(',',':'))
    expected=dict(model=effective['model'],messages=[dict(role='system',content=prefix.read_text(encoding='utf8')),dict(role='user',content=user)],
                  max_tokens=effective['max_output_tokens'],thinking=dict(type='enabled'),reasoning_effort=effective['reasoning'])
    if body!=expected or api.get('body')!=body or api.get('task_hash')!=rid:raise ValueError('Saved request/prompt/source binding mismatch')
    from llm_backend.adapters.python_api_relay_v1 import wire_body
    if checked_json(folder/'attempt/outbound_body.json',evidence)!=wire_body(body):raise ValueError('Saved outbound request mismatch')
    metadata=checked_json(folder/'attempt/response_metadata.json',evidence)
    audit_path=folder/'attempt/audit.jsonl';evidence[str(audit_path.resolve())]=jobs.sha(audit_path);audit=rows(audit_path)
    outcome=checked_json(run/'requests'/token/'outcome.json',evidence)
    if json.loads(owner['outcome'])!=outcome or outcome['request_id']!=rid:raise ValueError('Checkpoint/owning outcome mismatch')
    at=record['available_at_utc'];jobs.utc(at)
    complete=(record['status']=='completed' and api.get('http_status')==200 and api.get('delivery_status')=='http_response_received'
              and not api.get('timed_out') and not api.get('fatal_backend') and not api.get('error')
              and metadata.get('stop_reason')=='end_turn' and outcome.get('native_completion') is True
              and not outcome.get('backend_stop') and not outcome['held'] and outcome['available_at_utc']==at
              and api.get('available_at_utc')==at and any(e.get('event')=='model_response' and e.get('status')==200 for e in audit)
              and any(e.get('event')=='response_finished' for e in audit))
    raw_path=folder/'attempt/response_text.txt';evidence[str(raw_path.resolve())]=jobs.sha(raw_path)
    raw=raw_path.read_text(encoding='utf8')
    from worldview_judge.light_output_recovery_v1 import decode
    parsed,proof=decode(raw)
    if parsed!=api.get('raw') or proof['original_response_sha256']!=jobs.sha(raw_path):raise ValueError('Saved raw response/seal mismatch')
    if outcome.get('recovery',{}).get('original_response_sha256')!=jobs.sha(raw_path):raise ValueError('Owning response hash mismatch')
    return dict(complete=complete,raw=raw,outcome=outcome,source_ids=ids,request_id=rid,token=token,
                available_at_utc=at,response_sha256=jobs.sha(raw_path),response_path=str(raw_path))


def _build(request_id, registry, project):
    entry,request,receipt,run,resolved=jobs.load_job(request_id,registry,project)
    if request['workflow']!='worldview_judging' or receipt['state']!='prepared':raise ValueError('Prepared headline job required')
    protocol=jobs.read(run/'protocol.json');effective=protocol['effective_settings']
    if (protocol['version']!='light-unattended-runner-v2.18-reference-background' or protocol.get('sonnet_backup')
            or (effective['backend'],effective['model'],effective['reasoning'],protocol['api_transport'])!=('zcode_cli','GLM-5.3','low','python_api')):
        raise ValueError('Unsupported headline recovery runner/model/backup/transport')
    data=checkpoint(run);source_map={r['id']:r for r in data['sources']};inventory=rows(run/'inputs/sources.jsonl')
    if (len(source_map)!=len(inventory) or len(inventory)!=protocol['total_sources']
            or [(r['id'],r['text'],json.loads(r['metadata'])) for r in data['sources']]!=[(r['source_id'],r['text'],r['metadata']) for r in inventory]):
        raise ValueError('Frozen headline cohort/source mismatch')
    evidence={}
    for name in ('protocol.json','protocol.sha256','summary.json','FINAL_AUDIT.json','inputs/sources.jsonl','judgments.jsonl','judgment_provenance.jsonl','pending.jsonl'):
        evidence[str((run/name).resolve())]=jobs.sha(run/name)
    audit=jobs.read(run/'FINAL_AUDIT.json')
    if audit['status']!='passed' or not audit['checks'] or not all(audit['checks'].values()):raise ValueError('Parent final integrity audit must pass')
    accepted=[r for r in data['sources'] if r['status']=='accepted'];pending=[r for r in data['sources'] if r['status']!='accepted']
    judgments=[json.loads(r['judgment']) for r in accepted]
    provenance=[dict(source_id=r['id'],**json.loads(r['provenance'])) for r in accepted]
    if judgments!=rows(run/'judgments.jsonl') or provenance!=rows(run/'judgment_provenance.jsonl'):raise ValueError('Accepted original exports/checkpoint mismatch')
    summary=jobs.read(run/'summary.json')
    if summary['accepted']!=len(accepted) or summary['pending']!=len(pending):raise ValueError('Original summary accounting mismatch')
    repair,contract,dependencies=tools_for(run,protocol)
    reference=checked_json(local(run,protocol['reference']),evidence)
    names=[t['name'] for t in reference['topics']]
    good,errors,extras=contract.partition(dict(results=judgments),[dict(source_id='message:'+str(r['id']),text=r['text']) for r in accepted],names)
    if errors or extras or [r['judgment'] for r in good]!=judgments:raise ValueError('Accepted originals fail frozen contract')
    requests=data['requests'];submitted=[r for r in requests if r['status']!='not_submitted' and r['token'] not in data['meta'].get('transport_released_requests',[])
        and not(r['outcome'] and json.loads(r['outcome']).get('rate_limited'))]
    protected=any(data['meta'].get(k) for k in ('backend_fatal','backend_stop','fatal_backend','protected_stop')) or any(
        r['outcome'] and json.loads(r['outcome']).get('backend_stop') for r in requests)
    running=any(r['status']=='running' for r in requests) or any(r['status']=='running' for r in data['sources']) or any(r['status']=='running' for r in data['tasks'])
    candidates=[];blockers=[];recovered={}
    for row in pending:
        sid=row['id'];owned=[r for r in submitted if sid in json.loads(r['sources'])]
        consumed=sum(r['phase']=='correction' for r in owned)+data['meta'].get('imported_correction_attempts',{}).get(str(sid),0)
        if consumed!=row['corrections'] or consumed>effective['max_correction_rounds']:raise ValueError('Original correction attempt accounting mismatch')
        reason=('protected_stop' if protected else 'active_request' if running else 'held_or_unsupported_error'
                if row['status'] not in ('technical','exhausted') or row['error']!='Invalid topic names' or row['scope'] else None)
        if reason or not owned or owned[-1]['status']!='done':
            blockers.append(dict(source_id=sid,reason=reason or 'latest_owning_attempt_not_completed'));continue
        owner=owned[-1];proof=request_evidence(run,protocol,owner,source_map,evidence)
        if not proof['complete']:
            blockers.append(dict(source_id=sid,reason='owning_delivery_not_proven_complete'));continue
        if proof['outcome']['errors'].get(str(sid))!='Invalid topic names':raise ValueError('Latest owning error mismatch')
        batch=[dict(source_id=n,text=source_map[n]['text']) for n in proof['source_ids']]
        result=repair.recover(proof['raw'],batch,reference,contract)
        edits=[e for e in result['recovery']['edits'] if e['source_id']==sid]
        fixed=[r for r in result['valid'] if r['judgment']['source_id']==sid]
        if not edits or len(fixed)!=1 or result['extras']:
            blockers.append(dict(source_id=sid,reason='no_fully_valid_local_repair'));continue
        judgment=fixed[0]['judgment']
        recovered[sid]=dict(judgment=judgment,provenance=dict(source_id=sid,request_token=proof['token'],request_id=proof['request_id'],
            model_response_available_at_utc=proof['available_at_utc'],phase='local_topic_recovery',original_corrections=consumed,
            response_sha256=proof['response_sha256'],reference_sha256=jobs.sha(local(run,protocol['reference'])),validator_version=contract.VERSION,
            model={k:effective[k] for k in ('backend','model','reasoning')},workflow_version=protocol['workflow_version'],
            runner_version=protocol['version'],parent_protocol_sha256=jobs.sha(run/'protocol.json'),worldview_sha256=protocol['worldview_sha256']))
        candidates.append(dict(source_id=sid,source_text_sha256=hashlib.sha256(row['text'].encode()).hexdigest(),
            owning_request_token=proof['token'],owning_request_id=proof['request_id'],response_sha256=proof['response_sha256'],
            response_available_at_utc=proof['available_at_utc'],corrections_consumed=consumed,
            corrections_remaining=max(0,effective['max_correction_rounds']-consumed),edits=edits,judgment_sha256=jobs.identity(judgment)))
    # All request rows/metadata and the complete accepted cohort participate in CAS.
    result=dict(recovery_version=VERSION,request_id=request_id,request_sha256=receipt['request_sha256'],run=str(run),
        parent_protocol_sha256=jobs.sha(run/'protocol.json'),validator_sha256=dependencies[protocol['validator_module'].replace('.','/')+'.py'],
        reference_sha256=jobs.sha(local(run,protocol['reference'])),checkpoint_sha256=jobs.identity(data),
        accepted_cohort_sha256=jobs.identity(accepted),source_inventory_sha256=jobs.sha(run/'inputs/sources.jsonl'),
        workflow_version=protocol['workflow_version'],runner_version=protocol['version'],validator_version=protocol['validator_version'],
        model={k:effective[k] for k in ('backend','model','reasoning')},worldview_sha256=protocol['worldview_sha256'],
        scope={k:protocol[k] for k in ('start_utc','end_exclusive_utc','cutoff_exclusive_utc')},
        original_counts=dict(total=len(inventory),accepted=len(accepted),unresolved=len(pending)),candidates=candidates,blockers=blockers,
        completion_ready=len(recovered)==len(pending) and bool(recovered),new_model_calls=0,
        adapter_sha256=jobs.sha(__file__),repair_sha256=dependencies['worldview_judge/topic_recovery_v1.py'],
        dependency_sha256=dependencies,evidence_sha256=evidence,
        next_allowed_action='headline-recovery-apply' if candidates else 'none',
        _original=data,_recovered={str(k):v for k,v in recovered.items()})
    # Exclude effective revisions: applying cannot silently authorize another repair.
    result['plan_sha256']=jobs.identity(result)
    return entry,run,result


def public(plan):return {k:v for k,v in plan.items() if not k.startswith('_')}


def plan(request_id, *, registry=jobs.REGISTRY, project=jobs.PROJECT):
    entry=jobs.folder(request_id,registry);run=entry/'run'
    with owners(entry,run):
        _,_,result=_build(request_id,registry,project)
        for path,h in result['evidence_sha256'].items():
            if jobs.sha(path)!=h:raise ValueError('Headline evidence changed during planning')
        if jobs.identity(checkpoint(run))!=result['checkpoint_sha256']:raise ValueError('Headline checkpoint changed during planning')
        response=public(result);committed=effective(run)
        if committed:
            response['next_allowed_action']='none'
            response['committed_revision']={k:committed[k] for k in ('action_id','receipt_sha256','available_at_utc','computation_complete','effective_counts')}
        return jobs.envelope('headline_recovery_plan',response)


def _write_once(path, value):
    if path.exists():
        if jobs.read(path)!=value:raise ValueError('Immutable headline recovery artifact conflict: '+path.name)
    else:jobs.write(path,value)


def _write_rows_once(path, values):
    payload=b''.join((json.dumps(r,ensure_ascii=False)+'\n').encode() for r in values)
    if path.exists():
        if path.read_bytes()!=payload:raise ValueError('Immutable recovery rows conflict')
    else:jobs.settings.atomic_write(path,payload)


def apply(request_id, action, *, registry=jobs.REGISTRY, project=jobs.PROJECT, after=None):
    jobs.exact(action,('schema_version','recovery_version','action_id','request_sha256','plan_sha256','authorization'))
    if action['schema_version']!=jobs.VERSION or action['recovery_version']!=VERSION:raise ValueError('Unsupported headline recovery action')
    jobs.token(action['action_id']);auth=action['authorization'];jobs.exact(auth,('inference','authorized_by','authorized_at_utc'))
    if auth['inference'] is not False or not isinstance(auth['authorized_by'],str) or not auth['authorized_by'].strip():raise ValueError('Explicit local-only authorization required')
    jobs.utc(auth['authorized_at_utc']);entry=jobs.folder(request_id,registry);run=entry/'run'
    root=run/VERSION;target=root/jobs.identity(action['action_id'])
    # Resume the same copied adapter/repair after a checkout upgrade. Validate
    # the immutable intent and code before executing anything from the action.
    if (target/'intent.json').exists() and not (target/'receipt.json').exists():
        if jobs.read(target/'intent.json')!=action:raise ValueError('Headline recovery action identity conflict')
        frozen=jobs.read(target/'plan.json')
        if frozen['plan_sha256']!=action['plan_sha256'] or jobs.identity({k:v for k,v in frozen.items() if k!='plan_sha256'})!=action['plan_sha256']:
            raise ValueError('Frozen headline recovery plan seal mismatch')
        if jobs.sha(target/'adapter.py')!=frozen['adapter_sha256'] or jobs.sha(target/'repair.py')!=frozen['repair_sha256']:
            raise ValueError('Copied headline recovery code changed')
        if jobs.sha(__file__)!=frozen['adapter_sha256'] or jobs.sha(repair_module().__file__)!=frozen['repair_sha256']:
            spec=importlib.util.spec_from_file_location('twits_mcp._frozen_headline_adapter',target/'adapter.py')
            module=importlib.util.module_from_spec(spec)
            exec(compile((target/'adapter.py').read_bytes(),str(target/'adapter.py'),'exec'),module.__dict__)
            module.REPAIR_PATH=target/'repair.py'
            return module.apply(request_id,action,registry=registry,project=project,after=after)
    with owners(entry,run,create=True):
        if (target/'intent.json').exists():
            if jobs.read(target/'intent.json')!=action:raise ValueError('Headline recovery action identity conflict')
            if (target/'receipt.json').exists():
                receipt=verify_revision(run,target)
                jobs.load_job(request_id,registry,project)
                return jobs.envelope('headline_recovery_action',receipt)
        # A committed revision cannot be replayed under a different identity.
        if any(p!=target/'receipt.json' for p in root.glob('*/receipt.json')):raise ValueError('Headline recovery already committed; use its existing receipt')
        _,_,current=_build(request_id,registry,project)
        if current['plan_sha256']!=action['plan_sha256'] or current['request_sha256']!=action['request_sha256']:raise ValueError('Headline recovery plan/request mismatch')
        if not current['candidates']:raise ValueError('No eligible local headline repairs')
        target.mkdir(parents=True,exist_ok=True)
        repair=repair_module()
        for source,name,h in ((Path(__file__),'adapter.py',current['adapter_sha256']),(Path(repair.__file__),'repair.py',current['repair_sha256'])):
            if (target/name).exists():
                if jobs.sha(target/name)!=h:raise ValueError('Copied headline recovery code changed')
            else:shutil.copyfile(source,target/name)
        _write_once(target/'plan.json',current)
        _write_once(target/'intent.json',action)
        if after:after('intent')
        # Immutable commit clock survives interruptions; never reuse old response time.
        _write_once(target/'commit_clock.json',jobs.read(target/'commit_clock.json') if (target/'commit_clock.json').exists() else dict(available_at_utc=jobs.settings.now()))
        at=jobs.read(target/'commit_clock.json')['available_at_utc']
        original=current['_original'];recovered={int(k):v for k,v in current['_recovered'].items()}
        judgments=[];provenance=[];unresolved=[]
        for row in original['sources']:
            sid=row['id']
            if row['status']=='accepted':judgments.append(json.loads(row['judgment']));provenance.append(dict(source_id=sid,**json.loads(row['provenance'])))
            elif sid in recovered:
                judgments.append(recovered[sid]['judgment']);provenance.append(dict(recovered[sid]['provenance'],available_at_utc=at,
                    recovery=dict(version=VERSION,action_id=action['action_id'],plan_sha256=action['plan_sha256'],accepted_at_utc=at)))
            else:unresolved.append(dict(source_id=sid,status=row['status'],scope=row['scope'],error=row['error'],corrections=row['corrections']))
        protocol=jobs.read(run/'protocol.json');_,contract,_=tools_for(run,protocol);reference=jobs.read(local(run,protocol['reference']))
        source_map={r['id']:r for r in original['sources']}
        good,errors,extras=contract.partition(dict(results=judgments),[dict(source_id='message:'+str(r['source_id']),text=source_map[r['source_id']]['text']) for r in judgments],[t['name'] for t in reference['topics']])
        original_good=[json.loads(r['judgment']) for r in original['sources'] if r['status']=='accepted']
        original_provenance=[dict(source_id=r['id'],**json.loads(r['provenance'])) for r in original['sources'] if r['status']=='accepted']
        old_ids={r['source_id'] for r in original_good}
        latest=checkpoint(run)
        checks=dict(frozen_contract=not errors and not extras and [r['judgment'] for r in good]==judgments,
            unique_ids=len({r['source_id'] for r in judgments})==len(judgments),full_accounting=len(judgments)+len(unresolved)==len(original['sources']),
            canonical_text=all(r['text']==source_map[r['source_id']]['text'] for r in judgments),
            accepted_originals_unchanged=[r for r in judgments if r['source_id'] in old_ids]==original_good,
            original_provenance_unchanged=[r for r in provenance if r['source_id'] in old_ids]==original_provenance,
            checkpoint_unchanged=jobs.identity(latest)==current['checkpoint_sha256'],
            zero_model_calls=True,correction_budgets_unchanged=[(r['id'],r['corrections'],r['last_pass']) for r in latest['sources']]==
                [(r['id'],r['corrections'],r['last_pass']) for r in original['sources']])
        if not all(checks.values()):raise ValueError('Headline merged output audit failed')
        if any(jobs.utc(at)<jobs.utc(p.get('available_at_utc',p.get('model_response_available_at_utc'))) for p in provenance):raise ValueError('Recovery availability precedes original evidence')
        for name,values in (('judgments.jsonl',judgments),('judgment_provenance.jsonl',provenance),('pending.jsonl',unresolved)):_write_rows_once(target/name,values)
        _write_once(target/'FINAL_AUDIT.json',dict(status='passed',at_utc=at,checks=checks,original_audit_sha256=jobs.sha(run/'FINAL_AUDIT.json')))
        _write_once(target/'summary.json',dict(recovery_version=VERSION,at_utc=at,total=len(original['sources']),accepted=len(judgments),pending=len(unresolved),
            status='completed' if not unresolved else 'completed_with_unresolved',new_model_calls=0,published=False,activated=False))
        if after:after('outputs')
        names=('adapter.py','repair.py','plan.json','intent.json','commit_clock.json','judgments.jsonl','judgment_provenance.jsonl','pending.jsonl','FINAL_AUDIT.json','summary.json')
        files={name:jobs.sha(target/name) for name in names}
        available=jobs.settings.now()
        if jobs.utc(available)<jobs.utc(at):raise ValueError('Recovery commit clock moved backwards')
        receipt=dict(recovery_version=VERSION,action_id=action['action_id'],action_sha256=jobs.identity(action),request_id=request_id,
            request_sha256=action['request_sha256'],plan_sha256=action['plan_sha256'],available_at_utc=available,new_model_calls=0,
            original_counts=current['original_counts'],effective_counts=dict(total=len(original['sources']),accepted=len(judgments),unresolved=len(unresolved)),
            recovered_source_ids=sorted(recovered),computation_complete=not unresolved,files=files,outputs=[jobs.artifact(target/name,kind,available) for name,kind in
                [('judgments.jsonl','accepted_judgments'),('judgment_provenance.jsonl','judgment_provenance')]] if not unresolved else [])
        receipt['receipt_sha256']=jobs.identity(receipt)
        _write_once(target/'receipt.json',receipt)
        if after:after('receipt')
        return jobs.envelope('headline_recovery_action',receipt)


def verify_revision(run,target):
    receipt=sealed(jobs.read(target/'receipt.json'),'receipt_sha256')
    if receipt['recovery_version']!=VERSION:raise ValueError('Unknown headline recovery receipt')
    required={'adapter.py','repair.py','plan.json','intent.json','commit_clock.json','judgments.jsonl','judgment_provenance.jsonl','pending.jsonl','FINAL_AUDIT.json','summary.json'}
    if set(receipt['files'])!=required:raise ValueError('Incomplete headline recovery receipt inventory')
    for name,h in receipt['files'].items():
        path=local(target,name)
        if jobs.sha(path)!=h:raise ValueError('Headline recovery revision hash mismatch')
    action=jobs.read(target/'intent.json');frozen=jobs.read(target/'plan.json')
    if (jobs.identity(action)!=receipt['action_sha256'] or action['plan_sha256']!=receipt['plan_sha256']
            or receipt['request_sha256']!=frozen['request_sha256'] or receipt['request_id']!=frozen['request_id']
            or jobs.identity({k:v for k,v in frozen.items() if k!='plan_sha256'})!=receipt['plan_sha256']
            or jobs.sha(target/'adapter.py')!=frozen['adapter_sha256'] or jobs.sha(target/'repair.py')!=frozen['repair_sha256']):
        raise ValueError('Headline revision plan/action/code binding mismatch')
    for path,h in frozen['evidence_sha256'].items():
        if jobs.sha(path)!=h:raise ValueError('Original headline recovery evidence changed')
    if jobs.identity(checkpoint(run))!=frozen['checkpoint_sha256']:raise ValueError('Original headline checkpoint changed')
    expected=[]
    for row in frozen['_original']['sources']:
        if row['status']=='accepted':expected.append(json.loads(row['judgment']))
        elif str(row['id']) in frozen['_recovered']:expected.append(frozen['_recovered'][str(row['id'])]['judgment'])
    if (rows(target/'judgments.jsonl')!=expected or receipt['effective_counts']!=dict(total=len(frozen['_original']['sources']),accepted=len(expected),unresolved=len(frozen['_original']['sources'])-len(expected))
            or receipt['computation_complete']!=(len(expected)==len(frozen['_original']['sources']))
            or receipt['recovered_source_ids']!=sorted(int(k) for k in frozen['_recovered'])):
        raise ValueError('Headline recovery merged cohort mismatch')
    audit=jobs.read(target/'FINAL_AUDIT.json')
    if audit['status']!='passed' or not audit['checks'] or not all(audit['checks'].values()):raise ValueError('Headline recovery final audit failed')
    if receipt['outputs']:
        for output in receipt['outputs']:
            if Path(output['path']).resolve().parent!=target.resolve() or jobs.sha(output['path'])!=output['sha256'] or output['available_at_utc']!=receipt['available_at_utc']:
                raise ValueError('Headline recovery output binding mismatch')
    return receipt


def effective(run):
    """Read only committed revisions. Uncommitted files never count as results."""
    paths=list((run/VERSION).glob('*/receipt.json'))
    if not paths:return None
    if len(paths)!=1:raise ValueError('Ambiguous committed headline recovery revisions')
    receipt=verify_revision(run,paths[0].parent)
    return {k:v for k,v in receipt.items() if k!='files'}
