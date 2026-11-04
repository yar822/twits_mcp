"""Audited continuation: salvage saved outputs by ID, then batch20 corrections."""
import argparse
from collections import Counter
from pathlib import Path
import json
import shutil
import time

from llm_backend.execution import execute, ExecutionFailure, dependency_hashes
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import now, save
from llm_backend.rate_limit import api_key_rate_directory
from . import light_pipeline as files
from . import light_gold_through20260220_v3 as initial_job
from . import light_output_recovery_v2 as recovery
from . import light_batch_correction_v3 as workflow
from .light_failure_scope_v1 import classify
from .light_postprocess_v2 import CONFIG

VERSION = 'light-postprocess-batch20-v3.0'
PROJECT = Path(__file__).resolve().parents[1]
OLD = initial_job.FINAL
ROOT = OLD.with_name(OLD.name.replace('_recovery_v1', '_recovery_v2'))


def write_rows(path, rows):
    files.write_rows(path, rows)


def source_input(payload):
    return [{'source_id': f"marketfeed:{s['source_id']}", 'text': s['text']} for s in payload]


def recover_record(folder, sources, names):
    record = files.load(folder / 'result.json')
    metadata = folder / 'attempt/response_metadata.json'
    scope = classify(record['attempt'], files.load(metadata) if metadata.exists() else {})
    if scope in ('request_rejected', 'uncertain_delivery'):
        return dict(valid=[], errors={}, extras=[], held={s['source_id']: dict(scope=scope, reason='Held without replay') for s in sources})
    if scope != 'completed_output':
        raise ValueError('Unresolved backend-wide failure: ' + record['request_id'])
    try:
        outcome = recovery.recover((folder / 'attempt/response_text.txt').read_text(encoding='utf8'), sources, names)
    except ValueError:
        outcome = dict(valid=[], errors={s['source_id']: 'Unrecoverable completed JSON' for s in sources}, extras=[], recovery=None)
    outcome['held'] = {}
    return outcome


