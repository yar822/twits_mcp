"""Finite same-request preparation recovery after a proven download fence.

No inference, filtering, downloads, publication or service actions. Original
failed inputs/settings/diagnostics remain immutable. Normal preparation runs in
a separate child entry while dependency lookup stays in the original registry.
"""
import argparse
import json
from pathlib import Path
from types import FunctionType

from . import external_jobs as jobs

VERSION='external-readiness-recovery-v1'
DIRECTORY='source_readiness_recovery_v1'
MARKER='source_readiness_recovery.json'


def _original(request_id,registry,project):
    entry=jobs.folder(request_id,registry)
    request=jobs.read(entry/'request.json');receipt=jobs.read(entry/'receipt.json')
    jobs.validate_request(request)
    if (request['request_id']!=request_id or request['workflow']!='worldview_judging'
            or request.get('configuration_id')!='windgate-gold-glm-v1'
            or receipt.get('request_sha256')!=jobs.identity(request)
            or receipt.get('state')!='preparation_failed' or receipt.get('error_type')!='ValueError'):
        raise ValueError('Not a retained pre-execution GLM headline preparation failure')
    allowed={'request.json','receipt.json','selected_configuration.json','effective_request.json',
        'sources.jsonl','bindings','run','prepare.stdout.log','prepare.stderr.log',DIRECTORY,MARKER}
    if any(p.name not in allowed for p in entry.iterdir()):
        raise ValueError('Unexpected original preparation/delivery evidence')
    run=entry/'run'
    if any(p.name not in ('settings','inputs','preparation_failure.json') for p in run.iterdir()):
        raise ValueError('Run has a protocol/checkpoint or execution evidence; held')
    failure=jobs.read(run/'preparation_failure.json')
    if failure.get('error_type')!='ValueError' or failure.get('message')!='Source download incomplete':
        raise ValueError('Not the exact source-download readiness failure')
    if not (entry/'prepare.stderr.log').read_text(encoding='utf-8').rstrip().endswith('ValueError: Source download incomplete'):
        raise ValueError('Original diagnostic does not prove a download fence')
    allowed_inputs={'filter_exclusions.json','keyword_retrieval.json','message_filter.json',
        'original_sources.jsonl','reprint_review_evidence.json'}
    if any(p.name not in allowed_inputs for p in (run/'inputs').iterdir()):
        raise ValueError('Unexpected prepared input or execution artifacts')
    if not (run/'inputs/original_sources.jsonl').read_bytes().strip():
        raise ValueError('This recovery requires an original nonempty selection')
    resolved=jobs.settings.verify_snapshot(run,project=project)
    jobs.assert_binding(jobs.read(entry/'effective_request.json'),resolved)
    source=request['input_bindings']['sources']
    if jobs.sha(Path(source['path']))!=source['sha256'] or jobs.sha(entry/'sources.jsonl')!=source['sha256']:
        raise ValueError('Original input sources changed')
    files={str(p.relative_to(entry)):jobs.sha(p) for p in entry.rglob('*') if p.is_file()
        and p.relative_to(entry).parts[0] not in (DIRECTORY,MARKER)}
    return entry,request,resolved,files


def _readiness(request,resolved,project):
    from . import message_loader
    name=resolved['asset_settings']['message_source_resource']
    source=jobs.read(resolved['resources'][name]['path'])
    content=Path(request['input_bindings']['sources']['path']).read_bytes()
    selected=[json.loads(line) for line in content.splitlines() if line.strip()]
    result=message_loader.load_messages(jobs.settings.local_path(project,source['archive_path']),
        channel_id=source['channel_id'],source_name=source['source'],start=request['start_utc'],
        end_exclusive=request['end_exclusive_utc'],selected=selected)
    return dict(provenance_sha256=jobs.identity(result['provenance']),
        eligible=len(result['messages']),excluded=len(result['excluded']),
        scope='Shared reader readiness for the original selected hour; full normal preparation rechecks all context')


