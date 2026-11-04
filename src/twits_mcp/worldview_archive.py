"""Publish/read cached worldview judgments. No Telegram, inference or DB access."""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import threading
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .oil_major_archive import STEP, coverage_gaps
from .storage import parse_utc, utc_iso
from .sync import parse_datetime

LEVELS={'high':{'high'},'medium':{'high','medium'},'low':{'high','medium','low'}}
FILES=('metadata.json','decisions.jsonl','opening.json','upstream_pending.jsonl','groups.json')
VERSION='nq-worldview-export-v1'
OIL_VERSION='oil-worldview-export-v1'
MX_VERSION='mx-worldview-export-v1'
SI_VERSION='si-worldview-export-v1'
BTC_VERSION='btc-worldview-export-v1'
GOLD_VERSION='gold-worldview-export-v1'
MULTI_VERSIONS=(MX_VERSION,SI_VERSION)
SOURCED_VERSIONS=(*MULTI_VERSIONS,BTC_VERSION,GOLD_VERSION)
IDENTITIES={VERSION:'NQ1!',OIL_VERSION:'BRN1!',MX_VERSION:'MX1!',SI_VERSION:'USDRUB',BTC_VERSION:'BTCUSD',GOLD_VERSION:'GC1!'}
MX_SOURCES={'marketfeed':-1001263412188,'markettwits':-1001203560567}
BTC_SOURCES={'marketfeed':-1001263412188}


