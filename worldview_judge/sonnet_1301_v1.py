"""One Sonnet Relay attempt for a verified GLM HTTP 400 / 1301 receipt."""
from collections import Counter
import importlib
import json
import os
from pathlib import Path
import time

from llm_backend.files import digest, now
from twits_mcp.workflow_settings import atomic_write

from .job import frozen_protocol, sha
from .sonnet_backup_v1 import MODEL, audited, read, rows, write_rows
from .unattended_recovery_v1 import recover
from .unattended_state_v2 import State
from .weekly_context_v1 import prefix_path

VERSION = 'judge-sonnet-1301-v1'
ROOT = 'sonnet_1301'
RECOVERY = 'sonnet_1301_recovery'
POOL = 'pool'


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, json.dumps(value, ensure_ascii=False, sort_keys=True).encode())


def binding():
    from llm_backend.relay_backend_v8 import freeze

    config = dict(backend='claude_cli', model=MODEL, reasoning='low', provider_slug='claude-cli',
                  provider_response_name='Anthropic Claude subscription')
    return dict(version=VERSION, effective_settings=config, relay_backend=freeze(config))


def verified_record(path):
    record = read(path)
    if (record['request_id'] != path.parent.name or record['request_id'] != digest(record['request'])
            or record['record_hash'] != digest({k: v for k, v in record.items() if k != 'record_hash'})):
        raise ValueError('Saved execution receipt identity differs')
    return record


def primary_rejection(run, protocol, request, sources):
    """Derive eligibility from native delivery evidence and the frozen primary inputs."""
    primary = protocol['effective_settings']
    if (primary['backend'] != 'zcode_cli' or not primary['model'].startswith('GLM-')
            or request['status'] != 'done' or not request['request_id']):
        return None
    ids = json.loads(request['sources'])
    outcome = json.loads(request['outcome'])
    if (set(outcome['held']) != {str(sid) for sid in ids}
            or any(item['scope'] != 'request_rejected' for item in outcome['held'].values())):
        return None
    path = run / 'requests' / request['token'] / 'execution/requests' / request['request_id'] / 'result.json'
    if not path.is_file():
        return None
    record = verified_record(path)
    attempt = record['attempt']
    if (attempt.get('http_status') != 400 or str(attempt.get('code')) != '1301'
            or attempt.get('delivery_status') != 'http_response_received' or attempt.get('timed_out') is not False):
        return None
    spec = record['request']
    config = spec['config']
    messages = spec['body']['messages']
    payload = json.loads(messages[1]['content'].split('\n\n')[-1])
    originals = [{'source_id': sid, 'text': sources[sid]['text']} for sid in ids]
    if (not 1 <= len(ids) <= 20 or len(set(ids)) != len(ids)
            or [item['role'] for item in messages] != ['system', 'user']
            or messages[0]['content'] != prefix_path(run, protocol, ids).read_text(encoding='utf-8')
            or [{'source_id': row['source_id'], 'text': row['text']} for row in payload['sources']] != originals
            or spec['provenance']['request_token'] != request['token']
            or spec['provenance']['protocol_sha256'] != sha(run/'protocol.json')
            or spec['provenance']['phase'] != request['phase']
            or (config['backend'], config['model'], config['reasoning_effort']) !=
               (primary['backend'], primary['model'], primary['reasoning'])):
        raise ValueError('Rejected primary request differs from the frozen batch')
    return dict(primary_request_id=request['request_id'], primary_token=request['token'],
                primary_receipt=path.relative_to(run).as_posix(), primary_receipt_sha256=sha(path),
                source_ids=ids, messages_sha256=digest(messages))


def queued(run, root, protocol, request, sources):
    candidate = primary_rejection(run, protocol, request, sources)
    if candidate is None:
        return None
    key = digest(dict(version=VERSION, protocol_sha256=sha(run/'protocol.json'), **candidate))
    path = root/'batches'/key/'plan.json'
    if path.exists():
        if read(path) != candidate:
            raise ValueError('Backup batch plan differs from primary receipt')
    else:
        write(path, candidate)
    return path.parent


