"""Finite audited continuation of explicit 429/1302 rejections only.

Consumes parent frozen originals/settings, never current SQL eligibility.
Does not replay accepted, content-rejected or uncertain-delivery requests.
"""
import json
from pathlib import Path
from collections import Counter

from llm_backend.execution import execute, ExecutionFailure, UnresolvedRequest
from llm_backend.files import save, digest, now
from twits_mcp import workflow_settings as settings
from twits_mcp.workflow_selection import snapshot
from worldview_create import evidence_selection as selection
from worldview_create.background_job_universal_v14 import verify
from worldview_create.background_recovery_v1 import process_rounds, recover_completed, CORRECTION_INSTRUCTIONS
from worldview_judge.unattended_state_v2 import run_lock

VERSION = 'background-explicit-rate-rejection-continuation-v1'


def eligible_rejection(api):
    return (api.get('http_status'), str(api.get('code')), api.get('delivery_status'), api.get('timed_out')) == (429, '1302', 'http_response_received', False)


def prepare(parent, target):
    parent, target = Path(parent).resolve(), Path(target).resolve()
    protocol = verify(parent)
    summary = settings.read(parent / 'summary.json')
    for name, expected in summary['files'].items():
        if selection.sha(parent / name) != expected:
            raise ValueError('Parent output changed')
    pending = {r['source_id']: r for r in selection.rows(parent / 'pending.jsonl')}
    _, _, inputs, _ = selection.verified(parent / 'selection')
    originals = {r['source_id']: r for r in inputs['sources']}
    selected, proofs = {}, []
    for path in (parent / 'execution/attempts').glob('*.outcome.json'):
        outcome = settings.read(path)
        eligible = [r for r in outcome['held'] if r['source_id'] in pending]
        if not eligible:
            continue
        request = parent / 'execution/requests/requests' / outcome['request_id']
        api = settings.read(request / 'attempt.json')
        # A complete rejection is distinct from uncertain or partial delivery.
        if not eligible_rejection(api):
            continue
        if outcome.get('valid') or outcome.get('pending'):
            raise ValueError('Mixed rejected/accepted response')
        actual = settings.read(request / 'request.json')['request']['body']
        sources = [originals[sid] for sid in outcome['source_ids']]
        from worldview_create.background_recovery_v1 import CORRECTION_INSTRUCTIONS
        expected_prompt = (parent / 'selection/selection_prompt.txt').read_text(encoding='utf8')
        if path.name.startswith('correction_'):
            expected_prompt += CORRECTION_INSTRUCTIONS
        if actual['messages'][0]['content'] != expected_prompt:
            raise ValueError('Rejected request prompt differs')
        if json.loads(actual['messages'][1]['content']) != selection.headline_payload(sources):
            raise ValueError('Rejected request originals differ')
        for r in eligible:
            sid = r['source_id']
            if pending[sid].get('correction_attempts', 0) != 0:
                raise ValueError('Existing correction budget cannot be reset')
            if sid in selected:
                raise ValueError('Repeated rejected source')
            selected[sid] = originals[sid]
        proofs.append(dict(outcome=path.relative_to(parent).as_posix(), sha256=selection.sha(path), request_id=outcome['request_id'], http_status=429, code='1302'))
    if not selected:
        raise ValueError('No explicitly rejected eligible sources')
    config = settings.read(parent / 'settings/active_workflows.json')
    source = Path(__file__).resolve()
    config['resources']['rate_rejection_continuation'] = dict(path=source.relative_to(settings.PROJECT).as_posix(), sha256=selection.sha(source), snapshot='copy', version=VERSION)
    asset = protocol['asset']
    workflow = config['instruments'][asset]['workflows']['asset_background']
    workflow['resources'].append('rate_rejection_continuation')
    workflow['runner_resource'] = 'rate_rejection_continuation'
    snapshot(target, 'asset_background', asset, configuration=config, scope=summary['scope'])
    selection.write_rows(target / 'sources.jsonl', list(selected.values()))
    save(target / 'protocol.json', dict(version=VERSION, created_at_utc=now(), parent=str(parent), parent_protocol_sha256=selection.sha(parent / 'protocol.json'), parent_summary_sha256=selection.sha(parent / 'summary.json'), sources_sha256=selection.sha(target / 'sources.jsonl'), runner_sha256=selection.sha(source), prior_rejections=proofs, scope=summary['scope'], recovery_window_reason='Explicit completed 429/1302 rejection; original initial pass and shared cooldown completed, no blind delivery replay', max_corrections=protocol['max_corrections'], frozen_parent_used=True))
    (target / 'protocol.sha256').write_text(selection.sha(target / 'protocol.json'))
    return len(selected)


