"""Publish the sealed MX parent-plus-keyword-delta layout, without inference."""
import argparse
from collections import Counter
from datetime import timedelta
import json
import os
from pathlib import Path
import re

from llm_backend.files import save
from worldview_create import background_publication as store
from worldview_create import evidence_selection as selection
from worldview_create.background import instant, utc
from worldview_create.background_job_universal_v14 import verify
from worldview_judge.unattended_state_v2 import run_lock
from . import workflow_settings as settings

JOURNAL = Path('_journal/BACKGROUND_PUBLICATION_CHANGELOG.jsonl')


def reference(path, project):
    return dict(path=path.relative_to(project).as_posix(),sha256=selection.sha(path))


def results(folder):
    summary = settings.read(folder/'summary.json')
    for name,h in summary['files'].items():
        if Path(name).name != name or selection.sha(folder/name)!=h:
            raise ValueError('Sealed child result changed')
    if summary['pending'] or selection.rows(folder/'pending.jsonl'):
        raise ValueError('Pending MX sources cannot be published')
    rows = selection.rows(folder/'decisions.jsonl')
    _,manifest,inputs,config = selection.verified(folder/'selection')
    originals = {r['source_id']:r for r in inputs['sources']}
    if (len(rows)!=len(originals) or {r['source_id'] for r in rows}!=set(originals)
            or dict(Counter(r['decision'] for r in rows))!=summary['counts']):
        raise ValueError('Child source coverage/count mismatch')
    for r in rows:
        if any(r[k]!=originals[r['source_id']][k] for k in ('text','source_text_sha256','publication_time','permalink')):
            raise ValueError('Original MX source changed')
    if (config.backend,config.model,config.reasoning_effort)!=('zcode_cli','GLM-5.3','low'):
        raise ValueError('Unexpected MX model binding')
    return rows,manifest['scope']['prompt_sha256']


def validate(base, *, project=store.PROJECT):
    base,project=Path(base).resolve(),Path(project).resolve()
    if not base.is_relative_to(project):raise ValueError('Source outside project')
    completion=settings.read(base/'completion.json');plan=settings.read(base/'plan.json')
    if (completion['status']!='completed' or completion['pending'] or
            plan['candidate_version']!='mx-direct-response-candidates-v4-expanded-aliases'):
        raise ValueError('Complete MX v4 candidate delta required')
    parent=project/'research/background_selection/mx/full_v3_20230101_20261204'
    for path,key in [(parent/'completion.json','parent_completion_sha256'),(parent/'decisions.jsonl','parent_decisions_sha256'),
                     (base/'job.py','controller_sha256'),(base/'run/protocol.json','protocol_sha256')]:
        if selection.sha(path)!=plan[key]:raise ValueError('MX parent/protocol changed')
    for root in (parent,base):
        c=settings.read(root/'completion.json')
        for name,h in c['files'].items():
            if selection.sha(settings.local_path(root,name))!=h:raise ValueError('Completed MX output changed')
    expected={};folders={};prompt_hashes=set()
    for source in ('markettwits','marketfeed'):
        folder=parent/'run/sources'/source;verify(folder)
        rows,prompt=results(folder);prompt_hashes.add(prompt);folders[source]=folder
        for r in rows:
            if r['source_id'] in expected:raise ValueError('Duplicate parent source')
            expected[r['source_id']]=r
    parent_rows=selection.rows(parent/'decisions.jsonl')
    if len(parent_rows)!=len(expected) or any(r!=expected.get(r['source_id']) for r in parent_rows):
        raise ValueError('Parent merge differs from completed child results')
    verify(base/'run');delta,prompt=results(base/'run');prompt_hashes.add(prompt)
    if prompt_hashes!={plan['prompt_sha256']}:raise ValueError('MX prompt changed between stages')
    for r in delta:
        if r['source_id'] in expected:raise ValueError('Delta rejudged prior source')
        expected[r['source_id']]=r
    rows=selection.rows(base/'decisions.jsonl')
    if (len(rows)!=len(expected) or len({r['source_id'] for r in rows})!=len(rows)
            or any(r!=expected.get(r['source_id']) for r in rows)
            or dict(Counter(r['decision'] for r in rows))!=completion['counts']):
        raise ValueError('Final MX merge differs from sealed results')
    output={}
    for instrument,source,channel_id in store.MX_SCOPES:
        selected=[r for r in rows if r['source_id'].startswith(source+':')]
        filters=settings.read(folders[source]/'processing/filter_provenance.json')
        if source=='markettwits':
            delta_filters=settings.read(base/'run/processing/filter_provenance.json')
            if any(filters[k]!=delta_filters[k] for k in ('policy_hash','build_id')):
                raise ValueError('Different source filter builds in MX stages')
        observed=None
        with (folders[source]/'processing/eligible_inventory.jsonl').open(encoding='utf-8') as stream:
            for line in stream:
                stamp=instant(json.loads(line)['publication_time'])
                observed=max(observed,stamp) if observed is not None else stamp
        observed=min(instant(completion['scope']['end_exclusive_utc']),observed+timedelta(microseconds=1))
        policy=filters['policy']
        filter_meta=dict(loader_version=filters['loader_version'],policy_hash=filters['policy_hash'],build_id=filters['build_id'],
            digest_version=policy['digest_filter'],deduplication_enabled=policy.get('deduplication_enabled',True),counts=filters['counts'])
        if source=='marketfeed':filter_meta.update(threshold_percent=policy['threshold']*100,window_minutes=policy['window_minutes'])
        summary=dict(created_at_utc=completion['completed_at_utc'],available_at_utc=completion['completed_at_utc'],scope=completion['scope'],
            pending=0,candidate_count=len(selected),counts=dict(Counter(r['decision'] for r in selected)),
            prompt='mx-background-explained-response-v3',asset_profile_version='mx-background-asset-v3-response-only',
            rendered_prompt_sha256=plan['prompt_sha256'],candidate_preparation=plan['candidate_version'],
            backend='zcode_cli',model='GLM-5.3',reasoning='low',
            lineage={'completion':reference(base/'completion.json',project),'parent_completion':reference(parent/'completion.json',project),
                     'parent_protocol':reference(folders[source]/'protocol.json',project),
                     'delta_protocol':reference(base/'run/protocol.json',project),
                     'review':reference(base/'source_review.json',project)})
        output[source]=dict(rows=selected,summary=summary,observed=utc(observed),message_filter=filter_meta,channel_id=channel_id)
    return output


