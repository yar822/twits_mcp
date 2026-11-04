"""Finite, resumable, file-only Qwen3.8 Flash replay for Oct12-18 2026.

Reads cached Telegram data only. Never manages a service, writes SQLite, or
invokes another model. Raw API responses and every headline decision survive.
"""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import argparse
import inspect
import json
import math
from pathlib import Path
import re
import sqlite3
from threading import Lock
import time

from . import nq_qwen_pipeline as pipeline
from .topic_router_benchmark import Client, digest, save

MODEL = 'qwen/qwen3.8-flash'
VERSION = 'nq-qwen38-week-v1'
START = '2026-10-12T00:00:00Z'
END = '2026-10-19T00:00:00Z'
OLD = Path('research/headline_judging/nq/nq_qwen_strict_oct12_18_v3')


def utcnow():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def normalized(text):
    return re.sub(r'\s+', ' ', text).strip().casefold()


class RetrievalIndex:
    """Precompute the tested retrieval features; keep its ranking unchanged."""
    def __init__(self, records):
        self.records = sorted(records, key=pipeline.order)
        self.features = []
        self.by_macro, self.by_entity = defaultdict(set), defaultdict(set)
        for i, r in enumerate(self.records):
            w, e, m = pipeline.words(r['text']), pipeline.entities(r['text']), pipeline.macro(r['text'])
            self.features.append((w, e, m))
            self.by_macro[m[:2]].add(i)
            for entity in e:
                self.by_entity[entity].add(i)

    def retrieve(self, target, limit=3):
        tw, te, (release, country, months) = pipeline.words(target['text']), pipeline.entities(target['text']), pipeline.macro(target['text'])
        pool = self.by_macro[(release, country)] if release and country else set(range(len(self.records)))
        if te:
            pool = pool & set().union(*(self.by_entity[e] for e in te))
        ranked = []
        for i in pool:
            old = self.records[i]
            if pipeline.order(old) >= pipeline.order(target):
                continue
            ow, oe, (_, _, om) = self.features[i]
            if release and country:
                if months and om and not months & om:
                    continue
                if not om and old['publication_time'][:10] != target['publication_time'][:10]:
                    continue
            overlap, entity_overlap = tw & ow, te & oe
            if not overlap and not entity_overlap:
                continue
            score = 100*len(entity_overlap) + (100 if release and country else 0)
            score += 10*len(overlap)/math.sqrt(max(1, len(ow)))
            score += 10 if months and months & om else 0
            score += 3 if old['publication_time'][:10] == target['publication_time'][:10] else 0
            ranked.append((score, pipeline.order(old), old))
        return [r[2] for r in sorted(ranked, key=lambda x: (x[0], x[1]), reverse=True)[:limit]]


class Pacer:
    def __init__(self, interval=4.0, maximum=20.0):
        self.lock, self.interval, self.next_time = Lock(), interval, 0.0
        self.minimum, self.maximum = interval, maximum
        self.successes, self.rate_limits, self.new_requests = 0, 0, 0

    def wait(self):
        with self.lock:
            delay = self.next_time-time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.next_time = time.monotonic()+self.interval
            self.new_requests += 1

    def outcome(self, limited):
        with self.lock:
            if limited:
                self.rate_limits += 1; self.successes = 0
                self.interval = min(self.maximum, max(self.minimum*2, self.interval*1.5))
            else:
                self.successes += 1
                if self.successes >= 10:
                    self.interval = max(self.minimum, self.interval*.85); self.successes = 0


class PacedClient(Client):
    def __init__(self, *args, pacer, **kwargs):
        super().__init__(*args, **kwargs)
        self.pacer = pacer

    def once(self, model, payload, phase):
        key = digest({'model': model, 'prompt': self.prompt, 'payload': payload, 'phase': phase})
        cached = (self.root/'requests'/f'{key}.json').exists()
        if not cached:
            self.pacer.wait()
        response = super().call(model, payload, phase)
        if not cached:
            self.pacer.outcome(response.get('error') == 'transport_failed_status_429')
        return response

    def call(self, model, payload, phase='primary'):
        response = self.once(model, payload, phase)
        for attempt, delay in enumerate((20, 40), 1):
            if response.get('error') != 'transport_failed_status_429':
                break
            retry_phase = phase+f'_rate_limit_retry_{attempt}'
            key = digest({'model': model, 'prompt': self.prompt, 'payload': payload, 'phase': retry_phase})
            if not (self.root/'requests'/f'{key}.json').exists():
                time.sleep(delay)
            response = self.once(model, payload, retry_phase)
        return response


