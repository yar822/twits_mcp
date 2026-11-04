"""Stable finite job launcher: new jobs follow active settings; resume follows frozen code."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

PROJECT=Path(__file__).resolve().parents[1]


def read(path):return json.loads(Path(path).read_bytes())
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def selected_runner(instrument, *, project=PROJECT):
    from twits_mcp import workflow_settings as settings
    project=Path(project).resolve();active=settings.load_active(project=project)
    if instrument not in active['instruments'] or 'worldview_judging' not in active['instruments'][instrument]['workflows']:
        raise ValueError('No judging settings for instrument: '+instrument)
    workflow=active['instruments'][instrument]['workflows']['worldview_judging']
    name=workflow.get('runner_resource')
    if not name or name not in workflow['resources']:raise ValueError('Instrument does not explicitly select a job runner')
    entry=active['resources'][name];path=settings.local_path(project,entry['path'])
    if path.suffix!='.py' or not entry['path'].startswith('worldview_judge/') or entry['snapshot']!='copy':
        raise ValueError('Selected runner must be copied Python code under worldview_judge/')
    expected=entry['sha256']
    if sha(path)!=expected:raise ValueError('Selected runner hash mismatch')
    spec=importlib.util.spec_from_file_location('worldview_judge._selected_job_'+expected,path)
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module
    try:spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name,None);raise
    if any(not callable(getattr(module,name,None))for name in ('prepare','launch','status')):
        raise ValueError('Selected runner does not implement the job interface')
    return module


def frozen_protocol(run):
    run=Path(run).resolve()
    if sha(run/'protocol.json')!=(run/'protocol.sha256').read_text().strip():
        raise ValueError('Frozen protocol hash mismatch')
    protocol=read(run/'protocol.json')
    for name,expected in protocol['frozen_files'].items():
        path=(run/name).resolve()
        if not path.is_relative_to(run)or sha(path)!=expected:
            raise ValueError('Frozen job hash mismatch: '+name)
    if 'runtime/bootstrap.py'not in {name.replace('\\','/')for name in protocol['frozen_files']}:
        raise ValueError('Job has no frozen executable bootstrap')
    return protocol


def resume(run,key_file=None):
    run=Path(run).resolve();frozen_protocol(run)
    from llm_backend.python_runtime import executable_for_run
    command=[executable_for_run(run),'-I',str(run/'runtime/bootstrap.py'),str(run)]
    if key_file is not None:command.extend(['--key-file',str(Path(key_file).resolve())])
    return subprocess.run(command,cwd=run/'runtime',check=False).returncode


def status(run):
    run=Path(run).resolve();protocol=frozen_protocol(run)
    with sqlite3.connect((run/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as db:
        counts=dict(db.execute('SELECT status,COUNT(*) FROM sources GROUP BY status').fetchall())
    return dict(version=protocol['version'],instrument=protocol['asset'],counts=counts,
        applied_settings=protocol['effective_settings'],report=str(run/'REPORT.md'),new_model_calls=0)


def main(arguments=None):
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest='command',required=True)
    for name in ('prepare','run'):
        cmd=sub.add_parser(name);cmd.add_argument('--run',type=Path,required=True)
        cmd.add_argument('--instrument','--asset',dest='instrument',required=True)
        cmd.add_argument('--sources',type=Path,required=True);cmd.add_argument('--start-utc',required=True)
        cmd.add_argument('--end-exclusive-utc',required=True);cmd.add_argument('--overrides',type=Path)
        cmd.add_argument('--key-file',type=Path)
    cmd=sub.add_parser('resume');cmd.add_argument('--run',type=Path,required=True);cmd.add_argument('--key-file',type=Path)
    cmd=sub.add_parser('status');cmd.add_argument('--run',type=Path,required=True)
    args=parser.parse_args(arguments)
    try:
        from llm_backend import python_runtime
        binding = python_runtime.select(PROJECT, args.run, new=True) if args.command in ('prepare','run') else None
        if binding:
            dispatched = python_runtime.dispatch(binding, 'worldview_judge.job',
                list(arguments) if arguments is not None else sys.argv[1:])
            if dispatched is not None:return dispatched
        if args.command=='resume':return resume(args.run,args.key_file)
        if args.command=='status':print(json.dumps(status(args.run),indent=2));return 0
        driver=selected_runner(args.instrument)
        driver.prepare(args.run,args.instrument,args.sources,args.start_utc,args.end_exclusive_utc,
            overrides=read(args.overrides)if args.overrides else None)
        python_runtime.record(args.run, binding)
        if args.command=='prepare':
            print(json.dumps(dict(status='prepared',runner=driver.VERSION,new_model_calls=0)));return 0
        return driver.launch(args.run,args.key_file)
    except Exception as exc:
        # Model transport errors are handled/redacted inside the frozen worker.
        diagnostic=dict(status='failed',error_type=type(exc).__name__,error=str(exc),new_model_calls=0)
        print(json.dumps(diagnostic));return 3


if __name__=='__main__':raise SystemExit(main())
