"""One compact construction call; keyword packs and source review stay local."""
from .construction_v26 import *
from . import construction_v26 as common

SIMPLE_VERSION = 'worldview-simple-constructor-v1.1'
TOPIC_FIELDS = {'id','name','subtopics','mechanism','supporting_path','opposing_path','reversal','reaction_strength','evidence_ids'}


def validate_simple(value, ids):
    if not isinstance(value, dict) or set(value) != {'summary','topics','coverage_gaps'}:
        raise ValueError('Compact worldview envelope required')
    if not isinstance(value['summary'],str) or not value['summary'].strip(): raise ValueError('Summary required')
    if not isinstance(value['topics'],list) or not value['topics']: raise ValueError('Topics required')
    seen=set()
    for t in value['topics']:
        if not isinstance(t,dict) or set(t)!=TOPIC_FIELDS: raise ValueError('Compact topic fields mismatch')
        for key in TOPIC_FIELDS-{'subtopics','evidence_ids'}:
            if not isinstance(t[key],str) or not t[key].strip(): raise ValueError('Topic prose required')
        if t['id']in seen: raise ValueError('Duplicate topic')
        seen.add(t['id'])
        if not isinstance(t['subtopics'],list) or any(not isinstance(s,str)or not s.strip()for s in t['subtopics']): raise ValueError('Subtopic strings required')
        refs=t['evidence_ids']
        if not isinstance(refs,list) or not 1<=len(refs)<=3 or len(refs)!=len(set(refs)) or any(type(i)is not int or i not in ids for i in refs): raise ValueError('One to three original evidence references required')
    if not isinstance(value['coverage_gaps'],list) or any(not isinstance(s,str)or not s.strip()for s in value['coverage_gaps']): raise ValueError('Gap strings required')
    return value


def verify(run):
    return common.verify(run)


def prepare(run,instrument,cutoff,*,start=None,overrides=None,project=PROJECT,parent_run=None):
    if parent_run is not None: raise ValueError('New compact run cannot replay a stopped request')
    from .universal_inputs_v6 import prepare as shared_prepare
    result=shared_prepare(sys.modules[__name__],run,instrument,cutoff,start=start,overrides=overrides,project=project)
    run=Path(run).resolve();project=Path(project).resolve()
    before=sha(run/'preparation_manifest.json')
    protocol=load(run/'protocol.json')
    protocol.update(simple_runner=SIMPLE_VERSION,planned_semantic_calls=1,compression_review_required=False,upstream_dependencies_required=False,
        schema_version='simple-worldview-native-v1',completion_contract='compact-source-review-and-keyword-pack-v1',
        original_shared_preparation_manifest_sha256=before)
    save(run/'protocol.json',protocol)
    # This is still preparation; reseal the complete adapted runtime before use.
    for name in ['worldview_create/simple_constructor_v1_1.py']:
        target=run/'runtime'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(project/name,target)
    shutil.copyfile(project/'worldview_create/simple_bootstrap_v1_1.py',run/'runtime/bootstrap.py')
    save(run/'preparation_manifest.json',{'version':SIMPLE_VERSION,'created_at_utc':now(),
        'files':{p.relative_to(run).as_posix():sha(p)for p in run.rglob('*')if p.is_file()and p.name not in ('preparation_manifest.json','preparation_manifest.sha256')}})
    (run/'preparation_manifest.sha256').write_text(sha(run/'preparation_manifest.json'),encoding='ascii')
    return verify(run)


def process_once(run,stage,key_file,resume=False,execute_fn=None,record_use=True):
    if stage!='construct': raise ValueError('Compact workflow has no mandatory refinement generation')
    run=Path(run).resolve();verify(run);protocol=load(run/'protocol.json')
    if protocol.get('simple_runner')!=SIMPLE_VERSION or Path(__file__).resolve()!=run/'runtime/worldview_create/simple_constructor_v1_1.py': raise ValueError('Frozen compact runtime required')
    from research.llm_benchmarks.worldview_budget_execution_v4 import execute,build_body
    from llm_backend.relay_stage_transport_v8 import ZCodeCLI
    from llm_backend.relay_backend_v8 import key_path
    from llm_backend.files import digest
    from llm_backend import rate_limit
    from twits_mcp import workflow_settings as settings
    rate_limit.RUNTIME_DIRECTORY=Path(protocol['shared_rate_runtime_directory'])
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    config=execution_config(protocol)
    messages=[{'role':'system','content':(run/'inputs/system_prompt.txt').read_text(encoding='utf-8')},{'role':'user','content':'Construct the compact source-grounded worldview now. Return only the specified JSON.'}]
    build_body(config,messages)
    out=run/'outputs';intent=out/'construct_intent.json';request_hash=digest(messages)
    if intent.exists():
        if not resume or load(intent)['messages_sha256']!=request_hash: raise ValueError('Explicit identical-input resume required')
    elif resume: raise ValueError('No saved request to resume')
    else:save(intent,{'at_utc':now(),'messages_sha256':request_hash,'protocol_sha256':sha(run/'protocol.json')})
    if record_use:
        try:settings.mark_run_used(run,project=Path(protocol['project']))
        except Exception as exc:save(out/'usage_tracking_warning.json',{'at_utc':now(),'error_type':type(exc).__name__})
    result=(execute_fn or execute)(config,messages,root=out/stage,
        provenance={'version':SIMPLE_VERSION,'stage':stage,'protocol_sha256':sha(run/'protocol.json'),'source_payload_sha256':sha(run/'inputs/evidence_payload.json')},
        key_file=key_file,rate_controller_directory=str(Path(protocol['shared_rate_runtime_directory'])/'claude_cli'),
        transport=ZCodeCLI(binding=protocol['relay_backend'],runtime=protocol['shared_rate_runtime_directory'],transport=protocol['api_transport'],scheduler_policy=protocol['scheduler_policy'],
            job_id=digest({'run':str(run),'workflow':'worldview_creation'}),max_connect_attempts=protocol['transport']['max_connect_attempts'],
            normal_interval_ms=protocol['effective_settings']['normal_interval_ms'],allow_json_commentary=True,local_transport_delay_ms=protocol['effective_settings']['transport_recovery_delay_seconds']*1000))
    raw=result.record['attempt']['raw'];save(out/'construct_raw.json',raw)
    ids={int(x['source_id'].split(':')[-1])for x in load(run/'inputs/local_sources.json')}
    validate_simple(raw,ids);save(out/'draft_simple.json',raw)
    return {'status':'compact_draft_saved_requires_source_review','topics':len(raw['topics']),'planned_model_calls':1}


def process(run,stage,key_file,resume=False,execute_fn=None,record_use=True):
    if execute_fn:return process_once(run,stage,key_file,resume,execute_fn,record_use)
    from llm_backend.relay_backend_v8 import key_path
    protocol=load(Path(run)/'protocol.json')
    key_file=key_path(protocol['relay_backend'],protocol['project'],key_file)
    from .transport_supervisor_v8 import supervise
    return supervise(run,stage,key_file,process_once,resume=resume)


def finalize(run):
    raise ValueError('Source-reviewed compact acceptance is required before publication')