def freeze(root):
    path = root/'inputs.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf8'))
    db = sqlite3.connect('file:data/market_twits.sqlite3?mode=ro', uri=True)
    try:
        history = [{'id': f'-1001263412188:{i}', 'publication_time': dt, 'text': text,
                    'permalink': f'https://t.me/marketfeed/{i}'} for i, dt, text in db.execute(
            "SELECT message_id,message_datetime,message FROM messages WHERE channel_id=-1001263412188 AND message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id",
            ('2026-10-05', '2026-10-19'))]
    finally:
        db.close()
    raw = [r for r in history if START <= r['publication_time'] < END]
    # Classify the first weekly occurrence even if its exact earlier copy is in
    # warmup. This avoids inferring relevance for an unclassified preperiod post.
    earliest, weekly, local, first_week = {}, {}, {}, []
    for r in history:
        key = normalized(r['text'])
        if START <= r['publication_time'] < END:
            if key not in weekly:
                weekly[key] = r['id']; first_week.append(r)
            if key in earliest:
                local[r['id']] = earliest[key]
        earliest.setdefault(key, r['id'])
    representative = {r['id']: weekly[normalized(r['text'])] for r in raw}
    opening = json.loads(Path('research/worldview_construction/nq/nq_worldview_opening_20261012/judge_context.json').read_text(encoding='utf8'))
    assert opening['state_as_of_utc'] == START
    worldview = {k: opening[k] for k in ('state_as_of_utc', 'summary', 'topics')}
    result = {'raw': raw, 'history': history, 'selection_targets': first_week,
              'weekly_representative': representative, 'exact_earlier': local,
              'worldview': worldview, 'start_utc': START, 'end_exclusive_utc': END,
              'history_policy': 'Oct5-11 cached warmup plus strictly earlier week headlines; no later references.'}
    assert len(raw) == len({r['id'] for r in raw})
    save(path, result); pipeline.write_rows(root/'input.jsonl', raw)
    return result


def stage(folder, key, prompt, targets, validator, pacer, worldview=None, *, batch_size=10,
          workers=2, max_tokens=3000, seed_rows=None):
    folder.mkdir(exist_ok=True); (folder/'requests').mkdir(exist_ok=True); (folder/'batches').mkdir(exist_ok=True)
    client = PacedClient(folder, key, pacer=pacer, prompt=prompt, max_tokens=max_tokens, max_calls=1400, max_cost=10.0)
    seed_rows = seed_rows or []
    seeded = {r['id'] for r in seed_rows}
    targets = [t for t in targets if t['id'] not in seeded]
    jobs = [targets[i:i+batch_size] for i in range(0, len(targets), batch_size)]
    def process(index, original):
        payload = {'messages': original}
        if worldview is not None:
            payload['worldview'] = worldview
        path = folder/'batches'/f'{index:04d}.json'
        stamp = digest({'model': MODEL, 'prompt': prompt, 'payload': payload})
        if path.exists():
            previous = json.loads(path.read_text(encoding='utf8'))
            if previous['input_hash'] != stamp:
                raise ValueError('Batch input differs from checkpoint')
            return previous['rows']
        response = client.call(MODEL, payload)
        valid, errors = validator(response['raw'], original)
        primary = dict(errors); available = {i: response.get('available_at_utc') for i in valid}
        bad = [t for t in original if t['id'] in errors]
        if bad:
            repair = client.call(MODEL, {**payload, 'messages': bad, 'validation_feedback': errors}, 'repair')
            repaired, remaining = validator(repair['raw'], bad)
            valid.update(repaired); errors.update(remaining)
            available.update({i: repair.get('available_at_utc') for i in repaired})
        completed = utcnow()
        rows = [{'id': t['id'], 'result': valid.get(t['id']),
                 'error': errors.get(t['id']) if t['id'] not in valid else None,
                 'primary_error': primary.get(t['id']), 'available_at_utc': available.get(t['id']),
                 'validation_available_at_utc': completed} for t in original]
        save(path, {'input_hash': stamp, 'rows': rows})
        return rows
    result = list(seed_rows)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(process, i, original) for i, original in enumerate(jobs)]
        for complete, future in enumerate(as_completed(futures), 1):
            result.extend(future.result())
            pipeline.write_rows(folder/'progress.jsonl', sorted(result, key=lambda r: r['id']))
            if complete % 5 == 0 or complete == len(jobs):
                print(json.dumps({'stage': folder.name, 'batches': complete, 'total_batches': len(jobs),
                    'headlines': len(result), 'valid': sum(r['result'] is not None for r in result),
                    'rate_limits': pacer.rate_limits, 'request_interval': round(pacer.interval, 2)}), flush=True)
    pipeline.write_rows(folder/'results.jsonl', sorted(result, key=lambda r: r['id']))
    return {r['id']: r for r in result}


