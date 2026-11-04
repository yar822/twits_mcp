"""Finite cached Gold story-v2 backfill; preserve reviewed pilot, no collectors."""
import argparse
import copy
from collections import Counter
from datetime import datetime, timedelta
import json
from pathlib import Path
import sqlite3

from . import worldview_harness as h
from .gold_story_judge import prepare as prepare_week, read_jsonl
from .oil_major_archive import coverage_gaps
from .storage import parse_utc, utc_iso
from .worldview_v2_archive import WorldviewV2Archive, FILES
from .worldview_v2_archive import write_snapshot
from .mx_worldview_publish import normalize_ids
from .gold_worldview_rules import facts
from .btc_worldview_pilot import release_family

PILOT = Path('research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022')
DATASET = Path('worldview_output/gold_worldview_v2')


def checksum(path):
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_guards(root):
    for name, digest in h.load(root / 'protected_sources.json').items():
        if checksum(Path(name)) != digest:
            raise ValueError('Protected source changed: ' + name)


def prepare(database, output, *, pilot=PILOT, dataset=DATASET, start='2026-08-03T00:00:00Z', end=None):
    if output.exists():
        raise ValueError('Choose a new backfill directory')
    dataset = dataset.resolve(); pilot = pilot.resolve()
    snap = WorldviewV2Archive(dataset).load()
    metadata, _, _, _, _, snapshot_id, first, last = snap
    if utc_iso(first) != '2026-10-12T00:00:00Z' or metadata['end_exclusive_utc'] != '2026-10-19T00:00:00Z':
        raise ValueError('Expected the preserved October 12–18 reviewed pilot publication')
    if metadata['counts'] != {'medium':137,'low':196,'high':4,'pending':8}:
        raise ValueError('Reviewed pilot counts changed')
    pilot_inputs = h.load(pilot / 'run/inputs.json')
    guards = {str(p.resolve()): checksum(p) for p in (pilot / 'source_reviewed').glob('*') if p.is_file()}
    for name in ('inputs.json','recipe.json','complete.json','summary.json','judgments.jsonl'):
        p = pilot / 'run' / name; guards[str(p)] = checksum(p)
    for p in Path('worldview_output').glob('*/manifest.json'):
        if p.parent.resolve() != dataset:
            guards[str(p.resolve())] = checksum(p)
    for p in (Path(pilot_inputs['provenance']['worldview_file']), Path('config/worldview_judging/gold_story_v2_1.json')):
        guards[str(p.resolve())] = checksum(p)
    left = parse_utc(start)
    with sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True) as con:
        con.execute('PRAGMA query_only=ON')
        ranges = [(parse_utc(a),parse_utc(b)) for a,b in con.execute(
            'SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=?',(-1001263412188,))]
        if not ranges:
            raise ValueError('No cached Market Feed coverage')
        covered_until = max(b for _,b in ranges)
        right = parse_utc(end) if end else covered_until + timedelta(microseconds=1)
        if right <= left or coverage_gaps(left,right-timedelta(microseconds=1),ranges):
            raise ValueError('Requested period is not fully in cached coverage; no Telegram calls made')
        sql = con.execute('SELECT message_id,message_datetime,message FROM messages '
                          'WHERE channel_id=? AND message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id',
                          (-1001263412188,utc_iso(left-timedelta(days=7)),utc_iso(right))).fetchall()
    raw = [{'id':f'marketfeed:{i}','publication_time':h.utc(at),'text':text,'channel':'marketfeed'} for i,at,text in sql]
    if not raw:
        raise ValueError('No cached messages')
    output.mkdir(parents=True)
    for name in (*FILES,'manifest.json'):
        target = output / 'preserved_pilot_export' / name
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes((dataset/name).read_bytes())
        guards[str(target.resolve())] = checksum(target)
    h.save(output / 'protected_sources.json', guards)
    pilot_start,pilot_end = first,parse_utc(metadata['end_exclusive_utc'])
    weeks=[]; audits=[]; descriptors=[]; base=None
    cursor=left
    while cursor<right:
        stop=min(cursor+timedelta(days=7),right)
        if cursor < pilot_end and stop > pilot_start:
            if cursor != pilot_start or stop != pilot_end:
                raise ValueError('Week boundaries must align with the preserved pilot')
            descriptors.append({'id':cursor.strftime('%Y%m%dT%H%M%S'),'start_utc':h.utc(cursor.isoformat()),
                'end_exclusive_utc':h.utc(stop.isoformat()),'reused_pilot':True,
                'raw_messages':sum(cursor<=parse_utc(r['publication_time'])<stop for r in raw)})
        else:
            targets=[r for r in raw if cursor<=parse_utc(r['publication_time'])<stop]
            prior=[r for r in raw if cursor-timedelta(days=7)<=parse_utc(r['publication_time'])<cursor]
            if targets:
                data,routes=prepare_week(targets,start=cursor.isoformat(),end=stop.isoformat(),history=prior,retrospective=True)
                if base is None:base=data
                data['worldview']['state_as_of_utc']=h.utc(data['worldview']['state_as_of_utc'])
                data['selection_worldview']['state_as_of_utc']=h.utc(data['selection_worldview']['state_as_of_utc'])
                if data['worldview']!=pilot_inputs['worldview'] or data['criteria']!=pilot_inputs['criteria']:
                    raise ValueError('Frozen pilot worldview/criteria changed')
                weeks.extend(data['weeks']);audits.extend(routes)
                descriptor={'id':cursor.strftime('%Y%m%dT%H%M%S'),'start_utc':h.utc(cursor.isoformat()),
                    'end_exclusive_utc':h.utc(stop.isoformat()),'reused_pilot':False,
                    'raw_messages':len(targets),'routed_messages':sum(len(w['messages']) for w in data['weeks'])}
                descriptors.append(descriptor)
                print(json.dumps(descriptor),flush=True)
        cursor=stop
    if not weeks:raise ValueError('No new classification weeks')
    data=copy.deepcopy(base);data['weeks']=weeks
    data['provenance'].update(raw_headlines=len(audits),sent_to_semantic_selection=sum(len(w['messages']) for w in weeks),
        prefilter_excluded=sum(r['route']=='not_sent_by_prefilter' for r in audits),
        pilot_reused_unchanged=True,worldview_application='retrospective_fixed')
    h.save(output / 'new_weeks/inputs.json',data)
    h.rows(output / 'prefilter.jsonl',audits)
    policy=h.load(pilot / 'policy.json');h.save(output / 'policy.json',policy)
    manifest={'version':'gold-story-v2-backfill-v1','start_utc':h.utc(left.isoformat()),
        'end_exclusive_utc':h.utc(right.isoformat()),'latest_cached_headline_utc':max(r['publication_time'] for r in raw),
        'pilot_root':str(pilot),'pilot_snapshot_id':snapshot_id,'weeks':descriptors,
        'new_raw_messages':len(audits),'new_routed_messages':data['provenance']['sent_to_semantic_selection'],
        'worldview_hash':data['provenance']['worldview_hash'],'prepared_at_utc':h.now(),
        'Telegram_requests':0,'Oil_recalculated':False,'MCP_restarted':False}
    h.save(output / 'backfill_manifest.json',manifest)
    verify_guards(output)
    print(json.dumps({'new_raw':len(audits),'routed':manifest['new_routed_messages'],'weeks':len(weeks),'pilot_reused':True}),flush=True)
    return manifest


