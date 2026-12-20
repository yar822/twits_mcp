from llm_backend.relay_transport import resolve_transport
"""Finite unattended headline judging: frozen prepare, run, resume and status.

No inference on import or preparation. CLI run/resume explicitly launch a finite
worker from the job's copied runtime, never from newly promoted live settings.
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time

from llm_backend.files import save, now, digest
from .unattended_state_v2 import State, run_lock
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import prefix_path
from .unattended_config_v8 import validate as validate_config

VERSION = 'oil-unattended-runner-v1.1-batch20'
PROJECT = Path(__file__).resolve().parents[1]
WORKFLOW = 'worldview_judging'
MARKER = 'FROZEN MECHANISM AND OBSERVED-STRENGTH REFERENCE:'
MARKERS = (MARKER, 'FROZEN MECHANISM REFERENCE:')


class BackendPreflightError(ValueError):
    """Messages are fixed local diagnostics, never raw transport/credential text."""


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def instant(value):
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Explicit UTC/timezone required')
    return result.astimezone(timezone.utc)


def write_rows(path, rows):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name+f'.{os.getpid()}.tmp')
    temporary.write_text(''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in rows), encoding='utf8')
    temporary.replace(path)


def resource(run, resolved, name):
    entry = resolved['resources'][name]
    if entry['snapshot'] != 'copy' or not entry.get('run_path'):
        raise ValueError('Execution resources must be copied into the snapshot: '+name)
    return Path(run) / entry['run_path']


def frozen_module_path(path):
    path = Path(path)
    if path.parts[:1] == ('src',):
        path = Path(*path.parts[1:])
    return path


BOOTSTRAP = '''import hashlib,json,sys
from pathlib import Path
run=Path(sys.argv[1]).resolve()
try:
    raw=(run/'protocol.json').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=(run/'protocol.sha256').read_text().strip():
        raise ValueError('Frozen protocol hash mismatch')
    p=json.loads(raw)
    for name,expected in p['frozen_files'].items():
        target=(run/name).resolve()
        if not target.is_relative_to(run) or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
            raise ValueError('Frozen input/runtime hash mismatch: '+name)
except Exception as error:
    failure=dict(status='failed_preflight',error_type=type(error).__name__,new_model_calls=0)
    (run/'preflight_failure.json').write_text(json.dumps(failure,indent=2))
    (run/'LAST_FAILURE.md').write_text('Frozen job integrity check failed before inference. Check protocol/settings/runtime hashes; earlier exports were not rewritten.')
    print(json.dumps(failure));raise SystemExit(3)
sys.path.insert(0,str(run/'runtime'))
from worldview_judge.oil_unattended_v1 import worker_main
raise SystemExit(worker_main(run,sys.argv[2:]))
'''



def prepare(run, asset, sources, start, end, *, overrides=None, project=PROJECT):
    from twits_mcp import workflow_settings as settings

    run, project, sources = Path(run).resolve(), Path(project).resolve(), Path(sources).resolve()
    if asset != 'oil' or overrides:
        raise ValueError('Oil Judge needs the sealed cohort and selected settings')
    with settings.promotion_lock(project):
        active = settings.load_active(project=project)
        workflow = active['instruments'][asset]['workflows'][WORKFLOW]
        selected_runner = workflow['runner_resource']
        if active['resources'][selected_runner]['sha256'] != sha(__file__):
            raise ValueError('Wrong selected Oil runner')
        manifest_hash = sha(sources)
        if manifest_hash != workflow['asset_settings']['template_manifest_sha256']:
            raise ValueError('Select the exact verified Oil template')
        resolved = settings.snapshot_run(run, WORKFLOW, asset, scope=dict(
            start_utc=start, end_exclusive_utc=end, input_manifest_path=str(sources),
            input_manifest_sha256=manifest_hash), project=project)

    from .oil_template_v1 import verify as verify_template
    manifest = verify_template(sources.parent)
    if sources.name != 'manifest.json' or sha(sources) != manifest_hash:
        raise ValueError('Oil template changed during preparation')
    if (instant(start), instant(end)) != (instant(manifest['start_utc']), instant(manifest['end_exclusive_utc'])):
        raise ValueError('Requested dates differ from sealed Oil cohort')
    if sha(resource(run, resolved, 'oil_judge_prompt')) != manifest['files']['prompt.txt']:
        raise ValueError('Oil prompt mismatch')
    validator = resolved['resources']['judge_validator']
    if validator['sha256'] != manifest['files']['validator.py']:
        raise ValueError('Oil validator mismatch')

    from llm_backend.relay_backend_v8 import freeze
    capabilities_path = resource(run, resolved, 'oil_judge_capabilities')
    capabilities = read(capabilities_path)
    if capabilities['runner'] != VERSION:
        raise ValueError('Oil runner capability mismatch')
    frozen_binding = freeze(resolved['effective_settings'], openrouter_policy=read(
        resource(run, resolved, 'openrouter_relay_profile')))
    config = validate_config(resolved['effective_settings'], capabilities, validator['version'], binding=frozen_binding)
    if config['batch_size'] != manifest['batch_size'] or config['batch_max_bytes'] != manifest['batch_max_bytes']:
        raise ValueError('Oil batch settings mismatch')
    scheduler_policy = read(resource(run, resolved, 'backend_scheduler_profile'))
    if (config['max_connect_attempts'] != scheduler_policy['maxConnectionAttempts'] or
            config['transport_cycle_wait_seconds'] * 1000 != scheduler_policy['failedTaskCycleWaitMs'] or
            config['transport_no_progress_seconds'] * 1000 != scheduler_policy['nativeProgressTimeoutMs']):
        raise ValueError('Oil recovery policy mismatch')

    inputs = run / 'inputs'
    inputs.mkdir()
    (inputs / 'prefixes').mkdir()
    (inputs / 'template_manifest.json').write_bytes(sources.read_bytes())
    # Carry the frozen publication times and retrieval decisions into local provenance.
    selection_path = resource(run, resolved, 'oil_judge_overlay_cohort')
    selected = {}
    with selection_path.open(encoding='utf-8') as stream:
        for record in map(json.loads, stream):
            if record['keep']:
                selected[record['source_id']] = record
    rows, source_weeks, weeks = [], {}, {}
    pilot_prefix = manifest['batches'][manifest['pilot_request'] - 1]['prefix']
    source_week_entries = {item['key']: item for item in manifest['weeks']}
    all_names = set()
    for request in manifest['batches']:
        original_prefix = request['prefix']
        basename = Path(original_prefix).stem
        # The chosen pilot is the first batch in its week. Schedule that week first.
        key = ('0_' if original_prefix == pilot_prefix else '1_') + basename
        if key not in weeks:
            source_prefix = sources.parent / original_prefix
            destination = inputs / 'prefixes' / (key + '.txt')
            destination.write_bytes(source_prefix.read_bytes())
            if sha(destination) != manifest['files'][original_prefix]:
                raise ValueError('Oil weekly prefix changed during preparation')
            reference = json.loads(destination.read_text(encoding='utf-8').split(
                '\nOIL WORLDVIEW\n', 1)[1].split('\n\nDATED BACKGROUND\n', 1)[0])
            entry = source_week_entries[basename]
            names = sorted(t['name'] for t in reference['topics'])
            weeks[key] = dict(entry, prefix=destination.relative_to(run).as_posix(), topics=names)
            all_names.update(names)
        body_path = sources.parent / request['body']
        if sha(body_path) != manifest['files'][request['body']]:
            raise ValueError('Oil request body changed during preparation')
        for source in read(body_path)['sources']:
            audit = selected.pop(source['source_id'])
            entry = weeks[key]
            if source['text'] != audit['text'] or not (
                max(instant(entry['week_start_utc']), instant(basename[:10] + 'T00:00:00Z'))
                <= instant(audit['publication_time']) < instant(entry['week_end_utc'])
            ):
                raise ValueError('Oil headline text or time binding mismatch')
            metadata = dict(publication_time=audit['publication_time'], channel='marketfeed',
                            judge_week=key, worldview_id=entry['worldview_id'],
                            worldview_sha256=entry['worldview_sha256'], overlay_routes=audit['overlay_routes'])
            rows.append(dict(source, metadata=metadata))
            source_weeks[str(source['source_id'])] = key
    if selected or len(rows) != manifest['totals']['messages']:
        raise ValueError('Oil source accounting mismatch')
    lookup = {row['source_id']: dict(text=row['text'], metadata=json.dumps(row['metadata'])) for row in rows}
    expected = [tuple(source['source_id'] for source in read(sources.parent / request['body'])['sources'])
                for request in manifest['batches']]
    actual = [tuple(batch) for batch in batch_ids(list(lookup), lookup, 20, 50000)]
    if sorted(actual) != sorted(expected) or actual[0] != expected[manifest['pilot_request'] - 1]:
        raise ValueError('Runtime batch plan differs from Oil template')
    write_rows(inputs / 'sources.jsonl', rows)
    save(inputs / 'reference.json', {'topics': [{'name': name} for name in sorted(all_names)]})

    runtime = run / 'runtime'
    runtime.mkdir()
    for entry in resolved['resources'].values():
        if entry['snapshot'] == 'copy' and Path(entry['path']).suffix in ('.py', '.cjs'):
            target = runtime / frozen_module_path(entry['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((run / entry['run_path']).read_bytes())
    for directory in [path for path in runtime.rglob('*') if path.is_dir()]:
        (directory / '__init__.py').touch(exist_ok=True)
    (runtime / 'bootstrap.py').write_text(BOOTSTRAP, encoding='utf8')
    protocol = dict(
        version=VERSION, created_at_utc=now(), asset=asset, project=str(project),
        workflow_version=resolved['workflow_version'], validator_version=validator['version'],
        validator_module='worldview_judge.light_contract_v291',
        worldview_version='Eleven dated Oil v2 worldviews', worldview_sha256=manifest_hash,
        cutoff_exclusive_utc='per headline and weekly prefix', worldview_available_at_utc='per weekly prefix',
        start_utc=start, end_exclusive_utc=end, total_sources=len(rows),
        weekly_context=dict(weeks=weeks, source_weeks=source_weeks), reference='inputs/reference.json',
        effective_settings=config, batch_max_bytes=config['batch_max_bytes'],
        capabilities_path=capabilities_path.relative_to(run).as_posix(),
        settings_revision=resolved['active_revision'], instrument_revision=resolved['instrument_revision'],
        effective_overrides=resolved['overrides'], runner_resource=selected_runner,
        resource_hashes={name: entry['sha256'] for name, entry in resolved['resources'].items()},
        original_input_sha256=manifest_hash, application='retrospective_publication_time',
        api_transport=resolve_transport(read(resource(run, resolved,'backend_relay_transport'))['default_transport']),
        scheduler_client_contract='relay-rpc-v1', scheduler_policy=scheduler_policy,
        shared_rate_runtime=str(project / 'llm_backend/runtime'),
        relay_backend=frozen_binding, published=False, activated=False,
    )
    protocol['frozen_files'] = {path.relative_to(run).as_posix(): sha(path)
        for folder in (run / 'settings', runtime, inputs) for path in folder.rglob('*') if path.is_file()}
    save(run / 'protocol.json', protocol)
    (run / 'protocol.sha256').write_text(sha(run / 'protocol.json'), encoding='ascii')
    with run_lock(run):
        state = State(run)
        try:
            state.initialize(rows)
        finally:
            state.close()
    return protocol


def verify(run):
    run = Path(run).resolve()
    if sha(run/'protocol.json') != (run/'protocol.sha256').read_text().strip():
        raise ValueError('Frozen protocol hash mismatch')
    protocol = read(run/'protocol.json')
    for name, expected in protocol['frozen_files'].items():
        target = (run/name).resolve()
        if not target.is_relative_to(run) or sha(target) != expected:
            raise ValueError('Frozen input/runtime hash mismatch: '+name)
    if protocol['worldview_sha256'] != sha(run/'inputs/template_manifest.json'):
        raise ValueError('Frozen worldview hash differs from the keyword retrieval binding')
    validate_config(protocol['effective_settings'],read(run/protocol['capabilities_path']),protocol['validator_version'],binding=protocol['relay_backend'])
    if protocol['effective_settings']['concurrency']>protocol['effective_settings']['concurrency_cap']:
        raise ValueError('Starting concurrency exceeds frozen hard cap')
    if protocol['batch_max_bytes']!=protocol['effective_settings']['batch_max_bytes']:
        raise ValueError('Batch payload limit differs from frozen effective settings')
    from llm_backend.relay_backend_v8 import verify as verify_backend
    verify_backend(protocol['relay_backend'])
    return protocol


def batch_ids(ids, source_map, size, byte_limit):
    grouped = {}
    for sid in ids:
        week = json.loads(source_map[sid]['metadata'])['judge_week']
        grouped.setdefault(week, []).append(sid)
    return [batch for week in sorted(grouped)
            for batch in batch_week(grouped[week], source_map, size, byte_limit)]


def batch_week(ids, source_map, size, byte_limit):
    result = []; current = []
    for sid in ids:
        trial = current+[sid]
        payload = {'sources': [dict(source_id=i, text=source_map[i]['text']) for i in trial]}
        if current and (len(trial)>size or len(json.dumps(payload, ensure_ascii=False).encode())>byte_limit):
            result.append(current); current=[]
        current.append(sid)
    if current:
        result.append(current)
    return result


def completed_outcome(run, request, source_map, names, contract):
    """Recover saved execution only; None means it never created a request envelope."""
    from .light_failure_scope_v1 import classify
    folder = Path(run)/'requests'/request['token']
    ids = json.loads(request['sources'])
    sources = [dict(source_id=sid, text=source_map[sid]['text']) for sid in ids]
    envelopes = list((folder/'execution/requests').glob('*/request.json'))
    if not envelopes:
        return None
    if len(envelopes) != 1:
        raise ValueError('Multiple execution envelopes for one claimed request')
    envelope = envelopes[0]; evidence = read(envelope)
    record_path = envelope.with_name('result.json')
    attempt_folder = envelope.parent/'attempt'
    metadata_file = attempt_folder/'response_metadata.json'
    metadata = read(metadata_file) if metadata_file.exists() else {}
    attempt={}
    if record_path.exists():
        record = read(record_path)
        if record['record_hash'] != digest({k:v for k,v in record.items() if k!='record_hash'}):
            raise ValueError('Corrupt saved execution record')
        if record['request_id']!=evidence['request_id'] or record['request']!=evidence['request']:
            raise ValueError('Saved request/result mismatch')
        attempt = record['attempt']; at = record['available_at_utc']
        scope = classify(attempt, metadata)
        if attempt.get('http_status')is None:
            from .scheduled_delivery_v1 import no_delivery
            safe,_=no_delivery(record_path,request['token'],ids)
            scope='backend_stop'if safe else'uncertain_delivery'
        elif attempt.get('http_status')==400:scope='request_rejected'
        elif attempt.get('http_status',0)>=500:scope='uncertain_delivery'
        if (attempt.get('http_status')==429 and str(attempt.get('code'))=='1302'
                and attempt.get('delivery_status')=='http_response_received' and not attempt.get('timed_out')
                and not attempt.get('raw') and not (attempt_folder/'response_text.txt').read_text(encoding='utf8').strip()):
            scope='rate_limited'
    else:
        # A complete saved adapter response can survive a crash before result.json.
        audit_file = attempt_folder/'audit.jsonl'
        events = []
        if audit_file.exists():
            for line in audit_file.read_text().splitlines():
                try: events.append(json.loads(line))
                except ValueError: pass  # An interrupted final audit line proves no completion.
        responses = [event for event in events if event.get('event')=='model_response']
        last = responses[-1] if responses else {}
        if last.get('status')==200 and metadata.get('stop_reason')=='end_turn' and (attempt_folder/'response_text.txt').exists():
            scope='completed_output'
        elif last.get('status')==400 and str(last.get('code'))=='1301':
            scope='request_rejected'
        else:
            scope='uncertain_delivery'
        at=now()
    if attempt.get('backend')=='openrouter':
        if attempt.get('routing_error'):scope='backend_stop'
        elif attempt.get('request_rejected') or attempt.get('http_status')==422:scope='request_rejected'
        elif attempt.get('http_status')==408:scope='uncertain_delivery'
    frozen = read(Path(run) / 'protocol.json')
    week = frozen['weekly_context']['source_weeks'][str(ids[0])]
    names = set(frozen['weekly_context']['weeks'][week]['topics'])
    if scope in ('completed_output','rate_limited'):
        spec=evidence['request'];messages=spec['body']['messages']
        p=read(Path(run)/'protocol.json')
        if (digest(spec)!=evidence['request_id'] or
                messages[0]!=dict(role='system',content=prefix_path(run, p, ids).read_text(encoding='utf8')) or
                json.loads(messages[1]['content'].split('\n\n')[-1])!={'sources':sources} or
                spec['provenance']['request_token']!=request['token'] or
                spec['provenance']['protocol_sha256']!=sha(Path(run)/'protocol.json')):
            raise ValueError('Saved model input differs from frozen request source/prefix binding')
        if scope=='rate_limited':
            return dict(valid=[],errors={},extras=[],held={},rate_limited=True,backend_stop=False,
                retry_after_seconds=attempt.get('retry_after_seconds'),request_id=evidence['request_id'],available_at_utc=at)
        try:
            outcome=recover((attempt_folder/'response_text.txt').read_text(encoding='utf8'), sources, names, contract)
        except ValueError as exc:
            outcome=dict(valid=[], errors={sid:'Unrecoverable completed JSON: '+type(exc).__name__ for sid in ids}, extras=[], recovery=None)
        outcome['held']={}
    else:
        backend_reason=('Backend failure: HTTP '+str(attempt.get('http_status'))+
            ', provider code '+str(attempt.get('code'))+', transport '+str(attempt.get('transport_error_code'))+
            '; stop scheduling, resolve credentials/quota/network as applicable, then explicitly resume')
        outcome=dict(valid=[],errors={},extras=[],held={sid:dict(scope=scope,reason={
            'request_rejected':'Request-specific provider rejection; held without replay',
            'uncertain_delivery':'Uncertain completion/delivery; held without replay',
            'backend_stop':backend_reason}[scope]) for sid in ids})
    if scope == 'uncertain_delivery' and record_path.exists():
        from .partial_stream_recovery_v1 import recover_fragment

        protocol = read(Path(run)/'protocol.json')
        try:
            valid, partial = recover_fragment(
                Path(run), protocol, request['token'], record_path, record, sources, names, contract,
            )
        except (OSError, ValueError) as error:
            # Preserve the hold when the additional evidence cannot be verified.
            outcome['partial_recovery_error'] = type(error).__name__
        else:
            if partial is not None:
                outcome['partial_recovery'] = partial
                outcome['valid'] = valid
                for item in valid:
                    del outcome['held'][item['judgment']['source_id']]
    outcome.update(request_id=evidence['request_id'], available_at_utc=at, backend_stop=scope=='backend_stop',
        native_completion=scope=='completed_output' and attempt.get('http_status')==200)
    if record_path.exists()and attempt.get('http_status')is None and scope=='backend_stop':outcome['local_transport_failure']=True
    save(folder/'outcome.json', outcome)
    return outcome


def send_zcode(run, protocol, token, phase, sources, key_file, admission):
    from llm_backend.execution_v6 import execute, ExecutionConfig, ExecutionFailure
    from llm_backend.relay_transport_v8 import make_executor
    from llm_backend import rate_limit
    # The frozen transport must still share the original key-wide gate, not a new job-local gate.
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime'])
    from llm_backend.relay_backend_v8 import scheduler as backend_scheduler,key_path,execution_kwargs
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    scheduler=backend_scheduler(protocol['relay_backend'],protocol['shared_rate_runtime'],key_file=key_file)
    if False: # Shared admission owns protected stops; no worker waits here.
        raise BackendPreflightError('Shared backend fatal stop retained; resolve its cause before explicit resume')
    config=protocol['effective_settings']
    if not 1 <= len(sources) <= 20:
        raise ValueError('Oil Judge accepts one to twenty sources per request')
    payload={'sources':sources}
    user=json.dumps(payload,ensure_ascii=False,separators=(',',':'))
    if phase=='correction':
        user=('The prior completed outputs for these sources failed technical validation. '
              'Judge each source independently using the system instructions and exact numeric IDs. '
              'Return the agreed results JSON. Do not borrow facts from neighboring sources.\n\n'+user)
    execution=ExecutionConfig(backend=config['backend'],model=config['model'],
        provider_slug=config['provider_slug'],provider_response_name=config['provider_response_name'],
        reasoning_effort=config['reasoning'],timeout_seconds=config['timeout_seconds'],max_output_tokens=config['max_output_tokens'],**execution_kwargs(protocol['relay_backend']))
    try:
        return execute(execution,[dict(role='system',content=prefix_path(run, protocol, [source['source_id'] for source in sources]).read_text(encoding='utf8')),
                                 dict(role='user',content=user)], root=Path(run)/'requests'/token/'execution',
            provenance=dict(protocol_sha256=sha(Path(run)/'protocol.json'),request_token=token,phase=phase),
            key_file=key_file,rate_controller_directory=scheduler.directory,transport=make_executor(binding=protocol['relay_backend'],scheduler=scheduler,transport=protocol['api_transport'],normal_interval_ms=config['normal_interval_ms'],
                max_connect_attempts=1,allow_json_commentary=True,scheduler_lease=admission['id'],scheduler_policy=protocol['scheduler_policy'],connect_timeout_ms=protocol['scheduler_policy']['connectTimeoutMs']))
    except ExecutionFailure as failure:
        return failure.record


def policy_exclusions(state, contract):
    # New preparations already applied the accepted SQL policy and froze its
    # inventory. Reapplying a legacy digest classifier here would change those
    # decisions. Resume uses the verified frozen sources, never live SQL.
    return


def report(run, state, status, error=None):
    run=Path(run); protocol=read(run/'protocol.json'); rows=state.all_sources()
    accepted=[json.loads(r['judgment']) for r in rows if r['status']=='accepted']
    counts=Counter(row['status'] for row in rows)
    if counts['running']:
        raise ValueError('Cannot finalize with unaccounted active requests')
    kinds=dict(Counter(r['kind']for r in accepted));strengths=dict(Counter(str(r['strength'])for r in accepted))
    pending=[dict(source_id=r['id'],text=r['text'],status=r['status'],scope=r['scope'],
                  reason=r['error'],correction_attempts=r['corrections'],metadata=json.loads(r['metadata']))
             for r in rows if r['status']!='accepted']
    source_text={r['id']:r['text']for r in rows}
    original_inputs=[json.loads(line)for line in(run/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()]
    audit=dict(unique_ids=len(source_text)==len(rows),
        frozen_input_match=[(r['id'],r['text'],json.loads(r['metadata']))for r in rows]==
                           [(r['source_id'],r['text'],r['metadata'])for r in original_inputs],
        full_accounting=len(accepted)+len(pending)==protocol['total_sources'],
        canonical_text=all(j['text']==source_text[j['source_id']]for j in accepted),
        correction_budget=all(r['corrections']<=protocol['effective_settings']['max_correction_rounds']for r in rows),
        no_accepted_retry=True,no_held_retry=True,attempt_accounting=True)
    request_rows=state.requests();sent={};metrics=[];connections=0
    for request in request_rows:
        if request['status']=='not_submitted':
            continue
        for sid in json.loads(request['sources']):
            sent.setdefault(sid,[]).append(request)
        result_files=list((run/'requests'/request['token']/'execution/requests').glob('*/result.json'))
        for path in result_files:
            record=read(path);metric=dict(record['attempt'].get('cache_metrics')or{})
            usage=record['attempt'].get('usage',{})
            metric['reported_cost_usd']=usage.get('cost') if usage.get('cost_basis')=='reported' and type(usage.get('cost'))in(int,float) else None
            metrics.append(metric)
            connections+=record['attempt'].get('connection_attempts')or 0
    # Accepted sources must have no later submission than their accepted request.
    for row in rows:
        submitted=sent.get(row['id'],[])
        submitted=[r for r in submitted if not(r['outcome'] and json.loads(r['outcome']).get('rate_limited'))
                   and r['token']not in state.get('transport_released_requests',[])]
        audit['attempt_accounting'] &= sum(r['phase']=='initial'for r in submitted)<=1
        audit['attempt_accounting'] &= sum(r['phase']=='correction'for r in submitted)==row['corrections']-state.get('imported_correction_attempts',{}).get(str(row['id']),0)
        held_requests=[r for r in submitted if r['outcome'] and str(row['id'])in json.loads(r['outcome'])['held']]
        if held_requests:
            audit['no_held_retry'] &= submitted[-1]['token']==held_requests[0]['token']
        if row['status']=='accepted':
            provenance=json.loads(row['provenance'])
            if provenance.get('request_token'):
                audit['no_accepted_retry'] &= sent[row['id']][-1]['token']==provenance['request_token']
    audit['peak_within_cap']=state.get('peak_dispatched_requests',0)<=protocol['effective_settings']['concurrency_cap']
    integrity_passed=all(audit.values())
    if not integrity_passed:
        status='failed';error='Final source accounting/integrity audit failed; exports were not rewritten'
    known=sum(sum((m.get('raw_usage')or{}).get(k)or 0 for k in
        ['input_tokens','cache_read_input_tokens','cache_creation_input_tokens'])for m in metrics)
    summary=dict(version=VERSION,at_utc=now(),status=status,total=len(rows),accepted=len(accepted),
        pending=len(pending),held=counts['held'],exhausted=counts['exhausted'],untouched=counts['untouched'],
        technical=counts['technical'],kinds=kinds,strengths=strengths,
        logical_requests=sum(r['status']!='not_submitted'for r in request_rows),connections=connections,
        cache_hits=sum(m.get('cache_hit')is True for m in metrics),
        cache_read_tokens=sum(m.get('cache_read_tokens')or 0 for m in metrics),
        known_input_including_cache=known,output_tokens=sum((m.get('raw_usage')or{}).get('output_tokens',(m.get('raw_usage')or{}).get('completion_tokens'))or 0 for m in metrics),
        usage_unreported_requests=sum(r['status']!='not_submitted'for r in request_rows)-len(metrics)+
                                  sum(not m.get('raw_usage')for m in metrics),cost_usd=sum(m['reported_cost_usd']for m in metrics) if metrics and all(m.get('reported_cost_usd')is not None for m in metrics) else None,
                                  known_cost_usd=sum(m.get('reported_cost_usd')or 0 for m in metrics),
        invocation_elapsed_seconds=state.get('invocation_elapsed_seconds'),
        lifetime_started_at_utc=state.get('lifetime_started_at_utc'),error=error,
        capacity_learning=state.get('capacity_learning'),rate_rejection_events=state.get('capacity_event_count',0),
        audit=audit,audit_scope='Continuation requests and verified immutable imports; parent violations remain in migration evidence',published=False,activated=False,
        applied_settings=protocol['effective_settings'],effective_overrides=protocol['effective_overrides'],
        settings_revision=protocol['settings_revision'],instrument_revision=protocol['instrument_revision'],
        resource_hashes=protocol['resource_hashes'],peak_dispatched_requests=state.get('peak_dispatched_requests',0))
    if not integrity_passed:
        save(run/'FINAL_AUDIT.json',dict(at_utc=now(),status='failed',checks=audit))
        save(run/'summary.json',summary)
        (run/'REPORT.md').write_text('# Job integrity failure\n\n'+error+'\n\nSee summary.json and FINAL_AUDIT.json. No model replay or publication occurred.\n',encoding='utf8')
        return summary
    write_rows(run/'judgments.jsonl',accepted)
    write_rows(run/'judgment_provenance.jsonl',[dict(source_id=r['id'],**json.loads(r['provenance']))for r in rows if r['status']=='accepted'])
    write_rows(run/'pending.jsonl',pending)
    for name in ['held','exhausted','untouched','technical']:
        write_rows(run/f'{name}.jsonl',[r for r in pending if r['status']==name])
    write_rows(run/'high.jsonl',[r for r in accepted if r['strength']=='high'])
    save(run/'FINAL_AUDIT.json',dict(at_utc=now(),status='passed',checks=audit))
    save(run/'summary.json',summary)
    settings_table='\n'.join(f'| {name} | {value} |'for name,value in protocol['effective_settings'].items())
    text=f'''# Unattended headline job

Status: **{status}**. Accepted {len(accepted)} of {len(rows)} sources; pending {len(pending)}.
Held {counts['held']}; exhausted {counts['exhausted']}; untouched {counts['untouched']}; technical {counts['technical']}.

Frozen judge: {protocol['workflow_version']}; validator: {protocol['validator_version']}.
Worldview: {protocol['worldview_version']}; cutoff {protocol['cutoff_exclusive_utc']};
actual availability {protocol['worldview_available_at_utc']}.
Window: {protocol['start_utc']} inclusive to {protocol['end_exclusive_utc']} exclusive.
This runner consumes the sealed MarketFeed Oil supply and demand selection.

Settings revision {protocol['settings_revision']}; instrument revision {protocol['instrument_revision']}.
Effective overrides: {protocol['effective_overrides']}.
Peak dispatched requests: {summary['peak_dispatched_requests']}.

| Applied parameter | Value |
| --- | --- |
{settings_table}

Kinds: {kinds}. Strengths: {strengths}. Local policy exclusions and valid semantic
uncertainty are accepted outcomes, not technical retry targets.

Requests {summary['logical_requests']}; connections {connections}; cache hits {summary['cache_hits']};
cache-read tokens {summary['cache_read_tokens']}; known input including cache {known};
output {summary['output_tokens']}. Missing usage and dollar cost are unknown.
Latest invocation {summary['invocation_elapsed_seconds']} seconds; lifetime start {summary['lifetime_started_at_utc']}.

Error: {error or 'none'}. Backend stops require resolving the reported cause before
explicit resume. Held uncertain-delivery or rejected sources are never blindly replayed.
Final audit passed. No publication or activation. Contract validity does not establish judgment accuracy.

[Judgments](judgments.jsonl) · [High](high.jsonl) · [All pending](pending.jsonl) ·
[Held](held.jsonl) · [Exhausted](exhausted.jsonl) · [Untouched](untouched.jsonl) ·
[Summary](summary.json) · [Audit](FINAL_AUDIT.json)
'''
    (run/'REPORT.md').write_text(text,encoding='utf8')
    return summary


def run_engine(run, **kwargs):
    from .relay_engine_oil_v1 import run as scheduled_run
    return scheduled_run(run, __import__(__name__,fromlist=['verify']), **kwargs)


def worker_main(run, arguments):
    from twits_mcp.workflow_settings import snapshot_run, mark_run_used
    parser=argparse.ArgumentParser();parser.add_argument('--key-file',type=Path)
    args=parser.parse_args(arguments)
    processing_started=False
    try:
        p=verify(run)
        snapshot_run(run,WORKFLOW,p['asset'],resume=True,project=p['project'])
        try:
            mark_run_used(run, project=p['project'])
        except Exception as usage_error:
            # Operational metadata must not rebase or block a verified frozen job.
            save(Path(run)/'usage_tracking_warning.json', dict(at_utc=now(),
                error_type=type(usage_error).__name__, recorded_in_active_settings=False))
        processing_started=True
        summary = run_engine(run, key_file=args.key_file)
    except Exception as exc:
        diagnostic=dict(at_utc=now(),status='failed',error_type=type(exc).__name__,new_model_calls=None if processing_started else 0)
        save(Path(run)/'worker_failure.json',diagnostic)
        (Path(run)/'LAST_FAILURE.md').write_text('Job could not start or finalize. Inspect worker_failure.json and saved checkpoints; earlier exports are retained. No automatic replay was attempted.\n')
        print(json.dumps(diagnostic));return 3
    print(json.dumps({k: summary[k] for k in ('status','accepted','pending','held','exhausted',
        'untouched','error','reprint_review_candidates') if k in summary}))
    return 3 if summary['status'] in ('failed','blocked_backend') else 4 if summary['status']=='stopped_after_active' else 2 if summary['pending'] else 0


def status(run):
    p=verify(run);state=State(Path(run).resolve(),readonly=True)
    try:
        return dict(version=p['version'],asset=p['asset'],counts=state.counts(),
                    report=str(Path(run).resolve()/'REPORT.md'),new_model_calls=0)
    finally:
        state.close()


def launch(run,key_file=None):
    run=Path(run).resolve()
    try: verify(run)
    except Exception as exc:
        diagnostic=dict(at_utc=now(),status='failed_preflight',error_type=type(exc).__name__,new_model_calls=0)
        save(run/'preflight_failure.json',diagnostic)
        (run/'LAST_FAILURE.md').write_text('Frozen job integrity check failed before inference. Earlier outputs were not rewritten. Inspect protocol/settings/runtime hashes.\n',encoding='utf8')
        print(json.dumps(diagnostic));return 3
    command=[sys.executable,'-I',str(run/'runtime/bootstrap.py'),str(run)]
    if key_file is not None: command.extend(['--key-file',str(Path(key_file).resolve())])
    return subprocess.run(command,cwd=run/'runtime',check=False).returncode


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='command',required=True)
    for name in ['prepare','run']:
        cmd=commands.add_parser(name);cmd.add_argument('--run',type=Path,required=True)
        cmd.add_argument('--asset',required=True);cmd.add_argument('--sources',type=Path,required=True)
        cmd.add_argument('--start-utc',required=True);cmd.add_argument('--end-exclusive-utc',required=True)
        cmd.add_argument('--overrides',type=Path);cmd.add_argument('--key-file',type=Path)
    cmd=commands.add_parser('resume');cmd.add_argument('--run',type=Path,required=True);cmd.add_argument('--key-file',type=Path)
    cmd=commands.add_parser('status');cmd.add_argument('--run',type=Path,required=True)
    args=parser.parse_args()
    if args.command=='status': print(json.dumps(status(args.run),indent=2));return 0
    if args.command in ('prepare','run'):
        prepare(args.run,args.asset,args.sources,args.start_utc,args.end_exclusive_utc,
                overrides=read(args.overrides)if args.overrides else None)
    if args.command=='prepare': print(json.dumps(dict(status='prepared',new_model_calls=0,run=str(args.run.resolve()))));return 0
    return launch(args.run,args.key_file)


if __name__=='__main__':raise SystemExit(main())
