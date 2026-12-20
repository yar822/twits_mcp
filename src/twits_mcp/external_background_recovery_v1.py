"""Finite, append-only recovery of selected frozen Background jobs.

No delivery on reads. The worker runs this copied adapter with the parent's
sealed Python runtime. Transport and judgment validation belong to that runtime.
"""
from collections import Counter
from dataclasses import asdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from . import external_jobs as jobs
from . import workflow_settings as settings

VERSION = 'external-background-recovery-v1'


def rows(path):
    return [json.loads(line) for line in Path(path).read_bytes().splitlines() if line.strip()]


def seal(value, field):
    if value.get(field) != jobs.identity({k: v for k, v in value.items() if k != field}):
        raise ValueError('Recovery record seal mismatch: ' + field)
    return value


def checked(path, expected):
    if jobs.sha(path) != expected:
        raise ValueError('Recovery evidence hash mismatch: ' + str(path))


def record_view(folder, expected_ids, inputs, protocol, evidence):
    """Verify exact request and all connection evidence; timeout is not proof."""
    def get(path):
        evidence[str(path.resolve())] = jobs.sha(path)
        return jobs.read(path)
    request_path = folder / 'request.json'
    if not request_path.exists():
        return dict(classification='unknown_delivery', connections=0, valid=[])
    request = get(request_path); spec = request['request']; rid = request['request_id']
    if jobs.identity(spec) != rid or folder.name != rid or spec.get('executor_version') != 'shared-llm-execution/v2':
        raise ValueError('Execution request identity mismatch')
    from llm_backend.execution import ExecutionConfig, build_body
    from worldview_create.background_recovery_v1 import CORRECTION_INSTRUCTIONS, recover_completed
    from worldview_create import evidence_selection as selection
    config = ExecutionConfig(**jobs.read(inputs['run'] / 'selection/execution_config.json'))
    if spec['config'] != asdict(config):
        raise ValueError('Recovery model identity mismatch')
    batch = [inputs['sources'][sid] for sid in expected_ids]
    prompt = (inputs['run'] / 'selection/selection_prompt.txt').read_text(encoding='utf8')
    phase = spec['provenance'].get('original_phase', spec['provenance']['phase'])
    messages = [dict(role='system', content=prompt + (CORRECTION_INSTRUCTIONS if phase.endswith('correction') else '')),
                dict(role='user', content=settings.encoded(selection.headline_payload(batch)).decode())]
    if spec['body'] != build_body(config, messages):
        raise ValueError('Execution request/source/prompt binding mismatch')
    result_path = folder / 'result.json'
    if not result_path.exists():
        return dict(classification='unknown_delivery', connections=0, valid=[], request_id=rid)
    result = seal(get(result_path), 'record_hash')
    if result['request'] != spec or result['request_id'] != rid:
        raise ValueError('Execution result/request mismatch')
    api = result['attempt']; count = api.get('connection_attempts', 0)
    attempt_path = folder / 'attempt.json'
    if not attempt_path.exists() or get(attempt_path) != api:
        raise ValueError('Execution result/transport artifact mismatch')
    if type(count) is not int or count < 0:
        raise ValueError('Invalid connection count')
    if api.get('task_hash') not in (None,rid) or api.get('body',spec['body']) != spec['body']:
        raise ValueError('Transport request binding mismatch')
    base = dict(connections=count, request_id=rid, valid=[], available_at_utc=result['available_at_utc'])
    status, code = api.get('http_status'), api.get('code')
    if status in (401, 402, 403) or (status == 429 and str(code) != '1302'):
        return dict(base, classification='protected_stop')
    if status == 400:
        return dict(base, classification='request_rejected')
    text = folder / 'attempt/response_text.txt'
    if (status == 200 and api.get('delivery_status') == 'http_response_received'
            and not api.get('timed_out') and text.is_file()):
        evidence[str(text.resolve())] = jobs.sha(text)
        parsed = recover_completed(text.read_text(encoding='utf8'), batch)
        valid = [dict(row, execution_request_id=rid, selection_available_at_utc=result['available_at_utc'])
                 for row in parsed['valid']]
        return dict(base, classification='saved_response', valid=valid)
    # Validate each child, its complete audit, exact outbound body and empty
    # response artifacts. Missing, mixed or contradictory evidence stays held.
    safe = api.get('delivery_status') == 'not_sent' and api.get('retryable') is True and count > 0
    children = sorted((folder / 'attempt').glob('connection_*.json'))
    safe = safe and len(children) == count
    from llm_backend.adapters.python_api_relay_v1 import wire_body
    expected_wire = wire_body(spec['body'])
    all_events = []
    for index, child in enumerate(children, 1):
        part = get(child); root = child.with_suffix('')
        safe = safe and child.stem == f'connection_{index:02}' and part.get('task_hash') == rid
        safe = safe and part.get('body') == spec['body'] and part.get('delivery_status') == 'not_sent'
        safe = safe and part.get('connection_attempts') == 1 and part.get('http_status') is None
        safe = safe and part.get('retryable') is True and not part.get('fatal_backend')
        audit = root / 'audit.jsonl'
        if not audit.exists():
            safe = False; continue
        evidence[str(audit.resolve())] = jobs.sha(audit); events = rows(audit); all_events.extend(events)
        failures = [e for e in events if e.get('event') == 'transport_error']
        safe = safe and len(failures) == 1 and all(e.get('safePreSend') is True and e.get('phase') == 'connect' for e in failures)
        requests=[e for e in events if e.get('event')=='model_request']
        safe = safe and len(requests)==1 and all(e.get('model')==config.model and e.get('effort')==config.reasoning_effort for e in requests)
        safe = safe and not any(e.get('event') in ('model_response', 'response_headers', 'response_chunk') for e in events)
        outbound = root / 'outbound_body.json'
        safe = safe and outbound.exists()
        if outbound.exists() and get(outbound) != expected_wire:
            raise ValueError('Outbound request/source binding mismatch')
        for name in ('response_text.txt', 'response.sse'):
            path = root / name
            if path.exists():
                evidence[str(path.resolve())] = jobs.sha(path)
                safe = safe and not path.read_bytes().strip()
        metadata=root/'response_metadata.json'
        if metadata.exists():safe=safe and get(metadata) in (None,{})
    audit = folder / 'attempt/audit.jsonl'
    if not audit.exists():
        safe = False
    else:
        evidence[str(audit.resolve())] = jobs.sha(audit)
        safe = safe and rows(audit) == all_events
    if text.exists():
        evidence[str(text.resolve())] = jobs.sha(text)
        safe = safe and not text.read_bytes().strip()
    return dict(base, classification='proven_pre_send' if safe else 'unknown_delivery')


