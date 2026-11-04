"""Finite cached topic-selection experiment with a pinned FP8 provider.

Workers are child processes of this command, never persistent collectors or MCP.
Every request and decision is saved; no database writes or novelty reclassification.
"""
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import time
import urllib.error
import urllib.request
from .llm_transport import gated_urlopen

from . import nq_qwen_pipeline as pipeline
from .topic_router_benchmark import digest, save

MODEL = 'deepseek/deepseek-v4.1-flash-1017'
PROVIDER = 'inference-net/fp8'
PROVIDER_OPTIONS = {'only': [PROVIDER], 'allow_fallbacks': False,
                    'require_parameters': True, 'quantizations': ['fp8']}
VERSION = 'nq-deepseek-fp8-topic-v1'


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def request_body(payload, max_tokens, prompt=None):
    return {'model': MODEL, 'provider': PROVIDER_OPTIONS, 'temperature': 0, 'seed': 42,
            'max_tokens': max_tokens, 'reasoning': {'enabled': False},
            'response_format': {'type': 'json_object'},
            'messages': [{'role': 'system', 'content': pipeline.SELECT_PROMPT if prompt is None else prompt},
                         {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]}


def call(folder, key_file, payload, phase, max_tokens, *, prompt=None):
    body = request_body(payload, max_tokens, prompt)
    stamp = digest({'body': body, 'phase': phase})
    path = folder/'requests'/f'{stamp}.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf8'))
    secret = Path(key_file).read_text(encoding='utf-8-sig').strip()
    if not secret or '\n' in secret or '\r' in secret:
        raise ValueError('Invalid private key file')
    started = time.monotonic()
    out = {'body': body, 'phase': phase, 'started_at_utc': now(), 'worker_pid': os.getpid(),
           'requested_provider': PROVIDER, 'model': MODEL, 'raw': None}
    try:
        req = urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',
            data=json.dumps(body).encode(), headers={'Authorization': 'Bearer '+secret,
                                                     'Content-Type': 'application/json'})
        with gated_urlopen(req, timeout=120) as response:
            data = json.load(response)
        out['response'] = data
        usage = dict(data.get('usage') or {})
        if usage.get('cost') is None:
            usage.update(cost=.02, cost_basis='unknown_charge_reserve')
        else:
            usage['cost_basis'] = 'reported'
        out['usage'] = usage
        out['actual_provider'] = data.get('provider')
        if data.get('provider') != 'InferenceNet':
            out['error'] = 'Unexpected provider; refused result'
        else:
            choice = data['choices'][0]
            out['finish_reason'] = choice.get('finish_reason')
            if choice.get('finish_reason') == 'stop':
                try:
                    out['raw'] = json.loads(choice['message']['content'])
                except (ValueError, TypeError):
                    out['error'] = 'Invalid JSON content'
            else:
                out['error'] = 'Incomplete completion'
    except urllib.error.HTTPError as exc:
        out.update(error=f'HTTP_{exc.code}', http_status=exc.code,
                   usage={'cost': .02, 'cost_basis': 'unknown_charge_reserve'})
        try:
            out['provider_error'] = json.loads(exc.read().decode())
        except (ValueError, UnicodeError):
            pass
    except (OSError, TimeoutError, KeyError, IndexError, ValueError) as exc:
        out.update(error=type(exc).__name__, usage=out.get('usage', {'cost': .02, 'cost_basis': 'unknown_charge_reserve'}))
    out.update(elapsed_seconds=time.monotonic()-started, available_at_utc=now())
    save(path, out)
    return out


def call_retry(folder, key_file, payload, phase, max_tokens, *, prompt=None):
    response = call(folder, key_file, payload, phase, max_tokens, prompt=prompt)
    if response.get('http_status') in (429, 502, 503, 504):
        retry_phase = phase+'_retry1'
        stamp = digest({'body': request_body(payload, max_tokens, prompt), 'phase': retry_phase})
        if not (folder/'requests'/f'{stamp}.json').exists():
            time.sleep(5)
        response = call(folder, key_file, payload, retry_phase, max_tokens, prompt=prompt)
    return response


_STREAM_LAST_START = 0.0