def sha(data):return hashlib.sha256(data).hexdigest()
def load(path):return json.loads(path.read_text(encoding='utf8'))
def jsonbytes(value):return (json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode('utf8')


def validate(metadata,rows,opening,upstream,groups):
    multi=metadata.get('version') in MULTI_VERSIONS
    sourced=metadata.get('version') in SOURCED_VERSIONS
    sources=MX_SOURCES if multi else BTC_SOURCES
    if (metadata.get('version') not in IDENTITIES or
            (metadata.get('instrument'),metadata.get('channel'),metadata.get('channel_id'))!=
            (IDENTITIES[metadata['version']],'all' if multi else 'marketfeed',None if multi else -1001263412188)
            or sourced and metadata.get('source_channels')!=sources):
        raise ValueError('Unexpected worldview dataset identity')
    sources=MX_SOURCES if multi else {'marketfeed':-1001263412188}
    def valid_identity(row):
        ident=row.get('id')
        return isinstance(ident,str) and any(
            ident.startswith(str(channel_id)+':') and ident.split(':')[-1].isdigit()
            and (not sourced or row.get('channel')==channel and row.get('channel_id')==channel_id)
            for channel,channel_id in sources.items())
    if sourced:
        coverage=metadata.get('source_coverage',{})
        if set(coverage)!=set(sources):raise ValueError('Missing worldview source coverage')
        for source in coverage.values():
            for interval in source['ranges']:
                if parse_utc(interval['start'])>parse_utc(interval['end']):raise ValueError('Invalid worldview source coverage')
    first,last=parse_utc(metadata['start_utc']),parse_utc(metadata['end_exclusive_utc'])-STEP
    retrospective = (metadata.get('worldview_application')=='retrospective_fixed'
                     and metadata.get('strict_historical_isolation') is False)
    if (first>last or parse_utc(opening['state_as_of_utc'])>first and not retrospective
            or parse_utc(metadata['worldview_source_cutoff_utc'])!=parse_utc(opening['state_as_of_utc'])
            or metadata['worldview_construction_model']!=opening['construction_model']):
        raise ValueError('Invalid worldview coverage or opening cutoff')
    ids=set();counts=Counter()
    for row in rows:
        ident=row.get('id');level=row.get('strength');at=parse_utc(row['publication_time'])
        if (not valid_identity(row) or ident in ids
                or level not in (*LEVELS,'pending') or not first<=at<=last
                or row.get('impact_kind') not in ('fundamental','market_reaction','context','uncertain')
                or row.get('direction') not in ('positive','negative','mixed','unclear')
                or row.get('relation') not in ('supports','challenges','mixed','unchanged','uncertain')
                or not isinstance(row.get('text'),str)
                or row.get('processing_status') not in ('completed','processing_failed')
                or level!='pending' and row['processing_status']!='completed'
                or row.get('model')!=metadata['model'] or not row.get('prompt_version') or not row.get('prompt_hash')):
            raise ValueError('Invalid worldview row identity/classification/provenance')
        if (parse_utc(row['classification_context_cutoff_utc'])<at
                or parse_utc(row['classification_available_at_utc'])<at
                or parse_utc(row['worldview_as_of_utc'])!=parse_utc(opening['state_as_of_utc'])):
            raise ValueError('Invalid worldview row time/provenance')
        ids.add(ident);counts[level]+=1
    if dict(counts)!=metadata['counts'] or len(rows)!=metadata['judged_messages']:
        raise ValueError('Worldview counts do not match publication')
    if len(upstream)!=metadata['upstream_pending_count'] or len({r['id'] for r in upstream})!=len(upstream):
        raise ValueError('Invalid upstream pending counts')
    for row in upstream:
        if not first<=parse_utc(row['publication_time'])<=last or not valid_identity(row):
            raise ValueError('Invalid upstream pending identity/time')
    byid={r['id']:r for r in rows};assigned=set();keys=set()
    for group in groups:
        if group['group_id'] in keys:raise ValueError('Duplicate worldview group')
        keys.add(group['group_id'])
        members=group['headline_ids']
        if not members:raise ValueError('Empty worldview group')
        for ident in members:
            if ident in assigned or ident not in byid or byid[ident]['strength']!='high' or byid[ident]['impact_kind']!=group['impact_kind']:
                raise ValueError('Invalid worldview group membership')
            assigned.add(ident)
        if parse_utc(group['first_retained_high_publication_utc'])!=min(parse_utc(byid[i]['publication_time']) for i in members):
            raise ValueError('Invalid worldview group first publication')
    if groups and assigned!={r['id'] for r in rows if r['strength']=='high'}:
        raise ValueError('Worldview groups do not cover high judgments')
    return first,last


def publish(source:Path,output:Path):
    source=source.resolve();output=output.resolve()
    if output==source or source in output.parents:
        raise ValueError('Publish to a separate directory, outside the analysis source')
    recipe=load(source/'worldview/recipe.json');inputs=load(source/'source_inputs.json');summary=load(source/'summary.json')
    encoded=(source/'worldview/decisions.jsonl').read_bytes()
    rows=[json.loads(s) for s in encoded.splitlines() if s.strip()]
    opening=inputs['opening']
    upstream_bytes=(source/'worldview/upstream_pending.jsonl').read_bytes()
    upstream=[json.loads(s) for s in upstream_bytes.splitlines() if s.strip()]
    groups_path=source/'grouped_events.json'
    groups=[{k:v for k,v in g.items() if k!='members'} for g in load(groups_path)['groups']] if groups_path.exists() else []
    metadata={'version':VERSION,'instrument':'NQ1!','channel':'marketfeed','channel_id':-1001263412188,
        'start_utc':inputs['start_utc'],'end_exclusive_utc':inputs['end_exclusive_utc'],
        'counts':dict(Counter(r['strength'] for r in rows)),'judged_messages':len(rows),
        'upstream_pending_count':len(upstream),'model':summary['model'],'provider':summary['provider'],
        'batch_size':summary['batch_size'],'pipeline_version':summary['version'],
        'source_recipe_hash':sha(jsonbytes(recipe)),'source_decisions_sha256':sha(encoded),
        'worldview_construction_model':opening['construction_model'],
        'worldview_source_cutoff_utc':opening['state_as_of_utc'],
        'worldview_classification_available_at_utc':opening['classification_available_at_utc'],
        'selection_counts':summary['selection_counts'],
        'worldview_application':inputs.get('worldview_application','reconstructed_opening'),
        'review_policy':'Published reviewed decisions with original judgments/review metadata retained. Late validation did not replay downstream rolling context.',
        'strict_historical_isolation':False}
    validate(metadata,rows,opening,upstream,groups)
    content={'metadata.json':jsonbytes(metadata),'decisions.jsonl':encoded,
        'opening.json':jsonbytes(opening),'upstream_pending.jsonl':upstream_bytes,'groups.json':jsonbytes(groups)}
    hashes={name:sha(data) for name,data in content.items()}
    manifest={'version':VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))}
    output.mkdir(parents=True,exist_ok=True)
    # Manifest last: readers reject mixed generations instead of serving partial data.
    for name,data in {**content,'manifest.json':jsonbytes(manifest)}.items():
        temp=output/(name+'.tmp');temp.write_bytes(data);temp.replace(output/name)
    return manifest


