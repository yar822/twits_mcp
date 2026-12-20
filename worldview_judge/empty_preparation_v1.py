"""Versioned empty-selection preparation proof, using existing frozen routing.

No SQL refresh, alternate eligibility policy, model execution or protocol creation.
The legacy preparer must have finished the shared reader before this can succeed.
"""
import hashlib
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings

VERSION='verified-empty-preparation-v1'
EMPTY_FAILURES=('No eligible headlines matched the worldview or direct Gold keyword rules',
                'No eligible messages after the shared SQL filter')


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(run, *, project=settings.PROJECT):
    from . import unattended_v29 as parent
    from twits_mcp import message_loader
    from research.llm_benchmarks import worldview_inflections_v1,worldview_retrieval_v2
    run=Path(run).resolve();resolved=settings.verify_snapshot(run,project=project)
    if resolved['workflow']!='worldview_judging':raise ValueError('Empty completion requires headline settings')
    evidence={}
    def read(path):
        evidence[str(path.resolve())]=sha(path)
        return settings.read(path)
    def resource(name):
        entry=resolved['resources'][name]
        if entry['snapshot']!='copy' or not entry.get('run_path'):raise ValueError('Empty proof requires copied selection resources')
        path=run/entry['run_path']
        if sha(path)!=entry['sha256']:raise ValueError('Frozen empty resource changed')
        return path
    # Pin every copied settings resource and the original settings seals. Reference
    # resources retain their canonical hash validation in verify_snapshot.
    for path in (run/'settings').rglob('*'):
        if path.is_file():evidence[str(path.resolve())]=sha(path)
    failure=read(run/'preparation_failure.json')
    if failure.get('error_type')!='ValueError' or failure.get('message') not in EMPTY_FAILURES:
        raise ValueError('Original failure is not a verified empty-selection stop')
    runner=resource('windgate_judge_runner')
    if sha(parent.__file__)!=sha(runner) or resolved['resources']['windgate_judge_runner'].get('version')!='light-unattended-runner-v2.18-reference-background':
        raise ValueError('Unsupported original empty preparation runner')
    asset=resolved['asset'];config=resolved['asset_settings'];scope=resolved['scope']
    raw_path=run/'inputs/original_sources.jsonl'
    evidence[str(raw_path.resolve())]=sha(raw_path)
    if sha(raw_path)!=scope['input_manifest_sha256']:raise ValueError('Frozen raw input hash mismatch')
    original=parent.normalized_sources(raw_path,scope['start_utc'],scope['end_exclusive_utc'])
    source_profile=read(resource(config['message_source_resource']))
    provenance=read(run/'inputs/message_filter.json');excluded=read(run/'inputs/filter_exclusions.json')
    if (sha(message_loader.__file__)!=resolved['resources']['message_loader']['sha256']
            or provenance.get('loader_sha256')!=resolved['resources']['message_loader']['sha256']
            or provenance.get('loader_version')!=message_loader.VERSION or provenance.get('selected_input') is not True
            or provenance.get('source_name')!=source_profile['source'] or provenance.get('channel_id')!=source_profile['channel_id']
            or source_profile['source']!=config['source']
            or parent.instant(provenance['start_utc'])!=parent.instant(scope['start_utc'])
            or parent.instant(provenance['end_exclusive_utc'])!=parent.instant(scope['end_exclusive_utc'])
            or not provenance.get('build_id')):
        raise ValueError('Shared-reader readiness/scope identity is incomplete')
    policy=json.dumps(provenance['policy'],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    if hashlib.sha256(policy.encode()).hexdigest()!=provenance['policy_hash']:raise ValueError('Saved filter policy seal mismatch')
    if (provenance['policy'].get('name') not in ('marketfeed-digest-duplicate-v2-structure','rapidfuzz80-2h-current-v1')
            or not provenance['policy'].get('source_sha256')):raise ValueError('Unknown original reader policy/readiness')
    audit=provenance['messages']
    if hashlib.sha256(json.dumps(audit,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=provenance['inventory_sha256']:
        raise ValueError('Saved filter inventory seal mismatch')
    if [r['message_id'] for r in audit]!=[r['source_id'] for r in original]:raise ValueError('Incomplete original reader inventory')
    for row,flag in zip(original,audit):
        if (type(flag.get('skip_processing')) is not bool
                or flag['source_text_sha256']!=hashlib.sha256(row['text'].encode()).hexdigest()
                or not parent.instant(scope['start_utc'])<=parent.instant(flag['publication_time'])<parent.instant(scope['end_exclusive_utc'])):
            raise ValueError('Missing/changed original reader flag or source')
        if 'publication_time' in row['metadata'] and parent.instant(row['metadata']['publication_time'])!=parent.instant(flag['publication_time']):
            raise ValueError('Saved source publication binding mismatch')
    # Audit the existing reader's frozen result, never reinterpret its policy.
    retained=[r for r,f in zip(original,audit) if f['skip_processing'] is False]
    if provenance['counts']!=dict(input=len(original),eligible=len(retained),excluded=len(original)-len(retained)):
        raise ValueError('Original reader counts mismatch')
    if excluded!=[dict(source=dict(source_id=r['source_id'],text=r['text'],**r['metadata']),filter=f)
                  for r,f in zip(original,audit) if f['skip_processing']]:
        raise ValueError('Saved exclusions do not match frozen reader inventory')
    paths={role:resource(name) for role,name in config['unattended_bindings'].items()}
    if set(paths)!={'worldview','reference','prefix'}:raise ValueError('Complete frozen worldview/reference binding required')
    world=read(paths['worldview']);reference=read(paths['reference']);bundle=read(resource(config['judge_bundle_resource']))
    prompt=resource(config['judge_prompt_resource']).read_text(encoding='utf8');prefix=paths['prefix'].read_text(encoding='utf8')
    markers=[m for m in parent.MARKERS if m in prefix]
    if len(markers)!=1:raise ValueError('Ambiguous frozen reference prefix')
    before,after=prefix.split(markers[0],1)
    if (before.strip()!=prompt.strip() or json.loads(after)!=reference
            or sha(paths['worldview'])!=config['prepared_prefix_worldview_sha256']
            or world['asset'].casefold()!=asset or world['instrument']!=config['instrument']
            or world['cutoff_exclusive_utc']!=config['prepared_prefix_cutoff_exclusive_utc']
            or parent.instant(world['cutoff_exclusive_utc'])>parent.instant(scope['start_utc'])
            or bundle['version']!=resolved['workflow_version']
            or bundle['pending_worldview']['selected_reference_sha256']!=sha(paths['reference'])
            or bundle['validator']['sha256']!=resolved['resources']['judge_validator']['sha256']
            or bundle['validator']['version']!=resolved['effective_settings']['output_layout']):
        raise ValueError('Frozen worldview/prompt/validator/scope binding mismatch')
    for module,name in ((worldview_retrieval_v2,'judge_dependency_worldview_retrieval_v2'),
                        (worldview_inflections_v1,'judge_dependency_worldview_inflections_v1')):
        if sha(module.__file__)!=sha(resource(name)):raise ValueError('Frozen routing implementation mismatch')
    topics=world['result']['topics']
    if not topics or any(not t.get('keyword_rules') for t in topics):raise ValueError('Missing routing rules')
    rules=worldview_retrieval_v2.compiled(topics)
    fallback=read(resource(config['direct_gold_resource']))['direct_asset_retrieval']
    if fallback['asset']!=asset:raise ValueError('Wrong direct asset routing rules')
    direct=worldview_retrieval_v2.compiled([dict(id=asset,keyword_rules=fallback['keyword_rules'])])
    decisions=[dict(source_id=r['source_id'],topic_ids=worldview_retrieval_v2.hits(r['text'],rules),
                    direct_gold_match=bool(worldview_retrieval_v2.hits(r['text'],direct))) for r in retained]
    retrieval=dict(matcher=worldview_retrieval_v2.VERSION,worldview_sha256=sha(paths['worldview']),eligible=len(retained),
        matched=sum(bool(r['topic_ids'] or r['direct_gold_match']) for r in decisions),direct_gold_policy=fallback['version'],
        fallback_only=sum(not r['topic_ids'] and r['direct_gold_match'] for r in decisions),
        unmatched=sum(not r['topic_ids'] and not r['direct_gold_match'] for r in decisions),decisions=decisions)
    if retrieval['matched']:raise ValueError('Selection is not empty')
    routing_path=run/'inputs/keyword_retrieval.json'
    if routing_path.exists():
        if read(routing_path)!=retrieval:raise ValueError('Saved routing audit mismatch')
    elif retained or failure['message']!=EMPTY_FAILURES[1]:raise ValueError('Original routing evidence is missing')
    if failure['message']==EMPTY_FAILURES[1] and retained:raise ValueError('Failure contradicts retained input')
    if failure['message']==EMPTY_FAILURES[0] and not retained:raise ValueError('Failure contradicts the legacy preparation phase')
    # A legacy empty stop happens before a runtime, checkpoint or model request.
    for name in ('protocol.json','checkpoint.sqlite3','requests','execution','runtime','worker_failure.json','preflight_failure.json'):
        if (run/name).exists():raise ValueError('Unexpected processing/delivery evidence; empty completion held')
    if list(run.parent.glob('action-*.intent.json')):raise ValueError('Original job has execution intents; empty completion held')
    return dict(preparation_version=VERSION,runner_version=resolved['resources']['windgate_judge_runner']['version'],
        scope=dict(start_utc=scope['start_utc'],end_exclusive_utc=scope['end_exclusive_utc'],evidence_cutoff_exclusive_utc=world['cutoff_exclusive_utc']),
        raw_input_count=len(original),filter_eligible=len(retained),eligible=0,accepted=0,unresolved=0,new_model_calls=0,
        explanation='no eligible headlines',source_inventory_sha256=sha(raw_path),filter_inventory_sha256=provenance['inventory_sha256'],
        configuration_sha256=resolved['configuration_sha256'],workflow_version=resolved['workflow_version'],effective_settings=resolved['effective_settings'],
        worldview_sha256=sha(paths['worldview']),reference_sha256=sha(paths['reference']),worldview_available_at_utc=world['available_at_utc'],
        worldview_source=config.get('published_worldview_binding'),
        routing=dict(matcher=retrieval['matcher'],direct_asset_policy=fallback['version'],decisions_sha256=settings.digest(settings.encoded(decisions))),
        message_filter={k:provenance[k] for k in ('loader_version','loader_sha256','policy_hash','build_id')},
        coverage=dict(complete=True,completeness='local_inputs_only_not_telegram_collection'),evidence_sha256=evidence,
        verifier_sha256=sha(__file__))