def _plan(request_id, *, registry=jobs.REGISTRY, project=jobs.PROJECT):
    entry, request, receipt, run, resolved = jobs.load_job(request_id, registry, project)
    if request['workflow'] != 'asset_background' or not receipt.get('effective_request_sha256'):
        raise ValueError('Recovery requires a selected frozen Background runner')
    protocol = jobs.read(run / 'protocol.json')
    if protocol['version'] != 'background-runner-v2.0-selected-frozen' or protocol['api_transport'] != 'python_api':
        raise ValueError('Unsupported Background recovery parent/transport')
    # Local validators must agree with the sealed runtime; worker always uses it.
    for relative in ('worldview_create/evidence_selection.py', 'worldview_create/background_recovery_v1.py',
                     'llm_backend/execution.py', 'llm_backend/adapters/python_api_relay_v1.py',
                     'worldview_judge/light_output_recovery_v1.py', 'worldview_judge/light_contract_v27.py',
                     'llm_backend/parsing.py'):
        checked(Path(project) / relative, protocol['frozen_files']['runtime/' + relative])
    evidence = {}
    def pin(path):
        evidence[str(path.resolve())] = jobs.sha(path)
    for name in ('protocol.json', 'summary.json', 'decisions.jsonl', 'pending.jsonl'):
        pin(run / name)
    summary = jobs.read(run / 'summary.json')
    for name, sha in summary['files'].items():checked(run / name, sha)
    sources = jobs.read(run / 'selection/inputs.json')['sources']; inventory = {r['source_id']: r for r in sources}
    accepted_rows, pending_rows = rows(run / 'decisions.jsonl'), rows(run / 'pending.jsonl')
    if len(inventory) != len(sources) or len(accepted_rows) != summary['accepted'] or len(pending_rows) != summary['pending']:
        raise ValueError('Original Background cohort/count mismatch')
    accepted = {r['source_id']: r for r in accepted_rows}; pending = {r['source_id']: r for r in pending_rows}
    if (len(accepted) != len(accepted_rows) or len(pending) != len(pending_rows) or accepted.keys() & pending.keys()
            or accepted.keys() | pending.keys() != inventory.keys() or summary['candidate_count'] != len(sources)):
        raise ValueError('Original Background partition mismatch')
    for row in accepted_rows + pending_rows:
        source = inventory[row['source_id']]
        if any(row[k] != source[k] for k in source) or hashlib.sha256(row['text'].encode()).hexdigest() != row['source_text_sha256']:
            raise ValueError('Original Background source/hash mismatch')
    tasks, correction_counts, protected, original_valid, latest = {}, Counter(), False, {}, {}
    paths = list((run / 'execution/attempts').glob('*.outcome.json'))
    paths.sort(key=lambda p: jobs.read(p.with_name(p.name.replace('.outcome.json','.intent.json'))).get('at_utc',''))
    for path in paths:
        pin(path); outcome = seal(jobs.read(path), 'outcome_sha256')
        intent_path = path.with_name(path.name.replace('.outcome.json', '.intent.json'))
        pin(intent_path); intent = jobs.read(intent_path)
        ids = outcome['source_ids']
        if ids != intent['source_ids'] or len(ids) != len(set(ids)) or any(sid not in inventory for sid in ids):
            raise ValueError('Original attempt/source mismatch')
        if intent.get('phase','').endswith('correction') and outcome.get('correction_submitted'):
            correction_counts.update(ids)
        protected = protected or bool(outcome.get('protected_stop'))
        for row in outcome['valid']:original_valid[row['source_id']] = row
        unresolved = [sid for sid in ids if sid in pending]
        if not unresolved:continue
        key = path.name.removesuffix('.outcome.json')
        latest.update({sid:key for sid in unresolved})
        rid = outcome.get('request_id')
        folder = run / 'execution/requests/requests' / str(rid)
        view = record_view(folder, ids, dict(run=run, sources=inventory), protocol, evidence)
        if rid and view.get('request_id') != rid:raise ValueError('Original outcome request mismatch')
        if rid:
            provenance = jobs.read(folder/'request.json')['request']['provenance']
            if provenance != dict(phase=intent['phase'],round=intent['round'],batch=int(key.rsplit('_',1)[1])):
                raise ValueError('Original intent/request phase mismatch')
        tasks[key] = dict(task_id=key, source_ids=unresolved, original_source_ids=ids,
            original_request_id=rid, latest_request_id=rid, classification=view['classification'],
            connections_consumed=view['connections'], valid=[r for r in view['valid'] if r['source_id'] in unresolved],
            request_folder=str(folder), original_phase=intent.get('phase',''),
            messages=jobs.read(folder / 'request.json')['request']['body']['messages'] if rid else None)
        protected = protected or view['classification'] == 'protected_stop'
    for key, task in tasks.items():
        task['source_ids'] = [sid for sid in task['source_ids'] if latest[sid]==key]
        task['valid'] = [r for r in task['valid'] if r['source_id'] in task['source_ids']]
    tasks = {key:t for key,t in tasks.items() if t['source_ids']}
    for sid, row in accepted.items():
        original = original_valid.get(sid)
        if not original or any(row.get(k) != v for k, v in original.items()):
            raise ValueError('Accepted original provenance mismatch')
    for sid, row in pending.items():
        if row.get('correction_attempts') != correction_counts[sid]:
            raise ValueError('Original correction budget mismatch')
    # Any original interrupted intent without an outcome blocks its own sources.
    for path in (run / 'execution/attempts').glob('*.intent.json'):
        if not path.with_name(path.name.replace('.intent.json', '.outcome.json')).exists():
            pin(path)
            for task in tasks.values():
                if set(jobs.read(path)['source_ids']) & set(task['source_ids']):task['classification'] = 'unknown_delivery'
    history = []; recovered = {}; output = None
    folders = [p for p in (entry / VERSION).glob('*') if p.is_dir() and (p/'intent.json').exists()]
    folders.sort(key=lambda p:len(jobs.read(p/'plan.json')['history']))
    for folder in folders:
        if not folder.is_dir() or not (folder / 'intent.json').exists():continue
        intent_path = folder / 'intent.json'; pin(intent_path); action = jobs.read(intent_path)
        frozen = jobs.read(folder / 'plan.json'); pin(folder / 'plan.json')
        if jobs.identity(frozen) != action['plan_sha256']:raise ValueError('Recovery plan binding changed')
        adapter_manifest=jobs.read(folder/'adapter_manifest.json')
        if adapter_manifest.get('adapter.py')!=frozen['adapter_sha256']:raise ValueError('Recovery adapter identity changed')
        for name, expected in adapter_manifest.items():checked(folder / name, expected)
        pin(folder/'adapter_manifest.json')
        if frozen['history'] != history:raise ValueError('Recovery lineage fork or ordering mismatch')
        history.append(dict(action_id=action['action_id'], action_sha256=jobs.identity(action), path=str(folder)))
        for task in frozen['tasks']:
            if task['next_action'] not in ('recover_saved_response', 'retry_proven_pre_send'):continue
            key = task['task_id']; target = tasks[key]
            result_path = folder / (key + '.result.json')
            if not result_path.exists():
                # A crash after execution may leave a fully saved response. It
                # can be adopted locally, never inferred from an absent receipt.
                matches=[]
                for request_path in (folder/'requests/requests').glob('*/request.json'):
                    provenance=jobs.read(request_path)['request']['provenance']
                    if provenance.get('task_id')==key and provenance.get('action_id')==action['action_id']:
                        matches.append(request_path.parent)
                if len(matches)>1:raise ValueError('Ambiguous interrupted recovery request')
                if matches:
                    view=record_view(matches[0],task['source_ids'],dict(run=run,sources=inventory),protocol,evidence)
                    target['connections_consumed']+=view['connections']
                    target['request_folder']=str(matches[0]); target['latest_request_id']=view.get('request_id')
                    target['classification']=view['classification']
                    target['valid']=[r for r in view['valid'] if r['source_id'] not in recovered]
                    if view['classification']=='saved_response':correction_counts.update(task['source_ids'])
                    protected=protected or view['classification']=='protected_stop'
                    continue
                target['classification'] = 'recovery_action_delivery_unknown'
                target['connections_reserved'] = target.get('connections_reserved', 0) + task['proposed_connection_allowance']
                continue
            pin(result_path); outcome = seal(jobs.read(result_path), 'outcome_sha256')
            if outcome['source_ids'] != task['source_ids']:raise ValueError('Recovery outcome source mismatch')
            if outcome.get('request_folder'):
                view = record_view(Path(outcome['request_folder']), task['source_ids'], dict(run=run,sources=inventory), protocol, evidence)
                target['connections_consumed'] += view['connections']
                target['classification'] = view['classification']; target['latest_request_id'] = view.get('request_id')
                if view['valid'] != outcome['valid']:raise ValueError('Recovery response/outcome mismatch')
                target['request_folder'] = outcome['request_folder']
            else:
                if outcome['valid'] != task['saved_valid']:raise ValueError('Local response recovery mismatch')
                target['classification'] = 'saved_response'
            if outcome.get('correction_submitted'):correction_counts.update(task['source_ids'])
            protected = protected or outcome.get('protected_stop', False) or target['classification'] == 'protected_stop'
            for row in outcome['valid']:
                sid = row['source_id']
                if sid in accepted or sid in recovered:raise ValueError('Recovery attempted accepted source twice')
                recovered[sid] = dict(inventory[sid], **row)
            target['source_ids'] = [sid for sid in target['source_ids'] if sid not in recovered]
            target['valid'] = []
        complete = folder / 'completion.json'
        if complete.exists():
            pin(complete); completion = seal(jobs.read(complete), 'completion_sha256')
            for path, expected in completion['files'].items():checked(Path(path), expected); pin(Path(path))
            output = completion['output']
    result_tasks = []
    covered = set()
    for task in tasks.values():
        ids = task['source_ids']; covered.update(ids)
        if not ids:continue
        classification = task['classification']; max_used = max(correction_counts[sid] for sid in ids)
        remaining = max(0, protocol['effective_settings']['max_connect_attempts'] - task['connections_consumed'])
        next_action = ('recover_saved_response' if classification == 'saved_response' and task['valid'] else
                       'retry_proven_pre_send' if classification == 'proven_pre_send' and not protected and max_used < protocol['max_corrections'] else 'held')
        result_tasks.append(dict(task_id=task['task_id'], source_ids=ids,
            source_hashes={sid: inventory[sid]['source_text_sha256'] for sid in ids},
            original_request_id=task['original_request_id'], latest_request_id=task['latest_request_id'],
            request_folder=task['request_folder'], original_phase=task['original_phase'], classification=classification, next_action=next_action,
            connections_consumed=task['connections_consumed'], connections_reserved=task.get('connections_reserved',0),
            connection_allowance_remaining=remaining, proposed_additional_connections=1 if next_action=='retry_proven_pre_send' and not remaining else 0,
            proposed_connection_allowance=1 if next_action=='retry_proven_pre_send' else 0,
            correction_attempts={sid:correction_counts[sid] for sid in ids},
            correction_allowance_remaining={sid:max(0,protocol['max_corrections']-correction_counts[sid]) for sid in ids},
            saved_valid=task['valid'], messages=task['messages']))
    unresolved = set(pending) - recovered.keys()
    blockers = [dict(source_id=sid, reason='no_verified_recovery_task') for sid in sorted(unresolved-covered)]
    blockers += [dict(task_id=t['task_id'], reason=t['classification'] if t['classification']!='proven_pre_send' else 'correction_budget_or_protected_stop')
                 for t in result_tasks if t['next_action']=='held']
    if protected:blockers.append(dict(reason='protected_stop_retained'))
    if output and unresolved:raise ValueError('Recovery completion has unresolved sources')
    if output:
        from worldview_create.background_inputs import read_snapshot
        path=Path(output['path']).resolve()
        descriptor, complete_summary, decisions=read_snapshot(dict(path=path.relative_to(Path(project).resolve()).as_posix(),sha256=output['sha256']),project=project)
        expected=[accepted.get(r['source_id'],recovered.get(r['source_id'])) for r in sources]
        if (decisions!=expected or descriptor['available_at_utc']!=output['available_at_utc']
                or complete_summary['available_at_utc']!=output['available_at_utc']
                or descriptor['lineage']['parent_protocol_sha256']!=jobs.sha(run/'protocol.json')
                or jobs.utc(output['available_at_utc'])<jobs.utc(summary['available_at_utc'])):
            raise ValueError('Recovery completed descriptor/cohort/availability mismatch')
    data = dict(recovery_version=VERSION, request_id=request_id, request_sha256=receipt['request_sha256'],
        parent_protocol_sha256=jobs.sha(run / 'protocol.json'), run=str(run),
        candidate_count=len(sources), original_accepted=len(accepted), recovered_accepted=len(recovered),
        unresolved=len(unresolved), protected_stop=protected, tasks=result_tasks, blockers=blockers,
        history=history, evidence_sha256=evidence, computation_complete=bool(output), output=output,
        completion_ready=not unresolved, next_allowed_action='recover' if any(t['next_action']!='held' for t in result_tasks) or not unresolved and not output else 'none',
        requires_additional_authorization=any(t['proposed_additional_connections'] for t in result_tasks),
        adapter_sha256=jobs.sha(__file__))
    # Internal rows are frozen into the action, not recomputed after dispatch.
    data['accepted_rows'] = [accepted.get(r['source_id'], recovered.get(r['source_id'])) for r in sources if r['source_id'] in accepted or r['source_id'] in recovered]
    data['plan_sha256'] = jobs.identity(data)
    return jobs.envelope('recovery_plan', data)


