"""Finite, explicitly authorized GLM judge-metadata comparison on cached inputs."""
import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import re
import sqlite3
import time

from worldview_create.background import ASSETS, instant
from worldview_judge import background_protocol as protocol
from twits_mcp import worldview_harness as h, worldview_store as store
from twits_mcp.gold_group_week import grouped_tasks, validate
from llm_backend.pool import worker_pool

PROJECT = Path(__file__).resolve().parents[1]
VERSION = 'gold-story-v25-background-v1'
SOURCE = PROJECT / 'research/headline_judging/gold/v2_glm53_low'
START, END = '2026-08-24T00:00:00Z', '2026-08-31T00:00:00Z'


def read_rows(path):
    return [json.loads(s) for s in Path(path).read_text(encoding='utf8').splitlines() if s.strip()]


class PilotDispatcher(h.Dispatcher):
    def finish(self, request, response):
        outcome = super().finish(request, response)
        if response.get('error') and response.get('raw') is None:
            raise RuntimeError('Selected backend failed; checkpoint retained, no fallback or transport retry')
        return outcome


def selected_policy():
    policy = h.policy_from_json(h.load(PROJECT / 'llm_backend/config/zcode_glm53_low.json'))
    if (policy.backend, policy.model, policy.reasoning_effort) != ('zcode_cli', 'GLM-5.3', 'low'):
        raise ValueError('Explicitly selected GLM-5.3 Low ZCode policy required; no fallback')
    return policy


def freeze_bundle(data):
    """New immutable bundle, leaving every earlier version file unchanged."""
    import tempfile
    old = PROJECT / 'worldview_judge/versions/gold-story-v24-research-v1'
    dependencies = [Path(p) for p in h.load(old / 'version.json')['dependencies']]
    dependencies += [PROJECT / 'worldview_judge' / n for n in (
        'harness.py', 'background_protocol.py', 'background_pilot.py')]
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        h.save(folder / 'gold.json', {k: data[k] for k in ('instrument', 'channel', 'wire_protocol', 'criteria')})
        (folder / 'judge_prompt.txt').write_text(protocol.prompt('judge', 'GC1!', data['criteria']['judge']), encoding='utf8')
        return store.freeze_version('judge', VERSION, {
            'gold.json': folder / 'gold.json', 'judge_prompt.txt': folder / 'judge_prompt.txt',
            'protocol.py': PROJECT / 'worldview_judge/background_protocol.py',
            'pilot.py': PROJECT / 'worldview_judge/background_pilot.py',
            'harness.py': PROJECT / 'worldview_judge/harness.py'},
            project=PROJECT, dependencies=sorted(set(dependencies)))


