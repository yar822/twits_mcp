"""October 12-18 cached judge-only pilot with conservative source-reviewed packets."""
import argparse
import copy
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import multiprocessing
from pathlib import Path
import re
import sqlite3

from . import worldview_harness as h
from . import worldview_story_grouped as protocol
from .gold_context_pilot import validate_context
from .gold_group_pilot import packet_target
from .gold_role_pilot import guards, file_hash
from .gold_story_judge import read_jsonl

OLD = Path('research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022')
SMALL = Path('research/headline_judging/gold/gold_roles_v24_group20_20261022')
START, END = '2026-10-12T00:00:00Z', '2026-10-19T00:00:00Z'

# Explicit event membership; not a broad topic/actor deduplicator. >12 members
# are chronological update packets with their own later availability and parent ID.
SPECS = [
 ('hammack-20261012-speech', '1056448 1056451 1056453 1056455 1056458 1056464 1056476 1056507 1056510 1056516 1056529 1056530', ''),
 ('hammack-20261012-late', '1056632 1056637 1056638', '1056529 1056530'),
 ('waller-20261013', '1056826 1056828 1056829 1056831 1056833 1056917', ''),
 ('goolsbee-20261013', '1056906 1056910 1056912 1056915 1056918', ''),
 ('williams-20261013', '1057214 1057215 1057216 1057217 1057218 1057219 1057220 1057221 1057222 1057226 1057227 1057228', ''),
 ('collins-20261013', '1057297 1057299 1057301 1057303 1057310 1057311', ''),
 ('us-cpi-20261014', '1057903 1057905 1057907 1057908 1057926 1057932 1057941 1057942 1057943', ''),
 ('barkin-20261014', '1058137 1058138 1058139 1058141 1058144', '1057907'),
 ('goolsbee-20261014', '1058162 1058163 1058164 1058169 1058177 1058183 1058184 1058186 1058188 1058189 1058190 1058192 1058193 1058200 1058201 1058204', '1057907'),
 ('daly-20261014', '1058252 1058253 1058254 1058255 1058256 1058257 1058261', '1057907'),
 ('us-ppi-20261015', '1058753 1058762 1058763 1058765 1058766 1058768 1058772 1058784', ''),
 ('us-retail-sales-20261015', '1058755 1058756 1058761 1058777 1058780', ''),
 ('treasury-buyback-20261015', '1059009 1059014', '1034542 1034565'),
 ('hammack-20261015', '1059064 1059082 1059083 1059086 1059088 1059094', '1056529 1056638'),
 ('goolsbee-20261015', '1059122 1059123 1059124 1059125', '1058189 1058201'),
 ('warsh-20261016', '1059277 1059278 1059279 1059281 1059284 1059287 1059289 1059291 1059292 1059296 1059314 1059315', '1057907 1057961 1058102 1059047'),
 ('us-trade-prices-20261016', '1059528 1059529 1059533 1059537', ''),
 ('us-industrial-production-20261016', '1059551 1059553 1059554 1059555 1059570', ''),
]
AUCTIONS = ('1057094', '1057095', '1058931')


def read_cache():
    with sqlite3.connect(Path('data/market_twits.sqlite3').resolve().as_uri() + '?mode=ro', uri=True) as conn:
        conn.execute('PRAGMA query_only=ON')
        records = conn.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? AND message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id',
                               (-1001263412188, START, END)).fetchall()
        sources = {str(n): {'id': 'marketfeed:' + str(n), 'at': at, 'text': text} for n, at, text in records}
        for n in {n for _, _, base in SPECS for n in base.split()} - set(sources):
            at, text = conn.execute('SELECT message_datetime,message FROM messages WHERE channel_id=? AND message_id=?', (-1001263412188, int(n))).fetchone()
            sources[n] = {'id': 'marketfeed:' + n, 'at': at, 'text': text}
    return sources, len(records)


