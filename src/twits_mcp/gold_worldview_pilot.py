"""Finite Market Feed-only USD Gold pilot with the reviewed GD framework."""
import argparse
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .gold_worldview_rules import annotate, VERSION as SOURCE_GUARD_VERSION
from .btc_worldview_refine import refine, compact
from .mx_worldview_pilot import prepare as prepare_cached, report as report_cached
from .worldview_harness import load, save
from .worldview_harness import rows
from .storage import parse_utc, utc_iso


def prepare(worldview_dir, profile_path, database, start, end):
    profile=load(profile_path)
    if profile['channels']!={'-1001263412188':'marketfeed'}:
        raise ValueError('Gold pilot requires Market Feed only')
    data=prepare_cached(worldview_dir,profile_path,database,start,end,
                        instrument='GC1!',framework_asset='GD')
    for week in data['weeks']:
        annotate(week['history']+week['messages'])
    data['judge_uses_dedup_context']=True
    data['gold_source_guards']=SOURCE_GUARD_VERSION
    data['provenance'].update(framework_asset='GD',target_exposure='Gold priced in USD; no RUB translation or futures basis inference',
        positive_direction='USD gold price up',negative_direction='USD gold price down',
        channels_authorized='Market Feed only',
        earlier_retrieval='Same-day US release candidates prioritized, then own earlier lexical candidates; maximum 3. No BTC buyer rules.')
    return data


def report(root):
    result=report_cached(root,label='Gold / USD (GD)',framework_label='Reviewed Market Feed Gold v2 worldview')
    kept,suppressed=refine(root)
    repairs=[]
    if load(root/'inputs.json').get('gold_source_guards'):
        from .gold_cached_repair import repair
        kept,repairs=repair(root,kept)
        kept,extra=compact(kept);suppressed+=extra
        rows(root/'refined/judgments.jsonl',kept)
        rows(root/'refined/high.jsonl',[r for r in kept if r['strength']=='high'])
        rows(root/'refined/pending.jsonl',[r for r in kept if r['pending']])
        save(root/'refined/release_duplicates.json',suppressed)
        save(root/'refined/summary.json',{'retained':len(kept),'high':sum(r['strength']=='high' for r in kept),
            'suppressed_release_repeats':len(suppressed),'cached_representation_repairs':len(repairs),
            'original_model_decisions_unchanged':True,'extra_LLM_calls':0})
    result.update(instrument='GC1!',refined_counts=dict(Counter(r['strength'] for r in kept)),
        refined_retained=len(kept),verified_release_repeats_compacted=len(suppressed),
        positive_direction='USD gold price up',negative_direction='USD gold price down')
    result['cached_representation_repairs']=len(repairs)
    result['refined_judge_processing_failed']=sum(r['processing_status']=='processing_failed' for r in kept)
    result['refined_judge_semantic_pending']=sum(r['pending'] and r['processing_status']=='completed' for r in kept)
    result['refined_high_kind']=dict(Counter(r['impact_kind'] for r in kept if r['strength']=='high'))
    result['refined_high_direction']=dict(Counter(r['direction'] for r in kept if r['strength']=='high'))
    spec=load(root/'inputs.json')['weeks'][0]
    upstream=[json.loads(line) for line in (root/'topic_pending.jsonl').read_text(encoding='utf8').splitlines()]
    hourly=[];stamp=parse_utc(spec['start_utc'])
    while stamp<parse_utc(spec['end_exclusive_utc']):
        current=[r for r in kept if stamp<=parse_utc(r['publication_time'])<stamp+timedelta(hours=1)]
        pending=[r for r in upstream if stamp<=parse_utc(r['publication_time'])<stamp+timedelta(hours=1)]
        unresolved=[r for r in current if r['pending'] or r.get('dedup_review_required')]
        high=[r['id'] for r in current if r['strength']=='high']
        hourly.append({'start_utc':utc_iso(stamp),'high_ids':high,'no_high_event':not high,
                       'upstream_pending':len(pending),'unresolved_retained':len(unresolved),
                       'complete':not pending and not unresolved})
        stamp+=timedelta(hours=1)
    rows(root/'hourly_refined.jsonl',hourly)
    result['refined_hours_without_high']=sum(r['no_high_event'] for r in hourly)
    result['refined_hours_without_high_but_incomplete']=sum(r['no_high_event'] and not r['complete'] for r in hourly)
    save(root/'pilot_report.json',result)
    with (root/'report.md').open('a',encoding='utf8') as handle:
        handle.write('\n## USD gold direction and local release compaction\n\n'
                     'Positive = USD gold up; negative = USD gold down. Conflict has competing haven and oil/rate channels; '
                     'mixed/unclear is permitted. No RUB translation or real-yield inference from nominal yields.\n\n'
                     f'{len(suppressed)} identical structured release repeats compacted without inference; '
                     f'{len(kept)} final retained records. Final classifications: {json.dumps(result["refined_counts"])}. '
                     'Original model decisions above remain unchanged. See refined/release_duplicates.json for proof.\n')
        if repairs:
            handle.write(f'\n{len(repairs)} failed judgments recovered from cached responses by representation-only repairs; '
                         'no new inference or semantic re-judging. Evidence must match an exact source span; '
                         'numeric aliases must be valid own references. Availability is the repair time, not backdated. '
                         'See refined/representation_repairs.json.\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worldview',type=Path,default=Path('research/worldview_construction/gold/gold_worldview_opening_20261012_marketfeed_v2'))
    parser.add_argument('--profile',type=Path,default=Path('config/worldview_judging/gold.json'))
    parser.add_argument('--database',type=Path,default=Path('data/market_twits.sqlite3'))
    parser.add_argument('--start',default='2026-10-12T00:00:00Z')
    parser.add_argument('--end-exclusive',default='2026-10-19T00:00:00Z')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--report',action='store_true')
    args=parser.parse_args()
    if args.report:
        print(json.dumps(report(args.output),indent=2))
    else:
        if args.output.exists():raise ValueError('Refusing to replace prepared Gold inputs')
        data=prepare(args.worldview,args.profile,args.database,args.start,args.end_exclusive)
        save(args.output,data)
        print(json.dumps(data['provenance'],indent=2))
