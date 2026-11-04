"""Manage versioned file-only worldview workflows. Never starts services or schedules jobs."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

from . import worldview_store as store
from .worldview_timing import refresh_windows, bind_windows


def run_version(kind, version, argv, *, project=store.PROJECT):
    base = store.verify_version(kind, version, project=project)
    if '--output' not in argv:
        raise ValueError('Supply --output worldview_'+kind+'/results/asset/run_name')
    output = Path(argv[argv.index('--output')+1]).resolve()
    relative = output.relative_to((store.root_for(kind,project)/'results').resolve())
    if len(relative.parts)!=2:
        raise ValueError('Use results/asset/run_name; legacy output directories are not overwritten')
    if (output/'manifest.json').exists() and store.read(output/'manifest.json').get('worldview_id'):
        raise ValueError('Accepted worldview is immutable; choose a new run name')
    entry = 'prepare.py' if kind=='judge' and argv[:1]==['prepare'] else 'harness.py'
    if entry=='prepare.py':
        argv=argv[1:]
        if '--profile' not in argv: argv=[*argv,'--profile',str(base/'gold.json')]
    elif kind=='create' and argv[:1]==['prepare'] and '--profile' not in argv:
        raise ValueError('Select an asset profile explicitly with --profile inside the version bundle')
    spec = importlib.util.spec_from_file_location('twits_mcp._versioned_'+kind, base/entry)
    module = importlib.util.module_from_spec(spec)
    # Dataclass implementations consult sys.modules while the snapshot loads.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    if not callable(getattr(module,'main',None)):
        raise ValueError('This historical transformation bundle has no executable CLI; use its preserved Python functions')
    previous = sys.argv
    try:
        sys.argv = [str(base/'harness.py'), *argv]
        module.main()
    finally:
        sys.argv = previous
    if output.exists():
        if kind=='judge' and (output/'experiment.json').exists():
            from worldview_judge.experiments import seal
            return seal(output, version, project=project)
        return store.seal_run(kind, output, version, project=project)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    commands=parser.add_subparsers(dest='action',required=True)
    listing=commands.add_parser('list');listing.add_argument('--asset')
    getting=commands.add_parser('get');getting.add_argument('worldview_id')
    importing=commands.add_parser('import')
    importing.add_argument('--asset',required=True);importing.add_argument('--version',required=True)
    importing.add_argument('--source',type=Path,required=True)
    importing.add_argument('--companion',type=Path,action='append',default=[])
    importing.add_argument('--parent')
    plan=commands.add_parser('plan-refresh')
    plan.add_argument('--asset',required=True);plan.add_argument('--creation-version',required=True)
    plan.add_argument('--start',required=True);plan.add_argument('--end-exclusive',required=True)
    plan.add_argument('--refresh',choices=('weekly','monthly'),default='weekly')
    plan.add_argument('--history-months',type=int,default=6)
    plan.add_argument('--timing-mode',choices=('retrospective','as_available'),default='retrospective')
    run=commands.add_parser('run')
    run.add_argument('--kind',choices=('create','judge'),required=True)
    run.add_argument('--version',required=True)
    run.add_argument('arguments',nargs=argparse.REMAINDER)
    args=parser.parse_args()
    if args.action=='list': result=store.list_worldviews(args.asset)
    elif args.action=='get':
        document,manifest=store.get_worldview(args.worldview_id);result={'manifest':manifest,'worldview':document}
    elif args.action=='import':
        result=store.import_worldview(args.asset,args.version,args.source,companions=args.companion,parent=args.parent)
    elif args.action=='plan-refresh':
        artifacts=[a for a in store.list_worldviews(args.asset) if a['creation_version']==args.creation_version]
        windows=refresh_windows(args.start,args.end_exclusive,refresh=args.refresh,history_months=args.history_months)
        result={'asset':args.asset,'creation_version':args.creation_version,'new_model_calls':0,
                'segments':bind_windows(windows,artifacts,mode=args.timing_mode)}
    else:
        argv=args.arguments[1:] if args.arguments[:1]==['--'] else args.arguments
        result=run_version(args.kind,args.version,argv)
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