def prepare():
    initial_job.verify()
    if ROOT.exists():
        raise ValueError('Fresh output directory required')
    requests = list((OLD / 'execution/requests').glob('*/request.json'))
    if any(not p.with_name('result.json').exists() for p in requests):
        raise ValueError('Old requests remain in flight; drain first')
    old_summary = files.load(OLD / 'summary.json')
    if old_summary['status'] != 'interrupted_for_user_requested_batch20_id_recovery':
        raise ValueError('Old runner must be drained and stopped first')
    ROOT.mkdir(parents=True)
    for name in ['sources.jsonl', 'system_prompt.txt', 'reference_payload.json', 'worldview.json', 'bundle_manifest.json']:
        shutil.copyfile(OLD / name, ROOT / name)
    sources = {s['source_id']: s for s in files.rows(ROOT / 'sources.jsonl')}
    names = {t['name'] for t in files.load(ROOT / 'reference_payload.json')['topics']}
    accepted = {j['source_id']: j for j in files.rows(OLD / 'judgments.jsonl')}
    provenance = {j['source_id']: j for j in files.rows(OLD / 'judgment_provenance.jsonl')}
    before = len(accepted)
    held = files.load(OLD / 'held_pending.json')
    counts = Counter()
    raw_evidence = []
    # Preserve every previously accepted result, even if an earlier response now validates.
    initial = initial_job.ROOT
    entries = []
    for validation in sorted((initial / 'validated').glob('*.json')):
        v = files.load(validation)
        payload = files.load(initial / 'batches' / f"{v['batch']:04d}.json")['sources']
        entries.append((initial / 'execution/requests' / v['request_id'], payload, 'initial_saved_response'))
    for p in requests:
        request = files.load(p)['request']
        sid = request['provenance']['source_id']
        counts[f'marketfeed:{sid}'] += 1
        entries.append((p.parent, [{'source_id': sid, 'text': sources[f'marketfeed:{sid}']['text']}], 'saved_corrective_response'))
    for folder, payload, phase in entries:
        result = recover_record(folder, source_input(payload), names)
        held.update(result['held'])
        record = files.load(folder / 'result.json')
        raw_evidence.append(dict(request_id=record['request_id'], phase=phase, recovery=result.get('recovery'),
                                 accepted_ids=[x['judgment']['source_id'] for x in result['valid']],
                                 errors=result['errors'], extras=result['extras']))
        for item in result['valid']:
            judgment = item['judgment']
            sid = judgment['source_id']
            if sid in accepted or f'marketfeed:{sid}' in held:
                continue
            accepted[sid] = judgment
            provenance[sid] = dict(source_id=sid, phase='id_authoritative_saved_recovery',
                                   origin_phase=phase, request_id=record['request_id'],
                                   original_available_at_utc=record['available_at_utc'], validated_available_at_utc=now(),
                                   text_echo_recovery=item['text_echo_recovery'])
    errors = {sid: 'Remaining technical judgment failure' for sid in sources
              if int(sid.split(':')[-1]) not in accepted and sid not in held}
    write_rows(ROOT / 'local_judgments.jsonl', [accepted[sid] for sid in sorted(accepted)])
    write_rows(ROOT / 'local_provenance.jsonl', [provenance[sid] for sid in sorted(provenance)])
    write_rows(ROOT / 'saved_response_recovery_audit.jsonl', raw_evidence)
    save(ROOT / 'initial_pending.json', errors)
    save(ROOT / 'held_pending.json', held)
    save(ROOT / 'previous_correction_counts.json', dict(counts))
    protected = {str(p): files.sha(p) for parent in [initial, OLD] for p in parent.rglob('*') if p.is_file()}
    for module, name in [(Path(__file__), 'frozen_postprocess.py'), (Path(recovery.__file__), 'frozen_recovery.py'),
                         (Path(workflow.__file__), 'frozen_workflow.py')]:
        shutil.copyfile(module, ROOT / name)
    protocol = dict(version=VERSION, at_utc=now(), parent=str(OLD), initial_parent=str(initial),
                    total=len(sources), previously_valid=before, locally_valid=len(accepted),
                    newly_recovered_without_calls=len(accepted)-before, retry_eligible=len(errors), held=len(held),
                    judge_version='light-worldview-judge-v2.8-draft', worldview_version='gold-light-worldview-v2.5.4-observed-reviewed-v1',
                    recovery_version=recovery.VERSION, workflow_version=workflow.VERSION,
                    backend='zcode_cli', model='GLM-5.3', reasoning_effort='low', workers=2, batch_max=20,
                    batch_max_bytes=50000, cumulative_max_corrections=3,
                    text_policy='Exact unique expected numeric ID; canonical original text joined locally. Echo never triggers retry.',
                    input='numeric source_id and complete original text only', prefix_unchanged=True,
                    dependencies=dependency_hashes('zcode_cli'), protected_files=protected,
                    driver_sha256=files.sha(__file__), recovery_sha256=files.sha(recovery.__file__),
                    workflow_sha256=files.sha(workflow.__file__), published=False, activated=False)
    protocol['frozen_files'] = {str(p.relative_to(ROOT)): files.sha(p) for p in ROOT.rglob('*') if p.is_file()}
    save(ROOT / 'protocol.json', protocol)
    report('prepared')
    print(json.dumps({k: protocol[k] for k in ['total', 'previously_valid', 'locally_valid', 'newly_recovered_without_calls', 'retry_eligible', 'held']}), flush=True)


def verify():
    p = files.load(ROOT / 'protocol.json')
    if (files.sha(__file__) != p['driver_sha256'] or files.sha(recovery.__file__) != p['recovery_sha256'] or
            files.sha(workflow.__file__) != p['workflow_sha256'] or dependency_hashes('zcode_cli') != p['dependencies']):
        raise ValueError('Frozen implementation changed')
    for name, digest in p['frozen_files'].items():
        if files.sha(ROOT / name) != digest:
            raise ValueError('Frozen local input changed: ' + name)
    for name, digest in p['protected_files'].items():
        if files.sha(name) != digest:
            raise ValueError('Protected prior artifact changed: ' + name)
    return p


