"""Publish cached per-asset judgments, without inference or Telegram access."""
from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from .storage import parse_utc, utc_iso
from .worldview_archive import FILES, MX_SOURCES, BTC_SOURCES, MX_VERSION, SI_VERSION, BTC_VERSION, GOLD_VERSION, jsonbytes, load, sha, validate


def read_rows(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line.strip()]


def normalize_ids(value):
    if isinstance(value,str):
        for name,ident in MX_SOURCES.items():
            if value.startswith(name+':'):return str(ident)+':'+value.split(':',1)[1]
    if isinstance(value,list):return [normalize_ids(item) for item in value]
    if isinstance(value,dict):
        return {key:item if key=='source_headline_id' else normalize_ids(item) for key,item in value.items()}
    return value


def publish(source:Path,output:Path,project_root:Path,*,instrument='MX1!'):
    version={'MX1!':MX_VERSION,'USDRUB':SI_VERSION,'BTCUSD':BTC_VERSION,'GC1!':GOLD_VERSION}[instrument]
    single_source=instrument in ('BTCUSD','GC1!')
    sources=BTC_SOURCES if single_source else MX_SOURCES
    source,output,project_root=source.resolve(),output.resolve(),project_root.resolve()
    if source==output or source in output.parents or output in source.parents:
        raise ValueError('Publish to a separate directory, outside the analysis source')
    if (output/'manifest.json').exists() and load(output/'manifest.json').get('version')!=version:
        raise ValueError('Refusing to replace a different instrument publication')
    complete=load(source/'backfill_complete.json')
    if complete.get('status')!='complete' or complete.get('instrument')!=instrument:
        raise ValueError(f'{instrument} backfill is not complete')
    for name,digest in complete['files'].items():
        path=(source/Path(name.replace('\\','/'))).resolve()
        if source not in path.parents or sha(path.read_bytes())!=digest:
            raise ValueError('Cached source snapshot hash mismatch')
    manifest=load(source/'backfill_manifest.json');summary=load(source/'combined/summary.json')
    inputs=load(source/'new_weeks/inputs.json');recipe=load(source/'new_weeks/recipe.json')
    worldview=inputs['worldview']
    document=load(project_root/Path(inputs['provenance']['worldview_file'].replace('\\','/')))
    worldview_hash=sha(json.dumps(document,sort_keys=True,ensure_ascii=False).encode())
    if (worldview.get('instrument')!=instrument or worldview.get('source_worldview_hash')!=worldview_hash
            or manifest['worldview_hash']!=worldview_hash
            or document.get('source_review',{}).get('decision')!='accept'):
        raise ValueError('Reviewed worldview identity/hash mismatch')
    pilot=project_root/Path(manifest['pilot_root'].replace('\\','/'))
    for name,digest in manifest['preserved_pilot_files'].items():
        if sha((pilot/name).read_bytes())!=digest:raise ValueError('Preserved pilot hash mismatch')
    opening=copy.deepcopy(worldview)
    opening['classification_available_at_utc']=worldview['constructed_at_utc']
    for topic in opening['topics']:topic.setdefault('sensitivity','not_calibrated')
    rows=read_rows(source/'combined/judgments.jsonl')
    upstream=read_rows(source/'combined/topic_pending.jsonl')
    outcomes={}
    for row in rows:
        row['source_headline_id']=row['id']
        row['reference_identity_status']='provisional_unverified; prior_ids are not validated event groups'
        if row['processing_status']!='processing_failed':continue
        error=row['processing_error']
        spec=next(w for w in manifest['weeks'] if
                  parse_utc(w['start_utc'])<=parse_utc(row['publication_time'])<parse_utc(w['end_exclusive_utc']))
        root=pilot if spec['reused'] else source/'new_weeks'
        key=(str(root),error['task_hash'],error['phase'])
        if key not in outcomes:
            outcomes[key]=(load(root/'batches'/error['task_hash']/(error['phase']+'.json')),load(root/'recipe.json'))
        outcome,row_recipe=outcomes[key];task=outcome['task'];context=task['payload']['worldview']
        if (row['id'] not in task['source_ids'].values() or task['stage']!='judge'
                or context.get('source_worldview_hash')!=worldview_hash):
            raise ValueError('Pending judgment cached task/context mismatch')
        cutoff=max(parse_utc(t['at']) for t in task['payload']['targets'])
        row.update(model=outcome['model'],prompt_version=row_recipe['protocol_version'],
            prompt_hash=row_recipe['prompt_hashes']['judge'],source_task_id=error['task_hash'],
            processing_phase=error['phase'],classification_available_at_utc=outcome['validation_available_at_utc'],
            model_response_available_at_utc=outcome['available_at_utc'],headline_context_cutoff_utc=utc_iso(cutoff),
            classification_context_cutoff_utc=utc_iso(max(cutoff,parse_utc(context['state_as_of_utc']))),
            worldview_as_of_utc=context['state_as_of_utc'],requested_provider=outcome.get('requested_provider'),
            actual_provider=outcome.get('actual_provider'),advertised_quantization=outcome.get('advertised_quantization'),
            topic='unknown',direction='unclear',relation='uncertain',impact_kind='uncertain',novelty='unknown',
            claim_status='unclear',reason=error['error'],metadata_enriched_from_cached_task=True)
    rows,upstream=normalize_ids(rows),normalize_ids(upstream)
    counts=dict(Counter(row['strength'] for row in rows))
    if any(counts.get(level,0)!=summary['counts'][level] for level in ('high','medium','low','pending')):
        raise ValueError('Cached classification summary mismatch')
    metadata={'version':version,'instrument':instrument,
        'channel':'marketfeed' if single_source else 'all',
        'channel_id':BTC_SOURCES['marketfeed'] if single_source else None,
        'source_channels':sources,'source_coverage':manifest['source_coverage'],
        'start_utc':manifest['start_utc'],'end_exclusive_utc':manifest['end_exclusive_utc'],
        'counts':counts,'judged_messages':len(rows),'upstream_pending_count':len(upstream),
        'model':recipe['policy']['model'],'provider':recipe['policy']['providers'],
        'batch_size':recipe['policy']['batch_size'],'pipeline_version':recipe['version'],
        'source_recipe_hash':sha(jsonbytes(recipe)),
        'source_decisions_sha256':sha((source/'combined/judgments.jsonl').read_bytes()),
        'worldview_construction_model':opening['construction_model'],
        'worldview_source_cutoff_utc':opening['state_as_of_utc'],
        'worldview_classification_available_at_utc':opening['classification_available_at_utc'],
        'worldview_application':'retrospective_fixed','strict_historical_isolation':False,
        'review_policy':recipe['review_scope']+' No inference during publication; failed judgments remain pending.',
        'quality':{'classification_results_provisional':True,'limitations':summary['limitations'],
                   'audit':normalize_ids(load(source/'combined/source_pilot_audit.json')),
                   'event_references_semantically_validated':False}}
    if instrument in ('USDRUB','BTCUSD','GC1!'):
        metadata['direction_convention']={
            'positive':inputs['provenance']['positive_direction'],
            'negative':inputs['provenance']['negative_direction']}
        metadata['target_exposure']=inputs['provenance']['target_exposure']
    if (source/'combined/backfill_audit.json').is_file():
        metadata['quality']['backfill_audit']=normalize_ids(load(source/'combined/backfill_audit.json'))
    if instrument=='BTCUSD':
        metadata['quality']['local_release_compaction']={
            'retained_before':summary['counts']['retained_before_local_compaction'],
            'retained_after':len(rows),
            'duplicates':normalize_ids(load(source/'combined/release_duplicates.json')),
            'original_model_labels_preserved':True}
        metadata['quality']['review_flags']=normalize_ids(load(source/'combined/quality_review_flags.json'))
    if instrument=='GC1!':
        review_path=source/'quality_review.json'
        if review_path.is_file():
            metadata['quality']['post_run_review']=normalize_ids(load(review_path))
            metadata['quality']['post_run_review_sha256']=sha(review_path.read_bytes())
        metadata['quality']['local_release_compaction']={
            'retained_before':summary['counts']['retained_before_local_compaction'],
            'retained_after':len(rows),'duplicates':normalize_ids(load(source/'combined/release_duplicates.json'))}
    validate(metadata,rows,opening,upstream,[])
    content={'metadata.json':jsonbytes(metadata),'opening.json':jsonbytes(opening),'groups.json':jsonbytes([])}
    for name,items in [('decisions.jsonl',rows),('upstream_pending.jsonl',upstream)]:
        content[name]=''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in items).encode('utf8')
    hashes={name:sha(content[name]) for name in FILES}
    publication={'version':version,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))}
    output.mkdir(parents=True,exist_ok=True)
    # Manifest last; concurrent readers reject any mixed generation.
    for name,data in {**content,'manifest.json':jsonbytes(publication)}.items():
        temporary=output/(name+'.tmp');temporary.write_bytes(data);temporary.replace(output/name)
    return publication


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--project-root',type=Path,default=Path.cwd())
    args=parser.parse_args()
    print(json.dumps(publish(args.source,args.output,args.project_root),indent=2))
