"""Prepare/report a finite cached MX pilot, without constructing its worldview."""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import timedelta
import math
from pathlib import Path
import re
import sqlite3

from .storage import parse_utc, utc_iso
from .worldview_harness import digest, load, order, rows, save


STOP = set('the and for with from that this are was were has have will not said says into after before '
           'что это как для при или уже еще его она они все том так был была были будет также '
           'россии россия российский российские russian russia market markets stocks shares'.split())


def source_hash(document):
    # Match the construction artifact's documented serialization, which differs
    # from the compact harness digest. Preserve both identities in provenance.
    return hashlib.sha256(json.dumps(document, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def earlier_candidates(records):
    """Own earlier, Unicode-aware lexical candidates; no future corpus statistics."""
    index = defaultdict(set)
    features = {}
    available = {}
    ordering = {}
    for record in sorted(records, key=order):
        current_order=order(record)
        words = {w for w in re.findall(r'[^\W_]+', record['text'].casefold()) if len(w) >= 3 and w not in STOP}
        scores = Counter()
        for word in words:
            prior_ids = index[word]
            weight = math.log1p((len(available) + 1) / (len(prior_ids) + 1))
            for ident in prior_ids:
                if ordering[ident] < current_order:
                    scores[ident] += weight
        candidates = sorted(scores, key=lambda i: (scores[i] / math.sqrt(max(1, len(features[i]))), ordering[i]), reverse=True)
        record['earlier_ids'] = candidates[:3]
        features[record['id']] = words
        available[record['id']] = record
        ordering[record['id']] = current_order
        for word in words:
            index[word].add(record['id'])


def prepare(worldview_dir, profile_path, database, start, end, *, instrument='MX1!', framework_asset=None):
    document = load(worldview_dir / 'worldview.json')
    cards = load(worldview_dir / 'topic_cards.json')
    profile = load(profile_path)
    result = document['result']
    framework_asset = framework_asset or instrument
    if (profile['instrument'] != instrument or result['asset'] != framework_asset or cards['asset'] != framework_asset
            or document.get('source_review', {}).get('decision') != 'accept'
            or cards['worldview_hash'] != source_hash(document)):
        raise ValueError(f'Use the accepted {"MX" if instrument=="MX1!" else instrument} worldview and its matching topic cards')
    left, right = parse_utc(start), parse_utc(end)
    if not 0 < (right-left).total_seconds() <= 7*86400 or parse_utc(result['cutoff_exclusive_utc']) > left:
        raise ValueError('Pilot must be at most one week, at/after the frozen worldview cutoff')
    topics = []
    for driver in result['drivers']:
        topic = {key: driver[key] for key in ('id', 'name', 'prominence', 'state', 'linkage',
                                             'keywords', 'insufficient_for_high', 'uncertainty')}
        topic['hypothesis'] = driver['mechanism']
        for key in ('high_positive_patterns', 'high_negative_patterns', 'market_reaction_patterns'):
            # Historical evidence IDs belong to worldview construction, not own
            # current-message aliases that the judge is allowed to cite.
            topic[key] = [{k: v for k, v in p.items() if k != 'evidence_ids'} for p in driver[key]]
        topics.append(topic)
    worldview = {'instrument': instrument, 'state_as_of_utc': result['cutoff_exclusive_utc'],
                 'construction_model': document['model'], 'constructed_at_utc': document['available_at_utc'],
                 'source_worldview_hash': source_hash(document), 'summary': result['summary'],
                 'uncertainties': result['uncertainties'], 'topics': topics}
    selection_worldview = {'instrument': instrument, 'state_as_of_utc': cards['cutoff_exclusive_utc'],
                          'topics': cards['topics']}
    if [(t['id'], t['hypothesis']) for t in topics] != [(t['id'], t['hypothesis']) for t in cards['topics']]:
        raise ValueError('Topic cards differ from the reviewed mechanisms')
    history_start = left - timedelta(days=7)
    connection = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        cached = connection.execute(
            'SELECT channel_id,message_id,message_datetime,message FROM messages '
            'WHERE message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id',
            (utc_iso(history_start), utc_iso(right))).fetchall()
        coverage = connection.execute('SELECT channel_id,covered_from,covered_to FROM sync_coverage_ranges').fetchall()
    finally:
        connection.close()
    records = []
    for channel_id, ident, stamp, text in cached:
        channel = profile['channels'].get(str(channel_id))
        if channel:
            records.append({'id': f'{channel}:{ident}', 'channel': channel, 'channel_id': channel_id,
                            'publication_time': utc_iso(parse_utc(stamp)), 'text': text,
                            'permalink': f'https://t.me/{channel}/{ident}'})
    if not records:
        raise ValueError('No cached pilot data; fetching is not allowed')
    earlier_candidates(records)
    messages = [r for r in records if left <= parse_utc(r['publication_time']) < right]
    history = [r for r in records if parse_utc(r['publication_time']) < left]
    return {'instrument': instrument, 'channel': '+'.join(sorted(profile['channels'].values())), 'worldview': worldview,
            'selection_worldview': selection_worldview, 'criteria': profile['criteria'],
            'weeks': [{'id': left.strftime('%Y-%m-%d') + '_' + (right-timedelta(microseconds=1)).strftime('%d'), 'start_utc': utc_iso(left),
                       'end_exclusive_utc': utc_iso(right), 'messages': messages, 'history': history}],
            'provenance': {'database': str(database), 'cache_only': True,
                           'worldview_file': str(worldview_dir / 'worldview.json'),
                           'worldview_hash': source_hash(document), 'harness_worldview_hash': digest(document), 'topic_cards_hash': digest(cards),
                           'asset_profile_hash': digest(profile), 'asset_profile_version': profile['version'],
                           'raw_by_channel': dict(Counter(r['channel'] for r in messages)),
                           'history_by_channel': dict(Counter(r['channel'] for r in history)),
                           'cache_coverage_ranges': [{'channel_id': c, 'start': a, 'end': b}
                                                     for c, a, b in coverage if str(c) in profile['channels']],
                           'earlier_retrieval': 'Unicode lexical candidates from own earlier records, maximum 3; no cross-language semantic guarantee.',
                           'worldview_recalibrated': False, 'retrospective_construction': True,
                           'Telegram_requests': 0, 'database_writes': 0}}


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf8').splitlines() if line.strip()]


def report(root, *, label='MX', framework_label='Reviewed compact-v2 worldview'):
    data, summary = load(root / 'inputs.json'), load(root / 'summary.json')
    marker = load(root / 'complete.json')
    if marker['summary_hash'] != digest(summary) or marker['recipe_hash'] != digest(load(root / 'recipe.json')):
        raise ValueError('Completed pilot snapshot verification failed')
    spec = data['weeks'][0]
    folder = root / 'weeks' / spec['id']
    routes = read_rows(folder / 'routes.jsonl')
    unique = [r for r in routes if not r['exact_text_relevance_inherited']]
    selected = {r['id'] for r in unique if (r.get('selection') or {}).get('action') == 'K'}
    judgments = read_rows(root / 'judgments.jsonl')
    dedup = read_rows(folder / 'dedup.jsonl')
    repeats = sum(r.get('novelty') == 'repeat' for r in dedup)
    promoted = len({r['id'] for r in judgments} - selected)
    if len(selected) - repeats + promoted != len(judgments):
        raise ValueError('Dedup counts do not reconcile')
    counts = {'raw': len(routes), 'unique_text': len(unique),
              'selection': dict(Counter((r.get('selection') or {}).get('action', 'processing_failed') for r in unique)),
              'selected': len(selected), 'repeats_suppressed': repeats, 'earlier_representatives_promoted': promoted,
              'retained': len(judgments), 'classifications': dict(Counter(r['strength'] for r in judgments)),
              'judge_processing_failed': sum(r['processing_status'] == 'processing_failed' for r in judgments),
              'judge_semantic_pending': sum(r['pending'] and r['processing_status'] == 'completed' for r in judgments),
              'dedup_pending_retained': summary['dedup_pending_retained'], 'topic_pending': summary['topic_pending']}
    hourly = []
    for n in range(int((parse_utc(spec['end_exclusive_utc'])-parse_utc(spec['start_utc'])).total_seconds()//3600)):
        stamp = parse_utc(spec['start_utc']) + timedelta(hours=n)
        current = [r for r in judgments if stamp <= parse_utc(r['publication_time']) < stamp+timedelta(hours=1)]
        upstream = [r for r in unique if r['pending'] and stamp <= parse_utc(r['publication_time']) < stamp+timedelta(hours=1)]
        high = [r for r in current if r['strength'] == 'high']
        unresolved = [r for r in current if r['pending'] or r.get('dedup_review_required')]
        hourly.append({'start_utc': utc_iso(stamp), 'high_ids': [r['id'] for r in high],
                       'no_high_event': not high, 'unresolved_retained': len(unresolved),
                       'upstream_pending': len(upstream), 'complete': not upstream and not unresolved})
    rows(root / 'hourly.jsonl', hourly)
    rows(root / 'topic_pending.jsonl', [r for r in unique if r['pending']])
    reviews = {'counts': counts, 'raw_by_channel': data['provenance']['raw_by_channel'],
               'high_by_channel': dict(Counter(r['channel'] for r in judgments if r['strength'] == 'high')),
               'high_kind': dict(Counter(r['impact_kind'] for r in judgments if r['strength'] == 'high')),
               'high_direction': dict(Counter(r['direction'] for r in judgments if r['strength'] == 'high')),
               'hours_without_high': sum(r['no_high_event'] for r in hourly),
               'hours_without_high_but_incomplete': sum(r['no_high_event'] and not r['complete'] for r in hourly),
               'execution': summary, 'worldview_recalibrated': False, 'published_to_MCP': False}
    ledger = [load(p) for p in (root/'requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    started = min((parse_utc(r['started_at_utc']) for r in ledger), default=None)
    finished = max((parse_utc(r['available_at_utc']) for r in ledger), default=None)
    reviews['performance'] = {
        'request_span_seconds': (finished-started).total_seconds() if ledger else 0,
        'requests_by_stage_phase': dict(Counter(r['stage']+':'+r['phase'] for r in ledger)),
        'worker_pids_observed': len({r['worker_pid'] for r in ledger}),
        'input_tokens': sum(r['usage'].get('prompt_tokens', 0) for r in ledger),
        'output_tokens': sum(r['usage'].get('completion_tokens', 0) for r in ledger),
        'reasoning_tokens': sum((r['usage'].get('completion_tokens_details') or {}).get('reasoning_tokens', 0) for r in ledger),
    }
    audit = load(root/'manual_audit.json') if (root/'manual_audit.json').exists() else None
    if audit:
        reviews.update(manual_audit_file='manual_audit.json', classification_results_provisional=True)
    save(root / 'pilot_report.json', reviews)
    lines = [f'# {label} worldview pilot: October 12–18, 2026 (UTC)', '',
             f"Cached sources: {', '.join(data['provenance']['raw_by_channel'])}. {framework_label} unchanged; no Telegram reload or MCP restart/publication.", '',
             '## Counts', '', '```json', json.dumps(counts, indent=2), '```', '',
             f"Reported new inference cost: ${summary['reported_cost_usd']:.6f}; unknown-charge reserve: ${summary['unknown_charge_reserve_usd']:.6f} (not confirmed spending).",
             f"Request span: {reviews['performance']['request_span_seconds']:.1f}s; observed worker processes: {reviews['performance']['worker_pids_observed']}.", '',
             f"No high event in {reviews['hours_without_high']} of 168 hours; {reviews['hours_without_high_but_incomplete']} of those have unresolved cases, so absence is provisional.", '',
             '## High headlines (unchanged model decisions)', '',
             'Materiality, direction and economic hypothesis relation are separate. Reaction headlines are not independent fundamental events. This is a retrospective pilot, not a validated trading signal.', '']
    for kind in ('fundamental', 'market_reaction'):
        lines.extend([f'### {kind}', ''])
        for row in judgments:
            if row['strength'] == 'high' and row['impact_kind'] == kind:
                text = row['text'].replace('\n', ' ')[:900]
                lines.extend([f"- [{row['id']}]({row['permalink']}) {row['publication_time']} | {row['direction']} / {row['relation']} | {row['topic']}",
                              f"  {text}", f"  Reason: {row['reason']}", ''])
    if audit:
        lines.extend(['## Manual source review (classifications unchanged)', '', audit['scope'], ''])
        for finding in audit['findings']:
            lines.extend(['- **'+finding['issue']+'** ('+', '.join(finding['ids'])+'): '+finding['finding']+' '+finding['recommendation'], ''])
        lines.extend(['Targeted recall spot checks:', ''])
        lines.extend('- '+check['id']+': '+check['result'] for check in audit['recall_spot_checks'])
        lines.extend(['', 'These high headlines are model labels, not independent validated events. See manual_audit.json for unresolved issues and limitations.', ''])
    (root/'report.md').write_text('\n'.join(lines)+'\n', encoding='utf8')
    return reviews


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worldview', type=Path, default=Path('research/worldview_construction/mx/mx_worldview_opening_20261012_compact_v2'))
    parser.add_argument('--profile', type=Path, default=Path('config/worldview_judging/mx.json'))
    parser.add_argument('--database', type=Path, default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start', default='2026-10-12T00:00:00Z')
    parser.add_argument('--end-exclusive', default='2026-10-19T00:00:00Z')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--report', action='store_true')
    args = parser.parse_args()
    if args.report:
        print(json.dumps(report(args.output), indent=2))
    else:
        if args.output.exists():
            raise ValueError('Refusing to overwrite prepared pilot inputs')
        prepared = prepare(args.worldview, args.profile, args.database, args.start, args.end_exclusive)
        save(args.output, prepared)
        print(json.dumps(prepared['provenance'], indent=2))
