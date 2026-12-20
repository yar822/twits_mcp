"""User-authorized new attempts after audited uncertain-delivery holds.

No automatic timeout replay. Requires an exact hash-bound authorization receipt,
fresh continuation snapshot and identical parent input/body. Only the isolated
request timeout changes; frozen parent settings, runtime and attempts survive.
"""
import argparse
from dataclasses import asdict
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys

VERSION='construction-authorized-timeout-usdrub-v1'
def load(p):return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def require_authorization(receipt,parent,result):
    a=result.get('attempt',{})
    if (receipt.get('decision')!='user_authorized_new_attempt_after_timeout'
        or receipt.get('user_instruction')!='Please fix the 1 Nov 2023 world view'
        or receipt.get('asset')!='si' or receipt.get('cutoff_exclusive_utc')!='2023-11-01T00:00:00Z'
        or receipt.get('model')!='GLM-5.3' or receipt.get('reasoning')!='max'
        or receipt.get('new_timeout_seconds')!=3600
        or result.get('status')!='failed' or a.get('http_status')!=200
        or not a.get('timed_out') or a.get('delivery_status')!='unknown'
        or a.get('raw') is not None):
        raise ValueError('Exact user authorization and audited timeout hold required')
    matches=[x for x in receipt['parents'] if Path(x['run']).resolve()==parent.resolve()
             and x['request_id']==result['request_id']]
    if len(matches)!=1:raise ValueError('Authorization does not bind this parent request')
    return matches[0]

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',type=Path,required=True)
    ap.add_argument('--authorization',type=Path,required=True)
    ap.add_argument('--stage',choices=['prepare','construct','refine'],required=True)
    args=ap.parse_args();run=args.run.resolve();project=Path(load(run/'protocol.json')['project'])
    # Import the exact parent runtime first; never rebase its model/prompt/input.
    sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
    from worldview_create.transport_supervisor_v8 import owner
    with owner(run):return process(args,project)

