"""Append-only recovery of Weekly Gold Background results from frozen receipts."""
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path

from llm_backend.adapters.python_api_relay_v1 import wire_body
from llm_backend.execution import VERSION as EXECUTOR_VERSION, build_body, dependency_hashes
from llm_backend.files import digest, now
from llm_backend.parsing import parse_stream, recover_json_object
from worldview_create import evidence_selection as selection
from worldview_create.background_job_v21 import VERSION as PARENT_VERSION
from worldview_create.background_recovery_v1 import CORRECTION_INSTRUCTIONS, recover_completed
from worldview_judge.job import frozen_protocol

from . import external_jobs as jobs, workflow_settings as settings
from .weekly_wind_sources import clock

VERSION = 'weekly-gold-background-recovery-v1'
SAFE_ERRORS = {'ETIMEDOUT', 'ECONNREFUSED', 'ENOTFOUND', 'PermissionError', 'TimeoutError',
               'ConnectionError', 'ConnectionResetError', 'Shared authentication/quota stop',
               'Scheduler admission deadline'}
PHASES = {'prepare', 'connect', 'send', 'headers', 'streaming'}
VALIDATOR_FILES = ('llm_backend/execution.py', 'llm_backend/parsing.py',
                   'worldview_create/background_recovery_v1.py', 'worldview_create/evidence_selection.py',
                   'worldview_judge/light_output_recovery_v1.py', 'worldview_judge/light_contract_v27.py',
                   'src/twits_mcp/workflow_settings.py')


def reference(path, project):
    return dict(path=path.resolve().relative_to(project).as_posix(), sha256=jobs.sha(path))


def request_spec(config, prompt, batch, provenance):
    system = prompt + (CORRECTION_INSTRUCTIONS if provenance['phase'].endswith('correction') else '')
    messages = [dict(role='system', content=system),
                dict(role='user', content=settings.encoded(selection.headline_payload(batch)).decode())]
    return dict(executor_version=EXECUTOR_VERSION, config=asdict(config), body=build_body(config, messages),
                provenance=provenance, dependency_hashes=dependency_hashes(config.backend), injected_transport=True)


def verified_request(folder, spec):
    rid = digest(spec)
    request_path = folder / 'request.json'
    if not request_path.is_file():
        return None
    request = jobs.read(request_path)
    if request['request_id'] != rid or folder.name != rid or request['request'] != spec:
        raise ValueError('Gold Background recovery request differs from the frozen batch')
    path = folder / 'result.json'
    if not path.is_file():
        return None
    record = jobs.read(path)
    if (record['request_id'] != rid or record['request'] != spec or
            record.get('record_hash') != digest({k: v for k, v in record.items() if k != 'record_hash'})):
        raise ValueError('Gold Background recovery result seal or request mismatch')
    return record


def saved_response(folder, spec, batch, project):
    record = verified_request(folder, spec)
    receipt = folder / 'attempt.json'
    if not (folder / 'request.json').is_file():
        return None
    children = sorted((folder / 'attempt').glob('connection_*.json'))
    aggregate = receipt.is_file()
    if not aggregate:
        # A child response can be durable before its stage-level aggregation.
        if not children or (record and record['attempt'].get('delivery_status') != 'unknown'):
            return None
        receipt = children[-1]
    api = jobs.read(receipt)
    if (api.get('task_hash') != digest(spec) or api.get('body') != spec['body'] or
            api.get('http_status') != 200 or api.get('delivery_status') != 'http_response_received' or api.get('timed_out')):
        return None
    # A transport receipt can survive a crash before the executor commits result.json.
    if record and record['attempt'] != api and record['attempt'].get('delivery_status') != 'unknown':
        raise ValueError('Gold Background response and execution receipt disagree')
    root = receipt.with_suffix('')
    text, stream, audit = (root / name for name in ('response_text.txt', 'response.sse', 'audit.jsonl'))
    if not all(p.is_file() for p in (text, stream, audit)):
        return None
    events = read_rows(audit)
    if not any(event.get('event') == 'model_response' and event.get('status') == 200 for event in events):
        return None
    if not any(event.get('event') == 'response_finished' for event in events):
        return None
    outbound = (children[-1].with_suffix('') if aggregate and children else root) / 'outbound_body.json'
    if not outbound.is_file() or jobs.read(outbound) != wire_body(spec['body']):
        return None
    answer, raw, metadata = parse_stream(stream.read_text(encoding='utf-8', errors='replace'))
    if metadata.get('stop_reason') != 'end_turn' or answer != text.read_text(encoding='utf-8'):
        return None
    if raw is None and api['raw'] is not None:
        try:
            raw, _ = recover_json_object(answer)
        except ValueError:
            return None
    if raw != api['raw']:
        return None
    available = api['available_at_utc']
    clock(available)
    outcome = recover_completed(answer, batch)
    for row in outcome['valid']:
        row.update(execution_request_id=digest(spec), selection_available_at_utc=available)
    paths = [folder / 'request.json', receipt, text, stream, audit, outbound]
    if record:
        paths.append(folder / 'result.json')
    return outcome, [reference(path, project) for path in paths]