def publish(base,revision,*,reason,expected_index_sha256,project=store.PROJECT):
    project=Path(project).resolve()
    if not re.fullmatch(r'v4-mx-[a-z0-9-]+',revision) or not reason.strip():raise ValueError('MX revision and reason required')
    sources=validate(base,project=project)
    index_path=project/store.INDEX;lock=index_path.parent/'.publication-lock';lock.mkdir(exist_ok=True)
    with run_lock(lock):
        index,before=store.read_index(project)
        if before!=expected_index_sha256:raise ValueError('Background publication index changed')
        descriptors={};references={}
        for source,data in sources.items():
            folder=index_path.parent/revision/source;folder.mkdir(parents=True,exist_ok=True)
            decisions=folder/'decisions.jsonl'
            encoded=''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in data['rows']).encode('utf-8')
            if decisions.exists() and decisions.read_bytes()!=encoded:raise ValueError('Immutable MX decisions differ')
            if not decisions.exists():decisions.write_bytes(encoded)
            summary={**data['summary'],'files':{'decisions.jsonl':selection.sha(decisions)}}
            summary_path=folder/'summary.json'
            if summary_path.exists() and settings.read(summary_path)!=summary:raise ValueError('Immutable MX summary differs')
            if not summary_path.exists():save(summary_path,summary)
            target=folder/'publication.json'
            descriptor=dict(schema=store.ASSET_SCHEMA,status='complete',revision=revision,instrument='MX1!',channel=source,
                channel_id=data['channel_id'],published_at_utc=settings.now(),scope=summary['scope'],
                observed_through_exclusive_utc=data['observed'],coverage_note='Frozen locally cached source inventory; no claim of complete upstream history. MarketTwits cache ends December2,2026.',
                run_id=Path(base).name,pipeline_version='mx-parent-plus-keyword-delta-v1-universal-runner-v1.4',
                summary=reference(summary_path,project),decisions=reference(decisions,project),
                message_filter=data['message_filter'],lineage=summary['lineage'])
            if target.exists():
                old=settings.read(target);descriptor['published_at_utc']=old['published_at_utc']
                if descriptor!=old:raise ValueError('Immutable MX descriptor differs')
            else:save(target,descriptor)
            ref=reference(target,project);store.read_snapshot(ref,project=project)
            references[source]=ref;descriptors[source]=descriptor
        publications=index.setdefault('asset_publications',{})
        if all(publications.get('MX1!/'+source,{}).get('v4',{}).get('snapshot')==ref
               and publications['MX1!/'+source].get('default_version')=='v4' for source,ref in references.items()):return descriptors
        for source,ref in references.items():
            prior=publications.get('MX1!/'+source,{}).get('v4',{});history=list(prior.get('historical_revisions',[]))
            if prior.get('active_revision') and prior['active_revision']!=revision:history.append(prior['active_revision'])
            publications['MX1!/'+source]=dict(instrument='MX1!',channel=source,channel_id=sources[source]['channel_id'],
                default_version='v4',v4=dict(active_revision=revision,snapshot=ref,historical_revisions=list(dict.fromkeys(history))))
        journal=project/JOURNAL;event=dict(at_utc=settings.now(),instrument='MX1!',channels=list(sources),revision=revision,
            reason=reason,prior_index_sha256=before,snapshots=references)
        journal.parent.mkdir(parents=True,exist_ok=True)
        with journal.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps({**event,'status':'prepared'})+'\n');stream.flush();os.fsync(stream.fileno())
            save(index_path,index)
            stream.write(json.dumps({**event,'status':'selected','index_sha256':store.read_index(project)[1]})+'\n');stream.flush();os.fsync(stream.fileno())
        return descriptors


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True);parser.add_argument('--revision',required=True)
    parser.add_argument('--reason',required=True);parser.add_argument('--expected-index-sha256',required=True)
    args=parser.parse_args()
    print(json.dumps(publish(args.source,args.revision,reason=args.reason,expected_index_sha256=args.expected_index_sha256),indent=2))
