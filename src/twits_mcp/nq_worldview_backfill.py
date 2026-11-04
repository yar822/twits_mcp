"""Finite cached NQ replay with the already reviewed worldview and prompts.

Weekly checkpoints retain the existing seven-day retrieval warmup and reset
rolling evidence at each weekly boundary, just as the October experiment did.
The fixed October worldview is explicitly retrospective for earlier headlines.
"""
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse
import hashlib
import json
import sqlite3
import time

from . import nq_deepseek_topic as api
from . import nq_financing_review as review
from . import nq_fp8_worldview as flow
from . import nq_qwen_pipeline as rules
from . import nq_reconciled_pipeline as replay
from .nq_qwen38_week import normalized
from .topic_router_benchmark import digest, save

VERSION = 'nq-fixed-worldview-backfill-v1'
DB = Path('data/market_twits.sqlite3')
PILOT = Path('research/headline_judging/nq/nq_reconciled_fp8_oct12_18_v2')
START = '2026-08-03T00:00:00Z'
TRANSPORT_POLICY={'version':'bounded-fp8-backoff-v1','maximum_attempts':6,
    'minimum_stream_interval_seconds':2,'stage_budget_usd':4,
    'reason':'Shared upstream pool 429s. Preserve every response/unknown-charge reserve; repair only failed transport checkpoints. No model/prompt/provider change.',
    'overrides_legacy_recipe_transport_budget_only':True}


def iso(at):
    return at.isoformat().replace('+00:00', 'Z')


def window_inputs(history, start, end, opening):
    raw = [r for r in history if start <= r['publication_time'] < end]
    earliest, weekly, exact, targets = {}, {}, {}, []
    for row in history:
        key = normalized(row['text'])
        if start <= row['publication_time'] < end:
            if key not in weekly:
                weekly[key] = row['id']; targets.append(row)
            if key in earliest:
                exact[row['id']] = earliest[key]
        earliest.setdefault(key, row['id'])
    return {'raw': raw, 'history': history, 'selection_targets': targets,
            'weekly_representative': {r['id']: weekly[normalized(r['text'])] for r in raw},
            'exact_earlier': exact, 'opening': opening,
            'start_utc': start, 'end_exclusive_utc': end,
            'worldview_application': 'retrospective_fixed',
            'history_policy': 'Seven-day cached warmup plus this week. Rolling evidence resets each week. Earlier raw references only; unchanged repeat rules.'}