def prepare(root):
    root = Path(root).resolve()
    if root.exists():
        raise ValueError('Use a new pilot directory')
    original = h.load(SOURCE / 'inputs.json')
    manifest = h.load(SOURCE / 'manifest.json')
    if h.digest(original) != manifest['input_hash']:
        raise ValueError('Frozen GLM input hash differs')
    if h.digest((SOURCE / 'judge_prompt.txt').read_text(encoding='utf8')) != manifest['prompt_hash']:
        raise ValueError('Frozen GLM judge prompt differs')
    inputs = copy.deepcopy(original)
    targets = [t for t in inputs['payload']['targets'] if instant(START) <= instant(t['at']) < instant(END)]
    inputs['data']['wire_protocol'] = 'story-v2-background'
    represented = {s['id'] for t in targets for s in protocol.sources(t)}
    original_count, next_alias = len(targets), max(t['i'] for t in targets) + 1
    controls = []
    # Include every locally archived Gold-mention source in the week, even when
    # upstream selection/dedup excluded it. These are separate controls, not an
    # implicit republication or claim of new validated novelty.
    with sqlite3.connect((PROJECT / 'data/market_twits.sqlite3').as_uri() + '?mode=ro', uri=True) as c:
        rows = c.execute('SELECT message_id,message_datetime,message FROM messages '
                         'WHERE channel_id=? AND message_datetime>=? AND message_datetime<? '
                         'ORDER BY message_datetime,message_id', (-1001263412188, START[:10], END[:10])).fetchall()
    gold = []
    for ident, at, text in rows:
        if not re.search(ASSETS['GC1!'], text, re.I):
            continue
        ident = 'marketfeed:' + str(ident)
        gold.append({'id': ident, 'at': at, 'text': text})
        if ident in represented:
            continue
        target = {'i': next_alias, 'source_id': ident, 'at': at, 'text': text, 'earlier': [],
                  'dedup_assessment': {'novelty': 'uncertain', 'prior_alias': None}}
        protocol.enrich_target(target)
        targets.append(target); controls.append(ident)
        inputs['source_ids'][str(next_alias)] = ident
        inputs['prior_ids'][str(next_alias)] = {}
        next_alias += 1
    inputs['payload']['targets'] = sorted(targets, key=lambda t: (instant(t['at']), t['source_id']))
    aliases = {str(t['i']) for t in targets}
    inputs['source_ids'] = {str(k): v for k, v in inputs['source_ids'].items() if str(k) in aliases}
    inputs['prior_ids'] = {str(k): v for k, v in inputs['prior_ids'].items() if str(k) in aliases}
    validate(inputs, start=START, end=END)
    bundle = freeze_bundle(inputs['data'])
    root.mkdir(parents=True)
    h.save(root / 'inputs.json', inputs)
    h.save(root / 'policy.json', h.policy_json(selected_policy()))
    h.rows(root / 'gold_sources.jsonl', gold)
    baseline = [r for r in read_rows(SOURCE / 'judgments.jsonl') if instant(START) <= instant(r['publication_time']) < instant(END)]
    h.rows(root / 'baseline_judgments.jsonl', baseline)
    prompt = protocol.prompt('judge', 'GC1!', inputs['data']['criteria']['judge'])
    (root / 'judge_prompt.txt').write_text(prompt, encoding='utf8')
    protected = {str(p): store.sha(p) for p in [SOURCE / 'inputs.json', SOURCE / 'judgments.jsonl',
        SOURCE / 'manifest.json', SOURCE / 'judge_prompt.txt',
        PROJECT / 'worldview_output/gold_v2_glm53_low/manifest.json']}
    h.save(root / 'protected_files.json', protected)
    h.save(root / 'manifest.json', dict(
        version=VERSION, protocol_version=protocol.VERSION, input_hash=h.digest(inputs),
        prompt_hash=h.digest(prompt), bundle_sha256=store.sha(bundle / 'version.json'),
        original_run='v2_glm53_low', original_input_hash=manifest['input_hash'],
        start_utc=START, end_exclusive_utc=END, original_judge_units=original_count,
        added_archive_controls=controls, gold_sources=len(gold), judge_units=len(targets),
        timing_mode='retrospective_fixed', cutoff_check='failed_later_worldview_explicit_comparison',
        worldview_source_cutoff_utc=inputs['data']['worldview']['state_as_of_utc'],
        classification_context_cutoff_utc=inputs['data']['worldview']['state_as_of_utc'],
        selection_dedup='unchanged cached targets; separate archive controls have uncertain novelty',
        backend='zcode_cli', model='GLM-5.3', reasoning_effort='low',
        published=False, new_model_calls=0, created_at_utc=h.now()))
    return plan(root)


def plan(root):
    root = Path(root)
    inputs, manifest = h.load(root / 'inputs.json'), h.load(root / 'manifest.json')
    store.verify_version('judge', VERSION, project=PROJECT)
    if store.sha(PROJECT / 'worldview_judge/versions' / VERSION / 'version.json') != manifest['bundle_sha256']:
        raise ValueError('Frozen bundle differs')
    if h.digest(inputs) != manifest['input_hash']:
        raise ValueError('Frozen pilot inputs differ')
    prompt = protocol.prompt('judge', 'GC1!', inputs['data']['criteria']['judge'])
    if prompt != (root / 'judge_prompt.txt').read_text(encoding='utf8') or h.digest(prompt) != manifest['prompt_hash']:
        raise ValueError('Frozen metadata prompt differs')
    for path, expected in h.load(root / 'protected_files.json').items():
        if store.sha(path) != expected:
            raise ValueError('Protected baseline/publication changed: ' + path)
    policy = h.policy_from_json(h.load(root / 'policy.json'))
    if policy != selected_policy():
        raise ValueError('Selected backend policy differs; no fallback')
    validate(inputs, start=manifest['start_utc'], end=manifest['end_exclusive_utc'])
    tasks = grouped_tasks(inputs)
    result = dict(version=VERSION, judge_units=len(inputs['payload']['targets']),
                  main_batches=len(tasks), max_failed_only_review_batches=len(tasks),
                  backend=policy.backend, model=policy.model, reasoning_effort=policy.reasoning_effort,
                  gold_sources=manifest['gold_sources'], archive_controls=len(manifest['added_archive_controls']),
                  new_model_calls=0, published=False)
    h.save(root / 'plan.json', result)
    return result


