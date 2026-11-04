"""Publish/serve immutable grouped Gold snapshots. No Telegram, LLM or process calls."""
import argparse
import base64
import copy
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
import threading

from . import worldview_harness as h
from .gold_story_judge import read_jsonl
from .oil_major_archive import coverage_gaps, STEP
from .storage import parse_utc, utc_iso
from .sync import parse_datetime
from .worldview_archive import LEVELS, jsonbytes, sha
from .worldview_v2_archive import public_utc

VIEW = 'worldview_v2.2'
VERSION = 'gold-grouped-worldview-export-v2.2'
FILES = ('metadata.json','decisions.jsonl','upstream_pending.jsonl','opening.json','events.json')


def snapshot_id(hashes):
    return sha(jsonbytes({name:hashes[name] for name in sorted(hashes)}))


def validate(metadata, rows, upstream, opening, events):
    if (metadata.get('version'),metadata.get('view'),metadata.get('instrument'),metadata.get('channel')) != (VERSION,VIEW,'GC1!','marketfeed'):
        raise ValueError('Invalid grouped Gold snapshot identity')
    first,last=parse_utc(metadata['start_utc']),parse_utc(metadata['end_exclusive_utc'])-STEP
    ids=set()
    for row in rows:
        at=parse_utc(row['publication_time']);level=row['effective_classification']
        if (not isinstance(row['id'],str) or row['id'] in ids or not first<=at<=last
                or level not in (*LEVELS,'pending') or row['strength']!=level
                or row['pending']!=(level=='pending') or row['classification']!=(None if level=='pending' else level)
                or row.get('model')!=metadata['model'] or not row.get('prompt_version') or not row.get('prompt_hash')
                or row.get('processing_status') not in ('completed','processing_failed')
                or level!='pending' and row['processing_status']!='completed'
                or not row.get('classification_available_at_utc')
                or parse_utc(row['classification_context_cutoff_utc'])<at
                or parse_utc(row['classification_available_at_utc'])<at):
            raise ValueError('Invalid grouped Gold classification/provenance')
        ids.add(row['id'])
        if (not row.get('source_ids') or len({s['id'] for s in row['source_messages']})!=len(row['source_messages'])
                or {s['id'] for s in row['source_messages']}!=set(row['source_ids'])
                or any(parse_utc(s['publication_time'])>at for s in row['source_messages'])):
            raise ValueError('Invalid grouped source chronology')
        if level=='pending' and not row.get('pending_reasons'):raise ValueError('Missing explicit pending reason')
        if metadata.get('reconciliation') and (metadata['reconciliation'].get('validation_scope')!='high_only' or level=='high'):
            if (row.get('novelty_status') not in ('validated','unvalidated')
                    or not row.get('canonical_event_id')
                    or type(row.get('refreshes_driver_state')) is not bool
                    or row['refreshes_driver_state'] and (row['novelty_status']!='validated'
                        or row.get('novelty') not in ('new','update'))
                    or row.get('novelty')=='repeat' and row['refreshes_driver_state']
                    or parse_utc(row['reconciliation_available_at_utc'])<parse_utc(row['classification_available_at_utc'])):
                raise ValueError('Invalid reconciled novelty metadata')
    if dict(Counter(r['strength'] for r in rows))!=metadata['counts'] or len(rows)!=metadata['judged_messages']:
        raise ValueError('Grouped counts mismatch')
    if len(upstream)!=metadata['upstream_pending_count'] or len({r['id'] for r in upstream})!=len(upstream):
        raise ValueError('Upstream pending mismatch')
    if any(not first<=parse_utc(r['publication_time'])<=last or not r['pending'] or r['classification'] is not None for r in upstream):
        raise ValueError('Invalid upstream pending')
    if len({g['event_id'] for g in events})!=len(events):raise ValueError('Duplicate event identity')
    byid={r['id']:r for r in rows}
    for event in events:
        if not event['high_unit_ids'] or any(i not in byid or byid[i]['strength']!='high' for i in event['high_unit_ids']):
            raise ValueError('Invalid high event membership')
    if opening['state_as_of_utc']!=metadata['worldview_source_cutoff_utc']:raise ValueError('Worldview cutoff mismatch')
    return first,last


