"""Versioned, Relay-backed Background output recovery. Preparation is offline."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from llm_backend.execution import ExecutionFailure, UnresolvedRequest, execute
from llm_backend.files import digest, save
from llm_backend.parsing import recover_json_object, recover_numeric_id_quote
from llm_backend.relay_backend_v5 import freeze, key_path, verify
from llm_backend.relay_stage_transport_v7 import ZCodeCLI
from llm_backend.relay_transport import resolve_transport
from twits_mcp import workflow_settings as settings
from worldview_judge.light_output_recovery_v1 import decode
from worldview_judge.unattended_state_v2 import run_lock

from . import evidence_selection as selection

VERSION = 'background-recovery-v1'
MAX_CORRECTIONS = 3
WORKER_CEILING = 10
CORRECTION_INSTRUCTIONS = (
    '\n\nCorrection pass. Judge each supplied source independently. '
    'Return every supplied numeric ID exactly once with only id, reason, and decision. '
    'Decision must be exactly include, exclude, or uncertain. '
    'Put any admission-route label in the reason only.'
)
PROJECT = settings.PROJECT


def client_files():
    # Pin client/transport Python dependencies without freezing the Relay server or runtime.
    files = [Path(__file__), Path(selection.__file__), Path(settings.__file__),
             PROJECT / 'worldview_judge/light_output_recovery_v1.py',
             PROJECT / 'worldview_judge/light_contract_v27.py',
             PROJECT / 'worldview_judge/unattended_state_v2.py']
    files.extend(p for p in (PROJECT / 'llm_backend').rglob('*.py')
                 if not {'releases', 'runtime', '__pycache__'}.intersection(p.relative_to(PROJECT).parts))
    return {p.relative_to(PROJECT).as_posix(): selection.sha(p) for p in sorted(files)}


def prepare(run):
    run = Path(run).resolve()
    frozen = settings.verify_snapshot(run)
    if (frozen['workflow'], frozen['workflow_version']) != ('asset_background', 'generic_asset_v6_2_5_draft'):
        raise ValueError('Prepare a v6.2.5 Background settings snapshot first')
    root, manifest, _, config = selection.verified(run / 'selection')
    if config.backend != 'zcode_cli' or manifest['scope']['output_layout'] != selection.REASON_LAYOUT:
        raise ValueError('Recovery v1 requires ZCode and the ID/reason/decision contract')
    effective = frozen['effective_settings']
    if (config.model, config.reasoning_effort, manifest['batch_size']) != (
            effective['model'], effective['reasoning'], effective['batch_size']):
        raise ValueError('Selection differs from frozen settings')
    policy = settings.read(PROJECT / 'config/workflow_request_recovery_v1.json')
    transport = resolve_transport()
    if transport != 'python_api':
        raise ValueError('Recovery v1 requires the Python API transport')
    protocol = {
        'version': VERSION,
        'snapshot_sha256': selection.sha(run / 'settings/manifest.json'),
        'selection_sha256': selection.sha(root / 'manifest.json'),
        'binding': freeze(effective), 'transport': transport,
        'worker_ceiling': WORKER_CEILING, 'max_corrections': MAX_CORRECTIONS,
        'transport_policy': policy, 'relay_contract': 'relay-rpc-v1',
        'client_sha256': client_files(),
    }
    folder = run / VERSION
    folder.mkdir(exist_ok=False)
    save(folder / 'protocol.json', {'protocol': protocol, 'sha256': digest(protocol)})
    return protocol


def recover_completed(text, sources):
    """Recover container syntax and validate rows without guessing IDs or decisions."""
    try:
        raw, proof = decode(text)
    except ValueError:
        try:
            raw, proof = recover_json_object(text)
        except ValueError:
            try:
                raw, proof = recover_numeric_id_quote(text, list(selection.numeric_source_id_map(sources)))
            except ValueError:
                raw, proof = None, None
    valid, pending, anomalies = selection.partition_selection(raw, sources, output_layout=selection.REASON_LAYOUT)
    return {'valid': valid, 'pending': pending, 'anomalies': anomalies, 'json_recovery': proof}


def process_rounds(sources, batch_size, max_corrections, workers, attempt):
    """Keep successful decisions and correct only completed-output failures."""
    source_map = {source['source_id']: source for source in sources}
    if len(source_map) != len(sources):
        raise ValueError('Duplicate Background sources')
    accepted, pending, held, attempts = {}, {}, {}, {}
    if not sources:
        return accepted, pending, held, attempts

    def absorb(outcome, batch, phase):
        if outcome.get('untouched'):
            return
        for source in batch:
            sid = source['source_id']
            pending.pop(sid, None)
            if phase.endswith('correction') and outcome.get('correction_submitted'):
                attempts[sid] = attempts.get(sid, 0) + 1
        for row in outcome['valid']:
            accepted[row['source_id']] = row
        for row in outcome['pending']:
            pending[row['source_id']] = row
        for row in outcome['held']:
            held[row['source_id']] = row

    def waves(phase, number, selected):
        batches = [selected[i:i + batch_size] for i in range(0, len(selected), batch_size)]
        with ThreadPoolExecutor(max_workers=workers) as pool:
            submitted = [(batch, pool.submit(attempt, phase, number, index, batch))
                         for index, batch in enumerate(batches)]
            for batch, future in submitted:
                absorb(future.result(), batch, phase)

    seed = sources[:batch_size]
    absorb(attempt('seed', 0, 0, seed), seed, 'seed')
    for number in range(1, max_corrections + 1):
        if not pending:
            break
        batch = [source_map[sid] for sid in pending]
        absorb(attempt('seed_correction', number, 0, batch), batch, 'seed_correction')
    if all(row['source_id'] in accepted for row in seed):
        waves('initial', 0, sources[batch_size:])
        for number in range(1, max_corrections + 1):
            if not pending:
                break
            waves('correction', number, [source_map[sid] for sid in pending])
    return accepted, pending, held, attempts


def run_recovery(run, *, resume=False):
    run = Path(run).resolve()
    folder = run / VERSION
    with run_lock(folder):
        return _run_locked(run, folder, resume=resume)


def _run_locked(run, folder, *, resume):
    seal = settings.read(folder / 'protocol.json')
    protocol = seal['protocol']
    root, manifest, inputs, config = selection.verified(run / 'selection')
    settings.verify_snapshot(run)
    if (seal['sha256'] != digest(protocol) or protocol['version'] != VERSION
            or protocol['selection_sha256'] != selection.sha(root / 'manifest.json')
            or protocol['snapshot_sha256'] != selection.sha(run / 'settings/manifest.json')
            or any(selection.sha(PROJECT / path) != sha for path, sha in protocol['client_sha256'].items())):
        raise ValueError('Frozen Background recovery protocol changed')
    verify(protocol['binding'])
    started = folder / 'started.json'
    if started.exists() != resume:
        raise ValueError('Use run for a new recovery job or explicit resume for an existing one')
    if (folder / 'summary.json').exists():
        summary = settings.read(folder / 'summary.json')
        if any(selection.sha(folder / name) != sha for name, sha in summary['output_sha256'].items()):
            raise ValueError('Background recovery outputs changed')
        return summary
    key = key_path(protocol['binding'], PROJECT)
    if not key.is_file():
        raise ValueError('Configured API key file is missing')
    save(started, {'protocol_sha256': seal['sha256']})
    try:
        settings.mark_run_used(run)
    except Exception as exc:
        save(folder / 'settings_usage_error.json', {'error_type': type(exc).__name__})

    prompt = (root / 'selection_prompt.txt').read_text(encoding='utf8')
    sources = inputs['sources']
    stopped = Event()
    if any(settings.read(path).get('protected_stop') for path in (folder / 'attempts').glob('*.json')):
        stopped.set()
    execution = folder / 'execution'

    def attempt(phase, number, index, batch):
        task = {'phase': phase, 'round': number, 'batch': index}
        checkpoint = folder / 'attempts' / f'{phase}_{number}_{index:05}.json'
        expected_ids = [row['source_id'] for row in batch]
        if checkpoint.exists():
            outcome = settings.read(checkpoint)
            if outcome['source_ids'] != expected_ids:
                raise ValueError('Frozen correction inputs changed')
            if outcome.get('protected_stop'):
                stopped.set()
            return outcome
        outcome = {'source_ids': expected_ids, 'valid': [], 'pending': [], 'held': []}
        if stopped.is_set():
            return {**outcome, 'untouched': True}
        transport = ZCodeCLI(binding=protocol['binding'], runtime=str(PROJECT / 'llm_backend/runtime'),
                            scheduler_policy=protocol['transport_policy'],
                            job_id=digest({'run': str(run), **task}), transport=protocol['transport'],
                            max_connect_attempts=protocol['transport_policy']['maxConnectionAttempts'])
        system_prompt = prompt + CORRECTION_INSTRUCTIONS if phase.endswith('correction') else prompt
        messages = [{'role': 'system', 'content': system_prompt},
                    {'role': 'user', 'content': settings.encoded(selection.headline_payload(batch)).decode()}]
        try:
            record = execute(config, messages, root=execution, provenance=task, key_file=key, transport=transport).record
        except ExecutionFailure as exc:
            record = exc.record
        except UnresolvedRequest:
            record = {'attempt': {'delivery_status': 'unknown'}}
        request_id = record.get('request_id')
        api = record['attempt']
        status, code = api.get('http_status'), api.get('code')
        outcome['request_id'] = request_id
        outcome['correction_submitted'] = bool(request_id) and api.get('delivery_status') != 'not_sent'
        if (status == 200 and api.get('delivery_status') == 'http_response_received'
                and not api.get('timed_out') and request_id):
            path = execution / 'requests' / request_id / 'attempt/response_text.txt'
            if path.is_file():
                outcome.update(recover_completed(path.read_text(encoding='utf8'), batch))
            else:
                outcome['held'] = [{'source_id': sid, 'processing_status': 'response_artifact_missing'} for sid in expected_ids]
        else:
            protected = status in (401, 402, 403) or (status == 429 and code != '1302') or (
                not status and api.get('error') == 'Shared authentication/quota stop')
            if protected:
                stopped.set()
            reason = ('protected_stop' if protected else 'rate_limited' if status == 429
                      else 'request_rejected' if status == 400 else 'incomplete_delivery' if api.get('timed_out')
                      else api.get('delivery_status', 'unknown'))
            outcome.update(protected_stop=protected, held=[
                {'source_id': sid, 'processing_status': reason, 'http_status': status, 'code': code}
                for sid in expected_ids])
        for row in outcome['valid']:
            row['execution_request_id'] = request_id
            row['selection_available_at_utc'] = record['available_at_utc']
        save(checkpoint, outcome)
        return outcome

    accepted, pending, held, attempts = process_rounds(
        sources, manifest['batch_size'], protocol['max_corrections'], protocol['worker_ceiling'], attempt)
    decisions = [{**row, **accepted[row['source_id']]} for row in sources if row['source_id'] in accepted]
    selection.write_rows(folder / 'decisions.jsonl', decisions)
    decision_files = {'include': 'selected.jsonl', 'exclude': 'excluded.jsonl', 'uncertain': 'uncertain.jsonl'}
    for decision, filename in decision_files.items():
        selection.write_rows(folder / filename, [row for row in decisions if row['decision'] == decision])
    selection.write_rows(folder / 'pending.jsonl',
        [{**row, 'correction_attempts': attempts.get(row['source_id'], 0),
          **pending.get(row['source_id'], held.get(row['source_id'], {'processing_status': 'untouched'}))}
         for row in sources if row['source_id'] not in accepted])
    output_files = ['decisions.jsonl', 'pending.jsonl', *decision_files.values()]
    summary = {'status': 'completed' if len(accepted) == len(sources) else 'completed_with_unresolved',
               'accepted': len(accepted), 'held': len(held), 'output_pending': len(pending),
               'untouched': len(sources) - len(accepted) - len(pending) - len(held),
               'output_sha256': {name: selection.sha(folder / name) for name in output_files}}
    save(folder / 'summary.json', summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run', 'resume'))
    parser.add_argument('--settings-run', required=True, type=Path)
    args = parser.parse_args()
    result = prepare(args.settings_run) if args.action == 'prepare' else run_recovery(
        args.settings_run, resume=args.action == 'resume')
    print(settings.encoded(result).decode(), end='')
