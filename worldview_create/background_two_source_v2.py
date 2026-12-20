"""Frozen two-source Background orchestration over the existing Relay runner.

Preparation is offline. Source partitions use identical prompts and sequential
source phases, each inheriting the configured workers and shared API admission.
"""
import argparse
import json
from pathlib import Path
import sys

from llm_backend.files import save
from twits_mcp import workflow_settings as settings
from twits_mcp.workflow_selection import snapshot, freeze_runtime, load
from worldview_judge.unattended_state_v2 import run_lock
from . import evidence_selection as selection
from . import background_job_universal_v14 as child

VERSION = 'background-two-source-v2-configured'


def child_configuration(config, source, asset):
    """Project explicit parent resources; never borrow an instrument's defaults."""
    cfg = json.loads(json.dumps(config))
    original = cfg['instruments'][asset]
    workflow = original['workflows']['asset_background']
    binding = workflow['asset_settings']['sources'][source]
    aliases = workflow['asset_settings']['child_resource_aliases']
    resources = {name:cfg['resources'][resource] for name,resource in aliases.items()}
    resources['message_loader'] = cfg['resources'][binding['loader_resource']]
    resources['source_profile'] = cfg['resources'][binding['source_resource']]
    resources['candidate_profile'] = cfg['resources'][binding['candidate_resource']]
    # Keep every selected loader dependency, even if not accessed by preparation.
    for resource in workflow['resources']:
        resources.setdefault(resource,cfg['resources'][resource])
    projected = dict(version='universal-background-selection-v1',validation_status=workflow['validation_status'],
        resources=list(resources),defaults=workflow['defaults'],contracts=[],
        runner_resource='background_runner_universal_v1',
        asset_settings=dict(instrument=workflow['asset_settings']['instrument'],source=source,message_source_resource='source_profile',candidate_profile_resource='candidate_profile'))
    entry = {**original,'workflows':{**original['workflows'],'asset_background':projected}}
    return {**cfg,'resources':resources,'instruments':{asset:entry}}


def prepare(run, instrument, start, end, *, configuration=None, project=settings.PROJECT):
    config = load(configuration,project=project)
    workflow = config['instruments'][instrument]['workflows']['asset_background']
    if workflow['asset_settings'].get('selection_mode') != 'explained_response_only' or (workflow['defaults']['backend'],workflow['defaults']['model'],workflow['defaults']['reasoning']) != ('zcode_cli','GLM-5.3','low'):
        raise ValueError('Explicit response-only / GLM-5.3 Low configuration required')
    if config['resources'][workflow['runner_resource']]['sha256'] != selection.sha(__file__):
        raise ValueError('Selected two-source runner differs')
    if set(workflow['asset_settings']['sources']) != {'marketfeed','markettwits'}:
        raise ValueError('Exactly MarketFeed and MarketTwits must be bound')
    run = Path(run).resolve()
    scope = dict(start_utc=start,end_exclusive_utc=end,cutoff_exclusive_utc=end)
    snapshot(run,'asset_background',instrument,configuration=config,project=project,scope=scope)
    partitions = []; prompt_hash = None
    for source in ('markettwits','marketfeed'):
        folder = run / 'sources' / source
        child.prepare(folder,instrument,start,end,configuration=child_configuration(config,source,instrument),project=project)
        p = child.verify(folder)
        current_hash = selection.sha(folder / 'selection/selection_prompt.txt')
        if prompt_hash is not None and current_hash != prompt_hash:
            raise ValueError('Source prompts must be identical')
        prompt_hash = current_hash
        partitions.append(dict(source=source,path=folder.relative_to(run).as_posix(),protocol_sha256=selection.sha(folder/'protocol.json'),candidate_count=p['total_sources']))
    freeze_runtime(run,project)
    bootstrap = """import sys,json,hashlib
from pathlib import Path
run=Path(sys.argv[1]).resolve()
raw=(run/'protocol.json').read_bytes()
if hashlib.sha256(raw).hexdigest()!=(run/'protocol.sha256').read_text().strip():raise ValueError('Protocol changed')
sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
from worldview_create.background_two_source_v2 import process
result=process(run,resume=sys.argv[2]=='resume')
print(json.dumps(result))
raise SystemExit(2 if result['pending'] else 0)
"""
    (run/'runtime/two_source_bootstrap.py').write_text(bootstrap,encoding='utf8')
    protocol = dict(version=VERSION,workflow_version=workflow['version'],asset=instrument,project=str(Path(project).resolve()),
        prompt_version=workflow['asset_settings']['prompt_version'],asset_profile_version=workflow['asset_settings']['asset_profile_version'],
        prompt_sha256=prompt_hash,scope=scope,partitions=partitions,
        total_sources=sum(p['candidate_count'] for p in partitions),source_execution='sequential_source_phases_shared_relay',
        published=False,new_model_calls=0,
        frozen_files={p.relative_to(run).as_posix():selection.sha(p) for p in run.rglob('*') if p.is_file() and '__pycache__' not in p.parts})
    save(run/'protocol.json',protocol);(run/'protocol.sha256').write_text(selection.sha(run/'protocol.json'))
    return dict(status='prepared',candidate_count=protocol['total_sources'],sources={p['source']:p['candidate_count'] for p in partitions},new_model_calls=0)


