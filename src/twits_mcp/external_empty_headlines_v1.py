"""Durable zero-inference completion of verified empty local headline selections."""
import copy
import importlib.util
from pathlib import Path

from . import external_jobs as jobs
from . import external_headline_recovery_v1 as durable
from worldview_judge import empty_preparation_v1 as verifier

VERSION='external-empty-headline-v1'
VERIFIER_PATH=None


def verifier_module():
    if VERIFIER_PATH is None:return verifier
    spec=importlib.util.spec_from_file_location('worldview_judge._frozen_empty_verifier',VERIFIER_PATH)
    module=importlib.util.module_from_spec(spec)
    exec(compile(Path(VERIFIER_PATH).read_bytes(),str(VERIFIER_PATH),'exec'),module.__dict__)
    return module


def build(request_id,registry,project):
    entry,request,receipt,run,_=jobs.load_job(request_id,registry,project)
    if (request['workflow']!='worldview_judging' or request.get('configuration_id')!='windgate-gold-glm-v1'
            or receipt['state'] not in ('preparation_failed','prepared_empty')):
        raise ValueError('A failed or opt-in empty GLM headline preparation is required')
    proof=verifier_module().verify(run,project=project)
    # This named recipe is an immutable versioned artifact, not active defaults.
    # It witnesses the original pre-binding configuration commitment; never
    # accept arbitrary new defaults in a self-consistent run-local projection.
    # Explicit immutable configuration releases, never selected/current defaults.
    # Resource-location v2 has a distinct requested identity but identical models,
    # prompts and resource hashes. Existing requests still select their old witness.
    witnesses=[Path(project)/'config/workflow_configurations'/name for name in (
        'windgate_gold_glm_v1.json','windgate_gold_glm_v1_publication_pin_v2.json')]
    matches=[path for path in witnesses if path.is_file() and
        jobs.settings.configuration_digest(jobs.read(path))==request['expected_configuration_sha256']]
    if len(matches)!=1:
        raise ValueError('Original requested configuration witness is missing or mismatched')
    base=matches[0]
    proof['evidence_sha256'][str(base.resolve())]=jobs.sha(base)
    resolved=jobs.settings.verify_snapshot(run,project=project)
    effective=jobs.read(entry/'effective_request.json');config=jobs.read(entry/'selected_configuration.json')
    jobs.validate_request(effective);jobs.assert_binding(effective,resolved)
    expected=copy.deepcopy(request);expected['expected_configuration_sha256']=effective['expected_configuration_sha256']
    expected['input_bindings']['resources']=effective['input_bindings']['resources']
    if effective!=expected or jobs.settings.configuration_digest(config)!=proof['configuration_sha256']:
        raise ValueError('Original/effective empty configuration identity mismatch')
    if (resolved['scope']['start_utc']!=request['start_utc'] or resolved['scope']['end_exclusive_utc']!=request['end_exclusive_utc']
            or proof['scope']['evidence_cutoff_exclusive_utc']!=request['evidence_cutoff_exclusive_utc']
            or proof['source_inventory_sha256']!=request['input_bindings']['sources']['sha256']
            or jobs.sha(entry/'sources.jsonl')!=proof['source_inventory_sha256']
            or (proof['effective_settings']['backend'],proof['effective_settings']['model'],proof['effective_settings']['reasoning'])!=('zcode_cli','GLM-5.3','low')
            or resolved['asset_settings'].get('sonnet_backup_enabled') is not False):
        raise ValueError('Empty completion request/scope/model binding mismatch')
    for name in ('request.json','receipt.json','sources.jsonl','effective_request.json','selected_configuration.json'):
        proof['evidence_sha256'][str((entry/name).resolve())]=jobs.sha(entry/name)
    result=dict(recovery_version=VERSION,request_id=request_id,request_sha256=receipt['request_sha256'],run=str(run),
        original_state=receipt['state'],requested_configuration_sha256=request['expected_configuration_sha256'],
        **proof,adapter_sha256=jobs.sha(__file__),durable_helpers_sha256=jobs.sha(durable.__file__),
        next_allowed_action='empty-headline-apply')
    result['plan_sha256']=jobs.identity(result)
    return entry,run,result