def resilient_call_retry(folder, key_file, payload, phase, max_tokens, *, prompt=None, policy=None):
    """Opt-in bounded backoff; inference body/prompt/provider stay identical."""
    global _STREAM_LAST_START
    policy=policy or {}
    attempts=policy.get('maximum_attempts',6)
    for attempt in range(attempts):
        name=phase if attempt==0 else f'{phase}_backoff_{attempt}'
        stamp=digest({'body':request_body(payload,max_tokens,prompt),'phase':name})
        cached=(folder/'requests'/f'{stamp}.json').exists()
        if not cached:
            delay=max(0,policy.get('minimum_stream_interval_seconds',2)- (time.monotonic()-_STREAM_LAST_START))
            if attempt:delay=max(delay,min(32,2**attempt)+(os.getpid()%11)/10)
            if delay:time.sleep(delay)
            _STREAM_LAST_START=time.monotonic()
        response=call(folder,key_file,payload,name,max_tokens,prompt=prompt)
        transient=response.get('http_status') in (429,502,503,504) or response.get('error') in ('URLError','TimeoutError','ConnectionResetError')
        if not transient:return response
    return response


def recover_transport_batch(folder,key_file,payload,max_tokens,prompt,previous,policy,validator,target_key):
    """Repair only unresolved targets after a terminal transport error.

    Completed decisions are immutable. Original checkpoint and every HTTP
    response survive; semantic/validation uncertainty alone is not retried here.
    """
    failed={r['id'] for r in previous['rows'] if r['result'] is None}
    if not failed or previous.get('transport_recovery_attempt',0)>=2:return previous
    ledger=[json.loads(p.read_text(encoding='utf8')) for p in (folder/'requests').glob('*.json')]
    if not ledger:return previous
    last=max(ledger,key=lambda r:r['available_at_utc'])
    if last.get('raw') is not None or not (last.get('http_status') in (429,502,503,504) or last.get('error') in ('URLError','TimeoutError','ConnectionResetError')):
        return previous
    backup=folder/'batch_before_transport_recovery.json'
    if not backup.exists():save(backup,previous)
    attempt=previous.get('transport_recovery_attempt',0)+1
    targets=[r for r in payload[target_key] if r['id'] in failed]
    repair={**payload,target_key:targets,'validation_feedback':{r['id']:r['error'] for r in previous['rows'] if r['id'] in failed}}
    response=resilient_call_retry(folder,key_file,repair,f'checkpoint_recovery_{attempt}',max_tokens,prompt=prompt,policy=policy)
    valid,errors=validator(response['raw'],targets)
    for row in previous['rows']:
        if row['id'] not in failed:continue
        row.update(result=valid.get(row['id']),error=errors.get(row['id']),
            available_at_utc=response['available_at_utc'] if row['id'] in valid else None,
            validation_available_at_utc=now(),transport_recovery_attempt=attempt)
    previous['transport_recovery_attempt']=attempt
    save(folder/'batch.json',previous)
    return previous


def job_run(job):
    folder, key_file, payload, max_tokens = job[:4]
    prompt = job[4] if len(job)>4 else None
    policy = job[5] if len(job)>5 else None
    options={'prompt':prompt} if prompt is not None else {}
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder/'requests').mkdir(exist_ok=True)
    stamp = digest(request_body(payload, max_tokens, prompt))
    checkpoint = folder/'batch.json'
    if checkpoint.exists():
        previous = json.loads(checkpoint.read_text(encoding='utf8'))
        if previous['input_hash'] != stamp:
            raise ValueError('Batch differs from saved checkpoint')
        return recover_transport_batch(folder,key_file,payload,max_tokens,prompt,previous,policy,
            pipeline.validate_selection,'messages') if policy else previous
    started = time.monotonic()
    caller=resilient_call_retry if policy else call_retry
    if policy:options['policy']=policy
    response = caller(folder, key_file, payload, 'primary', max_tokens, **options)
    valid, errors = pipeline.validate_selection(response['raw'], payload['messages'])
    primary = dict(errors)
    available = {i: response['available_at_utc'] for i in valid}
    bad = [r for r in payload['messages'] if r['id'] in errors]
    if bad:
        repair = caller(folder, key_file, {**payload, 'messages': bad,
                    'validation_feedback': errors}, 'repair', max_tokens, **options)
        repaired, remaining = pipeline.validate_selection(repair['raw'], bad)
        valid.update(repaired); errors.update(remaining)
        available.update({i: repair['available_at_utc'] for i in repaired})
    finished = now()
    context = max(r['publication_time'] for r in payload['messages'])
    result = {'input_hash': stamp, 'worker_pid': os.getpid(),
        'elapsed_seconds': time.monotonic()-started,
        'rows': [{'id': r['id'], 'result': valid.get(r['id']),
                  'error': errors.get(r['id']) if r['id'] not in valid else None,
                  'primary_error': primary.get(r['id']),
                  'available_at_utc': available.get(r['id']),
                  'validation_available_at_utc': finished,
                  'batch_context_cutoff_utc': context} for r in payload['messages']]}
    save(checkpoint, result)
    return result


