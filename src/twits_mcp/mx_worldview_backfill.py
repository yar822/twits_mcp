"""Finite cached MX backfill using the unchanged pilot framework and decisions."""
from __future__ import annotations

import argparse
import copy
from collections import Counter
from datetime import timedelta
import hashlib
import json
from pathlib import Path
import sqlite3

from .mx_worldview_pilot import earlier_candidates, read_rows, source_hash
from .oil_major_archive import STEP, coverage_gaps
from .storage import parse_utc, utc_iso
from .worldview_harness import digest, load, order, rows, save, utc


def verified(root, instrument='MX1!'):
    summary, recipe, marker = (load(root/name) for name in ('summary.json','recipe.json','complete.json'))
    if marker['summary_hash'] != digest(summary) or marker['recipe_hash'] != digest(recipe):
        raise ValueError(f'Completed {instrument} run checksum mismatch')
    inputs = load(root/'inputs.json')
    if recipe['input_hash'] != digest(inputs) or inputs['instrument'] != instrument:
        raise ValueError(f'{instrument} frozen input checksum mismatch')
    return inputs, summary


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def normalized_inputs(data):
    """Mirror the harness's UTC normalization for source-to-frozen verification."""
    data=copy.deepcopy(data)
    for key in ('worldview','selection_worldview'):
        data[key]['state_as_of_utc']=utc(data[key]['state_as_of_utc'])
    for week in data['weeks']:
        for key in ('start_utc','end_exclusive_utc'):
            week[key]=utc(week[key])
        for key in ('messages','history'):
            for record in week[key]:record['publication_time']=utc(record['publication_time'])
            week[key].sort(key=order)
    data['weeks'].sort(key=lambda w:w['start_utc'])
    return data