def process(target):
    target = Path(target).resolve()
    if selection.sha(target / 'protocol.json') != (target / 'protocol.sha256').read_text():
        raise ValueError('Continuation protocol changed')
    own = settings.read(target / 'protocol.json')
    parent = Path(own['parent']); protocol = verify(parent)
    settings.verify_snapshot(target)
    if selection.sha(parent / 'protocol.json') != own['parent_protocol_sha256'] or selection.sha(parent / 'summary.json') != own['parent_summary_sha256'] or selection.sha(target / 'sources.jsonl') != own['sources_sha256'] or selection.sha(__file__) != own['runner_sha256']:
        raise ValueError('Continuation dependency changed')
    sources = selection.rows(target / 'sources.jsonl')
    _, _, _, config = selection.verified(parent / 'selection')
    prompt = (parent / 'selection/selection_prompt.txt').read_text(encoding='utf8')
    from llm_backend.relay_backend_v5 import key_path
    from llm_backend.relay_stage_transport_background_v2 import ZCodeCLI
    key = key_path(protocol['relay_backend'], protocol['project'])
    with run_lock(target):
        if (target / 'started.json').exists():
            raise ValueError('No implicit replay of continuation')
        save(target / 'started.json', dict(at_utc=now()))
        try:
            settings.mark_run_used(target)
        except Exception as exc:
            save(target / 'usage_tracking_warning.json', dict(error_type=type(exc).__name__))
        def attempt(phase, number, index, batch):
            label = f'{phase}_{number}_{index:05}'
            save(target / f'{label}.intent.json', dict(source_ids=[r['source_id'] for r in batch], at_utc=now()))
            transport = ZCodeCLI(binding=protocol['relay_backend'], runtime=str(Path(protocol['project']) / 'llm_backend/runtime'), scheduler_policy=protocol['scheduler_policy'], job_id=digest(dict(run=str(target), task=label)), transport=protocol['api_transport'], max_connect_attempts=protocol['effective_settings']['max_connect_attempts'])
            messages = [dict(role='system', content=prompt + (CORRECTION_INSTRUCTIONS if phase.endswith('correction') else '')), dict(role='user', content=settings.encoded(selection.headline_payload(batch)).decode())]
            try:
                record = execute(config, messages, root=target / 'requests', provenance=dict(phase=phase, round=number, batch=index), key_file=key, transport=transport).record
            except ExecutionFailure as exc:
                record = exc.record
            except UnresolvedRequest:
                record = dict(attempt=dict(delivery_status='unknown'))
            api = record['attempt']; request_id = record.get('request_id')
            result = dict(valid=[], pending=[], held=[], request_id=request_id, correction_submitted=bool(request_id) and api.get('delivery_status') != 'not_sent')
            if api.get('http_status') == 200 and api.get('delivery_status') == 'http_response_received' and not api.get('timed_out'):
                result.update(recover_completed((target / 'requests/requests' / request_id / 'attempt/response_text.txt').read_text(encoding='utf8'), batch))
                for r in result['valid']:
                    r.update(execution_request_id=request_id, selection_available_at_utc=record['available_at_utc'])
            else:
                result['held'] = [dict(source_id=r['source_id'], processing_status='continuation_held', http_status=api.get('http_status'), code=api.get('code')) for r in batch]
            save(target / f'{label}.outcome.json', result)
            return result
        accepted, pending, held, budgets = process_rounds(sources, protocol['effective_settings']['batch_size'], own['max_corrections'], protocol['worker_ceiling'], attempt)
        selection.write_rows(target / 'decisions.jsonl', [{**r, **accepted[r['source_id']]} for r in sources if r['source_id'] in accepted])
        selection.write_rows(target / 'pending.jsonl', [{**r, **pending.get(r['source_id'], held.get(r['source_id'], {'processing_status':'untouched'})), 'correction_attempts':budgets.get(r['source_id'],0)} for r in sources if r['source_id'] not in accepted])
        result = dict(version=VERSION, accepted=len(accepted), pending=len(sources)-len(accepted), counts=dict(Counter(r['decision'] for r in accepted.values())), files={name:selection.sha(target / name) for name in ['decisions.jsonl','pending.jsonl']}, published=False)
        save(target / 'summary.json', result)
        return result


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare','run'])
    parser.add_argument('--parent', type=Path)
    parser.add_argument('--target', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare(args.parent,args.target) if args.action == 'prepare' else process(args.target)))
