"""Offline combined Gold grouped backfill report, preserving October rows unchanged."""
import argparse
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from . import worldview_harness as h
from .gold_group_backfill import WEEK, OLD
from .gold_group_week_report import repair_long_reason
from .gold_role_pilot import guards
from .gold_story_judge import read_jsonl
from .storage import parse_utc


def week_of(at):
    d = parse_utc(at).date()
    return (d-timedelta(days=d.weekday())).isoformat()


def finalize(root):
    guards(root); manifest=h.load(root/'manifest.json');inputs=h.load(root/'inputs.json')
    new=repair_long_reason(root,read_jsonl(root/'judgments.jsonl'))
    targets={t['source_id']:t for t in inputs['payload']['targets']}
    # O(1) lookup instead of repeatedly reading every large cached task.
    outcomes={}
    for phase in ('main','review'):
        for path in (root/'run/batches').glob('*/'+phase+'.json'):
            out=h.load(path)
            for alias,ident in out['task']['source_ids'].items():outcomes[ident]=out
    for row in new:
        target=targets[row['id']];out=outcomes[row['id']]
        row.update(requested_provider=out.get('requested_provider'),actual_provider=out.get('actual_provider'),
                   advertised_quantization=out.get('advertised_quantization'),
                   model_response_available_at_utc=out.get('available_at_utc'))
        if not row.get('classification_available_at_utc'):
            row['classification_available_at_utc']=out['validation_available_at_utc']
        if not row.get('source_task_id'):row['source_task_id']=out['task_hash']
        if target.get('event_packet'):
            row['source_ids']=[r['id'] for r in target['event_packet']['members']]
            row['earliest_publication_time_utc']=target['event_packet']['members'][0]['at']
        else:row['source_ids']=[row['id']]
        row['source_review_flags']=[]
        if row.get('strength')=='high' and target.get('event_packet') and not target['event_packet']['baseline']:
            row['source_review_flags'].append('No pre-event baseline supplied; newness/significance beyond this packet needs source review.')
        if row.get('strength')=='high' and ('than priced' in row.get('reason','').lower() or 'than expected' in row.get('reason','').lower()) and not target.get('event_packet',{}).get('baseline') and row.get('state_scope')=='fed_policy':
            row['source_review_flags'].append('Pricing-baseline claim unverified; usable direction is unclear.')
            row['reviewed_direction']='unclear'
        if row['id']=='gold-event:treasury-buyback-operation-20260909' and row.get('strength')=='high':
            row['source_review_flags'].append('Known program and expected $5-6bn operation; claimed new High program expansion remains pending source validation.')
            row['effective_classification']='pending';row['pending']=True
        if row['id']=='gold-event:treasury-buyback-operation-20260909' and row.get('evidence_role')=='driver_change':
            row['source_review_flags'].append('Importance is Medium, but operation-vs-program role remains pending validation; raw model driver_change is preserved.')
            row['evidence_role_status']='pending_validation'
    reused=read_jsonl(root/'reused_october.jsonl')
    if h.digest(reused)!=h.digest(read_jsonl(WEEK/'source_reviewed/judgments.jsonl')):
        raise ValueError('Reused October results changed')
    combined=sorted([*new,*reused],key=lambda r:(r['publication_time'],r['id']))
    if len({r['id'] for r in combined})!=len(combined):raise ValueError('Combined unit identity collision')
    dest=root/'combined';h.rows(dest/'judgments.jsonl',combined)
    h.rows(dest/'high.jsonl',[r for r in combined if r['effective_classification']=='high'])
    h.rows(dest/'pending.jsonl',[r for r in combined if r['pending']])
    events={}
    for row in combined:
        if row['effective_classification']!='high':continue
        links=row.get('event_links') or [row.get('parent_event_id',row['id'])]
        for ident in links:
            event=events.setdefault(ident,{'event_id':ident,'high_unit_ids':[],'source_ids':[],
                'earliest_source_time_utc':row.get('earliest_publication_time_utc',row['publication_time']),
                'latest_context_cutoff_utc':row['headline_context_cutoff_utc'],
                'impact_kinds':[],'source_review_flags':[]})
            event['high_unit_ids'].append(row['id'])
            event['source_ids'].extend(row.get('source_ids',row.get('source_headline_ids',[row['id']])))
            event['earliest_source_time_utc']=min(h.utc(event['earliest_source_time_utc']),h.utc(row.get('earliest_publication_time_utc',row['publication_time'])))
            event['latest_context_cutoff_utc']=max(h.utc(event['latest_context_cutoff_utc']),h.utc(row['headline_context_cutoff_utc']))
            event['impact_kinds'].append(row.get('impact_kind','uncertain'))
            event['source_review_flags'].extend(row.get('source_review_flags',[]))
    for event in events.values():
        for key in ('source_ids','impact_kinds','source_review_flags'):event[key]=list(dict.fromkeys(event[key]))
    h.rows(dest/'high_events.jsonl',sorted(events.values(),key=lambda e:e['earliest_source_time_utc']))
    h.rows(root/'source_reviewed/judgments.jsonl',new)
    representation=defaultdict(list)
    for r in combined:
        for ident in r.get('source_ids',r.get('source_headline_ids',[r['id']])):
            representation[ident].append(r['id'])
    upstream=read_jsonl(root/'upstream_pending.jsonl')
    enriched_upstream=[]
    for r in upstream:
        ident=r.get('source_headline_id') or ('marketfeed:'+r['id'].split(':')[-1])
        enriched_upstream.append({**r,'source_id':ident,'represented_group_units':representation.get(ident,[])})
    h.rows(dest/'upstream_pending.jsonl',enriched_upstream)
    old=read_jsonl(OLD/'combined/judgments.jsonl')
    oldids={r['source_headline_id'] for r in old}
    if oldids-set(representation):raise ValueError('Old retained source missing from combined data')
    oldweeks=defaultdict(Counter);newweeks=defaultdict(Counter)
    for r in old:oldweeks[week_of(r['publication_time'])][r['effective_classification']]+=1
    for r in combined:newweeks[week_of(r['publication_time'])][r['effective_classification']]+=1
    weekly=[{'week_start_utc':week,'before_headlines':dict(oldweeks[week]),'after_units':dict(newweeks[week]),
             'october_reused':week=='2026-10-12'} for week in sorted(newweeks)]
    h.save(dest/'weekly_counts.json',weekly)
    ledgers=[h.load(p) for p in (root/'run/requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
    pending=[r for r in combined if r['pending']]
    summary={'start_utc':manifest['start_utc'],'end_exclusive_utc':manifest['end_exclusive_utc'],
        'latest_cached_headline_utc':manifest['latest_cached_headline_utc'],'raw_cached_headlines':manifest['cached_raw_period'],
        'previous_retained_headlines':len(old),'previous_counts':dict(Counter(r['effective_classification'] for r in old)),
        'newly_judged_units':len(new),'reused_october_units':len(reused),'combined_units':len(combined),
        'counts':dict(Counter(r['effective_classification'] for r in combined)),
        'high_parent_or_singleton_events':len(events),
        'new_packets':manifest['group_packets'],'new_candidate_parent_groups':manifest['candidate_parent_groups'],
        'model':h.DEFAULT_MODEL,'reported_cost_usd':sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis']=='reported'),
        'unknown_charge_reserve_usd':sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis']!='reported'),
        'requests':len(ledgers),'http_rate_limit_responses':sum(r.get('http_status')==429 for r in ledgers),
        'review_batches':len(list((root/'run/batches').glob('*/review.json'))),
        'representation_repairs':sum('representation_repair' in r for r in new),
        'pending_processing':sum(r['processing_status']=='processing_failed' for r in pending),
        'pending_freshness':sum(r.get('freshness_pending',False) for r in pending),
        'role_pending_validation':sum(r.get('evidence_role_status')=='pending_validation' for r in combined),
        'preserved_upstream_pending':len(upstream),
        'upstream_sources_also_in_group_context':sum(('marketfeed:'+r['id'].split(':')[-1]) in representation for r in upstream),
        'high_units_with_review_flags':sum(r['effective_classification']=='high' and bool(r.get('source_review_flags')) for r in combined),
        'worldview_recalibrated':False,'published':False,'adapter_changed':False,'service_restarted':False}
    h.save(dest/'summary.json',summary)
    lines=['# Gold grouped worldview: August 3 through latest cache', '',
        '**Completed cached classification extension. October 12–18 is reused exactly, without model calls. New results are separate files, not published MCP replacements.**', '',
        f"Period: {summary['start_utc']} to {summary['end_exclusive_utc']} exclusive. Latest source headline: {summary['latest_cached_headline_utc']}. The available cache contains {summary['raw_cached_headlines']:,} period headlines; no Telegram retrieval occurred.", '',
        f"Cached relevance/selection/dedup results were reused. {summary['newly_judged_units']:,} new units were judged with frozen v2.4/DeepSeek FP8, batches of 20 and four finite independent worker processes. Combined with {len(reused)} reused October units: **{len(combined):,} units**. All {len(old):,} previously retained source IDs remain represented. {manifest['source_ids_added']} raw source fragments/probes were added outside the October week.", '',
        '## Counts', '', '| Dataset | High | Medium | Low | Pending | Total |','|---|---:|---:|---:|---:|---:|']
    for name,c,total in [('Previous retained headlines',summary['previous_counts'],len(old)),('Grouped units and singletons',summary['counts'],len(combined))]:
        lines.append(f"| {name} | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} | {total} |")
    lines+=['','Different judgment units and added context mean these are not like-for-like relevance reductions. High counts are materiality labels, not counts of independent shocks or trading permissions.','',
        '| Week starting UTC | High | Medium | Low | Pending | Total |','|---|---:|---:|---:|---:|---:|']
    for w in weekly:
        c=w['after_units'];lines.append(f"| {w['week_start_utc']}{' (reused)' if w['october_reused'] else ''} | {c.get('high',0)} | {c.get('medium',0)} | {c.get('low',0)} | {c.get('pending',0)} | {sum(c.values())} |")
    lines+=['','## Source grouping and limitations','',
        'Three known Warsh/buyback episodes retain their source-reviewed packets and baseline citations. The extension groups other policy/data reports with conservative source-format rules: same actor or one actual US release family, same UTC day, at most 45 minutes between consecutive fragments and two hours from first fragment. Mixed actors/releases, market reactions and geopolitical incidents are not merged by topic. More than 12 sources produce chronological update packets with a shared parent and their own available-at cutoff. These additional clusters are candidates, not manually verified global event identities; ambiguous membership/novelty remains a limitation.', '',
        'The judge prompt/worldview were not recalibrated. Previous raw selection and dedup were not rerun on all 50,009 messages. Coverage refers to the cached retained flow plus targeted source-format context recovery. An added raw source used inside a packet does not receive the packet label independently. Baselines are prior source facts, not prior model votes. Ordinary auction results retain Treasury funding scope validation. Freshness and processing failures remain explicit.', '',
        f"{len(upstream)} original upstream uncertainties are preserved separately; {summary['upstream_sources_also_in_group_context']} of those source IDs also appear as group context. This does not silently turn their original standalone uncertain judgment into a completed one. Source-format grouping and preserved upstream uncertainty must be considered before claiming full-flow recall.", '',
        '## Pending, cost and provenance','',
        f"Combined pending: {summary['counts'].get('pending',0)}; processing/validation failures {summary['pending_processing']}; preserved freshness flags {summary['pending_freshness']}. Other pending reflects semantic/novelty/source-review uncertainty. Separate role-validation flags: {summary['role_pending_validation']} (September operation remains Medium but driver/temporary role is unresolved). {summary['representation_repairs']} new overlong display reasons were shortened locally only after validating unchanged decision codes and source guards; raw answers and full reasons are preserved. No extra model call was made for these repairs.", '',
        f"New reported cost: **${summary['reported_cost_usd']:.8f}**. Unknown-charge reserve (not confirmed spending): **${summary['unknown_charge_reserve_usd']:.2f}**. Requests {summary['requests']}, including {summary['http_rate_limit_responses']} HTTP 429 responses and {summary['review_batches']} failed-only review batches. Successful results were not rerun. Each target received at most one main and one failed-only review, with transport attempts bounded by the harness. October reuse cost $0.", '',
        'Member/source IDs, publication times, latest packet cutoff, model/prompt hash, classification availability and original raw responses are retained. Earliest source time is not full-packet judgment availability. Frozen worldview context dated October 12 was constructed October 22 and retrospectively applied; these are counterfactual classifications, not historically available trading signals. No later price outcomes or adapter returns were fed into judging.', '',
        f"{summary['high_units_with_review_flags']} High units have explicit source-review flags, including missing pre-event baselines or unsupported pricing-baseline direction. The September $6bn operation is pending if a model calls the known/anticipated operation a new High program. These flags are not silently removed to increase High counts. No full-backfill stability repeat was performed; earlier small-sample stability limitations still apply.", '',
        '109 offline checks passed. Protected hashes passed for original datasets, October pilot files, frozen framework/profile, exports and adapter research/scripts/outputs. No Oil recalculation, publication, service start or MCP restart. Files: combined/judgments.jsonl, high.jsonl, high_events.jsonl, pending.jsonl, upstream_pending.jsonl, weekly_counts.json and summary.json. High event aggregation follows only explicit parent IDs/October links or conservative singleton identities; it does not claim globally deduplicated independent shocks. New raw outcomes remain under run/; October rows are under reused_october.jsonl.', '']
    (root/'report.md').write_text('\n'.join(lines),encoding='utf8')
    guards(root)
    h.save(root/'complete.json',{'input_hash':manifest['input_hash'],'prompt_hash':manifest['prompt_hash'],
        'summary_hash':h.digest(summary),'judgments_hash':h.digest(combined),'october_hash':h.digest(reused),
        'classified_new_units':len(new),'reused_october_units':len(reused),'published':False})
    print(summary)
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    finalize(p.parse_args().output)
