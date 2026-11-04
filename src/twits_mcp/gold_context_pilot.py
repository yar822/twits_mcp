"""Bounded cached-context comparison: frozen 20 controls plus four first-report probes."""
import argparse
import copy
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path
import sqlite3

from . import worldview_harness as h
from .gold_story_judge import read_jsonl
from .gold_role_pilot import BACKFILL, guards, file_hash

PREVIOUS = Path('research/headline_judging/gold/gold_roles_v22_cached20_20261022')
PROFILE = Path('config/worldview_judging/gold_story_v2_3.json')
EXTRA = ('1026966', '1026969', '1021144', '1034542')
# Source-only selection, declared before inference. No later Gold-price evidence.
CONTEXT = {
    '1026966': ('1026918', '1026937', '1026962'),
    '1026969': ('1026918', '1026937', '1026966'),
    '1026988': ('1026918', '1026937', '1026966', '1026969', '1026970', '1026985', '1026986', '1026987'),
    '1021144': (),
    '1021276': ('1021144', '1021155'),
    '1034542': ('1021276', '1033782', '1033980'),
    '1034589': ('1033980', '1034542', '1034548', '1034565'),
}
ARMS = ('context_control', 'refined_forward', 'refined_reverse')


def validate_context(payload):
    for target in payload['targets']:
        rows = target.get('cached_source_context', [])
        if len(rows) > 8:
            raise ValueError('Context exceeds eight full source reports')
        for row in rows:
            if row['id'] == target.get('source_id') or h.utc(row['at']) >= h.utc(target['at']):
                raise ValueError('Context must be strictly earlier, never own/later/peer evidence')


def load_sources(db, ids):
    with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.execute('PRAGMA query_only=ON')
        result = {}
        for ident in sorted(ids):
            found = conn.execute('SELECT message_datetime,message FROM messages WHERE channel_id=? AND message_id=?',
                                 (-1001263412188, int(ident))).fetchall()
            if len(found) != 1:
                raise ValueError('Missing/ambiguous cached source: ' + ident)
            at, text = found[0]
            result[ident] = {'id': 'marketfeed:' + ident, 'at': at, 'text': text}
        return result


def prepare(root):
    if root.exists():
        raise ValueError('Use a new output revision')
    guards(PREVIOUS)
    inputs = h.load(PREVIOUS / 'inputs.json')
    targets = inputs['payload']['targets']
    source_ids = {int(i): ident for i, ident in inputs['source_ids'].items()}
    prior_ids = {int(i): {int(k) if str(k).isdigit() else k: v for k, v in d.items()}
                 for i, d in inputs['prior_ids'].items()}
    sources = load_sources(Path('data/market_twits.sqlite3'), set(CONTEXT) | {s for ss in CONTEXT.values() for s in ss})
    cached = {r['source_headline_id']: r for r in read_jsonl(BACKFILL / 'combined/judgments.jsonl')}
    audit = read_jsonl(PREVIOUS / 'sample_audit.jsonl')
    for num in EXTRA:
        i = len(targets); ident = 'marketfeed:' + num; source = sources[num]
        if ident in cached:
            old = cached[ident]
            outcome = h.load(BACKFILL / 'new_weeks/run/batches' / old['source_task_id'] / (old['processing_phase'] + '.json'))
            task = outcome['task']; alias = next(k for k, v in task['source_ids'].items() if v == ident)
            t = copy.deepcopy(next(t for t in task['payload']['targets'] if t['i'] == int(alias)))
            t['earlier_driver_context'] = copy.deepcopy(task['payload'].get('earlier_evidence_updates', []))
            prior_ids[i] = task['prior_ids'][alias]
            basis = 'existing cached validated dedup and judge target'
        else:
            t = {'at': source['at'], 'text': source['text'], 'earlier': [],
                 'dedup_assessment': {'novelty': 'new', 'prior_alias': None}}
            h.protocol_for(inputs['data']).enrich_target(t)
            prior_ids[i] = {}
            basis = 'source-reviewed distinct first speech facts; judge-only probe, no model dedup replay'
        t['i'] = i; targets.append(t); source_ids[i] = ident
        audit.append({'id': ident, 'category': 'first_report_probe', 'publication_time': source['at'],
                      'text': source['text'], 'published_strength': cached.get(ident, {}).get('strength'),
                      'novelty_basis_for_probe': basis})
    for target in targets:
        ident = source_ids[target['i']]; num = ident.split(':')[1]
        target['source_id'] = ident
        target['cached_source_context'] = [sources[n] for n in CONTEXT.get(num, ())]
    inputs.update(source_ids=source_ids, prior_ids=prior_ids)
    validate_context(inputs['payload'])
    profile = h.load(PROFILE)
    inputs['data'].update(criteria=profile['criteria'], wire_protocol=profile['wire_protocol'])
    protected = h.load(PREVIOUS / 'protected_files.json')
    for p in (Path('src/twits_mcp/worldview_story_roles.py'), Path('config/worldview_judging/gold_story_v2_2.json')):
        protected[str(p.resolve())] = file_hash(p)
    h.save(root / 'protected_files.json', protected)
    h.save(root / 'inputs.json', inputs)
    h.rows(root / 'sample_audit.jsonl', audit)
    for arm in ARMS:
        data = arm_data(inputs, arm)
        (root / (arm + '_prompt.txt')).write_text(h.protocol_for(data).prompt('judge', 'GC1!', data['criteria']['judge']), encoding='utf8')
    h.save(root / 'manifest.json', {
        'input_hash': h.digest(inputs), 'model': h.DEFAULT_MODEL, 'provider': 'inference-net/fp8',
        'sample_count': len(targets), 'batch_size': 20, 'arms': list(ARMS),
        'stability_plan': 'Two refined passes on identical own context: forward and reverse packing. No outcome-directed retuning.',
        'comparison_plan': 'v2.2 with richer context versus v2.3 with same richer context; original 20 unchanged plus four first-report probes',
        'context_policy': 'Exact cached full text, max eight strictly earlier source reports per target; no subsequent Gold reaction added',
        'novelty_caveat': 'Original cached dedup unchanged; two first speech probes use source-reviewed distinct-fact novelty, not rerun LLM dedup',
        'retrospective_framework': True, 'adapter_run': False, 'publication_changed': False,
        'max_attempts': 'One main and one failed-only review per arm/batch; transport retry bounded by harness',
    })
    guards(root)