def call_batch(batch, pass_number, counts):
    payload = {'sources': batch}
    ids = [f"marketfeed:{s['source_id']}" for s in batch]
    user = ('TECHNICAL OUTPUT CORRECTION: Judge each supplied source independently using the system instructions. '
            'Return the seven agreed fields for each exact numeric source_id. Local processing joins original text by ID; '
            'do not change IDs or borrow facts from neighboring sources. Return only the results JSON.\n\n' +
            json.dumps(payload, ensure_ascii=False, separators=(',', ':')))
    serial = f"{pass_number:02d}_{batch[0]['source_id']}"
    target = ROOT / 'batches' / f'{serial}.json'
    if target.exists():
        raise ValueError('Batch already planned; no blind replay')
    save(target, dict(at_utc=now(), sources=batch, pass_number=pass_number,
                     correction_numbers={sid: counts.get(sid, 0)+1 for sid in ids}))
    try:
        result = execute(CONFIG, [{'role': 'system', 'content': (ROOT / 'system_prompt.txt').read_text(encoding='utf8')},
                                  {'role': 'user', 'content': user}], root=ROOT / 'execution',
                         provenance=dict(protocol_sha256=files.sha(ROOT / 'protocol.json'), pass_number=pass_number,
                                         batch=serial, correction_numbers={sid: counts.get(sid, 0)+1 for sid in ids}),
                         key_file=PROJECT / '_secrets/zcode_api.txt',
                         transport=ZCodeCLI(normal_interval_ms=1000, max_connect_attempts=6,
                                            max_transport_failures=12, allow_json_commentary=True))
        record = result.record
    except ExecutionFailure as failure:
        record = failure.record
    folder = ROOT / 'execution/requests' / record['request_id']
    outcome = recover_record(folder, source_input(batch), {t['name'] for t in files.load(ROOT / 'reference_payload.json')['topics']})
    outcome.update(request_id=record['request_id'], pass_number=pass_number, batch=serial,
                   available_at_utc=record['available_at_utc'], correction_numbers={sid: counts.get(sid, 0)+1 for sid in ids})
    save(ROOT / 'validated' / f'{serial}.json', outcome)
    good = [f"marketfeed:{x['judgment']['source_id']}" for x in outcome['valid']]
    print(json.dumps(dict(batch=serial, sources=len(batch), accepted=len(good), pending=len(outcome['errors']), held=len(outcome['held']))), flush=True)
    return dict(accepted=good, errors=outcome['errors'], held=outcome['held'])