def reconcile(folder, plan, run, protocol, policy, *, contract=None):
    """Reconcile the one dispatched attempt without making a model request."""
    dispatch = read(folder/'dispatch.json')
    paths = list((folder/'execution/requests').glob('*/result.json'))
    if len(paths) > 1:
        raise ValueError('A backup batch has multiple delivery receipts')
    result = dict(state='held', reason='uncertain_delivery', judgments=[], available_at_utc=None,
                  receipt=None, recovered_count=0)
    if paths:
        path = paths[0]
        record = verified_record(path)
    else:
        native = list((folder/'execution/requests').glob('*/attempt.json'))
        if len(native) != 1:
            return result
        path = native[0]
        envelope = read(path.with_name('request.json'))
        attempt = read(path)
        if (envelope['request_id'] != path.parent.name or envelope['request_id'] != digest(envelope['request'])
                or attempt.get('body') != envelope['request']['body']
                or attempt.get('task_hash') != envelope['request_id']):
            raise ValueError('Interrupted native backup attempt differs from its request')
        record = dict(envelope, attempt=attempt, available_at_utc=attempt['available_at_utc'],
                      status='completed' if attempt.get('completion_confirmed') is True else 'failed')
    primary_path = run/plan['primary_receipt']
    if sha(primary_path) != plan['primary_receipt_sha256']:
        raise ValueError('Primary rejection receipt changed')
    primary = verified_record(primary_path)
    spec = record['request']
    config = spec['config']
    model = policy['effective_settings']
    if (spec['provenance'] != dispatch['provenance']
            or spec['body']['messages'] != primary['request']['body']['messages']
            or (config['backend'], config['model'], config['reasoning_effort']) !=
               (model['backend'], model['model'], model['reasoning'])):
        raise ValueError('Backup receipts differ from the frozen request')
    attempt = record['attempt']
    result.update(receipt=dict(path=path.relative_to(folder).as_posix(), sha256=sha(path),
                               request_id=record['request_id'], relay=attempt.get('relay')),
                  available_at_utc=record['available_at_utc'])
    if (attempt.get('http_status') != 200
            or attempt.get('delivery_status') != 'http_response_received'
            or attempt.get('completion_confirmed') is not True or attempt.get('timed_out')):
        if attempt.get('http_status') == 400:
            result['reason'] = 'request_rejected'
        elif attempt.get('fatal_backend'):
            result['reason'] = 'backend_stop'
        elif attempt.get('delivery_status') == 'not_sent':
            result['reason'] = 'not_sent'
        return result
    # The native adapter preserves the answer in its hash-bound attempt receipt.
    if isinstance(attempt.get('raw'), dict):
        answer = json.dumps(attempt['raw'], ensure_ascii=False)
    else:
        output = path.parent/'attempt/cli_stdout.txt'
        try:
            native = read(output)
        except (OSError, ValueError):
            native = {}
        if (native.get('stop_reason') != 'end_turn' or native.get('is_error')
                or native.get('num_turns') != 1 or set(native.get('modelUsage', {})) != {MODEL}
                or not isinstance(native.get('result'), str)):
            result['reason'] = 'invalid_output'
            return result
        answer = native['result']
        result['receipt']['native_stdout_sha256'] = sha(output)
    contract = contract or importlib.import_module(protocol['validator_module'])
    if contract.VERSION != protocol['validator_version']:
        raise ValueError('Backup validator binding changed')
    ids = plan['source_ids']
    week = protocol['weekly_context']['source_weeks'][str(ids[0])]
    topics = protocol['weekly_context']['weeks'][week].get('topics')
    if topics is None:
        topics = [topic['name'] for topic in read(run/protocol['reference'])['topics']]
    names = set(topics)
    messages = spec['body']['messages']
    sources = json.loads(messages[1]['content'].split('\n\n')[-1])['sources']
    try:
        validation = recover(answer, sources, names, contract)
    except ValueError:
        result['reason'] = 'invalid_output'
        return result
    accepted = validation['valid']
    result.update(judgments=accepted, recovered_count=len(accepted), reason='invalid_output',
                  recovery=validation['recovery'])
    if len(accepted) == len(ids):
        result.update(state='accepted', reason=None)
    return result


def send(run, folder, protocol, policy, plan, scheduler, lease, provenance):
    from llm_backend.execution_v6 import ExecutionConfig, ExecutionFailure, execute
    from llm_backend.relay_transport_v8 import make_executor

    options = dict(policy['effective_settings'])
    primary = verified_record(run/plan['primary_receipt'])
    messages = primary['request']['body']['messages']
    execute_config = ExecutionConfig(**{k: options[k] for k in ('backend', 'model', 'provider_slug', 'provider_response_name')},
        reasoning_effort=options['reasoning'], timeout_seconds=protocol['effective_settings']['timeout_seconds'],
        max_output_tokens=protocol['effective_settings']['max_output_tokens'])
    transport = make_executor(binding=policy['relay_backend'], scheduler=scheduler,
                              transport='claude_cli', scheduler_lease=lease['id'])
    try:
        execute(execute_config, messages, root=folder/'execution', provenance=provenance,
                rate_controller_directory=scheduler.directory, transport=transport)
    except ExecutionFailure:
        pass  # The native receipt is the authority for the resulting hold.


