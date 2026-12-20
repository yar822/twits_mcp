"""Finite universal Background research runner; explicit asset configuration. All preparation is offline."""
import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import subprocess
import sys
from threading import Event

from llm_backend.execution import execute, ExecutionFailure, UnresolvedRequest
from llm_backend.files import digest, save, now
from twits_mcp import workflow_settings as settings
from twits_mcp.workflow_selection import load, snapshot, freeze_runtime
from worldview_judge.unattended_state_v2 import run_lock
from . import evidence_selection as selection
from .background_recovery_v1 import process_rounds, recover_completed, CORRECTION_INSTRUCTIONS

VERSION = 'universal-background-runner-v1.4-selected-terminal-client'


def sha(path):
    return selection.sha(path)


def prepare(run, instrument, start, end, *, configuration=None, reuse_manifest=None, project=settings.PROJECT):
    run, project = Path(run).resolve(), Path(project).resolve()
    config = load(configuration, project=project)
    workflow = config['instruments'][instrument]['workflows']['asset_background']
    selected = workflow['runner_resource']
    if config['resources'][selected]['sha256'] != sha(__file__):
        raise ValueError('Selected Background runner mismatch')
    effective = workflow['defaults']
    if (workflow['version'], effective['backend'], effective['model'], effective['reasoning']) != (
            'universal-background-selection-v1', 'zcode_cli', 'GLM-5.3', 'low'):
        raise ValueError('Universal Background requires explicit v1 / GLM-5.3 Low')
    resolved = snapshot(run, 'asset_background', instrument, configuration=config, project=project,
        scope=dict(start_utc=start, end_exclusive_utc=end, cutoff_exclusive_utc=end))
    from .evidence_candidates_universal_v11 import prepare_from_snapshot as candidates
    from .evidence_selection_universal_v1 import prepare_from_snapshot as select
    candidates(run, project=project)
    select(run, project=project)
    reuse_resource = resolved['asset_settings'].get('judgment_reuse_manifest_resource')
    if reuse_resource:
        if reuse_manifest is not None:
            raise ValueError('Reuse manifest already selected by frozen settings')
        resource = resolved['resources'][reuse_resource]
        if resource['snapshot'] != 'copy':
            raise ValueError('Copied reuse manifest required')
        reuse_manifest = settings.local_path(run, resource['run_path'])
    from .background_reuse_universal_v11 import freeze_reuse
    reuse = freeze_reuse(run, reuse_manifest, project=project)
    from llm_backend.relay_transport import resolve_transport
    from llm_backend.relay_backend_v5 import freeze
    protocol = dict(version=VERSION, project=str(project), asset=instrument, source=resolved['asset_settings']['source'],
        workflow_version=resolved['workflow_version'], effective_settings=effective,
        start_utc=start, end_exclusive_utc=end, cutoff_exclusive_utc=end,
        total_sources=settings.read(run / 'selection/manifest.json')['source_count'],
        reused_sources=reuse['reused'], new_sources=reuse['new_sources'],
        relay_backend=freeze(effective), scheduler_client_contract='relay-rpc-v1',
        api_transport=resolve_transport(settings.read(run / resolved['resources']['backend_relay_transport']['run_path'])['default_transport']),
        scheduler_policy=settings.read(run / resolved['resources']['backend_scheduler_profile']['run_path']),
        max_corrections=3, worker_ceiling=effective['concurrency'], published=False)
    from .background_terminal_reconcile_v1 import prepare_seed
    protocol['seed_reconciliation'] = prepare_seed(run, resolved, project=project)
    freeze_runtime(run, project)
    bootstrap = '''import hashlib,json,sys
from pathlib import Path
run=Path(sys.argv[1]).resolve()
raw=(run/'protocol.json').read_bytes()
if hashlib.sha256(raw).hexdigest()!=(run/'protocol.sha256').read_text().strip():raise ValueError('Background protocol changed')
for name,h in json.loads(raw)['frozen_files'].items():
 p=(run/name).resolve()
 if not p.is_relative_to(run) or hashlib.sha256(p.read_bytes()).hexdigest()!=h:raise ValueError('Background frozen file changed')
sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
from worldview_create.background_job_universal_v14 import process
result=process(run,resume=sys.argv[2]=='resume')
print(json.dumps(result))
raise SystemExit(2 if result['pending'] else 0)
'''
    (run / 'runtime/bootstrap.py').write_text(bootstrap, encoding='utf8')
    protocol['frozen_files'] = {p.relative_to(run).as_posix(): sha(p) for p in run.rglob('*')
                                if p.is_file() and '__pycache__' not in p.parts}
    save(run / 'protocol.json', protocol)
    (run / 'protocol.sha256').write_text(sha(run / 'protocol.json'))
    return dict(status='prepared', version=VERSION, total_sources=protocol['total_sources'], new_model_calls=0)