def prepare(root, database=DB):
    root.mkdir(parents=True, exist_ok=True)
    frozen = root/'backfill.json'
    if frozen.exists():
        manifest = replay.load(frozen)
        for item in manifest['windows']:
            path = root/item['input_file']
            if hashlib.sha256(path.read_bytes()).hexdigest() != item['input_sha256']:
                raise ValueError('Frozen backfill input changed')
        return manifest
    opening = replay.opening_context(replay.load(replay.OPENING))
    # Verify byte-equivalent analytical context/prompts to the completed pilot.
    old = replay.load(PILOT/'source_inputs.json')
    old_recipe = replay.load(PILOT/'worldview/recipe.json')
    if digest(opening) != digest(old['opening']) or replay.config(opening)['prompt'] != old_recipe['judge_prompt']:
        raise ValueError('Worldview/prompt differs from the reviewed pilot')
    if replay.load(PILOT/'selection/recipe.json')['prompt'] != replay.SELECT_PROMPT:
        raise ValueError('Selection prompt differs from reviewed pilot')
    warmup = iso(datetime.fromisoformat(START)-timedelta(days=7))
    conn = sqlite3.connect(database.resolve().as_uri()+'?mode=ro', uri=True)
    try:
        history = [{'id': f'-1001263412188:{i}', 'publication_time': at, 'text': text,
                    'permalink': f'https://t.me/marketfeed/{i}'} for i, at, text in conn.execute(
            'SELECT message_id,message_datetime,message FROM messages WHERE channel_id=-1001263412188 AND message_datetime>=? ORDER BY message_datetime,message_id', (warmup,))]
    finally:
        conn.close()
    latest = max(r['publication_time'] for r in history if r['publication_time'] >= START)
    end_at = datetime.fromisoformat(latest)+timedelta(seconds=1)
    windows, current = [], datetime.fromisoformat(START)
    while current < end_at:
        end = min(current+timedelta(days=7), end_at)
        start_s, end_s = iso(current), iso(end)
        warmup_s = iso(current-timedelta(days=7))
        records = [r for r in history if warmup_s <= r['publication_time'] < end_s]
        inputs = window_inputs(records, start_s, end_s, opening)
        relative = Path('weeks')/start_s[:10]/'source_inputs.json'
        (root/relative).parent.mkdir(parents=True,exist_ok=True)
        save(root/relative, inputs)
        reuse = (start_s == old['start_utc'] and end_s == old['end_exclusive_utc']
                 and digest(inputs['raw']) == digest(old['raw']))
        windows.append({'start_utc': start_s, 'end_exclusive_utc': end_s,
            'raw_messages': len(inputs['raw']), 'unique_topic_inputs': len(inputs['selection_targets']),
            'input_file': str(relative), 'input_sha256': hashlib.sha256((root/relative).read_bytes()).hexdigest(),
            'reuse_pilot': reuse})
        current = end
    manifest = {'version': VERSION, 'start_utc': START, 'end_exclusive_utc': iso(end_at),
        'latest_cached_publication_utc': latest, 'frozen_at_utc': api.now(),
        'opening': opening, 'worldview_context_hash': digest(opening),
        'selection_prompt_hash': digest(replay.SELECT_PROMPT),
        'dedup_prompt_hash': digest(rules.DEDUP_PROMPT),
        'judge_prompt_hash': digest(replay.config(opening)['prompt']),
        'model': api.MODEL, 'provider': api.PROVIDER, 'batch_size': 20, 'workers': 4,
        'worldview_application': 'retrospective_fixed', 'windows': windows,
        'Telegram_requests': 0, 'database_writes': 0, 'Oil_recalculated': False, 'MCP_restarted': False}
    save(frozen, manifest)
    return manifest


def finish_week(folder, inputs):
    opening = inputs['opening']
    selection = rules.read_rows(folder/'selection/classified.jsonl')
    smap = {r['id']: r for r in selection}
    raw = [{**smap[inputs['weekly_representative'][r['id']]], **r,
        'selection_input_id': inputs['weekly_representative'][r['id']],
        'selection_prompt_hash': digest(replay.SELECT_PROMPT),
        'worldview_context_hash': digest(opening),
        'exact_text_relevance_inherited': r['id'] != inputs['weekly_representative'][r['id']]}
        for r in inputs['raw']]
    rules.write_rows(folder/'selection/classified_raw.jsonl', raw)
    rows = rules.read_rows(folder/'worldview/decisions.jsonl')
    for row in rows:
        row.update(prompt_hash=digest(replay.config(opening)['prompt']),
            worldview_context_hash=digest(opening),
            worldview_classification_available_at_utc=opening['classification_available_at_utc'],
            worldview_application='retrospective_fixed',
            event_time_status='Publication known; original event time not established by publication alone.')
    rules.write_rows(folder/'worldview/decisions.jsonl', rows)
    for name, subset in (
        ('high_impact', [r for r in rows if r['strength']=='high']),
        ('pending', [r for r in rows if r['strength']=='pending']),
        ('non_high', [r for r in rows if r['strength'] not in ('high','pending')]),
        ('high_fundamental', [r for r in rows if r['strength']=='high' and r['impact_kind']=='fundamental']),
        ('high_market_reaction', [r for r in rows if r['strength']=='high' and r['impact_kind']=='market_reaction'])):
        rules.write_rows(folder/f'worldview/{name}.jsonl', subset)
    summary = replay.load(folder/'worldview/summary.json')
    costs = {'selection': api.costs(folder/'selection'), **summary['costs'],
             **{mode: api.costs(folder/f'{mode}_review') for mode in ('financing','processing')}}
    summary.update(start_utc=inputs['start_utc'], end_exclusive_utc=inputs['end_exclusive_utc'],
        raw_messages=len(raw), unique_topic_inputs=len(selection), costs=costs,
        selection_counts=dict(Counter((r['selection'] or {}).get('decision','processing_failed') for r in selection)),
        reported_new_cost_usd=sum(c['reported_cost_usd'] for c in costs.values()),
        unknown_charge_reserve_usd=sum(c['unknown_charge_reserve_usd'] for c in costs.values()),
        worldview_application='retrospective_fixed')
    save(folder/'summary.json', summary)
    return summary