def arm_data(inputs, arm):
    data = copy.deepcopy(inputs['data'])
    if arm == 'context_control':
        profile = h.load(Path('config/worldview_judging/gold_story_v2_2.json'))
        data.update(criteria=profile['criteria'], wire_protocol=profile['wire_protocol'])
    return data


def run(root, key, *, data_for_arm=arm_data):
    guards(root); inputs = h.load(root / 'inputs.json')
    if h.digest(inputs) != h.load(root / 'manifest.json')['input_hash']:
        raise ValueError('Frozen input changed')
    validate_context(inputs['payload'])
    source_ids = {int(i): v for i, v in inputs['source_ids'].items()}
    prior_ids = {int(i): {int(k) if str(k).isdigit() else k: v for k, v in d.items()}
                 for i, d in inputs['prior_ids'].items()}
    policy = h.Policy(workers=2, providers=(h.Provider('inference-net/fp8', 'InferenceNet', 2, 'fp8'),), max_cost_usd=.50)
    summaries = {}
    with ProcessPoolExecutor(max_workers=2, mp_context=multiprocessing.get_context('spawn')) as pool:
        for arm in ARMS:
            data = data_for_arm(inputs, arm); wire = h.protocol_for(data)
            if wire.prompt('judge', 'GC1!', data['criteria']['judge']) != (root / (arm + '_prompt.txt')).read_text(encoding='utf8'):
                raise ValueError('Frozen prompt changed')
            targets = list(inputs['payload']['targets'])
            if arm == 'refined_reverse':
                targets.reverse()
            tasks = []
            for offset in range(0, len(targets), 20):
                batch = targets[offset:offset + 20]; ids = {t['i']: source_ids[t['i']] for t in batch}
                tasks.append(h.Task('sample-' + str(offset), 'judge', 'main',
                    {**inputs['payload'], 'targets': batch}, ids, {i: prior_ids[i] for i in ids}))
            h.save(root / arm / 'recipe.json', {'policy': h.asdict(policy), 'protocol_version': wire.VERSION,
                'prompt_hash': h.digest(wire.prompt('judge', 'GC1!', data['criteria']['judge'])),
                'tasks_hash': h.digest([h.asdict(t) for t in tasks])})
            dispatcher = h.Dispatcher(root / arm, data, policy, key)
            results = dispatcher.run(tasks, pool); valid = {}; errors = {}
            for task, result in zip(tasks, results):
                accepted = dict(result['valid']); failed = dict(result['errors'])
                if failed:
                    fixed = dispatcher.run([h.review_task(task, failed)], pool)[0]
                    accepted.update(fixed['valid']); failed = fixed['errors']
                valid.update(accepted); errors.update(failed)
            rows = [{'id': ident, **(valid.get(str(i)) or {'strength': 'pending'}),
                     'processing_status': 'completed' if str(i) in valid else 'processing_failed',
                     'processing_error': errors.get(str(i)), 'protocol_version': wire.VERSION}
                    for i, ident in source_ids.items()]
            h.rows(root / arm / 'judgments.jsonl', rows)
            ledgers = [h.load(p) for p in (root / arm / 'requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
            summary = {'counts': dict(Counter(r['strength'] for r in rows)),
                'validation_failures': sum(r['processing_status'] != 'completed' for r in rows),
                'reported_cost_usd': sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis'] == 'reported'),
                'unknown_charge_reserve_usd': sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis'] != 'reported'),
                'requests': len(ledgers)}
            summaries[arm] = summary; h.save(root / arm / 'summary.json', summary)
            print(json.dumps({arm: summary}), flush=True)
    guards(root); h.save(root / 'execution_summary.json', summaries)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--execute', action='store_true'); parser.add_argument('--key-file', type=Path)
    args = parser.parse_args()
    if args.execute:
        if not args.key_file or not args.key_file.is_file():
            raise ValueError('Private key file required')
        run(args.output, args.key_file)
    else:
        prepare(args.output)