def process(args,project):
    run=args.run.resolve();receipt=load(args.authorization)
    parent=next(x for x in receipt['parents'] if Path(x['run']).resolve()==run)
    result_path=Path(parent['result_path']);result=load(result_path)
    bound=require_authorization(receipt,run,result)
    if sha(result_path)!=bound['result_sha256']:raise ValueError('Parent result changed')
    protocol=load(run/'protocol.json')
    effective=protocol['effective_settings']
    if (protocol['asset'],effective['backend'],effective['model'],effective['reasoning'])!=('si','zcode_cli','GLM-5.3','max'):
        raise ValueError('Authorization is limited to the USD/RUB November2023 GLM Max parent')
    from twits_mcp import workflow_settings as settings
    settings.snapshot_run(run,'worldview_creation','si',resume=True,project=project)
    if protocol['cutoff_exclusive_utc']!='2023-11-01T00:00:00Z' or protocol['start_inclusive_utc']!='2023-05-01T00:00:00Z':
        raise ValueError('Authorization does not permit a different date window')
    old_resolved=load(run/'settings/resolved_settings.json')
    runner_resource=old_resolved['resources'][protocol['runner_resource']]
    runner_path=run/'runtime'/runner_resource['path']
    if sha(runner_path)!=runner_resource['sha256']:raise ValueError('Frozen runner changed')
    spec=importlib.util.spec_from_file_location('worldview_create._authorized_timeout_runner',runner_path)
    runner=importlib.util.module_from_spec(spec);sys.modules[spec.name]=runner;spec.loader.exec_module(runner)
    runner.verify(run)
    out=run/'outputs';stage=args.stage
    if (out/('draft.json' if stage=='construct' else 'refined.json')).exists():
        raise ValueError('Stage output exists; recover/review it without a model replay')
    root=run/'continuations/authorized_timeout_usdrub_01'
    if stage=='prepare':
        # Mandatory new settings container; timeout override is an independently
        # versioned execution policy, outside unchanged selected defaults.
        resolved=settings.snapshot_run(root,'worldview_creation','si',scope={'start_utc':protocol['start_inclusive_utc'],'cutoff_exclusive_utc':protocol['cutoff_exclusive_utc']},project=project)
        if (resolved['instrument_configuration_sha256']!=old_resolved['instrument_configuration_sha256']
            or resolved['effective_settings']!=old_resolved['effective_settings']):
            raise ValueError('Active USD/RUB changed; an explicit new continuation binding is required')
        copied=root/'continuation_runtime';copied.mkdir()
        shutil.copyfile(__file__,copied/'construction_authorized_timeout_usdrub_v1.py')
        executor=project/'research/llm_benchmarks/worldview_budget_execution_v5_long_timeout.py'
        shutil.copyfile(executor,copied/executor.name)
        for name in ['worldview_budget_execution_v4.py','worldview_budget_zcode_v1.py']:
            shutil.copyfile(run/'runtime/research/llm_benchmarks'/name,copied/name)
        shutil.copyfile(args.authorization,root/'authorization.json')
        plan=dict(version=VERSION,at_utc=datetime.now(timezone.utc).isoformat(),
          parent_run=str(run),parent_result=str(result_path),parent_result_sha256=sha(result_path),
          parent_protocol_sha256=sha(run/'protocol.json'),parent_preparation_manifest_sha256=sha(run/'preparation_manifest.json'),
          source_payload_sha256=sha(run/'inputs/evidence_payload.json'),authorization_sha256=sha(root/'authorization.json'),
          isolated_executor_sha256=sha(copied/executor.name),
          supplemental_dependency_hashes={name:sha(copied/name) for name in ['worldview_budget_execution_v4.py','worldview_budget_zcode_v1.py']},continuation_code_sha256=sha(copied/'construction_authorized_timeout_usdrub_v1.py'),
          effective_overrides={'timeout_seconds':3600},selected_timeout_seconds=protocol['effective_settings']['timeout_seconds'],
          max_new_attempts_per_stage=1,model='GLM-5.3',reasoning='max',prompt_changed=False,
          parent_supervisor_edited=False,parent_attempt_history_preserved=True,
          prior_uncertain_attempts=1,prior_rate_rejections=0,shared_admission_override=False,
          scope={k:protocol[k] for k in ['asset','start_inclusive_utc','cutoff_exclusive_utc']})
        runner.save(root/'plan.json',plan)
    else:
        settings.snapshot_run(root,'worldview_creation','si',resume=True,project=project)
        plan=load(root/'plan.json')
        if sha(root/'authorization.json')!=plan['authorization_sha256']:raise ValueError('Authorization changed')
    plan=load(root/'plan.json');copied=root/'continuation_runtime'
    if stage=='prepare':
        print(json.dumps({'status':'prepared_authorized_continuation','plan':str(root/'plan.json'),'new_model_calls':0}));return
    for name,expected in plan['supplemental_dependency_hashes'].items():
        if sha(copied/name)!=expected:raise ValueError('Copied executor dependency changed')
    if sha(__file__)!=plan['continuation_code_sha256']:
        raise ValueError('Continuation code differs from its frozen policy')
    if sha(copied/'worldview_budget_execution_v5_long_timeout.py')!=plan['isolated_executor_sha256']:
        raise ValueError('Continuation executor changed')
    stage_root=root/stage;stage_root.mkdir(exist_ok=False)
    modspec=importlib.util.spec_from_file_location('_authorized_long_executor',copied/'worldview_budget_execution_v5_long_timeout.py')
    executor=importlib.util.module_from_spec(modspec);sys.modules[modspec.name]=executor;modspec.loader.exec_module(executor)
    executor.dependency_hashes('zcode_cli')  # Finite complete bundle preflight before dispatch/use.
    messages=runner.messages_for(run,stage)
    frozen_config=runner.execution_config(protocol)
    extended=executor.ExecutionConfig(**{**asdict(frozen_config),'timeout_seconds':3600})
    if stage=='construct' and executor.build_body(extended,messages)!=result['request']['body']:
        raise ValueError('New attempt must use the exact frozen construction body')
    runner.save(stage_root/'dispatch_plan.json',dict(stage=stage,timeout_seconds=3600,
      plan_sha256=sha(root/'plan.json'),messages_sha256=hashlib.sha256(json.dumps(messages,sort_keys=True).encode()).hexdigest(),
      user_authorized_new_attempt=True,transport_retry_of_parent=False))
    def execute(config,outgoing,**kwargs):
        if asdict(config)!=asdict(frozen_config):raise ValueError('Frozen configuration changed')
        kwargs['root']=stage_root/'execution'
        kwargs['provenance']={**kwargs['provenance'],'continuation_version':VERSION,
          'continuation_plan_sha256':sha(root/'plan.json'),'new_attempt_authorization_sha256':sha(root/'authorization.json'),
          'prior_uncertain_request_id':result['request_id'],'timeout_override_seconds':3600}
        transport=kwargs['transport']
        def tracked_transport(payload):
            settings.mark_run_used(root,project=project)
            return transport(payload)
        kwargs['transport']=tracked_transport
        return executor.execute(extended,outgoing,**kwargs)
    try:
        output=runner.process(run,stage,None,resume=(out/f'{stage}_intent.json').exists(),execute_fn=execute,record_use=False)
        runner.save(stage_root/'completion.json',output);print(json.dumps(output))
    except Exception as exc:
        runner.save(stage_root/'local_exit.json',dict(type=type(exc).__name__,message=str(exc),
          note='Preserve response; inspect actual delivery, then recover complete JSON locally. No automatic replay.'))
        raise

if __name__=='__main__':main()