def prepare(database, pilot, output, start='2026-08-03T00:00:00Z', end=None, *, instrument='MX1!', progress=False,
            channels=None, candidate_refiner=None):
    if output.exists() and any(output.iterdir()):
        raise ValueError('Use a new output directory; preserve existing checkpoints')
    template, pilot_summary = verified(pilot,instrument)
    if len(template['weeks']) != 1:
        raise ValueError(f'Expected one completed {instrument} pilot week')
    worldview_path = Path(template['provenance']['worldview_file'])
    if source_hash(load(worldview_path)) != template['provenance']['worldview_hash']:
        raise ValueError(f'Reviewed {instrument} worldview differs from the pilot')
    channels = channels or {-1001203560567:'markettwits', -1001263412188:'marketfeed'}
    placeholders = ','.join('?' for _ in channels)
    left = parse_utc(start)
    c = sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True)
    try:
        c.execute('BEGIN')
        latest = {channels[ch]:stamp for ch,stamp in c.execute(
            f'SELECT channel_id,max(message_datetime) FROM messages WHERE channel_id IN ({placeholders}) GROUP BY channel_id',
            tuple(channels))}
        if len(latest) != len(channels) or any(not stamp for stamp in latest.values()):
            raise ValueError('Missing cached source channel')
        latest_stamp = max(parse_utc(stamp) for stamp in latest.values())
        right = parse_utc(end) if end else latest_stamp+timedelta(seconds=1)
        if left >= right or left.weekday() != 0:
            raise ValueError('Use a Monday start before the cached cutoff')
        cached = c.execute('SELECT channel_id,message_id,message_datetime,message FROM messages '
                           f'WHERE channel_id IN ({placeholders}) AND message_datetime>=? AND message_datetime<? '
                           'ORDER BY message_datetime,message_id',
                           (*channels,utc_iso(left-timedelta(days=7)),utc_iso(right))).fetchall()
        ranges = c.execute('SELECT channel_id,covered_from,covered_to FROM sync_coverage_ranges').fetchall()
    finally:
        c.close()
    records = [{'id':f'{channels[ch]}:{ident}', 'channel':channels[ch], 'channel_id':ch,
                'publication_time':utc_iso(parse_utc(stamp)), 'text':text,
                'permalink':f'https://t.me/{channels[ch]}/{ident}'} for ch,ident,stamp,text in cached]
    source_coverage = {}
    for ch,name in channels.items():
        available = [(parse_utc(a),parse_utc(b)) for ident,a,b in ranges if ident==ch]
        source_coverage[name] = {'latest_cached_publication_utc':latest[name],
            'coverage_gaps':coverage_gaps(left,right-STEP,available),
            'ranges':[{'start':utc_iso(a),'end':utc_iso(b)} for a,b in available]}
    specs, weeks = [], []
    pilot_spec = template['weeks'][0]
    cursor = left
    while cursor < right:
        stop = min(cursor+timedelta(days=7),right)
        ident = cursor.strftime('%Y-%m-%d')+'_'+(stop-STEP).strftime('%d')
        messages = [copy.deepcopy(r) for r in records if cursor<=parse_utc(r['publication_time'])<stop]
        history = [copy.deepcopy(r) for r in records if cursor-timedelta(days=7)<=parse_utc(r['publication_time'])<cursor]
        if not messages:
            raise ValueError('Empty cached week; inspect coverage rather than fetching')
        reuse = (parse_utc(pilot_spec['start_utc'])==cursor and parse_utc(pilot_spec['end_exclusive_utc'])==stop)
        if reuse:
            # Candidate IDs are derived locally, so compare the underlying raw
            # facts and do not rebuild or reclassify the completed pilot.
            core = lambda rs: {r['id']:(parse_utc(r['publication_time']),r['text']) for r in rs}
            if core(messages) != core(pilot_spec['messages']):
                raise ValueError('Cached pilot source messages changed')
        else:
            earlier_candidates([*history,*messages])
            if candidate_refiner:
                candidate_refiner([*history,*messages])
            weeks.append({'id':ident,'start_utc':utc_iso(cursor),'end_exclusive_utc':utc_iso(stop),
                          'messages':messages,'history':history})
        specs.append({'week':ident,'start_utc':utc_iso(cursor),'end_exclusive_utc':utc_iso(stop),
                      'raw_messages':len(messages),'raw_by_channel':dict(Counter(r['channel'] for r in messages)),
                      'reused':reuse})
        if progress:print(json.dumps({'prepared_week':ident,'raw_messages':len(messages),'reused':reuse}),flush=True)
        cursor = stop
    if not any(w['reused'] for w in specs):
        raise ValueError('Backfill period must include the unchanged completed pilot')
    data = {k:copy.deepcopy(template[k]) for k in ('instrument','channel','worldview','selection_worldview','criteria')}
    if 'judge_uses_dedup_context' in template:
        data['judge_uses_dedup_context']=template['judge_uses_dedup_context']
    data.update(weeks=weeks,provenance={**template['provenance'],
        'database':str(database),'earlier_pilot_reused':str(pilot),
        'start_utc':utc_iso(left),'end_exclusive_utc':utc_iso(right),
        'source_coverage':source_coverage,'worldview_application':'retrospective_fixed',
        'history_by_channel':dict(Counter(r['channel'] for w in weeks for r in w['history'])),
        'history_count_basis':'Context occurrences summed across the new week windows, not distinct headlines.',
        'raw_by_channel':dict(Counter(r['channel'] for w in weeks for r in w['messages']))})
    preserved = {name:file_hash(pilot/name) for name in ('inputs.json','recipe.json','summary.json',
        'complete.json','judgments.jsonl','high.jsonl','pending.jsonl','manual_audit.json') if (pilot/name).exists()}
    manifest = {'instrument':instrument, 'start_utc':utc_iso(left),'end_exclusive_utc':utc_iso(right),
        'latest_cache_publication_utc':utc_iso(latest_stamp), 'source_coverage':source_coverage,
        'raw_total':sum(w['raw_messages'] for w in specs),
        'raw_new':sum(w['raw_messages'] for w in specs if not w['reused']),
        'raw_reused':sum(w['raw_messages'] for w in specs if w['reused']),
        'weeks':specs,'pilot_root':str(pilot),'pilot_summary_hash':digest(pilot_summary),
        'preserved_pilot_files':preserved,'input_hash':digest(data),
        'worldview_hash':template['provenance']['worldview_hash'],
        'worldview_as_of_utc':template['worldview']['state_as_of_utc'],
        'worldview_recalibrated':False,'worldview_application':'retrospective_fixed',
        'published_to_MCP':False}
    output.mkdir(parents=True,exist_ok=True)
    save(output/'backfill_inputs.json',data)
    save(output/'backfill_manifest.json',manifest)
    return manifest