def enrich_failed(row,run,data,recipe):
    """Attach cached task provenance to failed rows without inventing a verdict."""
    if row['processing_status'] != 'processing_failed':return row
    error=row['processing_error']
    outcome=h.load(run/'batches'/error['task_hash']/(error['phase']+'.json'))
    task=outcome['task']
    if row['id'] not in task['source_ids'].values() or task['stage']!='judge':
        raise ValueError('Failed judgment task identity mismatch')
    row.update(model=outcome['model'],prompt_version=recipe['protocol_version'],prompt_hash=recipe['prompt_hashes']['judge'],
        classification_available_at_utc=outcome['validation_available_at_utc'],
        model_response_available_at_utc=outcome['available_at_utc'],
        classification_context_cutoff_utc=max(data['worldview']['state_as_of_utc'],*(r['at'] for r in task['payload']['targets'])),
        worldview_as_of_utc=data['worldview']['state_as_of_utc'],worldview_context_hash=h.digest(data['worldview']),
        requested_provider=outcome.get('requested_provider'),actual_provider=outcome.get('actual_provider'),
        topic='unknown',direction='unclear',relation='uncertain',impact_kind='uncertain',novelty='unknown',
        claim_status='unclear',reason=error['error'],canonical_event_id=None,metadata_enriched_from_cached_task=True)
    return row