def public_plan(data):
    result={k:v for k,v in data.items() if k!='accepted_rows'}
    result['tasks']=[{**{k:v for k,v in t.items() if k not in ('messages','saved_valid')},
                      'recoverable_source_ids':[r['source_id'] for r in t['saved_valid']]}
                     for t in data['tasks']]
    return result


def plan(request_id, *, registry=jobs.REGISTRY, project=jobs.PROJECT):
    return jobs.envelope('recovery_plan',public_plan(_plan(request_id,registry=registry,project=project)['result']))


def recover(request_id, action, *, authorize_inference=False, registry=jobs.REGISTRY, project=jobs.PROJECT, worker=None):
    jobs.exact(action, ('schema_version','recovery_version','action_id','request_sha256','plan_sha256','additional_connections','authorization'))
    if action['schema_version'] != jobs.VERSION or action['recovery_version'] != VERSION:raise ValueError('Unsupported recovery contract')
    jobs.token(action['action_id']); auth = action['authorization']
    jobs.exact(auth, ('inference','authorized_by','authorized_at_utc'))
    if type(auth['inference']) is not bool or not isinstance(auth['authorized_by'],str) or not auth['authorized_by'].strip():raise ValueError('Explicit recovery authorization required')
    jobs.utc(auth['authorized_at_utc'])
    entry = jobs.folder(request_id,registry)
    with jobs.owner(entry / '.external-owner.lock'):
        root = entry / VERSION; target = root / jobs.identity(action['action_id'])
        if (target / 'intent.json').exists():
            if jobs.read(target / 'intent.json') != action:raise ValueError('Recovery action identity conflict')
            if (target / 'receipt.json').exists():return jobs.envelope('recovery_action', jobs.read(target / 'receipt.json'))
            raise ValueError('Recovery action delivery unknown; inspect source-bound plan, never redispatch')
        current = _plan(request_id, registry=registry, project=project)['result']
        expected = current['plan_sha256']
        if action['plan_sha256'] != expected or action['request_sha256'] != current['request_sha256']:raise ValueError('Recovery plan/request identity mismatch')
        selected = [t for t in current['tasks'] if t['next_action']!='held']
        if not selected and not (current['completion_ready'] and not current['output']):raise ValueError('No eligible recovery work')
        additions = {t['task_id']:t['proposed_additional_connections'] for t in selected if t['proposed_additional_connections']}
        if action['additional_connections'] != additions:raise ValueError('Explicit exact proposed additional allowance required')
        network = any(t['next_action']=='retry_proven_pre_send' for t in selected)
        if auth['inference'] != network or network and not authorize_inference:raise ValueError('Explicit --authorize-inference required for network recovery')
        target.mkdir(parents=True,exist_ok=False)
        frozen = {k:v for k,v in current.items() if k!='plan_sha256'}
        jobs.write(target / 'plan.json', frozen)
        shutil.copyfile(__file__, target / 'adapter.py')
        bootstrap = """import hashlib,json,sys,importlib.util
from pathlib import Path
root=Path(sys.argv[1]).resolve()
frozen=json.loads((root/'plan.json').read_bytes())
if hashlib.sha256((root/'adapter.py').read_bytes()).hexdigest()!=frozen['adapter_sha256']:raise ValueError('Recovery adapter identity changed')
for name,h in json.loads((root/'adapter_manifest.json').read_bytes()).items():
 if hashlib.sha256((root/name).read_bytes()).hexdigest()!=h:raise ValueError('Recovery adapter changed')
run=Path(json.loads((root/'plan.json').read_bytes())['run'])
sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
spec=importlib.util.spec_from_file_location('twits_mcp._background_recovery',root/'adapter.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
module.run_worker(root)
"""
        (target / 'bootstrap.py').write_text(bootstrap,encoding='utf8')
        jobs.write(target / 'adapter_manifest.json',{name:jobs.sha(target/name) for name in ('adapter.py','bootstrap.py','plan.json')})
        # Entire finite scope and allowance are durable before any worker exists.
        jobs.write(target / 'intent.json', action)
        if worker:
            worker(target)
            code=0
        else:
            from llm_backend.python_runtime import executable_for_run
            with (target/'stdout.log').open('wb') as stdout,(target/'stderr.log').open('wb') as stderr:
                code=subprocess.run([executable_for_run(Path(current['run'])),'-I',str(target/'bootstrap.py'),str(target)],
                    cwd=project,stdout=stdout,stderr=stderr,check=False).returncode
        response=dict(action_id=action['action_id'],recovery_version=VERSION,returncode=code,
            finished_at_utc=settings.now(),plan=plan(request_id,registry=registry,project=project)['result'])
        jobs.write(target/'receipt.json',response)
        return jobs.envelope('recovery_action',response)


