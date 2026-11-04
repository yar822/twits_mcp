"""Matched-work, file-only Qwen3.8 model comparison on 20 frozen examples."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import argparse
import json
from pathlib import Path
import time

from . import nq_qwen_pipeline as pipeline
from .topic_router_benchmark import Client, digest, save

MODELS = ('qwen/qwen3.8-27b', 'qwen/qwen3.8-flash')
BASE = Path('research/headline_judging/nq/nq_qwen_pipeline_examples_v5')


class RateLimitRecoveryClient(Client):
    """Replay successful cache; at most two delayed retries of HTTP 429 only."""
    def call(self, model, payload, phase='primary'):
        response = super().call(model, payload, phase)
        for attempt, delay in enumerate((20, 40), 1):
            if response.get('error') != 'transport_failed_status_429':
                break
            retry_phase = phase + f'_rate_limit_retry_{attempt}'
            key = digest({'model': model, 'prompt': self.prompt, 'payload': payload, 'phase': retry_phase})
            if not (self.root/'requests'/f'{key}.json').exists():
                time.sleep(delay)
            response = super().call(model, payload, retry_phase)
        return response


def freeze(root):
    path = root/'inputs.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf8'))
    original = json.loads((BASE/'inputs.json').read_text(encoding='utf8'))
    selection = [{'worldview': original['worldview'], 'messages': [
        {'id': i, 'text': t['text'], 'publication_time': t['publication_time']}
        for i, t in enumerate(original['targets'])][start:start+10]}
        for start in range(0, len(original['targets']), 10)]
    novelty_targets = pipeline.read_rows(BASE/'novelty_inputs.jsonl')
    assert len(original['targets']) == 20 and len(novelty_targets) == 17
    value = {'targets': original['targets'], 'worldview': original['worldview'],
             'candidates': original['candidates'], 'selection_payloads': selection,
             'novelty_payloads': [{'messages': novelty_targets[i:i+10]} for i in range(0, len(novelty_targets), 10)],
             'baseline_recipe_hash': digest(json.loads((BASE/'recipe.json').read_text(encoding='utf8'))),
             'policy': 'Identical 20 relevance inputs AND identical 17 novelty inputs for both models. Fixed novelty workload avoids rewarding a model for dropping relevant headlines. Novelty-stage evaluation is independent of its selection gate.'}
    save(path, value)
    return value


def costs(folder):
    ledger = [json.loads(p.read_text(encoding='utf8')) for p in folder.glob('*/requests/*.json')]
    return {'reported_cost_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] == 'reported'),
            'unknown_charge_reserve_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] != 'reported'),
            'API_calls': len(ledger), 'primary_calls': sum(r['phase'] == 'primary' for r in ledger),
            'repair_calls': sum(r['phase'] == 'repair' for r in ledger),
            'input_tokens': sum(r['usage'].get('prompt_tokens', 0) for r in ledger),
            'output_tokens': sum(r['usage'].get('completion_tokens', 0) for r in ledger),
            'cached_input_tokens': sum((r['usage'].get('prompt_tokens_details') or {}).get('cached_tokens', 0) for r in ledger),
            'reasoning_tokens': sum((r['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for r in ledger),
            'providers': dict(Counter(r['usage'].get('provider') for r in ledger)),
            'transport_errors': dict(Counter(r['error'] for r in ledger if r.get('error'))),
            'successful_requests': sum(not r.get('error') for r in ledger),
            'successful_primary_requests': sum(not r.get('error') and r['phase'].startswith('primary') for r in ledger),
            'successful_repair_requests': sum(not r.get('error') and r['phase'].startswith('repair') for r in ledger),
            'rate_limit_failures': sum(r.get('error') == 'transport_failed_status_429' for r in ledger),
            'successful_request_mean_seconds': sum(r['elapsed_seconds'] for r in ledger if not r.get('error'))/sum(not r.get('error') for r in ledger) if any(not r.get('error') for r in ledger) else None,
            'request_mean_seconds': sum(r['elapsed_seconds'] for r in ledger)/len(ledger) if ledger else None,
            'primary_request_mean_seconds': sum(r['elapsed_seconds'] for r in ledger if r['phase'] == 'primary')/sum(r['phase'] == 'primary' for r in ledger) if ledger else None,
            'stage_costs': {stage: sum(json.loads(p.read_text(encoding='utf8'))['usage']['cost']
                            for p in (folder/stage/'requests').glob('*.json')
                            if json.loads(p.read_text(encoding='utf8'))['usage']['cost_basis'] == 'reported')
                            for stage in ('selection', 'novelty')}}


def evaluate_model(folder, key, model, inputs):
    folder.mkdir(exist_ok=True)
    started = time.monotonic()
    selection = pipeline.call_stage(folder/'selection', key, pipeline.SELECT_PROMPT,
                    inputs['selection_payloads'], pipeline.validate_selection, model=model,
                    client_factory=RateLimitRecoveryClient, workers=1)
    novelty = pipeline.call_stage(folder/'novelty', key, pipeline.DEDUP_PROMPT,
                    inputs['novelty_payloads'], pipeline.validate_novelty, model=model,
                    client_factory=RateLimitRecoveryClient, workers=1)
    completed = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    actual, novelty_only = [], []
    for i, source in enumerate(inputs['targets']):
        mapping = {j: e['id'] for j, e in enumerate(inputs['candidates'][source['id']])}
        out = pipeline.finalize(source, selection[i], novelty.get(i), mapping, model=model)
        out.update(validation_available_at_utc=completed, worldview_as_of_utc=inputs['worldview']['state_as_of_utc'])
        actual.append(out)
        if i in novelty:
            forced_relevant = {'result': {'topics': 'G', 'decision': 'K', 'reason': 'Matched-work novelty evaluation only'},
                               'error': None, 'available_at_utc': completed}
            novelty_only.append(pipeline.finalize(source, forced_relevant, novelty[i], mapping, model=model))
    pipeline.write_rows(folder/'results.jsonl', actual)
    pipeline.write_rows(folder/'matched_novelty_results.jsonl', novelty_only)
    pipeline.write_rows(folder/'review.jsonl', [r for r in actual if r['review_required']])
    must_select = {i for i, (_, _, expected, _) in enumerate(pipeline.CASES) if expected == 'K'}
    missed = [inputs['targets'][i]['id'] for i in must_select if selection[i]['result'] and selection[i]['result']['decision'] in ('C', 'D')]
    pending_important = [inputs['targets'][i]['id'] for i in must_select if not selection[i]['result'] or selection[i]['result']['decision'] == 'Q']
    by_novelty = {r['id']: r for r in novelty_only}
    unexpected_suppression = [r['id'] for r in novelty_only if r['suppressed'] and
                             r['id'].split(':')[-1] not in {ident for ident, _, _, expected in pipeline.CASES if expected == {'R'}}]
    novelty_matches = 0; novelty_checked = 0
    status_codes = {'new_or_unmatched': 'N', 'update': 'U', 'repeat': 'R', 'uncertain': 'Q'}
    for source, (_, _, _, expected) in zip(inputs['targets'], pipeline.CASES):
        if expected:
            novelty_checked += 1
            row = by_novelty.get(source['id'], {})
            novelty_matches += status_codes.get(row.get('novelty_status')) in expected
    stats = {**costs(folder), 'model': model, 'this_invocation_wall_seconds': time.monotonic()-started,
             'selection_counts': dict(Counter(r['selection_decision'] for r in actual)),
             'pipeline_routes': dict(Counter(r['route'] for r in actual)),
             'matched_novelty_counts': dict(Counter(r['novelty_status'] for r in novelty_only)),
             'selection_primary_valid': len(selection)-sum(bool(r['primary_error']) for r in selection.values()),
             'novelty_primary_valid': len(novelty)-sum(bool(r['primary_error']) for r in novelty.values()),
             'selection_unresolved': sum(r['result'] is None for r in selection.values()),
             'novelty_unresolved': sum(r['result'] is None for r in novelty.values()),
             'important_targets': len(must_select), 'important_excluded': missed,
             'important_uncertain_or_failed': pending_important,
             'additional_repeat_candidates_for_review': unexpected_suppression,
             'novelty_expectation_matches': novelty_matches, 'novelty_expectations': novelty_checked}
    save(folder/'summary.json', stats)
    print(json.dumps(stats, indent=2), flush=True)
    return actual, novelty_only, stats


def run(root, key, live=False):
    root.mkdir(parents=True, exist_ok=True)
    inputs = freeze(root)
    if len(inputs['targets']) > pipeline.MAX_SAMPLE:
        raise ValueError('Only small examples allowed')
    recipe = {'models': list(MODELS), 'input_hash': digest(inputs),
              'selection_prompt': pipeline.SELECT_PROMPT, 'novelty_prompt': pipeline.DEDUP_PROMPT,
              'batch_size': 10, 'temperature': 0, 'seed': 42, 'reasoning_enabled': False,
              'response_format': 'json_object', 'max_output_tokens': 3000,
              'audit_expectations': [[ident, sel, sorted(nov)] for ident, _, sel, nov in pipeline.CASES],
              'workload': inputs['policy']}
    if (root/'recipe.json').exists() and json.loads((root/'recipe.json').read_text(encoding='utf8')) != recipe:
        raise ValueError('Frozen comparison changed; use a different output directory')
    save(root/'recipe.json', recipe)
    if not live:
        print(json.dumps({'models': MODELS, 'selection': 20, 'novelty': 17})); return
    def job(model):
        return model, evaluate_model(root/model.split('/')[-1], key, model, inputs)
    with ThreadPoolExecutor(max_workers=2) as pool:
        output = dict(pool.map(job, MODELS))
    first, second = MODELS
    a = {r['id']: r for r in output[first][0]}
    b = {r['id']: r for r in output[second][0]}
    an = {r['id']: r for r in output[first][1]}
    bn = {r['id']: r for r in output[second][1]}
    baseline = {r['id']: r for r in pipeline.read_rows(BASE/'results.jsonl')}
    comparisons = []
    for source, (_, label, _, _) in zip(inputs['targets'], pipeline.CASES):
        ident = source['id']
        row = {'id': ident, 'case': label, 'publication_time': source['publication_time'],
               'text': source['text'], 'permalink': source['permalink'], 'models': {}}
        for model, results, novelties in ((first, a, an), (second, b, bn), ('cached_qwen3.7_flash', baseline, baseline)):
            r = results[ident]; n = novelties.get(ident, {})
            row['models'][model] = {'selection': r['selection_decision'], 'selection_reason': r.get('relevance_reason'),
                 'novelty': n.get('novelty_status'), 'novelty_reason': n.get('novelty_reason', n.get('novelty_error')),
                 'prior': n.get('related_message_id'), 'proof': n.get('repeat_proof'), 'route': r['route']}
        row['selection_disagrees'] = a[ident]['selection_decision'] != b[ident]['selection_decision']
        row['novelty_disagrees'] = an.get(ident, {}).get('novelty_status') != bn.get(ident, {}).get('novelty_status')
        comparisons.append(row)
    save(root/'case_comparison.json', comparisons)
    save(root/'disagreements.json', [r for r in comparisons if r['selection_disagrees'] or r['novelty_disagrees']])
    summary = {'models': {m: output[m][2] for m in MODELS}, 'selection_inputs_per_model': 20,
        'matched_novelty_inputs_per_model': 17,
        'selection_disagreements': sum(r['selection_disagrees'] for r in comparisons),
        'novelty_disagreements': sum(r['novelty_disagrees'] for r in comparisons),
        'total_reported_cost_usd': sum(output[m][2]['reported_cost_usd'] for m in MODELS),
        'total_unknown_charge_reserve_usd': sum(output[m][2]['unknown_charge_reserve_usd'] for m in MODELS),
        'DeepSeek_calls': 0, 'Telegram_requests': 0, 'database_writes': 0, 'services_started_or_restarted': False,
        'limitations': ['20 enriched challenge/control examples; not an unbiased accuracy or production-cost benchmark.',
            'One pass/model, with at most one validation repair per batch; no repeated-run stability test.',
            'Matched novelty workload is fixed to 17 baseline factual candidates; costs are comparable stage work, not a full-week estimate.',
            'Cached Qwen3.7 decisions are shown for context; its exploratory spend is excluded from new-model cost comparison.',
            'Review expectations are assistant labels, not independent ground truth; inspect disagreements and all repeats.',
            'Auto-routed providers may have different prices. Reported usage includes provider caching/repairs where present.']}
    save(root/'summary.json', summary)
    lines = ['# Qwen3.8 matched-example comparison', '',
        inputs['policy'], '', 'Temperature 0; seed 42; reasoning disabled; JSON mode; batches of 10.', '',
        '| Metric | Qwen3.8 27B | Qwen3.8 Flash |', '|---|---:|---:|']
    for title, name in [('Reported cost USD', 'reported_cost_usd'), ('API requests', 'API_calls'),
        ('Successful JSON repair requests', 'successful_repair_requests'), ('HTTP 429 rejections', 'rate_limit_failures'),
        ('Input tokens', 'input_tokens'), ('Output tokens', 'output_tokens'),
        ('First-successful-response relevance valid /20', 'selection_primary_valid'), ('First-successful-response novelty valid /17', 'novelty_primary_valid'),
        ('Unresolved relevance', 'selection_unresolved'), ('Unresolved novelty', 'novelty_unresolved'),
        ('Mean request seconds', 'request_mean_seconds')]:
        lines.append(f'| {title} | {output[first][2][name]} | {output[second][2][name]} |')
    lines += ['', '## Case decisions', '', '| Case | 27B relevance / novelty | Flash relevance / novelty |', '|---|---|---|']
    for row in comparisons:
        x, y = row['models'][first], row['models'][second]
        lines.append(f"| [{row['case']}]({row['permalink']}) | {x['selection']} / {x['novelty']} | {y['selection']} / {y['novelty']} |")
    lines += ['', '## Limits', '', *['- '+item for item in summary['limitations']]]
    (root/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Compare exactly two Qwen3.8 models on frozen small examples only.')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--key-file', type=Path)
    p.add_argument('--live', action='store_true')
    args = p.parse_args(); run(args.output, args.key_file, args.live)