class WorldviewArchive:
    def __init__(self,root,expected_instrument='NQ1!'):
        self.root=Path(root);self.lock=threading.Lock();self.signature=self.snapshot=None
        self.expected_instrument=expected_instrument

    def _signature(self):
        try:return tuple((p.stat().st_mtime_ns,p.stat().st_size) for p in (self.root/n for n in (*FILES,'manifest.json')))
        except FileNotFoundError:
            raise ValueError('Published worldview dataset is unavailable. No Telegram or LLM calls were made.') from None

    def load(self):
        with self.lock:
            signature=self._signature()
            if signature==self.signature:return self.snapshot
            try:
                manifest=load(self.root/'manifest.json');content={n:(self.root/n).read_bytes() for n in FILES}
                hashes={n:sha(data) for n,data in content.items()}
                if (manifest.get('version') not in IDENTITIES or manifest.get('files')!=hashes
                        or manifest.get('snapshot_id')!=sha(jsonbytes(hashes))):
                    raise ValueError('Worldview publication hash mismatch; retry after finalization')
                metadata=json.loads(content['metadata.json']);opening=json.loads(content['opening.json'])
                if metadata.get('version')!=manifest['version'] or metadata.get('instrument')!=self.expected_instrument:
                    raise ValueError('Unexpected worldview dataset identity for requested instrument')
                rows=[json.loads(s) for s in content['decisions.jsonl'].splitlines() if s.strip()]
                upstream=[json.loads(s) for s in content['upstream_pending.jsonl'].splitlines() if s.strip()]
                groups=json.loads(content['groups.json']);first,last=validate(metadata,rows,opening,upstream,groups)
                if self._signature()!=signature:raise ValueError('Worldview publication changed while reading; retry')
            except (KeyError,TypeError,json.JSONDecodeError) as exc:
                raise ValueError('Invalid/incomplete worldview publication') from exc
            self.snapshot=(metadata,rows,opening,upstream,groups,manifest['snapshot_id'],first,last)
            self.signature=signature
            return self.snapshot

    def query(self,*,start=None,end=None,days=5,classification='high',limit=100,cursor=None,format='structured',source_channel=None):
        classification=classification.lower() if isinstance(classification,str) else None
        if classification not in LEVELS:raise ValueError('classification must be high, medium, or low')
        if type(limit) is not int or not 1<=limit<=500:raise ValueError('worldview_limit must be an integer between 1 and 500')
        if days is not None and (type(days) is not int or not 1<=days<=3650):raise ValueError('days must be an integer between 1 and 3650')
        if format not in ('text','structured'):raise ValueError('format must be text or structured')
        metadata,rows,opening,upstream,groups,version,first,last=self.load()
        sources=metadata.get('source_channels',{'marketfeed':-1001263412188})
        if source_channel is not None and source_channel not in sources:raise ValueError('Unknown worldview source channel')
        requested_sources={source_channel:sources[source_channel]} if source_channel else sources
        def matches_source(row):
            return source_channel is None or row['id'].startswith(str(sources[source_channel])+':')
        right=parse_datetime(end) if end is not None else last
        left=parse_datetime(start) if start is not None else right+STEP-timedelta(days=days or 5)
        if left>right:raise ValueError('start must not be later than end')
        query={'snapshot':version,'start':utc_iso(left),'end':utc_iso(right),
               'classification':classification,'limit':limit,'format':format}
        if metadata['version'] in SOURCED_VERSIONS:query['source_channel']=source_channel
        fingerprint=sha(jsonbytes(query));offset=0
        if cursor:
            try:
                token=json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if set(token)!={'query','offset'} or token['query']!=fingerprint or type(token['offset']) is not int or token['offset']<0:raise ValueError()
                offset=token['offset']
            except Exception:
                raise ValueError('Invalid/stale worldview_cursor; keep the same query or restart pagination') from None
        selected=sorted([r for r in rows if matches_source(r) and left<=parse_utc(r['publication_time'])<=right],
                        key=lambda r:(parse_utc(r['publication_time']),int(r['id'].split(':')[-1])),reverse=True)
        accepted=[r for r in selected if r['strength'] in LEVELS[classification]]
        pending=[r for r in selected if r['strength']=='pending']
        upstream_pending=[r for r in upstream if matches_source(r) and left<=parse_utc(r['publication_time'])<=right]
        dedup_pending=[r for r in selected if r.get('dedup_review_required')]
        judged_ids={r['id'] for r in rows}
        if offset>len(accepted):raise ValueError('Invalid worldview_cursor offset')
        next_offset=offset+limit
        next_cursor=base64.urlsafe_b64encode(jsonbytes({'query':fingerprint,'offset':next_offset})).decode() if next_offset<len(accepted) else None
        group_map={ident:g for g in groups for ident in g['headline_ids']}
        snapshot_rows={r['id']:r for r in rows}

        def public(row):
            result=copy.deepcopy(row)
            def normalize(obj):
                if isinstance(obj,dict):
                    for key,value in obj.items():
                        if value and isinstance(value,str) and (key in ('ts','publication_time','classification_available_at','classification_context_cutoff') or key.endswith(('_at_utc','_cutoff_utc','_time_utc','_as_of_utc'))):
                            obj[key]=utc_iso(parse_utc(value))
                        elif isinstance(value,(dict,list)):normalize(value)
                elif isinstance(obj,list):
                    for item in obj:normalize(item)
            normalize(result)
            result.update(ts=utc_iso(parse_utc(row['publication_time'])),classification=None if row['strength']=='pending' else row['strength'],
                classification_status='pending' if row['strength']=='pending' else 'completed',
                pending=row['strength']=='pending',cache_hit=True,actionable=None)
            if row['id'] in group_map:
                g=group_map[row['id']]
                result['event_group']={k:copy.deepcopy(g[k]) for k in ('group_id','title','impact_kind',
                    'first_retained_high_publication_utc','headline_count','identity_status','worldview_interpretation')}
                result['event_group']['first_retained_high_publication_utc']=utc_iso(parse_utc(g['first_retained_high_publication_utc']))
                result['event_group'].update(
                    headline_count_in_requested_period=sum(left<=parse_utc(snapshot_rows[i]['publication_time'])<=right for i in g['headline_ids']),
                    grouping_context_cutoff_utc=utc_iso(max(parse_utc(snapshot_rows[i]['publication_time']) for i in g['headline_ids'])),
                    retrospective=True,grouping_availability_status='Retrospective grouping time unknown; not the headline classification time.',
                    scope='Title/interpretation/headline_count describe the full published group and can include later posts. Use headline_count_in_requested_period for this window.')
            return result

        messages=[public(r) for r in accepted[offset:offset+limit]]
        if format=='text':
            messages=[f"[{r['ts']}] {r['classification'].upper()} {r['impact_kind']} / {r['direction']} / {r['relation']} {r['topic']}: {r['text']} | {r['reason']} id={r['id']} {r['permalink']}" for r in messages]
        gaps=coverage_gaps(left,right,[(first,last)])
        source_gaps={}
        for channel in requested_sources:
            if channel in metadata.get('source_coverage',{}):
                intervals=[(max(first,parse_utc(r['start'])),min(last,parse_utc(r['end'])))
                           for r in metadata['source_coverage'][channel]['ranges']]
                source_gaps[channel]=coverage_gaps(left,right,[(a,b) for a,b in intervals if a<=b])
        covered=not gaps and not any(source_gaps.values())
        complete=covered and not pending and not upstream_pending and not dedup_pending
        return {'instrument':metadata['instrument'],'channel':source_channel or metadata['channel'],
            'channel_id':sources[source_channel] if source_channel else metadata['channel_id'],
            'source_channels':requested_sources,'timezone':'UTC',
            'view':'worldview','classification':classification,'included_classifications':sorted(LEVELS[classification],key=lambda s:('high','medium','low').index(s)),
            'start':utc_iso(left),'end':utc_iso(right),'days':days if start is None else None,'format':format,
            'min_relevance':None,'relevance_basis':'Cached worldview selection; old keyword/hashtag relevance is not reapplied.',
            'count':len(messages),'total_count':len(accepted),'messages':messages,
            'has_more':next_cursor is not None,'next_cursor':next_cursor,'truncated':bool(next_cursor) or not complete,
            'review_pending':[public(r) for r in pending],
            'judgment_pending_summary':{'total':len(pending),
                'processing_failed':sum(r['processing_status']=='processing_failed' for r in pending),
                'semantic_uncertainty':sum(r['processing_status']=='completed' for r in pending)},
            'upstream_pending_summary':{'total':len(upstream_pending),
                'not_judged':sum(r['id'] not in judged_ids for r in upstream_pending),
                'also_judged_as_earlier_representative':sum(r['id'] in judged_ids for r in upstream_pending),
                'relevance_uncertain':sum(bool(r.get('selection')) for r in upstream_pending),
                'processing_failed':sum(not r.get('selection') for r in upstream_pending)},
            'worldview_summary':{'snapshot_id':version,'coverage_complete':covered,'coverage_gaps':gaps,
                'source_coverage_gaps':source_gaps,'complete':complete,
                'available_from':utc_iso(first),'available_through':utc_iso(last),
                'judged_in_period':len(selected),'classification_counts':dict(Counter(r['strength'] for r in selected)),
                'returned_classification_counts':dict(Counter(r['strength'] for r in accepted)),
                'impact_kind_counts':dict(Counter(r['impact_kind'] for r in accepted)),
                'dedup_pending_retained':len(dedup_pending),'model':metadata['model'],'provider':metadata['provider'],
                'pipeline_version':metadata['pipeline_version'],'worldview_construction_model':metadata['worldview_construction_model'],
                'worldview_source_cutoff_utc':utc_iso(parse_utc(opening['state_as_of_utc'])),
                'worldview_application':metadata.get('worldview_application','reconstructed_opening'),
                'worldview_classification_available_at_utc':utc_iso(parse_utc(opening['classification_available_at_utc'])),
                'driver_hypotheses':[{k:t[k] for k in ('id','name','hypothesis','prominence','sensitivity')} for t in opening['topics']],
                'strict_historical_isolation':False,'new_api_calls':0,'new_api_cost_usd':0,
                'review_policy':metadata['review_policy'],
                'quality':copy.deepcopy(metadata.get('quality',{})),
                'direction_convention':copy.deepcopy(metadata.get('direction_convention')),
                'target_exposure':metadata.get('target_exposure'),
                'ordering':'publication_time_desc','default_end_is_classified_cutoff':end is None,
                'interpretation':'Importance, direction and hypothesis relation are separate. Fundamental and reaction headlines can describe the same event. Retrospective availability/batch context is not historical real-time availability.'},
            'sync':{'fetched':0,'ranges':[],'mode':'worldview_snapshot_only','requested_range_covered':covered}}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--source',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(publish(args.source,args.output),indent=2))
