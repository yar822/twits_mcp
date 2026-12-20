"""Audited local recovery of the proven pre-selection GLM resolver failure."""
from pathlib import Path
import json
from . import external_jobs as jobs

VERSION='external-preparation-recovery-v1'
ERROR='Unknown workflow configuration: windgate-gold-glm-v1'


def plan(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry=jobs.folder(request_id,registry)
    request=jobs.read(entry/'request.json');receipt=jobs.read(entry/'receipt.json')
    jobs.validate_request(request)
    if (request['request_id']!=request_id or request['workflow']!='asset_background'
            or request.get('configuration_id')!='windgate-gold-glm-v1'
            or receipt!={'request_sha256':jobs.identity(request),'state':'preparation_failed',
                         'error_type':'ValueError','error':ERROR}):
        raise ValueError('Not the proven pre-execution GLM resolver failure')
    allowed={'request.json','receipt.json','preparation_recovery_v1','preparation_recovery.json'}
    if any(p.name not in allowed for p in entry.iterdir()):
        raise ValueError('Prior preparation or delivery evidence exists; recovery held')
    from .workflow_selection_v2 import selected
    config=selected(request['configuration_id'],project=project)
    if jobs.settings.configuration_digest(config)!=request['expected_configuration_sha256']:
        raise ValueError('Recovery configuration differs from original request')
    workflow=config['instruments'][request['instrument']]['workflows'][request['workflow']]
    if {n:config['resources'][n]['sha256'] for n in workflow['resources']}!=request['input_bindings']['resources']:
        raise ValueError('Recovery resource pins differ')
    result=dict(version=VERSION,request_id=request_id,request_sha256=jobs.identity(request),
        original_files={n:jobs.sha(entry/n) for n in ('request.json','receipt.json')},
        configuration_sha256=request['expected_configuration_sha256'],new_model_calls=0,
        reason='Original resolver rejected the configuration before creating any run or dispatch')
    return jobs.envelope('preparation-recovery-plan',dict(result,plan_sha256=jobs.identity(result)))


def recovered_registry(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry=jobs.folder(request_id,registry)
    proof=jobs.read(entry/'preparation_recovery.json');seal=proof.pop('seal')
    expected=plan(request_id,registry=registry,project=project)['result']
    target=entry/'preparation_recovery_v1/registry'
    if (jobs.identity(proof)!=seal or proof['version']!=VERSION
            or proof['request_sha256']!=expected['request_sha256']
            or proof['original_files']!=expected['original_files']
            or proof['plan_sha256']!=expected['plan_sha256']
            or proof['registry']!=str(target.resolve())):
        raise ValueError('Preparation recovery seal/original evidence changed')
    child=jobs.folder(request_id,target)
    if (child/'preparation_recovery.json').exists():
        raise ValueError('Chained preparation redirects are not permitted')
    if jobs.read(child/'request.json')!=jobs.read(entry/'request.json'):
        raise ValueError('Recovered preparation changed the original request')
    return target


def apply(request_id,action,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    jobs.exact(action,('version','request_id','plan_sha256'))
    expected=plan(request_id,registry=registry,project=project)['result']
    if action!=dict(version=VERSION,request_id=request_id,plan_sha256=expected['plan_sha256']):
        raise ValueError('Recovery action does not match the exact read-only plan')
    entry=jobs.folder(request_id,registry)
    if (entry/'preparation_recovery.json').exists():
        recovered_registry(request_id,registry=registry,project=project)
        return jobs.inspect_job(request_id,registry=registry,project=project)
    recovery=entry/'preparation_recovery_v1';recovery.mkdir(exist_ok=True)
    target=recovery/'registry'
    view=jobs.prepare(jobs.read(entry/'request.json'),registry=target,project=project)
    if view['result']['state']!='prepared' or view['result']['actions'] or view['result']['in_flight_or_unknown_deliveries']:
        raise ValueError('Recovery preparation is not cleanly prepared; retain it without replay')
    proof=dict(version=VERSION,request_sha256=expected['request_sha256'],original_files=expected['original_files'],
        plan_sha256=expected['plan_sha256'],registry=str(target.resolve()),new_model_calls=0)
    payload=dict(proof,seal=jobs.identity(proof))
    path=entry/'preparation_recovery.json'
    if path.exists():
        if jobs.read(path)!=payload:raise ValueError('Another recovery claim differs')
    else:
        jobs.write(path,payload)  # Atomic publication: readers never see partial JSON.
    return jobs.inspect_job(request_id,registry=registry,project=project)