def plan(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry=jobs.folder(request_id,registry);run=entry/'run'
    with durable.owners(entry,run):
        _,_,result=build(request_id,registry,project)
        for path,h in result['evidence_sha256'].items():
            if jobs.sha(path)!=h:raise ValueError('Empty evidence changed during planning')
        response=dict(result);receipt=effective(run)
        if receipt:
            response['next_allowed_action']='none'
            response['committed_revision']={k:receipt[k] for k in ('action_id','receipt_sha256','available_at_utc')}
        return jobs.envelope('empty_headline_plan',response)


def apply(request_id,action,*,registry=jobs.REGISTRY,project=jobs.PROJECT,after=None):
    jobs.exact(action,('schema_version','recovery_version','action_id','request_sha256','plan_sha256','authorization'))
    if action['schema_version']!=jobs.VERSION or action['recovery_version']!=VERSION:raise ValueError('Unsupported empty completion action')
    jobs.token(action['action_id']);auth=action['authorization'];jobs.exact(auth,('inference','authorized_by','authorized_at_utc'))
    if auth['inference'] is not False or not isinstance(auth['authorized_by'],str) or not auth['authorized_by'].strip():raise ValueError('Local-only empty completion authority required')
    jobs.utc(auth['authorized_at_utc'])
    entry,_,_,run,_=jobs.load_job(request_id,registry,project)
    root=run/VERSION;target=root/jobs.identity(action['action_id'])
    if (target/'intent.json').exists() and not (target/'receipt.json').exists():
        frozen=jobs.read(target/'plan.json')
        if (jobs.read(target/'intent.json')!=action or jobs.identity({k:v for k,v in frozen.items() if k!='plan_sha256'})!=action['plan_sha256']):
            raise ValueError('Frozen empty action/plan mismatch')
        if (jobs.sha(target/'adapter.py')!=frozen['adapter_sha256'] or jobs.sha(target/'verifier.py')!=frozen['verifier_sha256']
                or jobs.sha(durable.__file__)!=frozen['durable_helpers_sha256']):raise ValueError('Frozen empty completion dependencies changed')
        if jobs.sha(__file__)!=frozen['adapter_sha256'] or jobs.sha(verifier_module().__file__)!=frozen['verifier_sha256']:
            spec=importlib.util.spec_from_file_location('twits_mcp._frozen_empty_completion',target/'adapter.py');module=importlib.util.module_from_spec(spec)
            exec(compile((target/'adapter.py').read_bytes(),str(target/'adapter.py'),'exec'),module.__dict__)
            module.VERIFIER_PATH=target/'verifier.py'
            return module.apply(request_id,action,registry=registry,project=project,after=after)
    with durable.owners(entry,run,create=True):
        if (target/'intent.json').exists():
            if jobs.read(target/'intent.json')!=action:raise ValueError('Empty action identity conflict')
            if (target/'receipt.json').exists():return jobs.envelope('empty_headline_action',verify_revision(run,target))
        if list(root.glob('*/receipt.json')):raise ValueError('Empty completion already committed; reuse the original action')
        _,_,current=build(request_id,registry,project)
        if action['request_sha256']!=current['request_sha256'] or action['plan_sha256']!=current['plan_sha256']:raise ValueError('Empty plan/request CAS mismatch')
        target.mkdir(parents=True,exist_ok=True)
        for source,name,h in ((Path(__file__),'adapter.py',current['adapter_sha256']),
                (Path(verifier_module().__file__),'verifier.py',current['verifier_sha256'])):
            if (target/name).exists():
                if jobs.sha(target/name)!=h:raise ValueError('Staged empty completion code changed')
            else:jobs.settings.atomic_write(target/name,source.read_bytes())
        durable._write_once(target/'plan.json',current);durable._write_once(target/'intent.json',action)
        if after:after('intent')
        durable._write_rows_once(target/'judgments.jsonl',[]);durable._write_rows_once(target/'judgment_provenance.jsonl',[])
        checks=dict(verified_empty_selection=current['eligible']==0,original_reader_verified=True,routing_replayed=True,
            empty_artifacts=(target/'judgments.jsonl').stat().st_size==0 and (target/'judgment_provenance.jsonl').stat().st_size==0,
            no_original_mutation=all(jobs.sha(path)==h for path,h in current['evidence_sha256'].items()),no_dispatch_or_budget_consumption=True)
        if not all(checks.values()):raise ValueError('Empty completion integrity audit failed')
        durable._write_once(target/'FINAL_AUDIT.json',dict(status='passed',checks=checks))
        durable._write_once(target/'summary.json',{k:current[k] for k in ('scope','raw_input_count','filter_eligible','eligible','accepted','unresolved','new_model_calls','explanation','source_inventory_sha256','configuration_sha256','worldview_sha256','reference_sha256','workflow_version','effective_settings','routing','message_filter','coverage')})
        if after:after('outputs')
        available=jobs.settings.now()
        if jobs.utc(available)<jobs.utc(current['worldview_available_at_utc']):raise ValueError('Empty availability precedes its context')
        names=('adapter.py','verifier.py','plan.json','intent.json','judgments.jsonl','judgment_provenance.jsonl','FINAL_AUDIT.json','summary.json')
        receipt=dict(recovery_version=VERSION,action_id=action['action_id'],action_sha256=jobs.identity(action),request_id=request_id,
            request_sha256=action['request_sha256'],plan_sha256=action['plan_sha256'],available_at_utc=available,
            computation_complete=True,eligible=0,accepted=0,unresolved=0,new_model_calls=0,raw_input_count=current['raw_input_count'],filter_eligible=current['filter_eligible'],
            source_inventory_sha256=current['source_inventory_sha256'],configuration_sha256=current['configuration_sha256'],
            preparation_version=current['preparation_version'],runner_version=current['runner_version'],reference_sha256=current['reference_sha256'],
            worldview_available_at_utc=current['worldview_available_at_utc'],
            worldview_source=current['worldview_source'],
            requested_configuration_sha256=current['requested_configuration_sha256'],workflow_version=current['workflow_version'],
            effective_settings=current['effective_settings'],worldview_sha256=current['worldview_sha256'],scope=current['scope'],
            explanation=current['explanation'],coverage=current['coverage'],files={n:jobs.sha(target/n) for n in names},
            outputs=[jobs.artifact(target/name,kind,available) for name,kind in [('judgments.jsonl','accepted_judgments'),('judgment_provenance.jsonl','judgment_provenance')]])
        receipt['receipt_sha256']=jobs.identity(receipt);durable._write_once(target/'receipt.json',receipt)
        if after:after('receipt')
        return jobs.envelope('empty_headline_action',receipt)


def verify_revision(run,target):
    receipt=durable.sealed(jobs.read(target/'receipt.json'),'receipt_sha256')
    if receipt['recovery_version']!=VERSION or set(receipt['files'])!={'adapter.py','verifier.py','plan.json','intent.json','judgments.jsonl','judgment_provenance.jsonl','FINAL_AUDIT.json','summary.json'}:
        raise ValueError('Invalid empty completion inventory')
    for name,h in receipt['files'].items():
        if jobs.sha(durable.local(target,name))!=h:raise ValueError('Empty revision hash mismatch')
    frozen=jobs.read(target/'plan.json');action=jobs.read(target/'intent.json')
    if (jobs.identity({k:v for k,v in frozen.items() if k!='plan_sha256'})!=receipt['plan_sha256']
            or frozen['plan_sha256']!=action['plan_sha256'] or action['plan_sha256']!=receipt['plan_sha256']
            or jobs.identity(action)!=receipt['action_sha256'] or receipt['request_sha256']!=frozen['request_sha256']
            or receipt['request_id']!=frozen['request_id'] or jobs.sha(target/'adapter.py')!=frozen['adapter_sha256']
            or jobs.sha(target/'verifier.py')!=frozen['verifier_sha256']):raise ValueError('Empty revision binding mismatch')
    for path,h in frozen['evidence_sha256'].items():
        if jobs.sha(path)!=h:raise ValueError('Original empty evidence changed')
    if any((run/name).exists() for name in ('protocol.json','checkpoint.sqlite3','requests','execution','runtime')) or list(run.parent.glob('action-*.intent.json')):
        raise ValueError('Processing evidence appeared after empty completion')
    for output,kind in zip(receipt['outputs'],('accepted_judgments','judgment_provenance')):
        if (output['kind']!=kind or Path(output['path']).resolve().parent!=target.resolve()
                or Path(output['path']).read_bytes()!=b'' or jobs.sha(output['path'])!=output['sha256']
                or output['available_at_utc']!=receipt['available_at_utc']):raise ValueError('Empty output binding mismatch')
    if len(receipt['outputs'])!=2 or any(receipt[k]!=0 for k in ('eligible','accepted','unresolved','new_model_calls')):raise ValueError('Invalid empty completion counts')
    audit=jobs.read(target/'FINAL_AUDIT.json')
    if audit['status']!='passed' or not audit['checks'] or not all(audit['checks'].values()):raise ValueError('Empty final audit failed')
    return receipt


def effective(run):
    paths=list((run/VERSION).glob('*/receipt.json'))
    if not paths:return None
    if len(paths)!=1:raise ValueError('Ambiguous empty completion revision')
    return {k:v for k,v in verify_revision(run,paths[0].parent).items() if k!='files'}


def finish_preparation(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    """Complete only an explicitly opted-in new preparation, including restart."""
    entry,request,receipt,run,_=jobs.load_job(request_id,registry,project)
    if receipt['state']!='prepared_empty' or 'preparation' not in request:raise ValueError('Explicit verified-empty preparation required')
    action_id='verified-empty-preparation-v1';target=run/VERSION/jobs.identity(action_id)
    if (target/'intent.json').exists():action=jobs.read(target/'intent.json')
    else:
        proposed=plan(request_id,registry=registry,project=project)['result']
        action=dict(schema_version=jobs.VERSION,recovery_version=VERSION,action_id=action_id,request_sha256=receipt['request_sha256'],
            plan_sha256=proposed['plan_sha256'],authorization=dict(inference=False,authorized_by='Explicit verified-empty preparation request',authorized_at_utc=jobs.settings.now()))
    return apply(request_id,action,registry=registry,project=project)
