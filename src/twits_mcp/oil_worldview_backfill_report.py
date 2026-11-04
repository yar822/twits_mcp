"""Combine the finite Oil backfill and unchanged cached pilot; no inference/I/O to services."""
from collections import Counter
from datetime import datetime, timedelta
import argparse
from pathlib import Path
import json

from .worldview_harness import load, save, rows, digest, order


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf8').splitlines()]


def verified(root):
    summary = load(root / 'summary.json')
    marker = load(root / 'complete.json')
    if marker['summary_hash'] != digest(summary) or marker['recipe_hash'] != digest(load(root / 'recipe.json')):
        raise ValueError('Completed snapshot verification failed')
    return summary


def report(root, pilot):
    manifest = load(root / 'backfill_manifest.json')
    fresh = root / 'new_weeks'
    fresh_summary, pilot_summary = verified(fresh), verified(pilot)
    if digest(pilot_summary) != manifest['pilot_summary_hash']:
        raise ValueError('Cached pilot changed')
    new_inputs, old_inputs = load(fresh / 'inputs.json'), load(pilot / 'inputs.json')
    if new_inputs['worldview'] != old_inputs['worldview'] or new_inputs['criteria'] != old_inputs['criteria']:
        raise ValueError('Pilot and backfill profiles differ')
    combined = root / 'combined'
    combined.mkdir(parents=True, exist_ok=True)
    weekly, all_judged, all_routes, all_dedup_pending, topic_pending = [], [], [], [], []
    all_ids = set()
    for spec in manifest['weeks']:
        source = pilot if spec['reused'] else fresh
        folder = source / 'weeks' / spec['week']
        route = read_rows(folder / 'routes.jsonl')
        dedup = read_rows(folder / 'dedup.jsonl')
        judged = [r for r in read_rows(folder / 'judge.jsonl') if not r['suppressed_after_dedup_review']]
        unique = [r for r in route if not r['exact_text_relevance_inherited']]
        selected = {r['id'] for r in unique if (r.get('selection') or {}).get('action') == 'K'}
        retained = {r['id'] for r in judged}
        statuses = Counter(r['strength'] for r in judged)
        pending_topic = [r for r in unique if r['pending']]
        pending_dedup = [r for r in dedup if r['processing_status'] == 'processing_failed' or r.get('novelty') == 'uncertain']
        repeat_count = sum(r.get('novelty') == 'repeat' for r in dedup)
        promoted = len(retained - selected)
        if len(selected) - repeat_count + promoted != len(judged):
            raise ValueError('Deduplication counts do not reconcile')
        if len(route) != spec['raw_messages'] or len({r['id'] for r in route}) != len(route):
            raise ValueError('Raw weekly coverage differs')
        if any(r['id'] in all_ids for r in route):
            raise ValueError('Raw message counted in multiple weeks')
        all_ids.update(r['id'] for r in route)
        all_routes.extend(route)
        all_judged.extend(judged)
        topic_pending.extend(pending_topic)
        all_dedup_pending.extend(pending_dedup)
        weekly.append({**spec, 'unique_text': len(unique), 'selected': len(selected),
                       'selection_context': sum((r.get('selection') or {}).get('action') == 'C' for r in unique),
                       'selection_skipped': sum((r.get('selection') or {}).get('action') == 'D' for r in unique),
                       'topic_pending': len(pending_topic),
                       'topic_semantic_uncertainty': sum(r.get('selection') is not None for r in pending_topic),
                       'topic_processing_failed': sum(r.get('selection') is None for r in pending_topic),
                       'repeats_suppressed': repeat_count, 'earliest_representatives_promoted': promoted,
                       'dedup_pending_retained': len(pending_dedup), 'retained': len(judged),
                       **{k: statuses[k] for k in ('high', 'medium', 'low', 'pending')},
                       'judge_processing_failed': sum(r['processing_status'] == 'processing_failed' for r in judged),
                       'judge_semantic_pending': sum(r['pending'] and r['processing_status'] == 'completed' for r in judged)})
    all_judged.sort(key=order)
    if len(all_ids) != manifest['raw_total'] or len({r['id'] for r in all_judged}) != len(all_judged):
        raise ValueError('Combined coverage/identity check failed')
    high = [r for r in all_judged if r['strength'] == 'high']
    pending = [r for r in all_judged if r['pending']]
    for name, values in [('judgments', all_judged), ('high', high), ('pending', pending),
                         ('topic_pending', sorted(topic_pending, key=order)),
                         ('dedup_pending', sorted(all_dedup_pending, key=order))]:
        rows(combined / (name + '.jsonl'), values)
    requests = [load(f) for f in (fresh / 'requests').glob('*/*.json') if not f.name.endswith('.journal.json')]
    first = min(datetime.fromisoformat(r['started_at_utc']) for r in requests)
    last = max(datetime.fromisoformat(r['available_at_utc']) for r in requests)
    pilot_report = load(pilot / 'pilot_report.json')
    pilot_seconds = pilot_report['execution']['recorded_request_span_seconds']
    fresh_seconds = (last - first).total_seconds()
    serial_projection = pilot_seconds * manifest['raw_new'] / manifest['raw_reused']
    peak_by_main_stage = {}
    for stage in ('selection', 'dedup', 'judge'):
        events = []
        for record in requests:
            if record['phase'] == 'main' and record['stage'] == stage:
                events.extend([(datetime.fromisoformat(record['started_at_utc']), 1),
                               (datetime.fromisoformat(record['available_at_utc']), -1)])
        active = peak = 0
        for _, delta in sorted(events):
            active += delta
            peak = max(active, peak)
        peak_by_main_stage[stage] = peak
    totals = {key: sum(w[key] for w in weekly) for key in (
        'raw_messages', 'unique_text', 'selected', 'selection_context', 'selection_skipped',
        'topic_pending', 'topic_semantic_uncertainty', 'topic_processing_failed', 'repeats_suppressed',
        'earliest_representatives_promoted', 'dedup_pending_retained', 'retained',
        'high', 'medium', 'low', 'pending', 'judge_processing_failed', 'judge_semantic_pending')}
    summary = {'instrument': 'BRN1!', 'channel': 'marketfeed',
               'start_utc': manifest['start_utc'], 'end_exclusive_utc': manifest['end_exclusive_utc'],
               'latest_cache_publication_utc': manifest['latest_cache_publication_utc'],
               'counts': totals, 'high_kind': dict(Counter(r['impact_kind'] for r in high)),
               'high_direction': dict(Counter(r['direction'] for r in high)),
               'execution': {'new_raw_messages': manifest['raw_new'], 'reused_raw_messages': manifest['raw_reused'],
                             'new_requests': len(requests), 'reused_pilot_new_calls': 0,
                             'new_reported_cost_usd': fresh_summary['reported_cost_usd'],
                             'new_unknown_charge_reserve_usd': fresh_summary['unknown_charge_reserve_usd'],
                             'historical_pilot_cost_usd': pilot_summary['reported_cost_usd'],
                             'fresh_request_span_seconds': fresh_seconds,
                             'fresh_headlines_per_second': manifest['raw_new'] / fresh_seconds,
                             'pilot_headlines_per_second': manifest['raw_reused'] / pilot_seconds,
                             'normalized_throughput_gain_vs_pilot': serial_projection / fresh_seconds,
                             'serial_projection_seconds_at_pilot_rate': serial_projection,
                             'configured_workers': 20,
                             'worker_pids_observed': len({r['worker_pid'] for r in requests}),
                             'peak_concurrent_requests': fresh_summary['global_peak_requests_this_invocation'],
                             'observed_main_peak_by_stage': peak_by_main_stage,
                             'providers': fresh_summary['providers'],
                             'transport_errors': dict(Counter(r['error'] for r in requests if r.get('error')))},
               'worldview_as_of_utc': new_inputs['worldview']['state_as_of_utc'],
               'worldview_source_context_hash': manifest['worldview_source_context_hash'],
               'worldview_recalibrated': False, 'retrospective_before_worldview_cutoff': True,
               'classification_results_provisional': True, 'published_to_MCP': False,
               'Telegram_requests': 0, 'MCP_restarted': False, 'existing_major_results_changed': False,
               'limitations': ['The unchanged pilot is reused, including its known residual duplicates and pending cases.',
                   'These are headline counts, not independent event counts; earlier-reference and novelty errors remain pending.',
                   'Using the October 12 opening worldview on August/September is retrospective and is not a historically available trading signal.',
                   'Speed ratio is observed throughput normalized by raw headline count, not a controlled hardware/provider benchmark.',
                   'Latest cache is October 20 11:41:37 UTC; later dates were not fetched.']}
    save(combined / 'weekly_counts.json', weekly)
    save(combined / 'summary.json', summary)
    save(combined / 'provenance.json', {'fresh_summary_hash': digest(fresh_summary),
        'reused_pilot_summary_hash': digest(pilot_summary), 'backfill_manifest_hash': digest(manifest),
        'new_run_root': str(fresh), 'reused_pilot_root': str(pilot)})
    lines = ['# Oil worldview backfill from August 3, 2026', '',
             f"All times UTC. Cached coverage: {manifest['start_utc']} inclusive to {manifest['end_exclusive_utc']} exclusive.", '',
             f"Processed {manifest['raw_new']:,} new raw headlines across 11 week windows; reused the completed {manifest['raw_reused']:,}-headline October 12-18 pilot unchanged. Total {manifest['raw_total']:,} raw cached headlines.", '',
             '## Weekly counts', '', '| UTC week starting | Raw | Selected | Retained | High | Medium | Low | Judge pending | Topic pending |',
             '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for w in weekly:
        label = w['start_utc'][:10] + (' (reused)' if w['reused'] else '')
        if w['end_exclusive_utc'] < '2026-10-26T00:00:00Z' and w['start_utc'].startswith('2026-10-19'):
            label += ' (partial)'
        lines.append('| ' + label + ' | ' + ' | '.join(str(w[k]) for k in ('raw_messages', 'selected', 'retained', 'high', 'medium', 'low', 'pending', 'topic_pending')) + ' |')
    lines.append('| **Total** | ' + ' | '.join(str(totals[k]) for k in ('raw_messages', 'selected', 'retained', 'high', 'medium', 'low', 'pending', 'topic_pending')) + ' |')
    e = summary['execution']
    lines += ['', '## Speed and cost', '',
              f"Fresh inference request span: {fresh_seconds / 60:.2f} minutes; throughput {e['fresh_headlines_per_second']:.2f} raw headlines/second versus {e['pilot_headlines_per_second']:.2f} in the single-week pilot. Normalized throughput gain: {e['normalized_throughput_gain_vs_pilot']:.2f}x. The same fresh workload projected at pilot throughput would take {serial_projection / 60:.2f} minutes. This is an observational comparison, not a controlled benchmark.", '',
              f"New reported cost ${e['new_reported_cost_usd']:.6f}; unknown-charge reserve ${e['new_unknown_charge_reserve_usd']:.2f} is separate, not reported spending. The historical pilot cost ${e['historical_pilot_cost_usd']:.6f} was not incurred again. New HTTP attempts: {len(requests)}. Peak requests: {e['peak_concurrent_requests']}; worker PIDs observed: {e['worker_pids_observed']}. Observed main-stage request peaks: {peak_by_main_stage}. Providers: {e['providers']}.", '',
              'One main pipeline run plus one failed-only review. Up to two bounded transport attempts per request. Selection/deduplication parallelize batches within weeks. Main judging has four batches per 80-headline chronological wave per week, and all weeks share a global 20-process pool. Review batches use the shared pool. Successful decisions and valid uncertainty were not re-judged.', '',
              '## Pending and quality', '',
              f"Judge pending: {totals['pending']} = {totals['judge_processing_failed']} processing failures + {totals['judge_semantic_pending']} semantic pending. Selection pending: {totals['topic_pending']} = {totals['topic_processing_failed']} processing failures + {totals['topic_semantic_uncertainty']} uncertain topic decisions. Dedup unresolved/retained: {totals['dedup_pending_retained']}; these overlap judgments and must not be added as separate messages.", '',
              'The pilot exposed duplicate versions of EIA releases and vessel claims, as well as weakly justified high reactions and invalid earlier references. This run uses the same workflow and preserves those limitations; high counts are not counts of independent validated shocks. No semantic third pass was added.', '',
              '## Temporal interpretation', '',
              'The October 12 worldview was constructed later from April 12-October 11 sources. Applying that same framework to August and September is explicitly retrospective. Own earlier-message references remain earlier than each target; no market-return data were used. The framework was not recalibrated during this backfill.', '',
              '## Files and service state', '',
              'Combined judgments: combined/judgments.jsonl. High: combined/high.jsonl. Judgment pending: combined/pending.jsonl. Upstream pending: combined/topic_pending.jsonl and combined/dedup_pending.jsonl. Per-week counts: combined/weekly_counts.json. Execution metrics: combined/summary.json. New raw/model checkpoints remain in new_weeks/. The reused pilot retains its own files.', '',
              'No Telegram reload, existing Oil-major recalculation, MCP publication or service restart was performed.']
    (root / 'report.md').write_text('\n'.join(lines) + '\n', encoding='utf8')
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--pilot', type=Path, default=Path('research/headline_judging/oil/oil_worldview_oct12_18_harness_v1'))
    args = parser.parse_args()
    report(args.root, args.pilot)