def reaction_anchor(row,sources):
    """Only explicit after-release reactions get a mechanical episode link."""
    import re
    text=row['text'].upper().replace('U.S.','US')
    match=re.search(r'\b(?:AFTER|FOLLOWING)\b.{0,65}\b(CPI|PPI|INFLATION (?:REPORT|DATA))\b',text)
    if not match:return None
    family='US_PPI' if match[1]=='PPI' else 'US_CPI'
    day=row['publication_time'][:10]
    candidates=[r for r in sources if r['publication_time'][:10]==day and h.order(r)<h.order(row)
                and release_family(r['text'])==family and facts(r['text'])]
    return min(candidates,key=h.order) if candidates else None


def finalize(root,output=DATASET):
    """Combine immutable pilot with new decisions and publish without inference."""
    verify_guards(root)
    manifest=h.load(root/'backfill_manifest.json');run=root/'new_weeks/run'
    data=h.load(run/'inputs.json');recipe=h.load(run/'recipe.json');execution=h.load(run/'summary.json')
    marker=h.load(run/'complete.json')
    if marker['recipe_hash']!=h.digest(recipe) or marker['summary_hash']!=h.digest(execution) or recipe['input_hash']!=h.digest(data):
        raise ValueError('New backfill completion hashes mismatch')
    pilot=WorldviewV2Archive(root/'preserved_pilot_export').load()
    metadata,kept,opening,upstream,_,_,_,_=pilot
    metadata=copy.deepcopy(metadata);metadata.pop('_events',None)
    kept=copy.deepcopy(kept);upstream=copy.deepcopy(upstream)
    events=copy.deepcopy(pilot[0]['_events']);review=h.load(root/'preserved_pilot_export/review.json')
    when=h.now();fresh=[];new_events=[];new_upstream=[]
    raw_sources=[r for w in data['weeks'] for r in w['messages']+w['history']]
    raw_sources=list({r['id']:r for r in raw_sources}.values())
    for row in read_jsonl(run/'judgments.jsonl'):
        enrich_failed(row,run,data,recipe)
        if parse_utc('2026-10-12T00:00:00Z')<=parse_utc(row['publication_time'])<parse_utc('2026-10-19T00:00:00Z'):
            raise ValueError('Attempted to recalculate preserved pilot')
        row.update(source_headline_id=row['id'],materiality_strength=row['strength'],effective_classification=row['strength'],
            original_classification_available_at_utc=row['classification_available_at_utc'],
            source_review_available_at_utc=when,classification_available_at_utc=when,
            canonical_event_id=None,event_id_scope='conservative source-derived group; not global canonical identity')
        if row['strength']=='pending':
            row['pending_reasons']=['processing_failed' if row['processing_status']=='processing_failed' else 'semantic_uncertainty']
        if row['strength']=='high':
            anchor=reaction_anchor(row,raw_sources) if row['impact_kind']=='market_reaction' else None
            # Same conservative policy as the reviewed pilot: do not start an
            # unanchored market-move/recap clock merely from publication time.
            if (row['impact_kind']=='market_reaction' and anchor is None) or row['text'].upper().startswith(('MORNING ALL','MARKET NEWS DIGEST','🌅 MARKET NEWS DIGEST')):
                row.update(strength='pending',effective_classification='pending',freshness_status='unresolved',pending=True,
                    pending_reasons=['freshness_unresolved'],context_eligibility='context_only_until_freshness_established',
                    original_market_move_time_utc=None,new_event_clock_started=False)
                fresh.append({'id':row['id'],'publication_time_utc':row['publication_time'],'materiality_strength':'high',
                    'freshness_status':'unresolved','reviewed_at_utc':when,
                    'reason':'No validated earlier release anchor for attributed reaction, or digest/recap. Original move time not established; no new event clock.'})
            else:
                # Single-headline groups intentionally avoid topic-based event merges.
                event='gold-v2-provisional:'+row['id'].split(':')[-1]
                row.update(review_event_id=event,freshness_status='specific_event_report_or_explicitly_linked_reaction')
                if anchor:row['release_anchor_id']=anchor['id']
                new_events.append({'event_id':event,'event_id_scope':'provisional singleton; separate groups may still describe the same event',
                    'identity_status':'unmerged_pending_event_identity_review','title':row['text'].replace('\n',' ')[:160],
                    'earliest_cached_report_utc':row['publication_time'],'high_headline_ids':[row['id']],
                    'fundamental_ids':[row['id']] if row['impact_kind']=='fundamental' else [],
                    'market_reaction_ids':[row['id']] if row['impact_kind']=='market_reaction' else [],
                    'important_update_ids':[],'direction':row['direction'],'worldview_relation':row['reason']})
        row.setdefault('review_event_id',None)
        kept.append(normalize_ids(row))
    for week in data['weeks']:
        rs=read_jsonl(run/'weeks'/week['id']/'routes.jsonl')
        new_upstream.extend(r for r in rs if r.get('pending') and not r.get('exact_text_relevance_inherited'))
    kept.sort(key=h.order)
    if len({r['id'] for r in kept})!=len(kept):raise ValueError('Duplicate combined judgment ID')
    # Pilot rows are already public-shaped; they remain byte-equivalent JSON objects.
    preserved={r['id']:r for r in pilot[1]};combined={r['id']:r for r in kept}
    if any(combined[i]!=r for i,r in preserved.items()):raise ValueError('Preserved pilot row changed')
    upstream+=normalize_ids(new_upstream);events+=normalize_ids(new_events)
    review['freshness_review']['reviews']+=normalize_ids(fresh)
    review['backfill']={'new_execution':execution,'pilot_reused_unchanged':True,'reviewed_at_utc':when,
        'freshness_guard':'Unanchored high reactions/recaps are context/pending; no new event clock.',
        'grouping_policy':'New eligible highs use provisional singleton groups, not distinct verified event counts.',
        'no_new_LLM_calls_during_finalization':True}
    counts=dict(Counter(r['strength'] for r in kept))
    policy=recipe['policy']
    raw_total=sum(w['raw_messages'] for w in manifest['weeks'])
    metadata.update(start_utc=manifest['start_utc'],end_exclusive_utc=manifest['end_exclusive_utc'],
        counts=counts,judged_messages=len(kept),upstream_pending_count=len(upstream),
        review_available_at_utc=when,published_at_utc=h.now(),provider=policy['providers'],
        source_coverage={'marketfeed':{'ranges':[{'start':manifest['start_utc'],
            'end':utc_iso(parse_utc(manifest['end_exclusive_utc'])-timedelta(microseconds=1))}]}},
        backfill_manifest=manifest,preserved_pilot_snapshot_id=manifest['pilot_snapshot_id'])
    pilot_routed=metadata['quality']['routed_to_selection']
    metadata['quality'].update(raw_headlines=raw_total,routed_to_selection=manifest['new_routed_messages']+pilot_routed,
        prefilter_excluded_unassessed=raw_total-manifest['new_routed_messages']-pilot_routed,
        reviewed_high_event_count=len(pilot[0]['_events']),provisional_singleton_groups=len(new_events),
        event_group_count_is_not_unique_event_count=True,latest_cached_headline_utc=manifest['latest_cached_headline_utc'],
        freshness_pending_new=len(fresh),dedup_unresolved_new=execution['dedup_pending_retained'],
        new_window_classifications_provisional=True)
    metadata['source_files_sha256']={str(p.relative_to(root)).replace('\\','/'):checksum(p)
        for p in [root/'backfill_manifest.json',root/'protected_sources.json',run/'inputs.json',run/'recipe.json',
                  run/'complete.json',run/'summary.json',run/'judgments.jsonl',root/'preserved_pilot_export/manifest.json']}
    summary={'version':'gold-story-v2-backfill-v1','start_utc':manifest['start_utc'],
        'end_exclusive_utc':manifest['end_exclusive_utc'],'latest_cached_headline_utc':manifest['latest_cached_headline_utc'],
        'raw_messages':raw_total,'new_raw_messages':manifest['new_raw_messages'],'new_routed_messages':manifest['new_routed_messages'],
        'counts':counts,'retained':len(kept),'upstream_pending':len(upstream),'pilot_reused_unchanged':True,
        'model_high_new':sum(r.get('materiality_strength')=='high' for r in kept if r['id'] not in preserved),
        'freshness_pending_new':len(fresh),'new_cost_usd':execution['reported_cost_usd'],
        'unknown_charge_reserve_usd':execution['unknown_charge_reserve_usd'],'new_requests':execution['requests'],
        'Telegram_requests':0,'MCP_restarted':False,'Oil_recalculated':False}
    weekly=[]
    for w in manifest['weeks']:
        a,b=parse_utc(w['start_utc']),parse_utc(w['end_exclusive_utc'])
        subset=[r for r in kept if a<=parse_utc(r['publication_time'])<b]
        weekly.append({**w,'retained':len(subset),'counts':dict(Counter(r['strength'] for r in subset)),
            'materiality_counts':dict(Counter(r['materiality_strength'] for r in subset))})
    h.rows(root/'combined/judgments.jsonl',kept)
    h.rows(root/'combined/high.jsonl',[r for r in kept if r['strength']=='high'])
    h.rows(root/'combined/pending.jsonl',[r for r in kept if r['strength']=='pending'])
    h.rows(root/'combined/upstream_pending.jsonl',upstream)
    h.save(root/'combined/events.json',events);h.save(root/'combined/weekly_counts.json',weekly)
    h.save(root/'combined/summary.json',summary)
    verify_guards(root)
    publication=write_snapshot(output,metadata,kept,opening,upstream,events,review)
    h.save(root/'publication.json',publication)
    h.save(root/'backfill_complete.json',{'summary_hash':h.digest(summary),'snapshot_id':publication['snapshot_id'],
        'completed_at_utc':h.now(),'files':{str(p.relative_to(root)).replace('\\','/'):checksum(p)
        for p in (root/'combined').glob('*') if p.is_file()}})
    print(json.dumps(summary,indent=2))
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    p.add_argument('--pilot',type=Path,default=PILOT)
    p.add_argument('--dataset',type=Path,default=DATASET)
    p.add_argument('--start',default='2026-08-03T00:00:00Z');p.add_argument('--end-exclusive')
    p.add_argument('--finalize',action='store_true')
    a=p.parse_args()
    if a.finalize:finalize(a.output,a.dataset)
    else:prepare(a.database,a.output,pilot=a.pilot,dataset=a.dataset,start=a.start,end=a.end_exclusive)