def finish_batch(run, folder, protocol, policy, *, stopped=lambda: False, scheduler=None, transmit=send,
                 contract=None, clock=time.monotonic, sleep=time.sleep):
    plan = read(folder/'plan.json')
    dispatch = folder/'dispatch.json'
    decision = folder/'outcome.json'
    if decision.exists():
        return read(decision)
    if dispatch.exists():
        result = reconcile(folder, plan, run, protocol, policy, contract=contract)
        write(decision, result)
        return result
    if stopped():
        return None
    if scheduler is None:
        from llm_backend.relay_backend_v8 import scheduler as relay_scheduler
        scheduler = relay_scheduler(policy['relay_backend'], protocol['shared_rate_runtime'])
    job = folder.name
    scheduler.call('register', job, os.getpid(), 1)
    queue_state = folder/'relay_queue.json'
    generation = read(queue_state)['generation'] if queue_state.exists() else 0
    task = digest(dict(backup_id=job, generation=generation))
    saved = scheduler.call('task', task)
    orphan = saved.get('lease') or {}
    status = (saved.get('task') or {}).get('status')
    if status == 'cancelled' or (status == 'finished' and orphan.get('phase') == 'cancelled_before_send'):
        generation += 1
        write(queue_state, dict(generation=generation))
        task = digest(dict(backup_id=job, generation=generation))
        orphan = {}
    elif status in ('finished', 'uncertain') or (orphan and orphan.get('phase') != 'reserved'):
        # No local dispatch intent can certify this Relay lease as unsent.
        write(decision, dict(state='held', reason='uncertain_delivery', judgments=[], recovered_count=0,
                             receipt=None, available_at_utc=None))
        return read(decision)
    if orphan.get('phase') == 'reserved':
        lease = orphan
    else:
        scheduler.call('enqueue', dict(id=task, jobId=job, eligibleAt=0))
        deadline = clock() + protocol['effective_settings']['transport_no_progress_seconds']
        while not stopped() and clock() < deadline:
            response = scheduler.call('admit', job)
            if response['status'] == 'protected_stop':
                write(folder/'blocked.json', dict(state='protected_stop', at_utc=now()))
                scheduler.call('cancel', task)
                return None
            if response['status'] == 'admitted':
                lease = response['lease']
                break
            sleep(.25)
        else:
            scheduler.call('cancel', task)
            return None
    if lease['taskId'] != task:
        raise ValueError('Relay admitted a different backup task')
    if stopped():
        scheduler.call('release', lease['id'], dict(kind='cancelled_before_send'))
        return None
    provenance = dict(policy=VERSION, backup_id=job, primary_request_id=plan['primary_request_id'],
                      primary_receipt_sha256=plan['primary_receipt_sha256'], protocol_sha256=sha(run/'protocol.json'))
    write(dispatch, dict(lease_id=lease['id'], provenance=provenance, at_utc=now()))
    try:
        transmit(run, folder, protocol, policy, plan, scheduler, lease, provenance)
    except (OSError, RuntimeError, ValueError) as exc:
        write(folder/'dispatch_error.json', dict(at_utc=now(), error_type=type(exc).__name__))
    finally:
        # The adapter releases its lease. This also covers a failure before it starts.
        try:
            scheduler.call('release', lease['id'], dict(kind='uncertain_delivery'))
        except (OSError, RuntimeError, ValueError):
            write(folder/'relay_release_pending.json', dict(at_utc=now(), lease_id=lease['id']))
    result = reconcile(folder, plan, run, protocol, policy, contract=contract)
    write(decision, result)
    return result


def state_view(root, policy):
    if policy is None:
        return None
    batches = Counter()
    affected = recovered = 0
    recovered_ids = []
    for path in sorted((root/'batches').glob('*/plan.json')):
        folder = path.parent
        plan = read(path)
        affected += len(plan['source_ids'])
        if (folder/'outcome.json').exists():
            result = read(folder/'outcome.json')
            batches[result['state']] += 1
            recovered += result['recovered_count']
            recovered_ids.extend(item['judgment']['source_id'] for item in result['judgments'])
        elif (folder/'dispatch.json').exists():
            batches['in_flight_or_unknown'] += 1
        elif (folder/'blocked.json').exists():
            batches['protected_stop'] += 1
        else:
            batches['queued'] += 1
    if root.name == RECOVERY and not (root/'authorization.json').is_file():
        plan = read(root/'plan.json')
        affected = plan['backup_count']
        batches = Counter(awaiting_execution_approval=1)
    return dict(policy_version=VERSION, model=MODEL, reasoning='low', affected_headlines=affected,
                recovered_headlines=recovered, unresolved_headlines=affected-recovered,
                batches=dict(batches), recovered_source_ids=recovered_ids)


