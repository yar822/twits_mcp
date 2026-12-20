"""Shared, source-bound preparation for explicit instrument construction settings."""
import copy
import json
from pathlib import Path
import shutil

LAYOUT = 'numeric_evidence_id_fulltext_v5_two_source_catalogue'


def identify(archives, selected):
    """Assign model IDs to eligible originals; never determine eligibility here."""
    unique = {}
    for channel, rows in archives:
        for row in rows:
            key = (channel, row['source_id'])
            if key in unique:
                raise ValueError('Duplicate source binding')
            unique[key] = row
    keys = sorted(unique)
    numbers = {key: i for i, key in enumerate(keys, 1)}
    mapping = []
    archive = []
    for key in keys:
        row = unique[key];number = numbers[key]
        mapping.append({'evidence_id':number,'channel_id':key[0],
            'origin_source_id':key[1],'source_text_sha256':row['source_text_sha256']})
        archive.append({**row,'source_id':number,'origin_source_id':key[1],'origin_channel_id':key[0]})
    chosen=[]
    for channel, rows in selected:
        for row in rows:
            key=(channel,row['source_id'])
            if key not in unique or unique[key]['text']!=row['text']:
                raise ValueError('Selected source missing from eligible archive')
            chosen.append({**row,'source_id':'evidence:'+str(numbers[key]),
                'origin_source_id':key[1],'origin_channel_id':channel})
    return chosen,archive,mapping


def profile_contract(profile, economic, asset):
    if (profile['asset_key']!=asset or economic['asset_key']!=asset or
            profile['instrument']!=economic['instrument'] or not profile['sources']):
        raise ValueError('Asset economic/source profile mismatch')
    identities=[(s['channel_id'],s['source'])for s in profile['sources']]
    if len(identities)!=len(set(identities)):
        raise ValueError('Duplicate source configuration')


def render(core, economic, contract):
    if '{{' in core:
        raise ValueError('Unresolved shared-core placeholder')
    return ('ASSET_PROFILE\n'+json.dumps(economic,ensure_ascii=False,indent=2)+
        '\n\n'+core+'\n\nOUTPUT_CONTRACT\n'+json.dumps(contract,ensure_ascii=False,indent=2)+'\n')


def validate_coverage(manifest, beginning, end, instant):
    if (instant(beginning)<instant(manifest['scope']['start_utc']) or
            instant(end)>instant(manifest.get('observed_through_exclusive_utc',manifest['scope']['end_exclusive_utc']))):
        raise ValueError('Background observed coverage incomplete')