def run_worker(root, *, execute_fn=None):
    """Called in the sealed parent's runtime, once per durable recovery action."""
    from llm_backend.execution import execute, ExecutionFailure
    from llm_backend.relay_stage_transport_v7 import ZCodeCLI
    from llm_backend.relay_backend_v5 import key_path
    from llm_backend.files import now
    from worldview_create import background_job, evidence_selection as selection
    from worldview_judge.unattended_state_v2 import run_lock
    root=Path(root); frozen=jobs.read(root/'plan.json'); action=jobs.read(root/'intent.json')
    if jobs.identity(frozen)!=action['plan_sha256']:raise ValueError('Recovery intent plan changed')
    for path,h in frozen['evidence_sha256'].items():checked(Path(path),h)
    run=Path(frozen['run']); protocol=background_job.verify(run)
    _,_,inputs,config=selection.verified(run/'selection'); sources={r['source_id']:r for r in inputs['sources']}
    with run_lock(run/'execution'):
        for path,h in frozen['evidence_sha256'].items():checked(Path(path),h)
        if (root/'worker_started.json').exists():raise ValueError('Recovery worker already started; no redispatch')
        jobs.write(root/'worker_started.json',dict(at_utc=now()))
        if action['authorization']['inference']:
            try:settings.mark_run_used(run,project=protocol['project'])
            except Exception as exc:jobs.write(root/'usage_tracking_warning.json',dict(error_type=type(exc).__name__))
        accepted={r['source_id']:r for r in frozen['accepted_rows']}; stopped=frozen['protected_stop']
        for task in frozen['tasks']:
            if task['next_action']=='held':continue
            if stopped and task['next_action']!='recover_saved_response':break
            path=root/(task['task_id']+'.result.json'); evidence={}; request_folder=None
            if task['next_action']=='recover_saved_response':
                valid=task['saved_valid']; submitted=False; protected=False
            else:
                ids=task['source_ids']; batch=[sources[sid] for sid in ids]
                messages=[task['messages'][0],dict(role='user',content=settings.encoded(selection.headline_payload(batch)).decode())]
                jobs.write(root/(task['task_id']+'.dispatch.json'),dict(source_ids=ids,at_utc=now(),allowance=task['proposed_connection_allowance']))
                transport=ZCodeCLI(binding=protocol['relay_backend'],runtime=str(Path(protocol['project'])/'llm_backend/runtime'),
                    scheduler_policy=protocol['scheduler_policy'],job_id=jobs.identity(dict(action=action,task=task['task_id'])),
                    transport=protocol['api_transport'],max_connect_attempts=task['proposed_connection_allowance'])
                try:
                    record=(execute_fn or execute)(config,messages,root=root/'requests',
                        provenance=dict(phase='recovery_correction',original_phase=task['original_phase'],parent_request_id=task['latest_request_id'],
                            action_id=action['action_id'],task_id=task['task_id'],plan_sha256=action['plan_sha256']),
                        key_file=key_path(protocol['relay_backend'],protocol['project']),transport=transport).record
                except ExecutionFailure as exc:record=exc.record
                request_folder=root/'requests/requests'/record['request_id']
                view=record_view(request_folder,ids,dict(run=run,sources=sources),protocol,evidence)
                valid=view['valid']; protected=view['classification']=='protected_stop'; stopped=stopped or protected
                submitted=record['attempt'].get('delivery_status')!='not_sent'
            outcome=dict(source_ids=task['source_ids'],valid=valid,request_folder=str(request_folder) if request_folder else None,
                correction_submitted=submitted,protected_stop=protected,at_utc=now())
            jobs.write(path,dict(outcome,outcome_sha256=jobs.identity(outcome)))
            for row in valid:
                if row['source_id'] in accepted:raise ValueError('Attempt to replace accepted decision')
                accepted[row['source_id']]=dict(sources[row['source_id']],**row)
        if len(accepted)==len(sources):
            selection.write_rows(root/'decisions.jsonl',[accepted[r['source_id']] for r in inputs['sources']])
            selection.write_rows(root/'pending.jsonl',[])
            available=max([now(),*[r['selection_available_at_utc'] for r in accepted.values()]],key=lambda t:datetime.fromisoformat(t.replace('Z','+00:00')))
            summary=dict(jobs.read(run/'summary.json'),status='completed',accepted=len(sources),pending=0,
                counts=dict(Counter(r['decision'] for r in accepted.values())),available_at_utc=available,
                files={name:jobs.sha(root/name) for name in ('decisions.jsonl','pending.jsonl')})
            jobs.write(root/'summary.json',summary)
            def reference(p):return dict(path=p.resolve().relative_to(Path(protocol['project']).resolve()).as_posix(),sha256=jobs.sha(p))
            profile=jobs.read(run/'processing/asset_profile.json')
            descriptor=dict(schema='background-job-output-v1',status='complete',published=False,
                revision='recovery-'+jobs.identity(action)[:16],instrument=profile['instrument'],channel=profile['channel'],channel_id=profile['channel_id'],
                scope=summary['scope'],available_at_utc=available,pipeline_version=VERSION,
                summary=reference(root/'summary.json'),decisions=reference(root/'decisions.jsonl'),
                message_filter=jobs.read(run/'processing/filter_provenance.json'),
                lineage=dict(parent_run=str(run),parent_protocol_sha256=frozen['parent_protocol_sha256'],
                    original_summary=reference(run/'summary.json'),original_decisions=reference(run/'decisions.jsonl'),
                    original_pending=reference(run/'pending.jsonl'),prior_actions=frozen['history'],action=reference(root/'intent.json'),plan=reference(root/'plan.json'),
                    recovery_artifacts=[reference(p) for p in sorted(root.rglob('*')) if p.is_file() and p.suffix not in ('.log','.pyc')
                        and p.name not in ('accepted_background.json','completion.json','receipt.json','stdout.log','stderr.log')]))
            jobs.write(root/'accepted_background.json',descriptor)
            output=jobs.artifact(root/'accepted_background.json','accepted_background',available)
            completion=dict(output=output,files={str((root/name).resolve()):jobs.sha(root/name) for name in ('accepted_background.json','summary.json','decisions.jsonl','pending.jsonl')})
            jobs.write(root/'completion.json',dict(completion,completion_sha256=jobs.identity(completion)))