def verify(run):
    from worldview_judge.job import frozen_protocol
    run = Path(run).resolve()
    protocol = frozen_protocol(run)
    if protocol['version'] != VERSION:
        raise ValueError('Unsupported Background protocol')
    settings.verify_snapshot(run, project=protocol['project'])
    selection.verified(run / 'selection')
    return protocol


def process(run, *, resume=False, execute_fn=None):
    run = Path(run).resolve()
    protocol = verify(run)
    folder = run / 'execution'; folder.mkdir(exist_ok=True)
    with run_lock(folder):
        started = folder / 'started.json'
        if started.exists() != resume:
            raise ValueError('Use explicit first run or resume; do not duplicate Background launch')
        summary_path = run / 'summary.json'
        if summary_path.exists():
            summary = settings.read(summary_path)
            for name, expected in summary['files'].items():
                if sha(run / name) != expected:
                    raise ValueError('Background output changed')
            if not summary['pending'] and not (run / 'accepted_background.json').exists():
                export_descriptor(run, protocol, summary)
            return summary
        if not started.exists():
            save(started, dict(started_at_utc=now(), protocol_sha256=sha(run / 'protocol.json')))
        with (folder / 'invocations.jsonl').open('a', encoding='utf8') as stream:
            stream.write(json.dumps(dict(at_utc=now(), resume=resume)) + '\n')
        try:
            settings.mark_run_used(run, project=protocol['project'])
        except Exception as exc:
            save(run / 'usage_tracking_warning.json', dict(error_type=type(exc).__name__))
        _, manifest, inputs, config = selection.verified(run / 'selection')
        prompt = (run / 'selection/selection_prompt.txt').read_text(encoding='utf8')
        attempts = folder / 'attempts'; attempts.mkdir(exist_ok=True)
        stopped = Event()
        if any(settings.read(p).get('protected_stop') for p in attempts.glob('*.outcome.json')):
            stopped.set()
        from llm_backend.relay_backend_v5 import key_path
        key = key_path(protocol['relay_backend'], protocol['project'])
        from llm_backend.relay_stage_transport_background_v2 import ZCodeCLI
        group = 0
        def attempt(phase, number, index, batch):
            label = (f'group_{group}_' if group else '') + f'{phase}_{number}_{index:05}'
            checkpoint = attempts / (label + '.outcome.json')
            intent = attempts / (label + '.intent.json')
            ids = [r['source_id'] for r in batch]
            if checkpoint.exists():
                outcome = settings.read(checkpoint)
                if outcome.get('outcome_sha256') != digest({k:v for k,v in outcome.items() if k != 'outcome_sha256'}):
                    raise ValueError('Background recovery outcome hash mismatch')
                if outcome['source_ids'] != ids:
                    raise ValueError('Frozen Background recovery inputs changed')
                return outcome
            outcome = dict(source_ids=ids, valid=[], pending=[], held=[])
            if stopped.is_set():
                return {**outcome, 'untouched': True}
            if phase == 'seed' and group == 0 and protocol.get('seed_reconciliation'):
                recovered = settings.read(run / protocol['seed_reconciliation']['path'])
                if recovered['source_ids'] != ids: raise ValueError('Reconciled seed IDs differ')
                save(checkpoint, {**recovered, 'outcome_sha256': digest(recovered)})
                return recovered
            if intent.exists():
                if settings.read(intent)['source_ids'] != ids:
                    raise ValueError('Interrupted Background input mismatch')
                outcome['held'] = [dict(source_id=sid, processing_status='unknown_delivery') for sid in ids]
                outcome['correction_submitted'] = phase.endswith('correction')
                save(checkpoint, {**outcome, 'outcome_sha256': digest(outcome)})
                return outcome
            save(intent, dict(source_ids=ids, at_utc=now(), phase=phase, round=number))
            transport = ZCodeCLI(binding=protocol['relay_backend'], runtime=str(Path(protocol['project']) / 'llm_backend/runtime'),
                scheduler_policy=protocol['scheduler_policy'], job_id=digest(dict(run=str(run), task=label)),
                transport=protocol['api_transport'], max_connect_attempts=protocol['effective_settings']['max_connect_attempts'])
            messages = [dict(role='system', content=prompt + (CORRECTION_INSTRUCTIONS if phase.endswith('correction') else '')),
                        dict(role='user', content=settings.encoded(selection.headline_payload(batch)).decode())]
            try:
                record = (execute_fn or execute)(config, messages, root=folder / 'requests',
                    provenance=dict(phase=phase, round=number, batch=index), key_file=key, transport=transport).record
            except ExecutionFailure as exc:
                record = exc.record
            except UnresolvedRequest:
                record = dict(attempt=dict(delivery_status='unknown'))
            api = record['attempt']; request_id = record.get('request_id')
            outcome['request_id'] = request_id
            outcome['correction_submitted'] = bool(request_id) and api.get('delivery_status') != 'not_sent'
            if api.get('http_status') == 200 and api.get('delivery_status') == 'http_response_received' and not api.get('timed_out'):
                text = folder / 'requests/requests' / request_id / 'attempt/response_text.txt'
                if text.exists():
                    outcome.update(recover_completed(text.read_text(encoding='utf8'), batch))
                else:
                    outcome['held'] = [dict(source_id=sid, processing_status='response_artifact_missing') for sid in ids]
            else:
                status, code = api.get('http_status'), api.get('code')
                protected = status in (401, 402, 403) or (status == 429 and code != '1302')
                if protected:
                    stopped.set()
                reason = 'protected_stop' if protected else 'request_rejected' if status == 400 else 'unknown_delivery'
                outcome.update(protected_stop=protected, held=[dict(source_id=sid, processing_status=reason) for sid in ids])
            for row in outcome['valid']:
                row.update(execution_request_id=request_id, selection_available_at_utc=record['available_at_utc'])
            save(checkpoint, {**outcome, 'outcome_sha256': digest(outcome)})
            return outcome
        from .background_reuse_universal_v11 import read_reuse
        cached = read_reuse(run, inputs['sources'])
        fresh = [r for r in inputs['sources'] if r['source_id'] not in cached]
        accepted, pending, held, budgets = process_rounds(fresh, manifest['batch_size'],
            protocol['max_corrections'], protocol['worker_ceiling'], attempt)
        accepted = {**cached, **accepted}
        # A request-specific rejected/unknown seed is not a backend-wide stop.
        # Try a real seed on previously untouched sources only. Existing holds,
        # accepted responses and correction budgets never enter another group.
        remaining = [r for r in inputs['sources'] if r['source_id'] not in accepted.keys() | pending.keys() | held.keys()]
        while remaining and not stopped.is_set():
            group += 1
            good, technical, holds, consumed = process_rounds(remaining, manifest['batch_size'],
                protocol['max_corrections'], protocol['worker_ceiling'], attempt)
            if not (good or technical or holds):break
            accepted.update(good); pending.update(technical); held.update(holds); budgets.update(consumed)
            remaining = [r for r in remaining if r['source_id'] not in accepted.keys() | pending.keys() | held.keys()]
        decisions = [{**r, **accepted[r['source_id']]} for r in inputs['sources'] if r['source_id'] in accepted]
        unresolved = [{**r, **pending.get(r['source_id'], held.get(r['source_id'], dict(processing_status='untouched'))),
                       'correction_attempts': budgets.get(r['source_id'], 0)} for r in inputs['sources'] if r['source_id'] not in accepted]
        selection.write_rows(run / 'decisions.jsonl', decisions)
        selection.write_rows(run / 'pending.jsonl', unresolved)
        summary = dict(status='completed' if not unresolved else 'completed_with_unresolved', pending=len(unresolved),
            candidate_count=len(inputs['sources']), accepted=len(decisions), counts=dict(Counter(r['decision'] for r in decisions)),
            scope=settings.read(run / 'settings/resolved_settings.json')['scope'],
            reused_count=len(cached), newly_judged_count=len(accepted)-len(cached),
            candidate_preparation='universal-background-candidates-v1.1-selected-casepack',
            pipeline_version=VERSION,
            settings_revision=settings.read(run / 'settings/resolved_settings.json')['instrument_revision'],
            prompt=protocol['workflow_version'], available_at_utc=max([now(), *[r['selection_available_at_utc'] for r in decisions]], key=lambda at: datetime.fromisoformat(at.replace('Z','+00:00'))), backend=config.backend, model=config.model,
            reasoning=config.reasoning_effort, published=False,
            files={name: sha(run / name) for name in ('decisions.jsonl', 'pending.jsonl')})
        save(summary_path, summary)
        consolidated = run / 'consolidated'; consolidated.mkdir(exist_ok=True)
        import shutil
        for name in ('decisions.jsonl', 'pending.jsonl'):
            shutil.copyfile(run / name, consolidated / name)
        save(consolidated / 'summary.json', summary)
        if not unresolved:
            export_descriptor(run, protocol, summary)
        return summary


