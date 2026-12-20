"""Publish the sealed MX allowed-review/today continuation, preserving prior judgments."""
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
from .background_promotion_mx_v1 import reference, results, validate as validate_parent

JOURNAL = Path('_journal/BACKGROUND_PUBLICATION_CHANGELOG.jsonl')


def validate(base, *, project=store.PROJECT):
    base,project=Path(base).resolve(),Path(project).resolve()
    if not base.is_relative_to(project):raise ValueError('Source outside project')
    parent=project/'research/background_selection/mx/candidate_v4_delta_20261204_v1'
    data=validate_parent(parent,project=project)
    plan=settings.read(base/'plan.json');completion=settings.read(base/'completion.json')
    if (plan['version']!='mx-allowed-tags-delta-existing-runner-v1' or completion['status']!='completed'
            or completion['pending'] or completion['scope']!=settings.read(parent/'completion.json')['scope']):
        raise ValueError('Complete compatible MX tag-policy continuation required')
    for path,key in [(parent/'completion.json','parent_completion_sha256'),(parent/'decisions.jsonl','parent_decisions_sha256'),
                     (base/'job.py','controller_sha256'),(base/'run/protocol.json','protocol_sha256')]:
        if selection.sha(path)!=plan[key]:raise ValueError('MX continuation parent/protocol changed')
    for name,h in completion['files'].items():
        if selection.sha(settings.local_path(base,name))!=h:raise ValueError('MX continuation output changed')
    verify(base/'run');delta,prompt=results(base/'run')
    if prompt!=plan['prompt_sha256'] or any(d['summary']['rendered_prompt_sha256']!=prompt for d in data.values()):
        raise ValueError('MX continuation prompt differs')
    expected={r['source_id']:r for d in data.values() for r in d['rows']}
    for r in delta:
        if not r['source_id'].startswith('markettwits:') or r['source_id'] in expected:
            raise ValueError('MX continuation rejudged or changed source identity')
        expected[r['source_id']]=r
    rows=selection.rows(base/'decisions.jsonl')
    if (len(rows)!=len(expected) or len({r['source_id'] for r in rows})!=len(rows)
            or any(r!=expected.get(r['source_id']) for r in rows)
            or dict(Counter(r['decision'] for r in rows))!=completion['counts']):
        raise ValueError('MX continuation merge differs from completed child/parent')
    filters=settings.read(base/'run/processing/filter_provenance.json');policy=filters['policy']
    if policy.get('deduplication_enabled') is not False or any(t in policy['settings']['rules']['excluded_tags'] for t in ('обзор','today')):
        raise ValueError('Accepted no-dedup review/today policy required')
    for source,d in data.items():
        d['rows']=[r for r in rows if r['source_id'].startswith(source+':')]
        summary=d['summary']
        summary.update(created_at_utc=completion['completed_at_utc'],available_at_utc=completion['completed_at_utc'],
            candidate_count=len(d['rows']),counts=dict(Counter(r['decision'] for r in d['rows'])))
        summary['lineage']={**summary['lineage'],'prior_publication_completion':summary['lineage']['completion'],
            'completion':reference(base/'completion.json',project),'tag_delta_protocol':reference(base/'run/protocol.json',project),
            'tag_delta_review':reference(base/'source_review.json',project)}
        if source=='markettwits':
            old_filter=d['message_filter']
            d['message_filter']=dict(loader_version=filters['loader_version'],policy_hash=filters['policy_hash'],build_id=filters['build_id'],
                digest_version=policy['digest_filter'],deduplication_enabled=False,counts=filters['counts'],
                counts_scope='newly_processed_tag_delta_only',prior_filter_stages=[old_filter],
                note='Prior1698judgments preserved under their original frozen policy;79newly eligible sources judged under accepted review/today policy.')
    return data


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
                run_id=Path(base).name,pipeline_version='mx-parent-plus-keyword-and-tag-deltas-v2-universal-runner-v1.4',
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