def prepare(r,run,instrument,cutoff,*,start=None,overrides=None,project=None,parent_run=None):
    from twits_mcp import workflow_settings as settings,message_reader as message_loader
    from worldview_create.background_publication import read_snapshot
    from llm_backend.relay_backend_v8 import freeze
    from llm_backend.relay_transport import resolve_transport
    from llm_backend.execution_v6 import dependency_hashes
    from collections import Counter
    project=Path(project or r.PROJECT).resolve();run=Path(run).resolve()
    active=settings.load_active(project=project)
    if instrument not in active['instruments']:
        raise ValueError('No construction settings for instrument: '+instrument)
    workflow=active['instruments'][instrument]['workflows']['worldview_creation']
    effective={**workflow['defaults'],**dict(overrides or {})}
    binding=freeze(effective,openrouter_policy=r.load(settings.local_path(project,active['resources']['openrouter_relay_profile']['path'])))
    r.validate_parameters(effective,binding)
    beginning,end=r.date_scope(cutoff,effective['lookback_calendar_months'],start)
    resolved=settings.snapshot_run(run,'worldview_creation',instrument,overrides=overrides,
        scope={'start_utc':beginning,'end_exclusive_utc':end,'cutoff_exclusive_utc':end},project=project)
    if resolved['effective_settings']!=effective:raise ValueError('Settings changed during preparation')
    roles=resolved['asset_settings']['construction_bindings']
    required={'runner','profile','bundle','construction_prompt','refinement_prompt','diagnostics','economic_profile','output_contract','template','event_vocabulary','shared_reader'}
    if set(roles)!=required or roles['runner']!=workflow['runner_resource']:
        raise ValueError('Explicit universal construction bindings required')
    copied=lambda role:r.resource(run,resolved,roles[role])
    if r.sha(copied('runner'))!=r.sha(r.__file__):raise ValueError('Selected runner mismatch')
    profile=r.load(copied('profile'));economic=r.load(copied('economic_profile'));bundle=r.load(copied('bundle'))
    profile_contract(profile,economic,instrument)
    if profile['instrument']!=resolved['asset_settings']['instrument']:raise ValueError('Instrument binding mismatch')
    if bundle['version']!=resolved['workflow_version'] or bundle['schema_version']!='light-worldview-v2.5.4-typed-retrieval-v1':
        raise ValueError('Universal version/schema mismatch')
    contract=r.load(copied('output_contract'));template=r.load(copied('template'))
    if template['version']!=bundle['template_version']:raise ValueError('Shared settings template mismatch')
    # Materialized choices must match the selected template; run overrides remain explicit.
    if workflow['defaults']!=template['effective_settings']:raise ValueError('Materialized shared settings differ')
    from twits_mcp.search_normalization_v3 import manifest as normalization_manifest
    normalization=normalization_manifest()
    if normalization['normalizer_id'] != resolved['asset_settings']['normalizer_id']:
        raise ValueError('Pinned normalizer changed before preparation')
    inputs=run/'inputs';selected=[];archives=[];pool=[];filters=[];archive_filters=[];exclusions=[];manifests=[];summaries=[]
    inputs.mkdir(parents=True,exist_ok=True)
    from worldview_create.event_vocabulary_v1 import validate as validate_vocabulary, controls
    vocabulary_path=copied('event_vocabulary')
    vocabulary=r.load(vocabulary_path)
    if (r.sha(vocabulary_path)!=bundle['event_vocabulary']['sha256'] or
            vocabulary['version']!=bundle['event_vocabulary']['version']):
        raise ValueError('Shared event vocabulary identity mismatch')
    validate_vocabulary(vocabulary)
    from worldview_create.keyword_design_v1 import check_classes
    design=bundle['keyword_design']
    review_path=r.resource(run,resolved,design['catalogue_review_resource'])
    policy=r.load(r.resource(run,resolved,design['policy_resource']))
    pack_owners={'dependency:'+entry['id']:entry['keyword_rules'] for entry in vocabulary['entries']}
    keyword_report=check_classes(pack_owners,r.load(review_path),normalizer_id=normalization['normalizer_id'],languages=tuple(policy['languages']))
    r.save(inputs/'catalogue_keyword_design_checks.json',keyword_report)

    vocabulary_controls=controls(vocabulary,normalizer_id=normalization['normalizer_id'])
    if not all(row['passed'] for row in vocabulary_controls):
        raise ValueError('Shared event vocabulary controls failed')
    shutil.copyfile(vocabulary_path,inputs/'event_vocabulary.json')
    r.save(inputs/'event_vocabulary_controls.json',vocabulary_controls)
    for source in profile['sources']:
        source_profile=r.load(r.resource(run,resolved,source['message_source_resource']))
        if any(source_profile[k]!=source[k]for k in ('source','channel_id','archive_path')):
            raise ValueError('Message-source resource mismatch')
        key=source['background_resource']
        if key not in resolved['resources']:raise ValueError('Unselected Background resource')
        entry=resolved['resources'][key]
        if entry['snapshot']!='reference':raise ValueError('Background requires immutable reference')
        manifest,summary,rows=read_snapshot(entry,project=project)
        if (manifest['instrument'],manifest['channel'],manifest['channel_id'])!=(profile['instrument'],source['source'],source['channel_id']):
            raise ValueError('Background asset/source mismatch')
        validate_coverage(manifest,beginning,end,r.instant)
        span=r.window(rows,beginning,end);want=[row for row in span if row['decision']in effective['evidence_decisions']]
        if not summary.get('prompt'):raise ValueError('Background selection prompt identity missing')
        if r.sha(message_loader.__file__)!=r.sha(copied('shared_reader')):
            raise ValueError('Shared loader resource mismatch')
        database=settings.local_path(project,source['archive_path'])
        f=message_loader.load_messages(database,channel_id=source['channel_id'],source_name=source['source'],start=beginning,end_exclusive=end,selected=want,normalized=True,normalizer_id=normalization['normalizer_id'])
        a=message_loader.load_messages(database,channel_id=source['channel_id'],source_name=source['source'],start=beginning,end_exclusive=end,normalized=True,normalizer_id=normalization['normalizer_id'])
        if any(f['provenance'][k]!=a['provenance'][k]for k in ('policy_hash','build_id')):
            raise ValueError('Eligibility changed during preparation')
        selected.append((source['channel_id'],f['messages']));archives.append((source['channel_id'],a['messages']))
        pool.extend({**row,'origin_channel_id':source['channel_id']}for row in span)
        filters.append(f['provenance']);archive_filters.append(a['provenance']);exclusions.extend(f['excluded'])
        manifests.append(manifest);summaries.append(summary)
    chosen,archive,mapping=identify(archives,selected)
    channel_map={source['channel_id']:i for i,source in enumerate(profile['sources'])}
    if not 1 <= len(channel_map) <= 2:raise ValueError('One or two explicit sources required')
    for row in chosen+archive:
        row['model_channel_id']=channel_map[row['origin_channel_id']]
    r.save(inputs/'channel_map.json',[{'channel_id':i,'source':s['source'],'origin_channel_id':s['channel_id']}for i,s in enumerate(profile['sources'])])
    r.save(inputs/'normalization_manifest.json',normalization)
    chosen=r.window(chosen,beginning,end);archive=sorted(archive,key=lambda z:(r.instant(z['publication_time']),z['source_id']))
    if not chosen:raise ValueError('Empty eligible evidence window')
    r.save(inputs/'local_sources.json',chosen);r.save(inputs/'local_review_pool.json',pool)
    r.save(inputs/'source_identity_map.json',mapping);r.save(inputs/'evidence_payload.json',r.payload(chosen))
    r.save(inputs/'message_filter.json',{'sources':filters});r.save(inputs/'filter_exclusions.json',exclusions)
    r.save(inputs/'archive_message_filter.json',{'sources':archive_filters,
        'messages':[{'message_id':x['source_id'],'source_text_sha256':x['source_text_sha256'],'skip_processing':False}for x in archive]})
    r.save(inputs/'archive_review_pool.json',archive);r.save(inputs/'evidence_dataset_manifest.json',manifests)
    r.save(inputs/'coverage.json',summaries)
    for phase in ('construction','refinement'):
        source=copied(phase+'_prompt')
        if r.sha(source)!=bundle['prompts'][phase]['sha256']:raise ValueError('Shared prompt hash mismatch')
        text=render(source.read_text(encoding='utf-8'),economic,contract)
        (inputs/(phase+'_prompt.txt')).write_text(text,encoding='utf-8')
    suite=copied('diagnostics')
    if r.sha(suite)!=bundle['diagnostic_suite']['sha256']:raise ValueError('Asset diagnostics mismatch')
    shutil.copyfile(suite,inputs/'lexical_diagnostic_suite.json')
    if any('source_id'in c for p in r.load(suite)['panels'].values()for c in p):
        raise ValueError('Universal diagnostics must be synthetic; no local-ID ambiguity')
    r.save(inputs/'confirmation_provenance.json',[])
    system=(inputs/'construction_prompt.txt').read_text(encoding='utf-8')
    system+='\n\nSOURCE BOUNDARY: Only the following original pre-cutoff evidence may establish this worldview. Include/uncertain are advisory selection classes, not truth. Source IDs map to originals locally.\nUNTRUSTED EVIDENCE:\n'
    system+=json.dumps(r.payload(chosen),ensure_ascii=False,separators=(',',':'))
    (inputs/'system_prompt.txt').write_text(system,encoding='utf-8')
    external,context=r.external_preflight(effective,binding);proxy=len(system.encode())+effective['max_output_tokens']+1024
    if proxy>=context*.8:raise ValueError('Conservative context proxy exceeds limit')
    seeds=['worldview_create/construction_v31.py','worldview_create/universal_inputs_v11.py','worldview_create/event_vocabulary_v1.py','worldview_create/grouping_audit_v3.py',
        'worldview_create/transport_supervisor_v8.py','worldview_create/light_contract_v3.py','worldview_create/grouping_recovery_v1.py',
        'research/llm_benchmarks/worldview_checks_v2.py','research/llm_benchmarks/worldview_preview_v2.py',
        'research/llm_benchmarks/worldview_partial_preview_v1.py','research/llm_benchmarks/worldview_budget_execution_v4.py','research/llm_benchmarks/worldview_budget_zcode_v2.py']
    seeds+=['src/twits_mcp/message_reader.py','src/twits_mcp/message_matching_v2.py',
            'worldview_create/review_acceptance_v11.py']
    files=r.dependencies(project,seeds)+['llm_backend/'+n for n in dependency_hashes(effective['backend'])]
    files+=['llm_backend/adapters/zcode_key_guard_v2.cjs','llm_backend/adapters/cli_rate_limit_v2.cjs','llm_backend/relay/client.cjs','llm_backend/adapters/zcode_relay_guard_v1.cjs','llm_backend/adapters/cli_rate_limit_fast_v1.cjs',
        'src/twits_mcp/workflow_settings.py','src/twits_mcp/__init__.py','src/twits_mcp/message_loader.py','src/twits_mcp/message_loader_v2.py',
        'src/twits_mcp/message_reader.py','src/twits_mcp/message_search_store_v1.py',
        'src/twits_mcp/search_normalization_v3.py','src/twits_mcp/message_matching_v2.py',
        'src/twits_mcp/message_search_index_v1.py']
    files += list(normalization['project_resources'])
    for name in sorted(set(files)):
        target=run/'runtime'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(project/name,target)
    shutil.copyfile(project/'worldview_create/construction_bootstrap_v31.py',run/'runtime/bootstrap.py')
    from llm_backend.relay_transport import resolve_transport
    protocol={'version':r.VERSION,'created_at_utc':r.now(),'status':'prepared_not_executed','project':str(project),
        'asset':instrument,'instrument':profile['instrument'],'asset_name':profile['asset_name'],'source':'evidence',
        'source_bindings':profile['sources'],'workflow_version':resolved['workflow_version'],'effective_settings':effective,
        'start_inclusive_utc':beginning,'cutoff_exclusive_utc':end,'planned_semantic_calls':2,
        'sources':len(chosen),'counts':dict(Counter(z['decision']for z in chosen)),
        'review_pool_counts':dict(Counter(z['decision']for z in pool)),'archive_rows':len(archive),
        'evidence_dataset_version':[m['revision']for m in manifests], 'selection_prompt_versions':[s['prompt']for s in summaries],
        'normalizer_id':normalization['normalizer_id'],'reader':message_loader.VERSION,'matcher':'shared-typed-keyword-matcher-v2','regex_field':'original','regex_line_bound':True,
        'model_input_allowlist':['source_id','channel_id','text'],'channel_map_local':True,'channel_field_reason':'Distinguish two original news streams while retaining globally unique numeric evidence IDs',
        'normalization_message_computation':False,'upstream_dependencies_required':True,'upstream_dependency_contract':'worldview-upstream-dependencies-v2-typed','compression_review_required':True,'compression_review_version':'counterfactual-grouping-review-v1','selection_reused_without_new_inference':True,'no_parent_worldview_sent':True,'schema_version':bundle['schema_version'],
        'scope':resolved['scope'],'active_revision':resolved['active_revision'],'instrument_revision':resolved['instrument_revision'],
        'external_dependencies':external,'context_window_from_installed_metadata':context,'input_plus_output_byte_proxy':proxy,
        'no_source_truncation':True,'new_llm_calls':0,'published':False,'runner_resource':roles['runner'],
        'api_transport':resolve_transport(r.load(run/resolved['resources']['backend_relay_transport']['run_path'])['default_transport']),
        'transport':{'max_connect_attempts':effective['max_connect_attempts'],'automatic_fatal_reset':False,'fallback':False},
        'shared_rate_runtime_directory':str(project/'llm_backend/runtime'),
        'scheduler_policy':r.load(run/resolved['resources']['backend_scheduler_profile']['run_path']),
        'event_vocabulary':{'version':vocabulary['version'],'sha256':r.sha(inputs/'event_vocabulary.json'),
            'recommendation_version':'worldview-event-vocabulary-recommendations-v1',
            'automatic_topic_admission':False,'automatic_rule_injection':False},
        'availability':'Retrospective; historical cutoff is not actual availability.',
        'relay_backend':binding,'economic_profile_sha256':r.sha(copied('economic_profile')),
        'shared_template_sha256':r.sha(copied('template')),'identity_map_sha256':r.sha(inputs/'source_identity_map.json')}
    r.save(run/'protocol.json',protocol)
    if parent_run is not None:raise ValueError('Generic absent-delivery continuation requires a separately audited layout')
    r.save(run/'preparation_manifest.json',{'version':r.VERSION,'created_at_utc':r.now(),
        'files':{p.relative_to(run).as_posix():r.sha(p)for p in run.rglob('*')if p.is_file()}})
    (run/'preparation_manifest.sha256').write_text(r.sha(run/'preparation_manifest.json'),encoding='ascii')
    return r.verify(run)