def read_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def transport_status(folder, record):
    api = record['attempt'] if record else {}
    status = api.get('http_status')
    audit = folder / 'attempt/audit.jsonl'
    events = read_rows(audit) if audit.is_file() else []
    failures = [e for e in events if e.get('event') == 'transport_error']
    phases = list(dict.fromkeys(e['phase'] for e in failures if e.get('phase') in PHASES))
    code = api.get('transport_error_code') or api.get('error')
    if code not in SAFE_ERRORS:
        code = None
    connections = api.get('connection_attempts', 0)
    protected = (status in (401, 402, 403) or (status == 429 and str(api.get('code')) != '1302')
                 or code == 'Shared authentication/quota stop')
    if protected:
        classification = 'protected_stop'
    elif status == 200 and api.get('delivery_status') == 'http_response_received' and not api.get('timed_out'):
        classification = 'completed_response'
    elif status is not None and status != 200:
        classification = 'request_rejected' if status == 400 else 'http_failure'
    elif (api.get('delivery_status') == 'not_sent' and connections and len(failures) == connections
          and all(e.get('safePreSend') is True and e.get('phase') == 'connect' for e in failures)
          and not any(e.get('event') in ('model_response', 'response_headers', 'response_chunk') for e in events)):
        classification = 'proven_pre_send'
    else:
        classification = 'unknown_delivery'
    return dict(classification=classification, transport_phase=phases[-1] if phases else
                'response' if status is not None else 'unknown', transport_phases=phases,
                error_summary=code or (f'HTTP {status}' if status is not None and status != 200 else None),
                connection_attempts=connections,
                pre_send_failures=sum(e.get('safePreSend') is True and e.get('phase') == 'connect' for e in failures))


def saved_chain(folder, spec, batch, project, config, prompt, corrections):
    response = saved_response(folder, spec, batch, project)
    if response is None:
        return None
    outcome, proof = response
    accepted = outcome['valid']
    remaining = outcome['pending']
    origin = spec['provenance']
    phase = 'seed_correction' if origin['phase'].startswith('seed') else 'correction'
    for number in range(origin['round'] + 1, corrections + 1):
        if not remaining:
            break
        ids = {row['source_id'] for row in remaining}
        pending = [row for row in batch if row['source_id'] in ids]
        next_spec = request_spec(config, prompt, pending, dict(phase=phase, round=number, batch=origin['batch']))
        correction = saved_response(folder.parent / digest(next_spec), next_spec, pending, project)
        if correction is None:
            break
        outcome, receipts = correction
        accepted.extend(outcome['valid'])
        proof.extend(receipts)
        remaining = outcome['pending']
    return accepted, remaining, proof