def export_descriptor(run, protocol, summary):
    # Research output only: registration/publication is a separate authorized operation.
    project = Path(protocol['project']).resolve()
    def reference(path):
        return dict(path=path.resolve().relative_to(project).as_posix(), sha256=sha(path))
    profile = settings.read(run / 'processing/asset_profile.json')
    descriptor = dict(schema='background-job-output-v1', status='complete', published=False,
        revision='job-' + sha(run / 'protocol.json')[:16], instrument=profile['instrument'],
        channel=profile['channel'], channel_id=profile['channel_id'], scope=summary['scope'],
        available_at_utc=summary['available_at_utc'], pipeline_version=VERSION,
        summary=reference(run / 'summary.json'), decisions=reference(run / 'decisions.jsonl'),
        message_filter=settings.read(run / 'processing/filter_provenance.json'))
    save(run / 'accepted_background.json', descriptor)
    return descriptor


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'run', 'resume', 'status'))
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--instrument', required=True)
    parser.add_argument('--start-utc')
    parser.add_argument('--end-exclusive-utc')
    parser.add_argument('--reuse-manifest', type=Path)
    args = parser.parse_args(arguments)
    from llm_backend import python_runtime
    if args.action == 'prepare':
        binding = python_runtime.select(settings.PROJECT, args.run, new=True)
        actual = list(arguments) if arguments is not None else sys.argv[1:]
        code = python_runtime.dispatch(binding, 'worldview_create.background_job_universal_v14', actual)
        if code is not None: return code
        if not args.start_utc or not args.end_exclusive_utc:
            parser.error('Preparation requires exact start/end scope')
        result = prepare(args.run, args.instrument, args.start_utc, args.end_exclusive_utc,
                         reuse_manifest=args.reuse_manifest)
        python_runtime.record(args.run, binding)
        print(json.dumps(result)); return 0
    from worldview_judge.job import frozen_protocol
    protocol = frozen_protocol(args.run)
    if protocol['version'] != VERSION: raise ValueError('Selected run is not universal Background v1')
    settings.verify_snapshot(args.run, project=protocol['project'])
    if args.action == 'status':
        print(json.dumps(dict(version=protocol['version'], new_model_calls=0))); return 0
    return subprocess.run([python_runtime.executable_for_run(args.run), '-I',
        str(args.run.resolve() / 'runtime/bootstrap.py'), str(args.run.resolve()), args.action], check=False).returncode


if __name__ == '__main__':
    raise SystemExit(main())