def assemble(inputs, selections, novelties, aliases):
    first = {i: r for i, r in enumerate(inputs['selection_targets'])}
    source_to_index = {r['id']: i for i, r in first.items()}
    primary = {}
    for i, source in first.items():
        out = pipeline.finalize(source, selections[i], novelties.get(i), aliases.get(i), model=MODEL)
        if source['id'] in inputs['exact_earlier'] and out['selection_decision'] == 'K':
            out.update(route='repeat', suppressed=True, novelty_status='exact_repeat', review_required=False,
                       related_message_id=inputs['exact_earlier'][source['id']], processing_source='local_exact_novelty')
        else:
            out['processing_source'] = 'qwen'
        out['model_response_available_at_utc'] = out.get('classification_available_at_utc')
        out['classification_available_at_utc'] = max(filter(None, (
            selections[i].get('validation_available_at_utc'),
            (novelties.get(i) or {}).get('validation_available_at_utc'))))
        out['worldview_as_of_utc'] = inputs['worldview']['state_as_of_utc']
        out['pipeline_version'] = VERSION
        primary[source['id']] = out
    rows = []
    for source in inputs['raw']:
        representative = inputs['weekly_representative'][source['id']]
        parent = primary[representative]
        if source['id'] == representative:
            rows.append(parent); continue
        out = {**parent, **source, 'input_hash': digest(source['text']),
               'processing_source': 'local_exact_inherited_relevance', 'qwen_taken': False,
               'relevance_source_message_id': representative, 'context_cutoff_utc': source['publication_time']}
        if parent['selection_decision'] == 'K':
            out.update(route='repeat', novelty_status='exact_repeat', suppressed=True,
                       review_required=False, related_message_id=inputs['exact_earlier'][source['id']])
        rows.append(out)
    byid = {r['id']: r for r in rows}; history = {r['id']: r for r in inputs['history']}
    def root(ident):
        seen = set()
        while ident in byid and byid[ident]['route'] == 'repeat':
            if ident in seen:
                raise ValueError('Repeat cycle')
            seen.add(ident); prior = byid[ident]['related_message_id']
            if pipeline.order(history[prior]) >= pipeline.order(history[ident]):
                raise ValueError('Non-earlier repeat reference')
            ident = prior
        return ident
    selected = {r['id']: r for r in rows if r['route'] == 'keep'}
    preperiod = {}
    for row in rows:
        row['qwen_taken'] = row.get('qwen_taken', True)
        row['novelty_pending'] = row['novelty_status'] in ('uncertain', 'processing_failed', 'suppression_rejected')
        if row['route'] == 'repeat':
            earlier = root(row['id']); row['repeat_root_id'] = earlier
            if history[earlier]['publication_time'] < START:
                preperiod[earlier] = {**history[earlier], 'processing_source': 'earlier_preperiod_reference'}
            elif earlier not in selected:
                selected[earlier] = {**history[earlier], 'route': 'keep', 'processing_source': 'earlier_repeat_representative',
                    'relevance_inferred_from_validated_repeat': True, 'represented_target_id': row['id']}
        row['event_id'] = 'nq-qwen38:'+row.get('repeat_root_id', row['id'])
        row['event_link_provisional'] = True
    assert len(rows) == len(inputs['raw']) == len(byid)
    return rows, sorted(selected.values(), key=pipeline.order), list(preperiod.values())