def validate(inputs, *, start=START, end=END):
    validate_context(inputs['payload'])
    ids = [t['source_id'] for t in inputs['payload']['targets']]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate judgment unit')
    for target in inputs['payload']['targets']:
        if not h.utc(start) <= h.utc(target['at']) < h.utc(end):
            raise ValueError('Outside October week')
        protocol.validate_packet(target)
        for earlier in [*target.get('earlier_driver_context', []), *target.get('earlier', [])]:
            if h.utc(earlier['at']) >= h.utc(target['at']):
                raise ValueError('Later rolling context')


def prepare(root):
    if root.exists(): raise ValueError('Use a new output directory')
    guards(SMALL)
    before = read_jsonl(OLD / 'source_reviewed/judgments.jsonl')
    sources, raw_count = read_cache()
    covered, targets, priors, audit, packet_ids = set(), [], {}, [], {}
    for name, members_str, baseline_str in SPECS:
        members = sorted(members_str.split(), key=lambda n: (sources[n]['at'], n))
        baseline = baseline_str.split(); parent = 'gold-event:' + name
        if covered.intersection(members): raise ValueError('Event source assigned twice')
        prior_packet = None
        for offset in range(0, len(members), 12):
            chunk = members[offset:offset + 12]; i = len(targets)
            gid = parent if offset == 0 else parent + ':update-' + str(offset // 12)
            current_base = baseline if offset == 0 else members[max(0, offset - 3):offset]
            spec = {'id': gid, 'members': chunk, 'baseline': current_base}
            t = packet_target(spec, sources, i); t['event_packet']['parent_event_id'] = parent
            priors[i] = {}
            if prior_packet:
                t['earlier'] = [{'i': 0, 'at': prior_packet['at'], 'text': prior_packet['text']}]
                t['dedup_assessment'] = {'novelty': 'update', 'prior_alias': 0}
                priors[i] = {0: prior_packet['source_id']}
            targets.append(t); prior_packet = t
            for n in chunk: packet_ids['marketfeed:' + n] = gid
            audit.append({'id': gid, 'parent_event_id': parent, 'unit': 'event_group',
                          'member_ids': [sources[n]['id'] for n in chunk],
                          'baseline_ids': [sources[n]['id'] for n in current_base],
                          'cutoff_utc': t['at'], 'earliest_utc': sources[chunk[0]]['at']})
        covered.update(members)
    outcomes = {}
    for row in before:
        ident = row['id']; num = ident.split(':')[1]
        if num in covered: continue
        key = (row['source_task_id'], row['processing_phase'])
        if key not in outcomes:
            outcomes[key] = h.load(OLD / 'run/batches' / key[0] / (key[1] + '.json'))
        task = outcomes[key]['task']; alias = next(k for k, v in task['source_ids'].items() if v == ident)
        t = copy.deepcopy(next(t for t in task['payload']['targets'] if t['i'] == int(alias)))
        i = len(targets); t.update(i=i, source_id=ident)
        t['earlier_driver_context'] = copy.deepcopy(task['payload'].get('earlier_evidence_updates', []))
        targets.append(t); priors[i] = task['prior_ids'][alias]
        audit.append({'id': ident, 'unit': 'headline', 'cutoff_utc': t['at'],
                      'old_effective_classification': row['effective_classification'],
                      'freshness_pending': row.get('freshness_status') == 'unresolved'})
    existing = {t['source_id'] for t in targets}
    for num in AUCTIONS:
        ident = 'marketfeed:' + num
        if ident in existing or num in covered: continue
        s = sources[num]; i = len(targets)
        t = {'i': i, 'source_id': ident, 'at': s['at'], 'text': s['text'], 'earlier': [],
             'dedup_assessment': {'novelty': 'new', 'prior_alias': None}}
        protocol.enrich_target(t); targets.append(t); priors[i] = {}
        audit.append({'id': ident, 'unit': 'headline', 'cutoff_utc': t['at'], 'added_auction_probe': True})
    template = h.load(SMALL / 'inputs.json')['data']
    data = copy.deepcopy(template)
    payload = {'worldview': protocol.wire_worldview(data['worldview']), 'targets': targets}
    inputs = {'data': data, 'payload': payload, 'source_ids': {t['i']: t['source_id'] for t in targets}, 'prior_ids': priors}
    validate(inputs)
    protected = h.load(SMALL / 'protected_files.json')
    for p in [OLD / 'source_reviewed/judgments.jsonl', OLD / 'source_reviewed/freshness_review.json',
              Path('config/worldview_judging/gold_story_v2_4.json')]:
        protected[str(p.resolve())] = file_hash(p)
    h.save(root / 'protected_files.json', protected); h.save(root / 'inputs.json', inputs)
    h.rows(root / 'unit_audit.jsonl', audit)
    h.rows(root / 'before.jsonl', before)
    (root / 'judge_prompt.txt').write_text(protocol.prompt('judge', 'GC1!', data['criteria']['judge']), encoding='utf8')
    cached_ids = {r['id'] for r in before}; represented = {s['id'] for t in targets for s in t.get('event_packet', {}).get('members', [])} | {t['source_id'] for t in targets}
    if cached_ids - represented: raise ValueError('Cached target lost in grouping')
    h.save(root / 'manifest.json', {'start_utc': START, 'end_exclusive_utc': END, 'cached_raw_week': raw_count,
        'old_retained_headlines': len(before), 'old_counts': dict(Counter(r['effective_classification'] for r in before)),
        'judge_units': len(targets), 'group_packets': sum('event_packet' in t for t in targets),
        'parent_event_groups': len(SPECS), 'cached_headlines_in_groups': len(cached_ids & {('marketfeed:' + n) for n in covered}),
        'added_source_headlines': sorted(represented - cached_ids - {t['source_id'] for t in targets if 'event_packet' in t}),
        'input_hash': h.digest(inputs), 'protocol_version': protocol.VERSION, 'prompt_hash': h.digest(protocol.prompt('judge','GC1!',data['criteria']['judge'])),
        'selection_and_dedup': 'Reused cached results; targeted source-reviewed policy/data packets and auction probes added, not a new all-flow selection run',
        'model': h.DEFAULT_MODEL, 'provider': 'inference-net/fp8', 'batch_size': 20, 'workers': 4,
        'max_semantic_attempts': 2, 'default_or_publication_changed': False, 'adapter_run': False})
    guards(root)


def grouped_tasks(inputs):
    """Build the same frozen judge-only batches for planning and execution."""
    ids = {int(i): v for i, v in inputs['source_ids'].items()}
    priors = {int(i): {int(k) if str(k).isdigit() else k: v for k, v in p.items()} for i, p in inputs['prior_ids'].items()}
    ordered = sorted(inputs['payload']['targets'], key=lambda t: (t['at'], t['source_id']))
    tasks = []
    for offset in range(0, len(ordered), 20):
        batch = ordered[offset:offset + 20]; selected = {t['i']: ids[t['i']] for t in batch}
        tasks.append(h.Task('cached-group-' + str(offset), 'judge', 'main',
            {**inputs['payload'], 'targets': batch}, selected, {i: priors[i] for i in selected}))
    return tasks


def run(root, key, *, policy=None):
    guards(root); inputs = h.load(root / 'inputs.json'); manifest = h.load(root / 'manifest.json')
    if h.digest(inputs) != manifest['input_hash']: raise ValueError('Frozen week input changed')
    validate(inputs, start=manifest['start_utc'], end=manifest['end_exclusive_utc']); data = inputs['data']
    if protocol.prompt('judge','GC1!',data['criteria']['judge']) != (root / 'judge_prompt.txt').read_text(encoding='utf8'):
        raise ValueError('Frozen prompt changed')
    policy = policy or h.Policy(workers=4, providers=(h.Provider('inference-net/fp8','InferenceNet',4,'fp8'),), max_cost_usd=1.0)
    recipe = {'policy': h.policy_json(policy), 'prompt_version': protocol.VERSION, 'prompt_hash': manifest['prompt_hash']}
    if policy.backend in ('zcode_cli','claude_cli') and (root / 'recipe.json').exists() and h.load(root / 'recipe.json') != recipe:
        raise ValueError('Frozen backend/policy differs; use a new run directory')
    h.save(root / 'recipe.json', recipe)
    ids = {int(i): v for i, v in inputs['source_ids'].items()}
    priors = {int(i): {int(k) if str(k).isdigit() else k: v for k, v in p.items()} for i, p in inputs['prior_ids'].items()}
    ordered = sorted(inputs['payload']['targets'], key=lambda t: (t['at'], t['source_id']))
    tasks = grouped_tasks(inputs)
    dispatcher = h.Dispatcher(root / 'run', data, policy, key)
    accepted, failed, metadata = {}, {}, {}
    with ProcessPoolExecutor(max_workers=policy.workers, mp_context=multiprocessing.get_context('spawn')) as pool:
        results = dispatcher.run(tasks, pool)
        reviews = []
        for task, out in zip(tasks, results):
            accepted.update(out['valid']); failed.update(out['errors'])
            for alias in out['valid']: metadata[alias] = out
            if out['errors']: reviews.append(h.review_task(task, out['errors']))
        print('Main:', dict(Counter(r['strength'] for r in accepted.values())), 'failed:', len(failed), flush=True)
        if reviews:
            for out in dispatcher.run(reviews, pool):
                accepted.update(out['valid'])
                for alias in out['valid']: failed.pop(alias, None); metadata[alias] = out
                failed.update(out['errors'])
    audit = {a['id']: a for a in read_jsonl(root / 'unit_audit.jsonl')}
    targets = {t['i']: t for t in ordered}; rows = []
    for i, ident in ids.items():
        alias = str(i); value = accepted.get(alias); target = targets[i]; out = metadata.get(alias, {})
        row = {'id': ident, 'text': target['text'], 'publication_time': target['at'],
            **(value or {'strength': 'pending'}), 'processing_status': 'completed' if value else 'processing_failed',
            'processing_error': failed.get(alias), 'prompt_version': protocol.VERSION, 'prompt_hash': manifest['prompt_hash'],
            'model': policy.model, 'classification_available_at_utc': out.get('available_at_utc'),
            'source_task_id': out.get('task_hash'), 'processing_phase': out.get('task', {}).get('phase'),
            'headline_context_cutoff_utc': target['at'],
            'classification_context_cutoff_utc': max(h.utc(target['at']), h.utc(data['worldview']['state_as_of_utc'])),
            'worldview_as_of_utc': data['worldview']['state_as_of_utc'], 'worldview_context_hash': h.digest(data['worldview']),
            'prior_ids': [priors[i][a] for a in value.get('prior_aliases', [])] if value else [],
            'freshness_pending': bool(audit[ident].get('freshness_pending')),
            'published': False}
        if target.get('event_packet'): row['parent_event_id'] = target['event_packet']['parent_event_id']
        row['effective_classification'] = 'pending' if row['freshness_pending'] else row['strength']
        row['pending'] = row['effective_classification'] == 'pending'
        rows.append(row)
    rows.sort(key=lambda r: (r['publication_time'], r['id']))
    h.rows(root / 'judgments.jsonl', rows)
    h.rows(root / 'high.jsonl', [r for r in rows if r['effective_classification'] == 'high'])
    h.rows(root / 'pending.jsonl', [r for r in rows if r['pending']])
    guards(root)
    print('Effective:', dict(Counter(r['effective_classification'] for r in rows)), flush=True)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--execute', action='store_true'); p.add_argument('--key-file', type=Path); a = p.parse_args()
    if a.execute:
        if not a.key_file or not a.key_file.is_file(): raise ValueError('Private key file required')
        run(a.output, a.key_file)
    else: prepare(a.output)
