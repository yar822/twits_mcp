"""Stable construction launcher: new preparation follows settings; saved jobs use frozen code."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

PROJECT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def selected_runner(instrument, *, project=PROJECT):
    from twits_mcp import workflow_settings as settings
    active = settings.load_active(project=project)
    if instrument not in active['instruments']:
        raise ValueError('No construction settings for instrument: ' + instrument)
    workflow = active['instruments'][instrument]['workflows']['worldview_creation']
    name = workflow.get('runner_resource')
    if not name or name not in workflow['resources']:
        raise ValueError('Instrument must explicitly select a construction runner')
    entry = active['resources'][name]
    path = settings.local_path(project, entry['path'])
    if entry['snapshot'] != 'copy' or not entry['path'].startswith('worldview_create/') or path.suffix != '.py':
        raise ValueError('Construction runner must be copied Python under worldview_create/')
    if sha(path) != entry['sha256']:
        raise ValueError('Selected construction runner hash mismatch')
    spec = importlib.util.spec_from_file_location('worldview_create._selected_' + entry['sha256'], path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    if any(not callable(getattr(module, key, None)) for key in ('prepare','verify','process','finalize')):
        raise ValueError('Selected construction runner interface mismatch')
    return module


def frozen_action(run, action, *, key_file=None, resume=False):
    """Never reads active configuration or imports mutable runner code."""
    run = Path(run).resolve()
    manifest_path = run / 'preparation_manifest.json'
    if sha(manifest_path) != (run / 'preparation_manifest.sha256').read_text().strip():
        raise ValueError('Preparation manifest hash mismatch')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    if 'runtime/bootstrap.py' not in manifest['files']:
        raise ValueError('Saved job has no frozen construction bootstrap')
    for name, expected in manifest['files'].items():
        path = (run / name).resolve()
        if not path.is_relative_to(run) or sha(path) != expected:
            raise ValueError('Frozen construction file changed: ' + name)
    from llm_backend.python_runtime import executable_for_run
    command = [executable_for_run(run), '-I', str(run / 'runtime/bootstrap.py'), str(run), action]
    if key_file is not None:
        command += ['--key-file', str(Path(key_file).resolve())]
    if resume:
        command += ['--resume']
    return subprocess.run(command, cwd=run / 'runtime', check=False).returncode


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    prepare = sub.add_parser('prepare')
    prepare.add_argument('--run', type=Path, required=True)
    prepare.add_argument('--instrument', required=True)
    prepare.add_argument('--cutoff-exclusive-utc', required=True)
    prepare.add_argument('--start-utc')
    prepare.add_argument('--overrides', type=Path)
    prepare.add_argument('--parent-run', type=Path, help='Audited absent-delivery continuation, supported runners only')
    for action in ('verify','status','construct','refine','finalize','resume'):
        command = sub.add_parser(action)
        command.add_argument('--run', type=Path, required=True)
        if action in ('construct','refine','resume'):
            command.add_argument('--key-file', type=Path)
        if action == 'resume':
            command.add_argument('--stage', choices=('construct','refine'), required=True)
    args = parser.parse_args(arguments)
    if args.action == 'prepare':
        from llm_backend import python_runtime
        binding = python_runtime.select(PROJECT, args.run, new=True)
        dispatched = python_runtime.dispatch(binding, 'worldview_create.job',
            list(arguments) if arguments is not None else sys.argv[1:])
        if dispatched is not None:
            return dispatched
        runner = selected_runner(args.instrument)
        result = runner.prepare(args.run, args.instrument, args.cutoff_exclusive_utc, start=args.start_utc,
            overrides=json.loads(args.overrides.read_text(encoding='utf-8')) if args.overrides else None,
            **({'parent_run': args.parent_run} if args.parent_run else {}))
        python_runtime.record(args.run, binding)
        print(json.dumps(result, ensure_ascii=False))
        return 0
    return frozen_action(args.run, args.stage if args.action == 'resume' else args.action,
        key_file=getattr(args, 'key_file', None), resume=args.action == 'resume')


if __name__ == '__main__':
    raise SystemExit(main())