def publish(source, output):
    source,output=source.resolve(),output.resolve()
    if source==output or source in output.parents or output in source.parents:raise ValueError('Publish outside analysis source')
    if (output/'manifest.json').exists() and h.load(output/'manifest.json').get('version')!=VERSION:
        raise ValueError('Do not overwrite another worldview view')
    rows=read_jsonl(source/'combined/judgments.jsonl');summary=h.load(source/'combined/summary.json')
    complete=h.load(source/'complete.json');inputs=h.load(source/'inputs.json')
    if (h.digest(rows)!=complete['judgments_hash'] or h.digest(summary)!=complete['summary_hash']
            or h.digest(inputs)!=complete['input_hash']
            or h.digest(read_jsonl(source/'reused_october.jsonl'))!=complete['october_hash']):
        raise ValueError('Completed grouped backfill hashes mismatch')
    from .gold_group_backfill import WEEK
    pilot=h.load(WEEK/'inputs.json')
    targets={t['source_id']:t for d in (inputs,pilot) for t in d['payload']['targets']}
    missing={r['id'] for r in rows if not r.get('classification_available_at_utc')}
    availability={}
    if missing:
        for base in (source,WEEK):
            for phase in ('main','review'):
                for path in (base/'run/batches').glob('*/'+phase+'.json'):
                    outcome=h.load(path)
                    for ident in set(outcome['task']['source_ids'].values()) & missing:
                        availability[ident]=outcome
    when=h.now()
    for row in rows:
        if row['id'] in missing:
            outcome=availability[row['id']]
            row.update(classification_available_at_utc=outcome['validation_available_at_utc'],
                       model_response_available_at_utc=outcome['available_at_utc'],
                       availability_enriched_from_cached_outcome=True)
        row['unit_id']=row['id'];level=row['effective_classification']
        row['model_strength']=row['strength'];row['materiality_strength']=row.get('materiality_strength',row['strength'])
        row.update(strength=level,classification=None if level=='pending' else level,
            classification_status='pending' if level=='pending' else 'completed',pending=level=='pending',
            channel='marketfeed',channel_id=-1001263412188,published=True,published_at_utc=when,actionable=None)
        row['pending_reasons']=[]
        if level=='pending':
            if row['processing_status']=='processing_failed':row['pending_reasons'].append('processing_failed')
            if row.get('freshness_pending'):row['pending_reasons'].append('freshness_unresolved')
            if not row['pending_reasons']:row['pending_reasons'].append('semantic_or_novelty_uncertainty')
        row.setdefault('impact_kind','uncertain');row.setdefault('direction','unclear');row.setdefault('relation','uncertain')
        row.setdefault('topic','unknown');row.setdefault('reason',row.get('processing_error') or 'Pending')
        t=targets[row['id']];packet=t.get('event_packet')
        members=packet['members'] if packet else [{'id':row['id'],'at':row['publication_time'],'text':row['text']}]
        row['judgment_unit']='event_group' if packet else 'headline'
        row['source_ids']=[m['id'] for m in members]
        row['source_messages']=[{'id':m['id'],'publication_time':m['at'],'text':m['text'],
                                 'permalink':'https://t.me/marketfeed/'+m['id'].split(':')[-1]} for m in members]
        row['source_headline_id']=None if packet else members[0]['id']
        row['permalink']=None if packet else row['source_messages'][0]['permalink']
        row['metadata_pending_fields']=['evidence_role'] if row.get('evidence_role_status')=='pending_validation' else []
        if row['metadata_pending_fields']:
            row['model_evidence_role']=row.get('evidence_role');row['evidence_role']=None
        if 'reviewed_direction' in row and row['reviewed_direction']!=row['direction']:
            row['model_direction']=row['direction'];row['direction']=row['reviewed_direction']
            row['metadata_pending_fields'].append('direction')
    upstream=read_jsonl(source/'combined/upstream_pending.jsonl')
    for row in upstream:
        row.update(classification=None,classification_status='pending',pending=True,pending_reasons=['selection_or_dedup_uncertainty'])
    opening=copy.deepcopy(inputs['data']['worldview'])
    events=read_jsonl(source/'combined/high_events.jsonl')
    metadata={'version':VERSION,'view':VIEW,'instrument':'GC1!','channel':'marketfeed','channel_id':-1001263412188,
        'start_utc':summary['start_utc'],'end_exclusive_utc':summary['end_exclusive_utc'],
        'latest_cached_headline_utc':summary['latest_cached_headline_utc'],'counts':summary['counts'],
        'judged_messages':len(rows),'upstream_pending_count':len(upstream),'model':summary['model'],
        'pipeline_version':h.load(source/'manifest.json')['protocol_version'],
        'worldview_source_cutoff_utc':opening['state_as_of_utc'],'worldview_application':'retrospective_fixed',
        'strict_historical_isolation':False,'published_at_utc':when,'quality':{
            'classification_results_provisional':True,'high_units_with_review_flags':summary['high_units_with_review_flags'],
            'selection_dedup_reused':True,'grouping':'Explicit reviewed episodes plus bounded source-format candidate packets; not global canonical events'},
        'source_completion_hash':h.digest(complete),'timezone':'UTC'}
    for value in (metadata,rows,upstream,opening,events):public_utc(value)
    validate(metadata,rows,upstream,opening,events)
    content={'metadata.json':jsonbytes(metadata),'opening.json':jsonbytes(opening),'events.json':jsonbytes(events),
             'decisions.jsonl':''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows).encode(),
             'upstream_pending.jsonl':''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in upstream).encode()}
    hashes={n:sha(b) for n,b in content.items()};snapshot=snapshot_id(hashes);folder=output/snapshot
    folder.mkdir(parents=True,exist_ok=True)
    for name,data in content.items():
        path=folder/name
        if path.exists() and path.read_bytes()!=data:raise ValueError('Immutable snapshot collision')
        if not path.exists():path.write_bytes(data)
    manifest={'version':VERSION,'snapshot_id':snapshot,'files':hashes}
    temporary=output/'manifest.json.tmp';temporary.write_bytes(jsonbytes(manifest));temporary.replace(output/'manifest.json')
    return {'view':VIEW,'snapshot_id':snapshot,'counts':metadata['counts'],'upstream_pending':len(upstream),'output':str(output)}