def recover(run, registry, project, *, at=now):
    """Use durable local responses, including an exact recorded correction chain."""
    summary_path = run / 'summary.json'
    if not summary_path.is_file():
        return None
    root = run.parent / VERSION
    descriptor_path = root / 'accepted_background.json'
    protocol = frozen_protocol(run)
    if (protocol['asset'], protocol['version'], protocol['api_transport']) != ('gold', PARENT_VERSION, 'python_api'):
        return None
    summary = jobs.read(summary_path)
    source_root = Path(__file__).resolve().parents[2]
    compatible_validator = all(protocol['frozen_files'].get('runtime/' + name) == jobs.sha(source_root / name)
                               for name in VALIDATOR_FILES)
    for name in ('decisions.jsonl', 'pending.jsonl'):
        if jobs.sha(run / name) != summary['files'][name]:
            raise ValueError('Gold Background recovery parent output hash mismatch')
    if descriptor_path.is_file():
        lineage = jobs.read(descriptor_path)['lineage']
        audit_path = root / 'audit.json'
        if (lineage['parent_summary'] != reference(summary_path, project)
                or lineage['audit'] != reference(audit_path, project)):
            raise ValueError('Completed Gold Background recovery lineage changed')
        return descriptor_path
    _, manifest, inputs, config = selection.verified(run / 'selection')
    prompt = (run / 'selection/selection_prompt.txt').read_text(encoding='utf-8')
    sources = {row['source_id']: row for row in inputs['sources']}
    original = {row['source_id']: row for row in read_rows(run / 'decisions.jsonl')}
    pending = {row['source_id']: row for row in read_rows(run / 'pending.jsonl')}
    if (len(sources) != manifest['source_count'] or len(original) != summary['accepted']
            or len(pending) != summary['pending'] or original.keys() & pending.keys()
            or original.keys() | pending.keys() != sources.keys()):
        raise ValueError('Gold Background recovery cohort differs from the frozen input')
    recovered, statuses = {}, []
    requests = run / 'execution/requests/requests'
    attempts = run / 'execution/attempts'
    for intent_path in sorted(attempts.glob('*.intent.json')):
        intent = jobs.read(intent_path)
        task = intent_path.name.removesuffix('.intent.json')
        batch = [sources[sid] for sid in intent['source_ids']]
        spec = request_spec(config, prompt, batch, dict(phase=intent['phase'], round=intent['round'], batch=int(task[-5:])))
        rid = digest(spec)
        folder = requests / rid
        record = verified_request(folder, spec)
        status = transport_status(folder, record)
        if status['classification'] == 'completed_response' and compatible_validator:
            response = saved_response(folder, spec, batch, project)
            if response:
                parsed, _ = response
                if parsed['pending']:
                    status['error_summary'] = 'Completed output requires GLM correction'
                elif parsed['json_recovery'] and parsed['json_recovery'].get('edits'):
                    status['error_summary'] = 'Completed output recovered by local JSON repair'
            else:
                status['error_summary'] = 'Completed HTTP response has no verified saved output'
        statuses.append(dict(task=task, request_id=rid, source_count=len(batch),
                             max_connect_attempts=protocol['effective_settings']['max_connect_attempts'], **status))
        gap = [row for row in batch if row['source_id'] in pending and row['source_id'] not in recovered]
        if not gap or status['classification'] != 'unknown_delivery':
            continue
        if not compatible_validator:
            statuses[-1].update(recovery='held', held_reason='Frozen Background validator differs from the recovery runtime')
            continue
        # A saved result is eligible by exact request identity, including its initial
        # batch and stage. Subsequent corrections must bind the validator's unresolved subset.
        folders = [folder, *sorted(registry.glob(f'*/background-*/run/execution/requests/requests/{rid}'))]
        for candidate in dict.fromkeys(folders):
            try:
                chain = saved_chain(candidate, spec, batch, project, config, prompt, protocol['max_corrections'])
            except (OSError, KeyError, ValueError):
                continue
            if chain is None or chain[1]:
                continue
            decisions, _, proof = chain
            eligible = {row['source_id'] for row in gap}
            recovered.update((row['source_id'], row) for row in decisions if row['source_id'] in eligible)
            statuses[-1].update(recovery='reused_exact_saved_response', receipts=proof)
            break
        else:
            statuses[-1].update(recovery='held', error_summary=status['error_summary'] or 'Delivery could not be established',
                                held_reason='No matching complete validated saved response')

    audit = dict(version=VERSION, adapter_sha256=jobs.sha(__file__), parent_protocol=reference(run / 'protocol.json', project),
                 original_accepted=len(original), saved_recovered=len(recovered), pending=len(pending)-len(recovered), batches=statuses)
    root.mkdir(exist_ok=True)
    jobs.write(root / 'audit.json', audit)
    if not pending or pending.keys() != recovered.keys():
        return None
    decisions = [original[sid] if sid in original else {**row, **recovered[sid]} for sid, row in sources.items()]
    selection.write_rows(root / 'decisions.jsonl', decisions)
    selection.write_rows(root / 'pending.jsonl', [])
    available = max([at(), *(row['selection_available_at_utc'] for row in decisions)], key=clock)
    merged = dict(summary, status='completed', accepted=len(decisions), pending=0, pipeline_version=VERSION,
                  recovered_count=len(recovered),
                  counts=dict(Counter(row['decision'] for row in decisions)), available_at_utc=available,
                  files={name: jobs.sha(root / name) for name in ('decisions.jsonl', 'pending.jsonl')})
    jobs.write(root / 'summary.json', merged)
    profile = jobs.read(run / 'processing/asset_profile.json')
    descriptor = dict(schema='background-job-output-v1', status='complete', published=False,
        revision='recovery-' + jobs.sha(root / 'audit.json')[:16], instrument=profile['instrument'], channel=profile['channel'],
        channel_id=profile['channel_id'], scope=merged['scope'], available_at_utc=available, pipeline_version=VERSION,
        summary=reference(root / 'summary.json', project), decisions=reference(root / 'decisions.jsonl', project),
        message_filter=jobs.read(run / 'processing/filter_provenance.json'),
        lineage=dict(audit=reference(root / 'audit.json', project), parent_summary=reference(summary_path, project)))
    jobs.write(descriptor_path, descriptor)
    return descriptor_path
