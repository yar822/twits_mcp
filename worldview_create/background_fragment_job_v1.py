"""Finite local-only recovery of a frozen Background run; no model executor."""
from collections import Counter
import json
from pathlib import Path

from twits_mcp import workflow_settings as settings
from twits_mcp.workflow_selection import snapshot,freeze_runtime
from . import evidence_selection as selection
from .background_fragment_recovery_v1 import recover,VERSION as RECOVERY

VERSION='background-local-fragment-job-v1'


def finish(parent,target):
    from .background_job_universal_v14 import verify
    parent,target=Path(parent).resolve(),Path(target).resolve()
    original=verify(parent);project=Path(original['project'])
    old=settings.read(parent/'summary.json')
    sources=settings.read(parent/'selection/inputs.json')['sources'];by_id={r['source_id']:r for r in sources}
    accepted=selection.rows(parent/'decisions.jsonl');pending=selection.rows(parent/'pending.jsonl')
    if len(pending)!=20 or len(accepted)!=599 or len(sources)!=619:raise ValueError('Unexpected recovery scope')
    if any(r.get('correction_attempts')!=3 for r in pending):raise ValueError('Do not reset correction budgets')
    outcome_path=parent/'execution/attempts/correction_3_00000.outcome.json'
    outcome=settings.read(outcome_path)
    if set(outcome['source_ids'])!={r['source_id'] for r in pending}:raise ValueError('Final attempt scope mismatch')
    request=parent/'execution/requests/requests'/outcome['request_id']
    attempt=settings.read(request/'attempt.json');metadata=settings.read(request/'attempt/response_metadata.json')
    if (attempt.get('http_status')!=200 or attempt.get('timed_out') or attempt.get('delivery_status')!='http_response_received'
            or metadata.get('stop_reason')!='end_turn'):raise ValueError('Not a completed model response')
    batch=[by_id[sid] for sid in outcome['source_ids']]
    actual=settings.read(request/'request.json')['request']['body']
    payload=json.loads(next(m['content'] for m in actual['messages'] if m['role']=='user'))
    if selection.headline_payload(batch)!=payload:raise ValueError('Original request/text/ID mismatch')
    from .background_recovery_v1 import CORRECTION_INSTRUCTIONS
    prompt=(parent/'selection/selection_prompt.txt').read_text(encoding='utf8')
    if next(m['content'] for m in actual['messages'] if m['role']=='system')!=prompt+CORRECTION_INSTRUCTIONS:
        raise ValueError('Final corrective prompt differs')
    response=request/'attempt/response_text.txt'
    result=recover(response.read_text(encoding='utf8'),batch)
    # Freeze the original run configuration, not newer active choices or SQL flags.
    config=settings.read(parent/'settings/active_workflows.json')
    for name,file in [('fragment_recovery_job',Path(__file__)),('fragment_recovery_implementation',Path(__file__).with_name('background_fragment_recovery_v1.py'))]:
        config['resources'][name]=dict(path=file.relative_to(project).as_posix(),sha256=selection.sha(file),snapshot='copy')
    workflow=config['instruments']['btc']['workflows']['asset_background']
    workflow['resources']=list(dict.fromkeys(workflow['resources']+['fragment_recovery_job','fragment_recovery_implementation']))
    workflow['runner_resource']='fragment_recovery_job'
    workflow['validation_status']='local_recovery_only_no_model_calls'
    snapshot(target,'asset_background','btc',configuration=config,project=project,scope=old['scope'])
    freeze_runtime(target,project)
    try:settings.mark_run_used(target,project=project)
    except Exception as exc:(target/'usage_tracking_warning.json').write_bytes(settings.encoded(dict(error_type=type(exc).__name__)))
    evidence=target/'evidence';evidence.mkdir()
    for name,file in [('response_text.txt',response),('response_metadata.json',request/'attempt/response_metadata.json'),
                      ('final_outcome.json',outcome_path),('parent_summary.json',parent/'summary.json')]:
        (evidence/name).write_bytes(file.read_bytes())
    (evidence/'recovery_proof.json').write_bytes(settings.encoded(result['proof']))
    available=settings.now();existing={r['source_id']:r for r in accepted}
    for row in result['valid']:
        sid=row['source_id']
        if sid in existing:raise ValueError('Never overwrite an accepted judgment')
        existing[sid]={**by_id[sid],**row,'execution_request_id':outcome['request_id'],
            'selection_available_at_utc':available,'original_response_available_at_utc':attempt['available_at_utc'],
            'correction_attempts':3,'local_recovery':dict(version=RECOVERY,proof_sha256=selection.sha(evidence/'recovery_proof.json'))}
    combined=[existing[r['source_id']] for r in sources]
    if len(combined)!=619 or any(existing[r['source_id']]!=r for r in accepted):raise ValueError('Parent accepted rows changed')
    selection.write_rows(target/'decisions.jsonl',combined);selection.write_rows(target/'pending.jsonl',[])
    summary={**old,'status':'completed','pending':0,'accepted':619,'newly_judged_count':573,
        'counts':dict(Counter(r['decision'] for r in combined)),'available_at_utc':available,
        'parent_completed_preserved':599,'locally_recovered':20,'new_model_calls':0,'recovery_version':RECOVERY,
        'files':{name:selection.sha(target/name) for name in ('decisions.jsonl','pending.jsonl')}}
    (target/'summary.json').write_bytes(settings.encoded(summary))
    protocol=dict(version=VERSION,parent=parent.relative_to(project).as_posix(),project=str(project),
        parent_protocol_sha256=selection.sha(parent/'protocol.json'),
        parent_files={name:selection.sha(parent/name) for name in ('summary.json','decisions.jsonl','pending.jsonl')},
        original_request_id=outcome['request_id'],response_sha256=selection.sha(response),
        original_correction_budget=3,new_model_calls=0,frozen_original_ids=[r['source_id'] for r in sources],
        output_files={p.relative_to(target).as_posix():selection.sha(p) for p in target.rglob('*') if p.is_file() and '__pycache__' not in p.parts})
    (target/'protocol.json').write_bytes(settings.encoded(protocol))
    (target/'protocol.sha256').write_text(selection.sha(target/'protocol.json'))
    return summary


def verify_output(target,parent):
    target,parent=Path(target).resolve(),Path(parent).resolve()
    if selection.sha(target/'protocol.json')!=(target/'protocol.sha256').read_text().strip():raise ValueError('Recovery protocol changed')
    protocol=settings.read(target/'protocol.json')
    if protocol['version']!=VERSION:raise ValueError('Unknown local recovery')
    settings.verify_snapshot(target,project=protocol['project'])
    for name,expected in protocol['output_files'].items():
        if selection.sha(target/name)!=expected:raise ValueError('Recovery artifact changed')
    if selection.sha(parent/'protocol.json')!=protocol['parent_protocol_sha256']:raise ValueError('Parent protocol changed')
    for name,expected in protocol['parent_files'].items():
        if selection.sha(parent/name)!=expected:raise ValueError('Parent output changed')
    return settings.read(target/'summary.json')


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(finish(args.parent,args.output)))