class WorldviewV22Archive:
    view = VIEW
    version = VERSION
    validate_snapshot = staticmethod(validate)

    def __init__(self,root):
        self.root=Path(root);self.lock=threading.RLock();self.signature=None;self.snapshot=None

    def load(self):
        with self.lock:
            try:manifest_bytes=(self.root/'manifest.json').read_bytes()
            except FileNotFoundError:raise ValueError(f'{self.view} snapshot unavailable; no fetching or inference performed') from None
            signature=sha(manifest_bytes)
            if signature==self.signature:return self.snapshot
            manifest=json.loads(manifest_bytes);sid=manifest['snapshot_id']
            if manifest.get('version')!=self.version or not isinstance(sid,str) or len(sid)!=64 or any(c not in '0123456789abcdef' for c in sid):
                raise ValueError('Invalid grouped snapshot manifest')
            content={n:(self.root/sid/n).read_bytes() for n in FILES};hashes={n:sha(b) for n,b in content.items()}
            if hashes!=manifest['files'] or snapshot_id(hashes)!=sid:raise ValueError('Grouped snapshot integrity mismatch')
            meta,opening,events=[json.loads(content[n]) for n in ('metadata.json','opening.json','events.json')]
            rows=[json.loads(s) for s in content['decisions.jsonl'].splitlines() if s.strip()]
            upstream=[json.loads(s) for s in content['upstream_pending.jsonl'].splitlines() if s.strip()]
            first,last=self.validate_snapshot(meta,rows,upstream,opening,events)
            self.signature=signature;self.snapshot=(meta,rows,upstream,opening,events,sid,first,last)
            return self.snapshot

    def query(self,*,start=None,end=None,days=5,classification='high',limit=100,cursor=None,format='structured'):
        if classification not in LEVELS:raise ValueError('classification must be high, medium, or low')
        if type(limit) is not int or not 1<=limit<=500:raise ValueError('worldview_limit must be an integer between 1 and 500')
        if days is not None and (type(days) is not int or not 1<=days<=3650):raise ValueError('Invalid days')
        if format not in ('text','structured'):raise ValueError('format must be text or structured')
        meta,rows,upstream,opening,events,sid,first,last=self.load()
        right=parse_datetime(end) if end is not None else last
        left=parse_datetime(start) if start is not None else right+STEP-timedelta(days=days or 5)
        if left>right:raise ValueError('start must not be later than end')
        fp=sha(jsonbytes({'view':self.view,'snapshot':sid,'start':utc_iso(left),'end':utc_iso(right),
                         'classification':classification,'limit':limit,'format':format}));offset=0
        if cursor:
            try:
                token=json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if set(token)!={'query','offset'} or token['query']!=fp or type(token['offset']) is not int or token['offset']<0:raise ValueError()
                offset=token['offset']
            except Exception:raise ValueError('Invalid/stale worldview_cursor; keep query/view unchanged') from None
        selected=sorted([r for r in rows if left<=parse_utc(r['publication_time'])<=right],key=lambda r:(r['publication_time'],r['id']),reverse=True)
        accepted=[r for r in selected if r['strength'] in LEVELS[classification]]
        pending=[copy.deepcopy(r) for r in selected if r['pending']]
        up=[copy.deepcopy(r) for r in upstream if left<=parse_utc(r['publication_time'])<=right]
        if offset>len(accepted):raise ValueError('Invalid cursor offset')
        stop=offset+limit;next_cursor=base64.urlsafe_b64encode(jsonbytes({'query':fp,'offset':stop})).decode() if stop<len(accepted) else None
        page=copy.deepcopy(accepted[offset:stop])
        for r in page:r.update(ts=r['publication_time'],cache_hit=True)
        if format=='text':page=[f"[{r['ts']}] {r['classification'].upper()} {r['judgment_unit']} / {r['direction']}: {r['text']} | {r['reason']} unit_id={r['id']} novelty={r.get('novelty','uncertain')} novelty_status={r.get('novelty_status','unvalidated')} refreshes_driver_state={r.get('refreshes_driver_state',False)} canonical_event_id={r.get('canonical_event_id',r['id'])}" for r in page]
        accepted_ids={r['id'] for r in accepted};event_groups=[];byid={r['id']:r for r in selected}
        for event in events:
            matched=[i for i in event['high_unit_ids'] if i in accepted_ids]
            if not matched:continue
            group=copy.deepcopy(event);group['high_unit_ids']=matched
            group['source_ids']=list(dict.fromkeys(i for unit in matched for i in byid[unit]['source_ids']))
            group['earliest_source_time_utc']=utc_iso(min(parse_utc(s['publication_time']) for unit in matched for s in byid[unit]['source_messages']))
            group['latest_context_cutoff_utc']=utc_iso(max(parse_utc(byid[unit]['publication_time']) for unit in matched))
            group['source_review_flags']=list(dict.fromkeys(flag for unit in matched for flag in byid[unit].get('source_review_flags',[])))
            group['impact_kinds']=list(dict.fromkeys(byid[unit]['impact_kind'] for unit in matched))
            group['repeat_unit_ids']=[i for i in matched if byid[i].get('novelty')=='repeat']
            group['state_refresh_eligible_unit_ids']=[i for i in matched if byid[i].get('refreshes_driver_state') is True]
            group['scope']='In-period high unit IDs only; source members can precede start as own event context. Not independent shock votes.'
            event_groups.append(group)
        gaps=coverage_gaps(left,right,[(first,last)])
        return {'instrument':'GC1!','channel':'marketfeed','channel_id':-1001263412188,'view':self.view,'timezone':'UTC',
            'start':utc_iso(left),'end':utc_iso(right),'classification':classification,
            'included_classifications':[s for s in ('high','medium','low') if s in LEVELS[classification]],
            'format':format,'count':len(page),'total_count':len(accepted),'messages':page,
            'has_more':next_cursor is not None,'next_cursor':next_cursor,'truncated':bool(next_cursor or pending or up or gaps),
            'review_pending':pending,'upstream_review_pending':up,
            'metadata_review_pending':[copy.deepcopy(r) for r in selected if r['metadata_pending_fields']],
            'metadata_pending_summary':{'total':sum(bool(r['metadata_pending_fields']) for r in selected),
                'evidence_role':sum('evidence_role' in r['metadata_pending_fields'] for r in selected),
                'direction':sum('direction' in r['metadata_pending_fields'] for r in selected)},
            'judgment_pending_summary':{'total':len(pending),'processing_failed':sum(r['processing_status']=='processing_failed' for r in pending),
                'freshness_unresolved':sum('freshness_unresolved' in r['pending_reasons'] for r in pending)},
            'upstream_pending_summary':{'total':len(up),'not_judged':len(up)},'event_groups':event_groups,
            'novelty_review_pending':[{k:r.get(k) for k in ('id','publication_time','canonical_event_id',
                'novelty','novelty_status','baseline_status','novelty_review_status','novelty_review_reason',
                'novelty_detail','novelty_limits','refreshes_driver_state')} for r in accepted if r.get('novelty_status','unvalidated')=='unvalidated'],
            'novelty_summary':{'scope':'All materiality-threshold-matching units in period, across pages; separate from classification pending.',
                'validated':sum(r.get('novelty_status')=='validated' for r in accepted),
                'unvalidated':sum(r.get('novelty_status','unvalidated')=='unvalidated' for r in accepted),
                'repeats':sum(r.get('novelty')=='repeat' for r in accepted),
                'reaffirmations':sum(r.get('novelty_detail')=='reaffirmation' for r in accepted),
                'same_event_repeats':sum(r.get('novelty')=='repeat' and r.get('novelty_detail')!='reaffirmation' for r in accepted),
                'observations':sum(r.get('novelty_detail')=='observation' for r in accepted),
                'detail_counts':dict(Counter(r.get('novelty_detail','prior_review' if r.get('novelty_review_status')=='reviewed' else 'not_reviewed') for r in accepted)),
                'state_refresh_eligible':sum(r.get('refreshes_driver_state') is True for r in accepted)},
            'worldview_summary':{'snapshot_id':sid,'view_version':self.version,'pipeline_version':meta['pipeline_version'],
                'classification_counts':dict(Counter(r['strength'] for r in selected)),'judged_in_period':len(selected),
                'novelty_validation_complete':all(r.get('novelty_status')=='validated' for r in accepted),
                'available_from':utc_iso(first),'available_through':utc_iso(last),'coverage_complete':not gaps,'coverage_gaps':gaps,
                'complete':not (gaps or pending or up),'published_at_utc':meta['published_at_utc'],
                'worldview_source_cutoff_utc':meta['worldview_source_cutoff_utc'],'worldview_application':'retrospective_fixed',
                'driver_hypotheses':[{k:t[k] for k in ('id','name','hypothesis') if k in t} for t in opening['topics']],
                'strict_historical_isolation':False,'model':meta['model'],'quality':copy.deepcopy(meta['quality']),
                'reconciliation':copy.deepcopy(meta.get('reconciliation') or meta.get('novelty_reconciliation')),
                'reconciliation_history':copy.deepcopy(meta.get('reconciliation_history',[])),
                'new_api_calls':0,'new_api_cost_usd':0,'ordering':'publication_time_desc',
                'interpretation':'Units are groups or headlines, filtered at publication/packet-complete time. Earliest member is not full-packet availability. Materiality, direction, novelty and metadata pending are separate. High repeats remain visible as evidence, not independent shocks. refreshes_driver_state=false forbids a new pressure-clock refresh; true is novelty eligibility only, not trading permission. Reconciliation availability is separate from original classification availability.'},
            'sync':{'fetched':0,'ranges':[],'mode':self.view+'_snapshot_only','requested_range_covered':not gaps}}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--source',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();print(publish(a.source,a.output))