def report(root, *, instrument='MX1!', label='MX', framework_label='compact-v2', compactor=None):
    manifest = load(root/'backfill_manifest.json')
    pilot = Path(manifest['pilot_root'])
    if manifest['instrument']!=instrument:raise ValueError('Backfill instrument mismatch')
    fresh_inputs, fresh_summary = verified(root/'new_weeks',instrument)
    pilot_inputs, pilot_summary = verified(pilot,instrument)
    source_inputs=load(root/'backfill_inputs.json')
    if (digest(pilot_summary)!=manifest['pilot_summary_hash']
            or digest(source_inputs)!=manifest['input_hash']
            or digest(fresh_inputs)!=digest(normalized_inputs(source_inputs))):
        raise ValueError('Backfill inputs or pilot summary changed')
    for name,value in manifest['preserved_pilot_files'].items():
        if file_hash(pilot/name)!=value:
            raise ValueError(f'Preserved {instrument} pilot files changed')
    for key in ('worldview','selection_worldview','criteria'):
        if fresh_inputs[key]!=pilot_inputs[key]:
            raise ValueError('Backfill must use unchanged pilot criteria and worldview')
    all_judged, upstream, dedup_pending, weekly = [], [], [], []
    original_judgments, local_repeats = [], []
    raw_ids = set()
    for spec in manifest['weeks']:
        folder = (pilot if spec['reused'] else root/'new_weeks')/'weeks'/spec['week']
        routes, dedup, judgments = (read_rows(folder/(name+'.jsonl')) for name in ('routes','dedup','judge'))
        judgments = [r for r in judgments if not r['suppressed_after_dedup_review']]
        unique = [r for r in routes if not r['exact_text_relevance_inherited']]
        selected = {r['id'] for r in unique if (r.get('selection') or {}).get('action')=='K'}
        repeats = sum(r.get('novelty')=='repeat' for r in dedup)
        promoted = len({r['id'] for r in judgments}-selected)
        if len(selected)-repeats+promoted!=len(judgments):
            raise ValueError('Weekly dedup counts do not reconcile')
        original_count=len(judgments)
        if compactor:
            original_judgments.extend(judgments)
            judgments,suppressed=compactor(judgments)
            local_repeats.extend({**r,'week':spec['week']} for r in suppressed)
        if len(routes)!=spec['raw_messages'] or len({r['id'] for r in routes})!=len(routes) or raw_ids & {r['id'] for r in routes}:
            raise ValueError('Raw cached coverage identity/count mismatch')
        raw_ids.update(r['id'] for r in routes)
        pending = [r for r in unique if r['pending']]
        dp = [r for r in dedup if r['processing_status']=='processing_failed' or r.get('novelty')=='uncertain']
        if compactor:
            retained_ids={r['id'] for r in judgments}
            dp=[r for r in dp if r['id'] in retained_ids]
        counts = Counter(r['strength'] for r in judgments)
        weekly.append({**spec,'unique_text':len(unique),'selected':len(selected),
            'repeats_suppressed':repeats,'earliest_representatives_promoted':promoted,
            'retained':len(judgments),**{key:counts[key] for key in ('high','medium','low','pending')},
            'topic_pending':len(pending),'topic_processing_failed':sum(not r.get('selection') for r in pending),
            'topic_semantic_uncertainty':sum(bool(r.get('selection')) for r in pending),
            'judge_processing_failed':sum(r['processing_status']=='processing_failed' for r in judgments),
            'judge_semantic_pending':sum(r['pending'] and r['processing_status']=='completed' for r in judgments),
            'dedup_pending_retained':len(dp)})
        if compactor:
            weekly[-1].update(retained_before_local_compaction=original_count,
                              local_release_repeats=original_count-len(judgments))
        all_judged.extend(judgments);upstream.extend(pending);dedup_pending.extend(dp)
    if len(raw_ids)!=manifest['raw_total'] or len({r['id'] for r in all_judged})!=len(all_judged):
        raise ValueError('Combined message count/identity mismatch')
    combined = root/'combined'
    if compactor:
        rows(combined/'model_judgments.jsonl',sorted(original_judgments,key=order))
        save(combined/'release_duplicates.json',local_repeats)
    all_judged.sort(key=order)
    for name,items in [('judgments',all_judged),('high',[r for r in all_judged if r['strength']=='high']),
                       ('pending',[r for r in all_judged if r['pending']]),('topic_pending',sorted(upstream,key=order)),
                       ('dedup_pending',sorted(dedup_pending,key=order))]:
        rows(combined/(name+'.jsonl'),items)
    totals = {key:sum(w[key] for w in weekly) for key in ('raw_messages','unique_text','selected',
        'repeats_suppressed','earliest_representatives_promoted','retained','high','medium','low','pending',
        'topic_pending','topic_processing_failed','topic_semantic_uncertainty',
        'judge_processing_failed','judge_semantic_pending','dedup_pending_retained')}
    if compactor:
        for key in ('retained_before_local_compaction','local_release_repeats'):
            totals[key]=sum(w[key] for w in weekly)
    ledger = [load(p) for p in (root/'new_weeks/requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    started = min(parse_utc(r['started_at_utc']) for r in ledger)
    finished = max(parse_utc(r['available_at_utc']) for r in ledger)
    summary = {'instrument':instrument,'start_utc':manifest['start_utc'],'end_exclusive_utc':manifest['end_exclusive_utc'],
        'source_coverage':manifest['source_coverage'],'counts':totals,
        'high_direction':dict(Counter(r['direction'] for r in all_judged if r['strength']=='high')),
        'high_kind':dict(Counter(r['impact_kind'] for r in all_judged if r['strength']=='high')),
        'execution':{'raw_new':manifest['raw_new'],'raw_reused':manifest['raw_reused'],
            'new_requests':len(ledger),'new_reported_cost_usd':fresh_summary['reported_cost_usd'],
            'new_unknown_charge_reserve_usd':fresh_summary['unknown_charge_reserve_usd'],
            'request_span_seconds':(finished-started).total_seconds(),
            'worker_pids_observed':len({r['worker_pid'] for r in ledger}),
            'peak_concurrent_requests':fresh_summary['global_peak_requests_this_invocation'],
            'providers':fresh_summary['providers'],'reused_pilot_new_calls':0},
        'worldview_as_of_utc':manifest['worldview_as_of_utc'],'worldview_application':'retrospective_fixed',
        'classification_results_provisional':True,'worldview_recalibrated':False,
        'Telegram_requests':0,'database_writes':0,'MCP_restarted':False,'published_to_MCP':False,
        'limitations':['The October 12 opening framework is retrospectively applied to earlier headlines, not an as-of trading simulation.',
            'Unchanged pilot criteria retain known high/medium inconsistencies, residual duplicates and reference failures; high counts are not independent validated event counts.',
            'Medium event qualifications are retained in judgments.jsonl; high-only output can omit important qualifications.',
            'Inspect source_coverage gaps for each requested channel. No missing data were fetched.',
            'One main run plus one failed-only review; semantic uncertainty was not rerun. Exact-text cross-day behavior is unchanged.']}
    for key in ('target_exposure','positive_direction','negative_direction'):
        if key in fresh_inputs['provenance']:summary[key]=fresh_inputs['provenance'][key]
    audit=load(root/'backfill_audit.json') if (root/'backfill_audit.json').exists() else None
    if audit:
        summary['backfill_audit_file']='combined/backfill_audit.json'
        save(combined/'backfill_audit.json',audit)
    save(combined/'weekly_counts.json',weekly)
    save(combined/'summary.json',summary)
    save(combined/'source_pilot_audit.json',load(pilot/'manual_audit.json'))
    lines = [f'# {label} worldview backfill from August 3, 2026', '',
        f"UTC period: {manifest['start_utc']} inclusive to {manifest['end_exclusive_utc']} exclusive.", '',
        f'Same frozen {framework_label} framework and pilot criteria. October 12–18 pilot reused unchanged. Provisional classifications; not published to MCP.', '',
        '| Week starting UTC | Raw | Selected | Retained | High | Medium | Low | Judgment pending | Topic pending |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|']
    for w in weekly:
        label = w['start_utc'][:10]+(' (reused)' if w['reused'] else '')
        lines.append('| '+label+' | '+' | '.join(str(w[k]) for k in ('raw_messages','selected','retained','high','medium','low','pending','topic_pending'))+' |')
    lines.append('| **Total** | '+' | '.join(str(totals[k]) for k in ('raw_messages','selected','retained','high','medium','low','pending','topic_pending'))+' |')
    lines.extend(['',f"New reported cost: ${fresh_summary['reported_cost_usd']:.6f}; unknown-charge reserve: ${fresh_summary['unknown_charge_reserve_usd']:.2f} (not confirmed spending).",
        f"Fresh inference request span: {(finished-started).total_seconds()/60:.2f} minutes; worker processes: {summary['execution']['worker_pids_observed']}; peak requests: {summary['execution']['peak_concurrent_requests']}.", '',
        '## Channel coverage', '', '```json',json.dumps(manifest['source_coverage'],indent=2),'```', '',
        '## Interpretation and limitations', '', *('- '+s for s in summary['limitations']), '',
        'See combined/source_pilot_audit.json for the preserved source review. Pending judgments, upstream selection pending and retained dedup flags are separate; dedup flags overlap judgments.', '',
        'No Telegram reload, other-asset recalculation/publication, or MCP restart.'])
    if 'positive_direction' in summary:
        lines.extend(['', 'Direction convention: '+summary['positive_direction']+' (positive); '+summary['negative_direction']+' (negative).'])
    if audit:
        lines.extend(['', '## Backfill source review (classifications unchanged)', '', audit['scope'], ''])
        for finding in audit['findings']:
            lines.extend(['- **'+finding['issue']+'** ('+', '.join(finding['ids'])+'): '+finding['finding'], ''])
    (root/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    save(root/'backfill_complete.json',{'status':'complete','instrument':instrument,
        'files':{str(p.relative_to(root)):file_hash(p) for p in sorted(combined.iterdir()) if p.is_file()},
        'summary_hash':digest(summary),'preserved_pilot_files':manifest['preserved_pilot_files']})
    return summary


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--pilot',type=Path,default=Path('research/headline_judging/mx/mx_worldview_oct12_18_harness_v1'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-08-03T00:00:00Z')
    parser.add_argument('--end-exclusive')
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    result = report(args.root) if args.report else prepare(args.database,args.pilot,args.root,args.start,args.end_exclusive)
    print(json.dumps(result,indent=2))