def batch_context_bounds(root, reuse_source=None):
    """Conservative visible-context bounds, including later peers in a batch.

    The prompt forbids using peer headlines, but their text was visible. Do not
    advertise this file replay as a strictly chronological historical signal.
    """
    bounds = {}
    for directory in [root] + ([Path(reuse_source)] if reuse_source else []):
        for path in directory.glob('*/requests/*.json'):
            response = json.loads(path.read_text(encoding='utf8'))
            if not response.get('available_at_utc'):
                continue
            messages = response['payload'].get('messages', [])
            times = [r['publication_time'] for r in messages if r.get('publication_time')]
            times += [p['publication_time'] for r in messages for p in r.get('earlier', [])]
            if not times:
                continue
            cutoff = max(times)
            for r in messages:
                bounds[r['id']] = max(bounds.get(r['id'], cutoff), cutoff)
    return bounds


def export(root, inputs, selections, novelties, aliases):
    rows, selected, preperiod = assemble(inputs, selections, novelties, aliases)
    recipe = json.loads((root/'recipe.json').read_text(encoding='utf8'))
    reuse_source = recipe.get('reuse_source')
    bounds = batch_context_bounds(root, reuse_source)
    source_indices = {r['id']: i for i, r in enumerate(inputs['selection_targets'])}
    source_rows = {r['id']: r for r in rows}
    for row in rows + selected:
        representative = inputs['weekly_representative'][row['id']]
        bound = max(row['publication_time'], bounds.get(source_indices[representative], row['publication_time']))
        if row.get('relevance_inferred_from_validated_repeat'):
            target = source_rows[row['represented_target_id']]
            target_rep = inputs['weekly_representative'][target['id']]
            bound = max(bound, target['publication_time'], bounds.get(source_indices[target_rep], target['publication_time']))
            row.update(classification_available_at_utc=target['classification_available_at_utc'],
                       model=MODEL, prompt_version=pipeline.VERSION, pipeline_version=VERSION,
                       worldview_as_of_utc=inputs['worldview']['state_as_of_utc'],
                       event_id='nq-qwen38:'+row['id'], event_link_provisional=True)
        row['intended_source_cutoff_utc'] = row['publication_time']
        row['context_cutoff_utc'] = bound
        row['context_cutoff_policy'] = 'Conservative upper bound including visible batch peers; not a lookahead-free replay.'
    pipeline.write_rows(root/'qwen_results.jsonl', rows)
    pipeline.write_rows(root/'selected.jsonl', selected)
    pipeline.write_rows(root/'context.jsonl', [r for r in rows if r['route'] == 'context'])
    pipeline.write_rows(root/'review.jsonl', [r for r in rows if r['review_required'] or r['route'] == 'review'])
    pipeline.write_rows(root/'processing_failed.jsonl', [r for r in rows if r['processing_status'] == 'processing_failed' or r['novelty_status'] == 'processing_failed'])
    pipeline.write_rows(root/'relevance_uncertain.jsonl', [r for r in rows if r['relevance_status'] == 'uncertain'])
    pipeline.write_rows(root/'duplicates.jsonl', [r for r in rows if r['route'] == 'repeat'])
    pipeline.write_rows(root/'preperiod_references.jsonl', preperiod)
    byid = {r['id']: r for r in rows}; kept = {r['id'] for r in selected}
    # Coverage labels are comparison references only, not supplied to either LLM stage.
    old = {r['id']: r for r in pipeline.read_rows(OLD/'qwen_results.jsonl')}
    reference_path = Path('research/headline_judging/nq/nq_worldview_qwen_routed_oct12_18_v1/routed_decisions.jsonl')
    important = {r['id'] for r in pipeline.read_rows(reference_path) if r['strength'] == 'high'}
    important.update('-1001263412188:'+ident for ident, _, expected, _ in pipeline.CASES if expected == 'K')
    checks = []
    for ident in sorted(important, key=lambda i: pipeline.order(byid[i])):
        row = byid[ident]
        status = ('represented' if ident in kept else 'earlier_in_period' if row.get('repeat_root_id') in kept else
                  'already_preperiod' if row['route'] == 'repeat' else 'unresolved' if row['route'] == 'review' else 'excluded')
        checks.append({**row, 'coverage': status, 'old_decision': old.get(ident, {}).get('decision')})
    save(root/'important_checks.json', checks)
    ledger = [json.loads(p.read_text(encoding='utf8')) for p in root.glob('*/requests/*.json')]
    own_ledger = list(ledger)
    if reuse_source:
        ledger += [json.loads(p.read_text(encoding='utf8')) for p in Path(reuse_source).glob('*/requests/*.json')]
    summary = {'version': VERSION, 'model': MODEL, 'completed_at_utc': utcnow(),
        'raw_messages': len(rows), 'unique_weekly_texts': len(inputs['selection_targets']),
        'local_exact_weekly_duplicates': len(rows)-len(inputs['selection_targets']),
        'exact_earlier_matches_including_warmup': len(inputs['exact_earlier']),
        'selection_counts_unique': dict(Counter((r['result'] or {'decision': 'processing_failed'})['decision'] for r in selections.values())),
        'raw_route_counts': dict(Counter(r['route'] for r in rows)),
        'novelty_counts_relevant_unique': dict(Counter(r['novelty_status'] for r in rows if r['qwen_taken'] and r['selection_decision'] == 'K')),
        'selected_period_headlines_including_earlier_representatives': len(selected),
        'retained_targets': sum(r['route'] == 'keep' for r in rows),
        'retained_with_novelty_review': sum(r['route'] == 'keep' and r['novelty_pending'] for r in rows),
        'processing_failed': sum(r['processing_status'] == 'processing_failed' for r in rows),
        'novelty_processing_failed_retained': sum(r['novelty_status'] == 'processing_failed' for r in rows),
        'relevance_uncertain': sum(r['relevance_status'] == 'uncertain' for r in rows),
        'review_queue': sum(r['review_required'] or r['route'] == 'review' for r in rows),
        'preperiod_fact_references': len(preperiod), 'important_reference_headlines': len(checks),
        'important_coverage': dict(Counter(r['coverage'] for r in checks)),
        'old_automatic_selected': 372, 'old_automatic_pending': 623,
        'reported_cost_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] == 'reported'),
        'reported_cost_usd_this_directory': sum(r['usage']['cost'] for r in own_ledger if r['usage']['cost_basis'] == 'reported'),
        'cost_includes_earlier_attempt': reuse_source,
        'reused_successful_selection_rows': len(json.loads((root/'reused_selection.json').read_text(encoding='utf8'))['rows']) if reuse_source else 0,
        'diagnostic_HTTP_429_without_usage': 2 if reuse_source else 0,
        'unknown_charge_reserve_usd': sum(r['usage']['cost'] for r in ledger if r['usage']['cost_basis'] != 'reported'),
        'API_calls': len(ledger), 'HTTP_429': sum(r.get('error') == 'transport_failed_status_429' for r in ledger),
        'DeepSeek_calls': 0, 'Telegram_requests': 0, 'database_writes': 0, 'services_started_or_restarted': False,
        'limitations': ['Reconstructed pre-week worldview, not a historical live signal or causal backtest.',
            'Batch peers visible; only strictly earlier references permitted, but not a lookahead-free replay.',
            'New/unmatched means no match found in three retrieved earlier candidates, not first publication anywhere.',
            'Importance/direction are not judged here. Cached high labels are coverage references, not independent truth.',
            'Unknown charge reserves are not reported spend; failed requests have no usage information.']}
    save(root/'summary.json', summary)
    lines = ['# NQ filtered headlines: October 12–18 2026 (UTC)', '',
             'Relevant first matched reports and updates; not a major/direction classification. Review flags retain the headline. Preperiod originals are in a separate reference file.', '']
    for r in selected:
        lines.append(f"- **{r['publication_time']} · {r.get('novelty_status', 'earlier representative')}** [{r['id'].split(':')[-1]}]({r['permalink']}): {r['text'].replace(chr(10), ' ')}")
    (root/'selected.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    print(json.dumps(summary, indent=2), flush=True)


def run(root, key, live=False, *, efficient=False, reuse=None):
    root.mkdir(parents=True, exist_ok=True)
    inputs = freeze(root)
    selection_batch, novelty_batch = (40, 20) if efficient else (10, 10)
    workers, interval, maximum = (4, 2, 10) if efficient else (2, 4, 20)
    seed_rows = []
    if reuse:
        old_inputs = json.loads((reuse/'inputs.json').read_text(encoding='utf8'))
        old_recipe = json.loads((reuse/'recipe.json').read_text(encoding='utf8'))
        if digest(old_inputs) != digest(inputs) or old_recipe['model'] != MODEL or old_recipe['selection_prompt'] != pipeline.SELECT_PROMPT:
            raise ValueError('Reuse inputs/model/prompt differ')
        seed_rows = [r for r in pipeline.read_rows(reuse/'selection/progress.jsonl') if r['result']]
        save(root/'reused_selection.json', {'source': str(reuse), 'rows': seed_rows})
    recipe = {'version': VERSION, 'model': MODEL, 'input_hash': digest(inputs),
              'selection_prompt': pipeline.SELECT_PROMPT, 'novelty_prompt': pipeline.DEDUP_PROMPT,
              'selection_batch_size': selection_batch, 'novelty_batch_size': novelty_batch,
              'temperature': 0, 'seed': 42, 'reasoning': False,
              'selection_max_output_tokens': 6000 if efficient else 3000,
              'novelty_max_output_tokens': 4500 if efficient else 3000,
              'workers': workers, 'initial_request_interval_seconds': interval,
              'maximum_request_interval_seconds': maximum,
              'reuse_source': str(reuse) if reuse else None,
              'stage_call_limit': 1400, 'stage_budget_usd_including_unknown_reserves': 10.0,
              'validator_hash': digest(''.join(inspect.getsource(f) for f in (
                  pipeline.validate_selection, pipeline.result_rows, pipeline.validate_novelty,
                  pipeline.repeat_problems, pipeline.quote_in, pipeline.finalize)))}
    if (root/'recipe.json').exists() and json.loads((root/'recipe.json').read_text(encoding='utf8')) != recipe:
        raise ValueError('Frozen run differs; use new directory')
    save(root/'recipe.json', recipe); save(root/'worldview.json', inputs['worldview'])
    print(json.dumps({'raw': len(inputs['raw']), 'selection_targets': len(inputs['selection_targets']), 'live': live}), flush=True)
    if not live:
        return
    pacer = Pacer(interval, maximum)
    selection_targets = [{'id': i, 'publication_time': r['publication_time'], 'text': r['text']}
                         for i, r in enumerate(inputs['selection_targets'])]
    selection = stage(root/'selection', key, pipeline.SELECT_PROMPT, selection_targets, pipeline.validate_selection,
                      pacer, inputs['worldview'], batch_size=selection_batch, workers=workers,
                      max_tokens=6000 if efficient else 3000, seed_rows=seed_rows)
    index = RetrievalIndex(inputs['history']); novelty_targets, aliases = [], {}
    for i, source in enumerate(inputs['selection_targets']):
        if not selection[i]['result'] or selection[i]['result']['decision'] != 'K' or source['id'] in inputs['exact_earlier']:
            continue
        prior = index.retrieve(source)
        aliases[i] = {j: r['id'] for j, r in enumerate(prior)}
        assert all(pipeline.order(r) < pipeline.order(source) for r in prior)
        novelty_targets.append({'id': i, 'publication_time': source['publication_time'], 'text': source['text'],
            'earlier': [{'id': j, 'publication_time': r['publication_time'], 'text': r['text']} for j, r in enumerate(prior)]})
    pipeline.write_rows(root/'novelty_inputs.jsonl', novelty_targets)
    save(root/'candidate_aliases.json', {str(i): a for i, a in aliases.items()})
    print(json.dumps({'selection_complete': True, 'selected_for_novelty': len(novelty_targets)}), flush=True)
    novelty = stage(root/'novelty', key, pipeline.DEDUP_PROMPT, novelty_targets, pipeline.validate_novelty, pacer,
                    batch_size=novelty_batch, workers=workers, max_tokens=4500 if efficient else 3000)
    export(root, inputs, selection, novelty, aliases)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description='Finite cached Oct12-18 Qwen3.8 Flash run; no services.')
    p.add_argument('--output', type=Path, required=True); p.add_argument('--key-file', type=Path)
    p.add_argument('--live', action='store_true')
    p.add_argument('--efficient', action='store_true'); p.add_argument('--reuse', type=Path)
    args = p.parse_args(); run(args.output, args.key_file, args.live, efficient=args.efficient, reuse=args.reuse)