def report(status, elapsed=None):
    p = files.load(ROOT / 'protocol.json')
    sources = files.rows(ROOT / 'sources.jsonl')
    good = {j['source_id']: j for j in files.rows(ROOT / 'local_judgments.jsonl')}
    provenance = {j['source_id']: j for j in files.rows(ROOT / 'local_provenance.jsonl')}
    errors = files.load(ROOT / 'initial_pending.json')
    held = files.load(ROOT / 'held_pending.json')
    counts = Counter(files.load(ROOT / 'previous_correction_counts.json'))
    for path in sorted((ROOT / 'validated').glob('*.json')):
        outcome = files.load(path)
        for sid, count in outcome['correction_numbers'].items():
            counts[sid] = max(counts[sid], count)
        held.update(outcome['held'])
        for sid in outcome['held']:
            errors.pop(sid, None)
        errors.update(outcome['errors'])
        for item in outcome['valid']:
            row = item['judgment']; sid = row['source_id']
            if sid in good:
                raise ValueError('Accepted source was reprocessed')
            good[sid] = row; errors.pop(f'marketfeed:{sid}', None)
            provenance[sid] = dict(source_id=sid, phase='batch20_correction', request_id=outcome['request_id'],
                                   available_at_utc=outcome['available_at_utc'], text_echo_recovery=item['text_echo_recovery'])
    write_rows(ROOT / 'judgments.jsonl', [good[sid] for sid in sorted(good)])
    write_rows(ROOT / 'judgment_provenance.jsonl', [provenance[sid] for sid in sorted(provenance)])
    pending = [{**s, 'error': (held.get(s['source_id']) or {}).get('reason') or errors.get(s['source_id'])}
               for s in sources if int(s['source_id'].split(':')[-1]) not in good]
    assert len(good)+len(pending) == p['total']
    write_rows(ROOT / 'pending.jsonl', pending)
    write_rows(ROOT / 'retry_exhausted.jsonl', [s for s in pending if s['source_id'] not in held and counts[s['source_id']] >= 3])
    save(ROOT / 'all_held_pending.json', held)
    records = [files.load(f) for f in (ROOT / 'execution/requests').glob('*/result.json')]
    metrics = [r['attempt'].get('cache_metrics') or {} for r in records]
    summary = dict(at_utc=now(), status=status, total=p['total'], valid=len(good), technical_pending=len(pending),
                   held=len(held), eligible_pending=len(pending)-len(held), correction_requests=len(records),
                   local_valid=p['locally_valid'], local_newly_recovered=p['newly_recovered_without_calls'],
                   correction_counts=dict(counts), elapsed_seconds=elapsed,
                   cache_hits=sum(m.get('cache_hit') is True for m in metrics),
                   cache_read_tokens=sum(m.get('cache_read_tokens') or 0 for m in metrics),
                   known_input_including_cache=sum(sum((m.get('raw_usage') or {}).get(k) or 0 for k in
                       ['input_tokens','cache_read_input_tokens','cache_creation_input_tokens']) for m in metrics),
                   output_tokens=sum((m.get('raw_usage') or {}).get('output_tokens') or 0 for m in metrics),
                   cost_usd=None, published=False, activated=False)
    save(ROOT / 'summary.json', summary)
    reused = files.rows(initial_job.ROOT / 'reused_600_judgments.jsonl')
    combined = reused + [good[sid] for sid in sorted(good)]
    assert len({j['source_id'] for j in combined}) == len(combined)
    write_rows(ROOT / 'combined_judgments.jsonl', sorted(combined, key=lambda j: j['source_id']))
    save(ROOT / 'combined_summary.json', dict(at_utc=now(), status=status, reused=600, newly_valid=len(good),
         valid=len(combined), technical_pending=len(pending), combined_target_sources=9883,
         strengths=dict(Counter(str(j['strength']) for j in combined)), kinds=dict(Counter(j['kind'] for j in combined)),
         postprocess=summary, published=False, activated=False))
    return summary


def run():
    p = verify()
    if (ROOT / 'started.json').exists():
        raise ValueError('Already started; inspect saved checkpoints rather than replaying')
    state = api_key_rate_directory('zcode_cli', (PROJECT / '_secrets/zcode_api.txt').read_text(encoding='utf-8-sig').strip()) / 'state.json'
    if state.exists() and files.load(state).get('fatal'):
        raise ValueError('Shared fatal stop retained; no reset')
    save(ROOT / 'started.json', dict(at_utc=now(), full_initial_pass_complete=True))
    start = time.monotonic(); status = 'running'
    try:
        def checkpoint(number, stage, errors, counts):
            save(ROOT / 'rounds' / f'{number:02d}_{stage}.json', dict(at_utc=now(), pending=errors, counts=counts))
            report('correcting')
        result = workflow.correct_remaining(files.load(ROOT / 'initial_pending.json'),
            files.load(ROOT / 'previous_correction_counts.json'),
            {s['source_id']: s for s in files.rows(ROOT / 'sources.jsonl')}, call_batch, checkpoint,
            should_stop=lambda: (ROOT / 'stop_after_active.json').exists())
        status = 'stopped_after_active_by_request' if result.get('stopped') else 'completed_with_explicit_pending'
    except BaseException as error:
        status = 'stopped_on_backend_failure'
        save(ROOT / 'failure.json', dict(at_utc=now(), type=type(error).__name__, message=str(error)[:300]))
        raise
    finally:
        report(status, time.monotonic()-start)
        verify()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['prepare', 'run', 'report'])
    mode = parser.parse_args().mode
    if mode == 'prepare': prepare()
    elif mode == 'run': run()
    else: print(json.dumps(report('checkpoint'), indent=2))