def verify(run):
    run = Path(run).resolve()
    if selection.sha(run/'protocol.json') != (run/'protocol.sha256').read_text().strip():
        raise ValueError('Two-source protocol changed')
    protocol = settings.read(run/'protocol.json')
    if protocol['version'] != VERSION:
        raise ValueError('Unsupported two-source run')
    for name,h in protocol['frozen_files'].items():
        path = (run/name).resolve()
        if not path.is_relative_to(run) or selection.sha(path) != h:
            raise ValueError('Frozen two-source dependency changed')
    settings.verify_snapshot(run,project=protocol['project'])
    for entry in protocol['partitions']:
        folder = run/entry['path'];child.verify(folder)
        if selection.sha(folder/'protocol.json') != entry['protocol_sha256'] or selection.sha(folder/'selection/selection_prompt.txt') != protocol['prompt_sha256']:
            raise ValueError('Source binding or prompt changed')
    return protocol


def process(run, *, resume=False):
    run = Path(run).resolve();protocol = verify(run)
    folder = run/'execution';folder.mkdir(exist_ok=True)
    with run_lock(folder):
        if (folder/'started.json').exists() != resume:
            raise ValueError('Use explicit run/resume; do not duplicate a live run')
        if (run/'summary.json').exists():
            summary=settings.read(run/'summary.json')
            if any(selection.sha(run/name)!=h for name,h in summary['files'].items()):
                raise ValueError('Combined outputs changed')
            return summary
        if not resume:save(folder/'started.json',dict(at_utc=settings.now()))
        try:
            settings.mark_run_used(run,project=protocol['project'])
        except Exception as exc:
            save(run/'usage_tracking_warning.json',dict(error_type=type(exc).__name__))
        accepted=[];pending=[];summaries={};seen=set()
        for entry in protocol['partitions']:
            source=entry['source'];part=run/entry['path']
            # Child resume consumes only its frozen checkpoint, never newer SQL flags.
            summaries[source]=child.process(part,resume=(part/'execution/started.json').exists())
            for name,output in [('decisions.jsonl',accepted),('pending.jsonl',pending)]:
                for row in selection.rows(part/name):
                    sid=row['source_id']
                    if not sid.startswith(source+':') or sid in seen:
                        raise ValueError('Cross-source ID collision or wrong source')
                    seen.add(sid);output.append(row)
        if len(seen)!=protocol['total_sources']:
            raise ValueError('Combined output does not cover frozen inputs')
        selection.write_rows(run/'decisions.jsonl',accepted);selection.write_rows(run/'pending.jsonl',pending)
        from collections import Counter
        summary=dict(version=VERSION,prompt_version=protocol['prompt_version'],status='completed' if not pending else 'completed_with_unresolved',
            candidate_count=len(seen),accepted=len(accepted),pending=len(pending),counts=dict(Counter(r['decision'] for r in accepted)),
            sources={s:{k:v for k,v in x.items() if k!='files'} for s,x in summaries.items()},published=False,
            files={name:selection.sha(run/name) for name in ['decisions.jsonl','pending.jsonl']})
        save(run/'summary.json',summary)
        return summary


def main():
    from llm_backend import python_runtime
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','run','resume','status'])
    p.add_argument('--run',type=Path,required=True);p.add_argument('--instrument');p.add_argument('--start-utc');p.add_argument('--end-exclusive-utc');args=p.parse_args()
    if args.action=='prepare':
        if not args.instrument or not args.start_utc or not args.end_exclusive_utc:p.error('Explicit instrument and date scope required')
        binding=python_runtime.select(settings.PROJECT,args.run,new=True)
        dispatched=python_runtime.dispatch(binding,'worldview_create.background_two_source_v2',sys.argv[1:])
        if dispatched is not None:return dispatched
        result=prepare(args.run,args.instrument,args.start_utc,args.end_exclusive_utc);python_runtime.record(args.run,binding);print(json.dumps(result));return 0
    protocol=verify(args.run)
    if args.action=='status':print(json.dumps(dict(status='verified',candidate_count=protocol['total_sources'],new_model_calls=0)));return 0
    import subprocess
    return subprocess.run([python_runtime.executable_for_run(args.run),'-I',str(args.run.resolve()/'runtime/two_source_bootstrap.py'),str(args.run.resolve()),args.action],check=False).returncode


if __name__=='__main__':raise SystemExit(main())