def aggregate(root, manifest):
    folders, summaries = [], []
    for item in manifest['windows']:
        week = root/Path(item['input_file']).parent
        marker = week/'completed.json'
        if not marker.exists():
            raise ValueError('Backfill incomplete; refusing to publish partial coverage')
        result = replay.load(marker)
        folder = Path(result['source'])
        folders.append(folder); summaries.append({**result['summary'], 'reused_existing_pilot': item['reuse_pilot']})
    (root/'worldview').mkdir(exist_ok=True)
    (root/'selection').mkdir(exist_ok=True)
    rows = []
    for folder in folders:
        rows.extend(rules.read_rows(folder/'worldview/decisions.jsonl'))
    if len({r['id'] for r in rows}) != len(rows):
        raise ValueError('Overlapping backfill judgments')
    rows.sort(key=rules.order)
    for row in rows:
        # Preserve the headline-only batch cutoff, while exposing the complete
        # classification context including the fixed (possibly later) worldview.
        row['headline_context_cutoff_utc']=row['classification_context_cutoff_utc']
        row['classification_context_cutoff_utc']=max(row['classification_context_cutoff_utc'],manifest['opening']['state_as_of_utc'])
        row['worldview_application']='retrospective_fixed'
    names = ['decisions','dedup_decisions','deduplicated','upstream_pending','preperiod_references']
    for name in names:
        combined = rows if name=='decisions' else [r for f in folders for r in rules.read_rows(f/f'worldview/{name}.jsonl')]
        rules.write_rows(root/f'worldview/{name}.jsonl', combined)
    for name in ('classified','classified_raw','selected','context','skipped','pending'):
        rules.write_rows(root/f'selection/{name}.jsonl', [r for f in folders for r in rules.read_rows(f/f'selection/{name}.jsonl')])
    hours = [h for f in folders for h in replay.load(f/'worldview/hours.json')]
    for hour in hours:
        next_hour=iso(datetime.fromisoformat(hour['hour_start_utc'])+timedelta(hours=1))
        hour['covered_end_exclusive_utc']=min(next_hour,manifest['end_exclusive_utc'])
        hour['partial_hour']=hour['covered_end_exclusive_utc']!=next_hour
    save(root/'worldview/hours.json', hours)
    save(root/'worldview/worldview_changes.json', [h for f in folders for h in replay.load(f/'worldview/worldview_changes.json')])
    for name, subset in (
        ('high_impact',[r for r in rows if r['strength']=='high']),
        ('pending',[r for r in rows if r['strength']=='pending']),
        ('non_high',[r for r in rows if r['strength'] not in ('high','pending')])):
        rules.write_rows(root/f'worldview/{name}.jsonl', subset)
    summary = {k:manifest[k] for k in ('version','model','provider','batch_size','workers','start_utc','end_exclusive_utc','worldview_application')}
    summary.update(raw_messages=sum(s['raw_messages'] for s in summaries),
        unique_topic_inputs=sum(s['unique_topic_inputs'] for s in summaries),
        local_exact_text_copies=sum(s['raw_messages']-s['unique_topic_inputs'] for s in summaries),
        selection_counts=dict(sum((Counter(s['selection_counts']) for s in summaries),Counter())),
        suppressed_repeats=sum(s['suppressed_repeats'] for s in summaries),
        retained_selected_targets=sum(s['retained_targets'] for s in summaries),
        earlier_representatives_added=sum(s['earlier_representatives_added'] for s in summaries),
        worldview_judged=len(rows), strength_counts=dict(Counter(r['strength'] for r in rows)),
        high_impact_kind_counts=dict(Counter(r['impact_kind'] for r in rows if r['strength']=='high')),
        high_direction_counts=dict(Counter(r['direction'] for r in rows if r['strength']=='high')),
        hour_status_counts=dict(Counter(h['status'] for h in hours)),
        upstream_pending=sum(s['upstream_topic_pending_not_judged'] for s in summaries),
        dedup_pending_retained=sum(s['dedup_pending_retained'] for s in summaries),
        reported_new_cost_usd=sum(s['reported_new_cost_usd'] for s in summaries if not s['reused_existing_pilot']),
        unknown_charge_reserve_usd=sum(s['unknown_charge_reserve_usd'] for s in summaries if not s['reused_existing_pilot']),
        reused_pilot_judgments=sum(s['worldview_judged'] for s in summaries if s['reused_existing_pilot']),
        completed_at_utc=api.now(), weeks=summaries,
        limitations=['Fixed October-12 worldview applied retrospectively; not an as-of historical trading simulation.',
            'Weekly rolling evidence resets; seven-day raw warmup, unchanged exact/semantic repeat rules including cross-day risk.',
            'Pending is explicit. Unmatched means unmatched within provided earlier context, not first publication globally.',
            'High fundamental and market reaction headlines may concern the same event; counts are not independent shocks.'],
        Telegram_requests=0,database_writes=0,Oil_recalculated=False,MCP_restarted=False)
    save(root/'summary.json',summary)
    save(root/'source_inputs.json',{k:manifest[k] for k in ('start_utc','end_exclusive_utc','opening','worldview_application')})
    save(root/'worldview/recipe.json',{k:manifest[k] for k in ('version','selection_prompt_hash','dedup_prompt_hash','judge_prompt_hash','worldview_context_hash','worldview_application')})
    lines=['# NQ cached headline backfill','',f"UTC: {manifest['start_utc']} to {manifest['end_exclusive_utc']} (exclusive).",'',
        f"Raw {summary['raw_messages']} → unique topic inputs {summary['unique_topic_inputs']} → selected {summary['selection_counts'].get('K',0)} → repeats suppressed {summary['suppressed_repeats']} → judged {len(rows)}.",
        f"Judged = {summary['retained_selected_targets']} retained selected targets + {summary['earlier_representatives_added']} earlier representatives. Local exact-text copies before topic selection: {summary['local_exact_text_copies']}.",
        f"Classifications: {summary['strength_counts']}. Upstream pending: {summary['upstream_pending']}.",
        f"New reported cost ${summary['reported_new_cost_usd']:.6f}; unknown-charge reserve ${summary['unknown_charge_reserve_usd']:.6f} (not observed spend).",'',
        '| Week UTC | Raw | Selected | Repeats | Judged | High | Medium | Low | Judge pending | Topic pending | Dedup uncertain |',
        '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    for item,s in zip(manifest['windows'],summaries):
        c=s['strength_counts']
        lines.append(f"| {item['start_utc'][:10]} | {s['raw_messages']} | {s['selection_counts'].get('K',0)} | {s['suppressed_repeats']} | {s['worldview_judged']} | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} | {s['upstream_topic_pending_not_judged']} | {s['dedup_pending_retained']} |")
    lines+=['','Pending columns are stage counts and can overlap; do not add them to judged counts.',*summary['limitations']]
    (root/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
    return summary


def audit(root):
    """Read-only audit, also safe while a run is partially complete."""
    manifest=replay.load(root/'backfill.json')
    requests=[]; prompt_errors=[]
    expected_prompts={'selection':replay.SELECT_PROMPT,'dedup':rules.DEDUP_PROMPT,
        'judge':replay.config(manifest['opening'])['prompt'],
        'financing_review':replay.config(manifest['opening'])['prompt']+review.ADDENDUM,
        'processing_review':replay.config(manifest['opening'])['prompt']+review.REPAIR_ADDENDUM}
    for path in (root/'weeks').glob('*/**/requests/*.json'):
        req=replay.load(path);requests.append(req)
        relative=path.relative_to(root/'weeks').parts
        stage=relative[2] if relative[1]=='worldview' else relative[1]
        if req['body']['messages'][0]['content']!=expected_prompts.get(stage):
            prompt_errors.append(str(path))
    errors=[]
    if prompt_errors:errors.append('Request prompt differs from established pipeline')
    for req in requests:
        if req['model']!=api.MODEL or req['requested_provider']!=api.PROVIDER:
            errors.append('Unexpected requested model/provider')
        if req.get('actual_provider') not in ('InferenceNet',None):
            errors.append('Unexpected serving provider')
    for item in manifest['windows']:
        path=root/item['input_file']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=item['input_sha256']:
            errors.append('Frozen input changed: '+str(path))
    protected=replay.load(PILOT/'prior_files_hashes.json')
    changed=[p for p,h in protected.items() if not Path(p).exists() or hashlib.sha256(Path(p).read_bytes()).hexdigest()!=h]
    if changed:errors.append('Prior protected files changed')
    active=peak=0
    for _,delta in sorted([(r['started_at_utc'],1) for r in requests]+[(r['available_at_utc'],-1) for r in requests]):
        active+=delta;peak=max(peak,active)
    if peak>4:errors.append('More than four concurrent requests')
    result={'audited_at_utc':api.now(),'errors':errors,'protected_files_checked':len(protected),
        'protected_files_changed':changed,'new_requests':len(requests),
        'requested_models':dict(Counter(r['model'] for r in requests)),
        'serving_providers':dict(Counter(r.get('actual_provider','no_response') for r in requests)),
        'peak_concurrent_requests':peak,'worker_process_count':len({r['worker_pid'] for r in requests}),
        'new_processing_wall_seconds':(datetime.fromisoformat(max(r['available_at_utc'] for r in requests))-datetime.fromisoformat(min(r['started_at_utc'] for r in requests))).total_seconds() if requests else 0,
        'reported_new_cost_usd':sum(r['usage']['cost'] for r in requests if r['usage']['cost_basis']=='reported'),
        'unknown_charge_reserve_usd':sum(r['usage']['cost'] for r in requests if r['usage']['cost_basis']!='reported'),
        'prompt_hashes_match_pilot':manifest['selection_prompt_hash']==digest(replay.SELECT_PROMPT)
            and manifest['judge_prompt_hash']==digest(replay.config(manifest['opening'])['prompt'])
            and manifest['dedup_prompt_hash']==digest(rules.DEDUP_PROMPT),
        'request_prompt_mismatches':prompt_errors,
        'worldview_context_matches_pilot':digest(manifest['opening'])==digest(replay.load(PILOT/'source_inputs.json')['opening'])}
    if (root/'worldview/decisions.jsonl').exists():
        history={r['id']:r for w in manifest['windows'] for r in replay.load(root/w['input_file'])['history']}
        rows=rules.read_rows(root/'worldview/decisions.jsonl')
        raw=rules.read_rows(root/'selection/classified_raw.jsonl')
        expected_raw={r['id'] for w in manifest['windows'] for r in replay.load(root/w['input_file'])['raw']}
        if len(raw)!=len(expected_raw) or {r['id'] for r in raw}!=expected_raw:
            errors.append('Raw route coverage differs from frozen inputs')
        bad_refs=[r['id'] for r in rows if any(p not in history or rules.order(history[p])>=rules.order(r) for p in r['prior_ids'])]
        if bad_refs:errors.append('Judgment has missing/non-earlier headline reference')
        fields=('id','strength','direction','topic','relation','novelty','reason','impact_kind','claim_status','prior_ids','evidence')
        expected_pilot=[{k:r[k] for k in fields} for r in rules.read_rows(PILOT/'worldview/decisions.jsonl')]
        actual_pilot=[{k:r[k] for k in fields} for r in rows if flow.START<=r['publication_time']<flow.END]
        if actual_pilot!=expected_pilot:errors.append('October pilot verdicts changed')
        result.update(raw_routes_checked=len(raw),judgments_checked=len(rows),
            invalid_earlier_reference_ids=bad_refs,october_pilot_verdicts_unchanged=actual_pilot==expected_pilot,
            publication_coverage=[manifest['start_utc'],manifest['end_exclusive_utc']])
    save(root/'audit.json',result)
    if errors:raise ValueError('Backfill audit failed: '+str(errors))
    return result


def run(root,key,prepare_only=False):
    manifest=prepare(root)
    print(json.dumps({'frozen':True,'windows':len(manifest['windows']),'raw':sum(w['raw_messages'] for w in manifest['windows']),
        'end_exclusive_utc':manifest['end_exclusive_utc'],'prompt_hashes':{k:v for k,v in manifest.items() if k.endswith('prompt_hash')}}),flush=True)
    if prepare_only:return
    if (digest(replay.SELECT_PROMPT)!=manifest['selection_prompt_hash'] or digest(rules.DEDUP_PROMPT)!=manifest['dedup_prompt_hash']
            or digest(replay.config(manifest['opening'])['prompt'])!=manifest['judge_prompt_hash']):
        raise ValueError('Frozen prompts changed; refusing new inference')
    started=time.monotonic()
    save(root/'transport_policy.json',TRANSPORT_POLICY)
    for item in manifest['windows']:
        folder=root/Path(item['input_file']).parent
        if (folder/'completed.json').exists():continue
        print(json.dumps({'week_start':item['start_utc'],'raw':item['raw_messages'],'reuse':item['reuse_pilot']}),flush=True)
        if item['reuse_pilot']:
            summary=replay.load(PILOT/'summary.json')
            save(folder/'completed.json',{'source':str(PILOT.resolve()),'summary':summary,'reused':True})
            continue
        inputs=replay.load(folder/'source_inputs.json')
        # A fully exported stage is immutable on resume: reviews must never change
        # the rolling contexts used in already checkpointed judge payloads.
        if not (folder/'worldview/summary.json').exists():
            api.execute(folder/'selection',{'targets':inputs['selection_targets'],'worldview':inputs['opening']},key,20,4,replay.SELECT_PROMPT,TRANSPORT_POLICY)
            downstream={**{k:inputs[k] for k in ('history','raw','exact_earlier','opening','start_utc','end_exclusive_utc')},
                'selected':rules.read_rows(folder/'selection/selected.jsonl'),
                'upstream_pending':rules.read_rows(folder/'selection/pending.jsonl')}
            flow.run(folder/'worldview',key,downstream,{**replay.config(inputs['opening']),'transport_policy':TRANSPORT_POLICY},replay.VERSION)
        for mode in ('financing','processing'):
            if not (folder/f'{mode}_review/changes.json').exists():review.run(folder,key,mode,TRANSPORT_POLICY)
        summary=finish_week(folder,inputs)
        save(folder/'completed.json',{'source':str(folder.resolve()),'summary':summary,'reused':False})
        save(root/'progress.json',{'completed_weeks':len(list((root/'weeks').glob('*/completed.json'))),
            'last_completed_start':item['start_utc'],'updated_at_utc':api.now(),'elapsed_this_run_seconds':time.monotonic()-started})
        print(json.dumps({'week_complete':item['start_utc'],'strength_counts':summary['strength_counts'],
            'cost_usd':summary['reported_new_cost_usd']}),flush=True)
    summary=aggregate(root,manifest)
    print(json.dumps({'backfill_complete':True,**{k:summary[k] for k in ('raw_messages','worldview_judged','strength_counts','reported_new_cost_usd')}}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--key-file',type=Path,default=Path('D:/PY/202607_algo_mcp/twits_mcp/_secrets/openrouter_api.txt'))
    parser.add_argument('--prepare-only',action='store_true')
    parser.add_argument('--finalize-only',action='store_true')
    args=parser.parse_args()
    if args.finalize_only:
        aggregate(args.output,replay.load(args.output/'backfill.json'))
        print(json.dumps(audit(args.output),indent=2))
    else:run(args.output,args.key_file,args.prepare_only)