def execute(root, key_file, backend):
    if backend != 'zcode_cli':
        raise ValueError('Explicit selected backend zcode_cli required; no fallback')
    root = Path(root)
    plan(root)
    inputs, manifest = h.load(root / 'inputs.json'), h.load(root / 'manifest.json')
    policy = h.policy_from_json(h.load(root / 'policy.json'))
    tasks = grouped_tasks(inputs)
    dispatch = PilotDispatcher(root / 'run', inputs['data'], policy, key_file)
    accepted, outcomes, errors = {}, {}, {}
    started = time.monotonic()
    h.save(root / 'execution.json', {'status': 'running', 'started_at_utc': h.now(), 'backend': backend})
    try:
        with worker_pool(policy.workers) as pool:
            main = dispatch.run(tasks, pool)
            review = []
            for task, out in zip(tasks, main):
                accepted.update(out['valid']); errors.update(out['errors'])
                for alias in out['valid']: outcomes[alias] = out
                if out['errors']:
                    review.append(h.review_task(task, out['errors']))
            print('Main accepted:', len(accepted), 'invalid:', len(errors), flush=True)
            if review:
                for out in dispatch.run(review, pool):
                    accepted.update(out['valid']); errors.update(out['errors'])
                    for alias in out['valid']:
                        errors.pop(alias, None); outcomes[alias] = out
        records, background = [], []
        for target in inputs['payload']['targets']:
            alias = str(target['i']); value = accepted.get(alias)
            out = outcomes.get(alias, {})
            record = dict(id=target['source_id'], publication_time=target['at'], text=target['text'],
                          **(value or {'strength': 'pending'}), processing_status='completed' if value else 'processing_failed',
                          processing_error=errors.get(alias), classification_available_at_utc=out.get('available_at_utc'),
                          classification_context_cutoff_utc=manifest['classification_context_cutoff_utc'],
                          prompt_version=protocol.VERSION, model=policy.model, backend=backend, reasoning_effort='low',
                          archive_control=target['source_id'] in manifest['added_archive_controls'], published=False)
            records.append(record)
            for entry in (value or {}).get('asset_background', []):
                source = protocol.sources(target)[entry['member_index']]
                background.append({**entry, 'source_id': source['id'], 'text': source['text'],
                    'permalink': 'https://t.me/marketfeed/' + source['id'].split(':')[-1],
                    'unit_id': record['id'], 'metadata_available_at_utc': record['classification_available_at_utc'],
                    'metadata_context_cutoff_utc': record['classification_context_cutoff_utc'],
                    'archive_control': record['archive_control'], 'published': False})
        h.rows(root / 'judgments.jsonl', records)
        h.rows(root / 'background_sources.jsonl', background)
        h.rows(root / 'background.jsonl', [r for r in background if r['eligible']])
        base = {r['id']: r for r in read_rows(root / 'baseline_judgments.jsonl')}
        drift = [{'id': r['id'], 'before': {k: base[r['id']].get(k) for k in ('strength', 'impact_kind', 'direction')},
                  'after': {k: r.get(k) for k in ('strength', 'impact_kind', 'direction')}}
                 for r in records if r['id'] in base and any(r.get(k) != base[r['id']].get(k) for k in ('strength', 'impact_kind', 'direction'))]
        h.save(root / 'judgment_drift.json', drift)
        summary = dict(status='completed' if not errors else 'completed_with_pending',
                       judged_units=len(records), completed_units=len(accepted), failed_units=len(errors),
                       background_sources=len(background), background_counts=dict(Counter(r['status'] for r in background)),
                       judged_field_drift_units=len(drift), elapsed_seconds=round(time.monotonic() - started, 3),
                       backend=backend, model=policy.model, reasoning_effort='low', prompt_version=protocol.VERSION,
                       cost_usd=None, cost_basis='ZCode quota/cost not reported; inspect request usage records',
                       published=False, telegram_fetches=0)
        h.save(root / 'summary.json', summary)
        plan(root)
        h.save(root / 'execution.json', {**summary, 'finished_at_utc': h.now()})
        return summary
    except Exception as error:
        h.save(root / 'execution.json', {'status': 'stopped_on_failure', 'error_type': type(error).__name__,
            'finished_at_utc': h.now(), 'elapsed_seconds': time.monotonic() - started, 'backend': backend})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--plan', action='store_true')
    parser.add_argument('--backend', choices=['zcode_cli'])
    parser.add_argument('--key-file', type=Path)
    args = parser.parse_args()
    if args.execute:
        if not args.key_file or not args.key_file.is_file() or not args.backend:
            parser.error('Explicit --backend zcode_cli and existing --key-file required')
        print(execute(args.output, args.key_file, args.backend), flush=True)
    elif args.plan:
        print(plan(args.output), flush=True)
    else:
        print(prepare(args.output), flush=True)


if __name__ == '__main__':
    main()