def plan(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry,request,resolved,files=_original(request_id,registry,project)
    from .workflow_selection_v2 import selected
    config=selected(request['configuration_id'],project=project)
    if jobs.settings.configuration_digest(config)!=request['expected_configuration_sha256']:
        raise ValueError('Selected configuration changed since the failed request')
    readiness=_readiness(request,resolved,project)
    if readiness['provenance_sha256']!=jobs.identity(jobs.read(entry/'run/inputs/message_filter.json')):
        raise ValueError('Accepted original source eligibility changed; no rebase')
    value=dict(version=VERSION,request_id=request_id,request_sha256=jobs.identity(request),
        original_files=files,readiness=readiness,new_model_calls=0,
        component_sha256=jobs.sha(Path(__file__)),preparation_boundary_sha256=jobs.sha(Path(jobs.__file__)),
        rule='One finite local preparation in a new child; no original request/attempt reset or inference')
    return dict(value,plan_sha256=jobs.identity(value))


def _verify(value,registry,project):
    if (value.get('version')!=VERSION or value.get('plan_sha256')!=jobs.identity({k:v for k,v in value.items() if k!='plan_sha256'})
            or value.get('component_sha256')!=jobs.sha(Path(__file__))):
        raise ValueError('Readiness recovery plan/component seal changed')
    entry,request,resolved,files=_original(value['request_id'],registry,project)
    if files!=value['original_files'] or jobs.identity(request)!=value['request_sha256']:
        raise ValueError('Original readiness failure evidence changed')
    return entry,request,resolved


def _functions(request_id,target):
    """Private function namespaces; never patch global routing or runners."""
    def folder(identifier,registry):
        return target if identifier==request_id else jobs.folder(identifier,registry)
    def clone(function,**overrides):
        value=FunctionType(function.__code__,dict(function.__globals__,**overrides),
            function.__name__,function.__defaults__,function.__closure__)
        value.__kwdefaults__=function.__kwdefaults__
        return value
    load=clone(jobs.load_job,folder=folder)
    inspect=clone(jobs.inspect_job,folder=folder,load_job=load)
    prepare=clone(jobs.prepare,folder=folder,inspect_job=inspect)
    return prepare,load,inspect


def recovered_entry(request_id,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry=jobs.folder(request_id,registry);proof=jobs.read(entry/MARKER)
    if proof.get('seal')!=jobs.identity({k:v for k,v in proof.items() if k!='seal'}):
        raise ValueError('Readiness recovery link seal changed')
    value=jobs.read(entry/DIRECTORY/'plan.json');_verify(value,registry,project)
    target=entry/DIRECTORY/'prepared'
    if (proof.get('version')!=VERSION or proof.get('plan_sha256')!=value['plan_sha256']
            or proof.get('request_sha256')!=value['request_sha256'] or proof.get('entry')!=str(target.resolve())
            or jobs.read(target/'request.json')!=jobs.read(entry/'request.json')
            or jobs.sha(entry/DIRECTORY/'component.py')!=value['component_sha256']
            or jobs.sha(entry/DIRECTORY/'external_jobs_used.py')!=value['preparation_boundary_sha256']):
        raise ValueError('Readiness recovery identity/component proof differs')
    if (target/MARKER).exists() or (target/'preparation_recovery.json').exists():
        raise ValueError('Chained readiness recovery is not supported')
    _,load,_=_functions(request_id,target)
    _,_,receipt,_,_=load(request_id,registry,project)
    if receipt['state']!='prepared':raise ValueError('Readiness recovery child is not verified prepared')
    return target


def apply(value,*,registry=jobs.REGISTRY,project=jobs.PROJECT):
    entry,request,resolved=_verify(value,registry,project)
    recovery=entry/DIRECTORY;recovery.mkdir(exist_ok=True)
    with jobs.owner(recovery/'.owner.lock'):
        if (entry/MARKER).exists():
            recovered_entry(value['request_id'],registry=registry,project=project)
            return jobs.inspect_job(value['request_id'],registry=registry,project=project)
        if jobs.sha(Path(jobs.__file__))!=value['preparation_boundary_sha256']:
            raise ValueError('Preparation boundary changed after planning')
        # A fresh shared-reader probe is mandatory; it never downloads or updates flags.
        readiness=_readiness(request,resolved,project)
        if readiness['provenance_sha256']!=value['readiness']['provenance_sha256']:
            raise ValueError('Source eligibility changed after planning; no rebase')
        for name,content in (('plan.json',value),):
            path=recovery/name
            if path.exists() and jobs.read(path)!=content:raise ValueError('Recovery workspace binding changed')
            if not path.exists():jobs.write(path,content)
        for name,source in (('component.py',Path(__file__)),('external_jobs_used.py',Path(jobs.__file__))):
            path=recovery/name
            if path.exists() and jobs.sha(path)!=jobs.sha(source):raise ValueError('Recovery component copy changed')
            if not path.exists():jobs.settings.atomic_write(path,source.read_bytes())
        target=recovery/'prepared';prepare,_,_=_functions(value['request_id'],target)
        result=prepare(request,registry=registry,project=project)['result']
        if result['state']!='prepared' or result['actions'] or result['in_flight_or_unknown_deliveries']:
            raise ValueError('Recovery child is not cleanly prepared; retained without automatic replay: '+str(result.get('preparation_error') or result['state']))
        for name in ('original_sources.jsonl','message_filter.json'):
            if jobs.sha(target/'run/inputs'/name)!=jobs.sha(entry/'run/inputs'/name):
                raise ValueError('Recovered original selection/filter provenance differs; no activation')
        proof=dict(version=VERSION,request_sha256=value['request_sha256'],plan_sha256=value['plan_sha256'],
            entry=str(target.resolve()),new_model_calls=0)
        jobs.write(entry/MARKER,dict(proof,seal=jobs.identity(proof)))
        return jobs.inspect_job(value['request_id'],registry=registry,project=project)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('plan','apply'))
    parser.add_argument('--request-id')
    parser.add_argument('--plan',type=Path)
    parser.add_argument('--registry',type=Path,default=jobs.REGISTRY)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.command=='plan':
        if not args.request_id:parser.error('Plan requires --request-id')
        result=plan(args.request_id,registry=args.registry)
    else:
        if not args.plan:parser.error('Apply requires --plan')
        result=apply(jobs.read(args.plan),registry=args.registry)
    if args.output:
        if args.output.exists() and jobs.read(args.output)!=result:raise ValueError('Refusing to overwrite recovery evidence')
        if not args.output.exists():jobs.write(args.output,result)
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':main()