def costs(root):
    ledger = [json.loads(p.read_text(encoding='utf8')) for p in root.glob('batches/*/requests/*.json')]
    successful = [r for r in ledger if r.get('actual_provider') == 'InferenceNet']
    return {'reported_cost_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] == 'reported'),
            'unknown_charge_reserve_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] != 'reported'),
            'API_calls': len(ledger), 'API_errors': dict(Counter(r['error'] for r in ledger if r.get('error'))),
            'providers': dict(Counter(r.get('actual_provider', 'no_response') for r in ledger)),
            'input_tokens': sum(r['usage'].get('prompt_tokens', 0) for r in ledger),
            'output_tokens': sum(r['usage'].get('completion_tokens', 0) for r in ledger),
            'cached_input_tokens': sum((r['usage'].get('prompt_tokens_details') or {}).get('cached_tokens', 0) for r in ledger),
            'reasoning_tokens': sum((r['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for r in ledger),
            'mean_successful_request_seconds': sum(r['elapsed_seconds'] for r in successful)/len(successful) if successful else None}


def execute(root, inputs, key_file, batch_size=10, workers=1, select_prompt=None, transport_policy=None):
    root.mkdir(parents=True, exist_ok=True)
    max_tokens = 3000 if batch_size <= 10 else 4000
    recipe = {'version': VERSION, 'model': MODEL, 'provider': PROVIDER_OPTIONS,
              'prompt': pipeline.SELECT_PROMPT if select_prompt is None else select_prompt, 'input_hash': digest(inputs), 'batch_size': batch_size,
              'workers': workers, 'max_output_tokens': max_tokens, 'temperature': 0, 'seed': 42,
              'reasoning_enabled': False, 'budget_usd_including_unknown_reserves': 2.0,
              'maximum_inflight_request_reserve_usd': .08,
              'deduplication_changed': False}
    if (root/'recipe.json').exists() and json.loads((root/'recipe.json').read_text(encoding='utf8')) != recipe:
        raise ValueError('Frozen experiment differs; choose another output folder')
    save(root/'recipe.json', recipe); save(root/'inputs.json', inputs)
    if transport_policy:save(root/'transport_policy.json',transport_policy)
    targets = [{'id': i, 'publication_time': r['publication_time'], 'text': r['text']}
               for i, r in enumerate(inputs['targets'])]
    jobs = [(str(root/'batches'/f'{n//batch_size:04d}'), str(key_file),
             {'worldview': inputs['worldview'], 'messages': targets[n:n+batch_size]}, max_tokens, select_prompt, transport_policy)
            for n in range(0, len(targets), batch_size)]
    started, started_utc = time.monotonic(), now()
    results, completed, submitted = [], 0, 0
    # Parent alone submits work and accounts for costs. Unique per-batch folders
    # avoid shared mutable counters/files between Windows spawned processes.
    with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        active = {}
        while submitted < len(jobs) or active:
            committed = costs(root)
            spent = committed['reported_cost_usd']+committed['unknown_charge_reserve_usd']
            while submitted < len(jobs) and len(active) < workers:
                if spent + .08*(len(active)+1) > (transport_policy or {}).get('stage_budget_usd',2):
                    raise RuntimeError('Finite run budget reached; saved checkpoints retained')
                future = pool.submit(job_run, jobs[submitted]); active[future] = submitted
                submitted += 1
            done, _ = wait(active, return_when=FIRST_COMPLETED)
            for future in done:
                results.extend(future.result()['rows']); del active[future]; completed += 1
            pipeline.write_rows(root/'progress.jsonl', sorted(results, key=lambda r: r['id']))
            if completed % 10 == 0 or completed == len(jobs):
                print(json.dumps({'folder': root.name, 'batches': completed, 'total': len(jobs),
                                  'headlines': len(results), 'wall_seconds': round(time.monotonic()-started, 2)}), flush=True)
    assert {r['id'] for r in results} == set(range(len(targets)))
    results.sort(key=lambda r: r['id'])
    pipeline.write_rows(root/'results.jsonl', results)
    enriched = [{**source, 'model': MODEL, 'requested_provider': PROVIDER,
                  'selection': row['result'], 'processing_error': row['error'],
                  'classification_available_at_utc': row['validation_available_at_utc'],
                  'context_cutoff_utc': row['batch_context_cutoff_utc'],
                  'worldview_as_of_utc': inputs['worldview']['state_as_of_utc']}
                for source, row in zip(inputs['targets'], results)]
    pipeline.write_rows(root/'classified.jsonl', enriched)
    pipeline.write_rows(root/'selected.jsonl', [r for r in enriched if r['selection'] and r['selection']['decision'] == 'K'])
    pipeline.write_rows(root/'context.jsonl', [r for r in enriched if r['selection'] and r['selection']['decision'] == 'C'])
    pipeline.write_rows(root/'skipped.jsonl', [r for r in enriched if r['selection'] and r['selection']['decision'] == 'D'])
    pipeline.write_rows(root/'pending.jsonl', [r for r in enriched if not r['selection'] or r['selection']['decision'] == 'Q'])
    elapsed = time.monotonic()-started
    summary = {**costs(root), 'model': MODEL, 'requested_provider': PROVIDER,
        'started_at_utc': started_utc, 'completed_at_utc': now(), 'wall_seconds': elapsed,
        'headlines_per_second': len(targets)/elapsed, 'messages': len(targets), 'batch_size': batch_size,
        'workers': workers, 'worker_pids': sorted({json.loads((Path(j[0])/'batch.json').read_text(encoding='utf8'))['worker_pid'] for j in jobs}),
        'selection_counts': dict(Counter((r['result'] or {}).get('decision', 'processing_failed') for r in results)),
        'primary_validation_errors': sum(bool(r['primary_error']) for r in results),
        'selection_unresolved': sum(r['result'] is None for r in results),
        'deduplication_run': False, 'Telegram_requests': 0, 'database_writes': 0,
        'services_started_or_restarted': False, 'Oil_recalculated': False,
        'limitations': ['Topic selection only; no novelty/impact judgment.',
            'Reconstructed opening worldview; batch peers visible, not a lookahead-free live simulation.',
            'Reported wall time includes worker startup and repairs. A resumed run is not a fresh speed benchmark.',
            'Failed API requests without usage have reserves, not observed charges.']}
    save(root/'summary.json', summary)
    print(json.dumps(summary, indent=2), flush=True)
    return enriched, summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--key-file', type=Path, required=True)
    parser.add_argument('--scope', choices=['test', 'week'], required=True)
    parser.add_argument('--workers', type=int, default=4)
    args = parser.parse_args()
    if not 1 <= args.workers <= 8:
        raise ValueError('Use 1-8 finite worker processes')
    if args.scope == 'test':
        source = json.loads(Path('research/headline_judging/nq/nq_qwen38_comparison_examples/inputs.json').read_text(encoding='utf8'))
        inputs = {k: source[k] for k in ('targets', 'worldview')}
        if len(inputs['targets']) != 20:
            raise ValueError('Unexpected test set')
        execute(args.output/'serial', inputs, args.key_file, workers=1)
        execute(args.output/'parallel', inputs, args.key_file, workers=args.workers)
    else:
        source = json.loads(Path('research/headline_judging/nq/nq_qwen38_flash_oct12_18_v2/inputs.json').read_text(encoding='utf8'))
        inputs = {'targets': source['selection_targets'], 'worldview': source['worldview']}
        execute(args.output, inputs, args.key_file, batch_size=20, workers=args.workers)


if __name__ == '__main__':
    main()