def merge(run, root, protocol, policy, *, write_outputs=False):
    """Validate the saved mixed result against the audited original checkpoint."""
    summary, inputs, checkpoint = audited(run, protocol)
    judgments, provenance = {}, {}
    primary = protocol['effective_settings']
    expected = {r['id']: r for r in checkpoint}
    for row in checkpoint:
        if row['status'] == 'accepted':
            sid = row['id']
            judgments[sid] = json.loads(row['judgment'])
            attempt = json.loads(row['provenance'])
            provenance[sid] = dict(source_id=sid, origin='primary', backend=primary['backend'],
                model=primary['model'], reasoning=primary['reasoning'], attempt=attempt,
                available_at_utc=attempt.get('available_at_utc') or summary['at_utc'])
    at = [summary['at_utc']]
    state = State(run, readonly=True)
    try:
        requests = {row['token']: row for row in state.requests('done')}
    finally:
        state.close()
    for path in sorted((root/'batches').glob('*/plan.json')):
        folder = path.parent
        if not (folder/'dispatch.json').exists() or not (folder/'outcome.json').exists():
            continue
        plan = read(path)
        if primary_rejection(run, protocol, requests[plan['primary_token']], expected) != plan:
            raise ValueError('Backup plan differs from the original held request')
        saved = read(folder/'outcome.json')
        if not saved['judgments']:
            continue
        result = reconcile(folder, plan, run, protocol, policy)
        if saved != result:
            raise ValueError('Saved backup acceptance differs from its native receipt')
        for item in result['judgments']:
            row = item['judgment']
            sid = row['source_id']
            original = expected[sid]
            if (sid in judgments or sid not in plan['source_ids'] or original['status'] != 'held'
                    or original['scope'] != 'request_rejected' or row['text'] != original['text']):
                raise ValueError('Backup would replace a primary judgment or accept a different original')
            judgments[sid] = row
            provenance[sid] = dict(source_id=sid, origin='sonnet_backup', backend='claude_cli', model=MODEL,
                reasoning='low', available_at_utc=result['available_at_utc'], primary_request_id=plan['primary_request_id'],
                primary_receipt_sha256=plan['primary_receipt_sha256'], backup_receipt=result['receipt'],
                backup_id=folder.name, validation=dict(recovery=result.get('recovery'), text_echo=item.get('text_echo_recovery')))
        at.append(result['available_at_utc'])
    from datetime import datetime
    stamp = max(at, key=datetime.fromisoformat)
    ordered = [row['source_id'] for row in inputs if row['source_id'] in judgments]
    records, lineage = [judgments[sid] for sid in ordered], [provenance[sid] for sid in ordered]
    result = dict(version=VERSION, total=len(inputs), accepted=len(ordered), pending=len(inputs)-len(ordered),
                  available_at_utc=stamp, protocol_sha256=sha(run/'protocol.json'))
    target = root/POOL
    manifest = target/'SUMMARY.json'
    if write_outputs:
        if not result['pending']:
            write_rows(target/'judgments.jsonl', records)
            write_rows(target/'judgment_provenance.jsonl', lineage)
            result['files'] = {name: sha(target/name) for name in ('judgments.jsonl', 'judgment_provenance.jsonl')}
            write(manifest, result)
        write(root/'completion.json', result)
    elif manifest.is_file():
        saved = read(manifest)
        files = {name: sha(target/name) for name in ('judgments.jsonl', 'judgment_provenance.jsonl')}
        if (saved != dict(result, files=files) or rows(target/'judgments.jsonl') != records
                or rows(target/'judgment_provenance.jsonl') != lineage):
            raise ValueError('Saved processed judgments differ from verified receipts')
    else:
        return None
    return result, records, target


def location(run):
    protocol = read(run/'protocol.json')
    policy = protocol.get('sonnet_1301_backup')
    if policy:
        return run/ROOT, policy
    recovery = run.parent.parent/RECOVERY
    path = recovery/'plan.json'
    if run.parent.name == 'judge' and path.is_file():
        plan = read(path)
        if (plan['seal'] != digest({k: v for k, v in plan.items() if k != 'seal'})
                or plan['primary_protocol_sha256'] != sha(run/'protocol.json') or plan['run'] != str(run.resolve())):
            raise ValueError('Recovery plan differs from this frozen Judge')
        return recovery, plan['policy']
    return run/ROOT, None
