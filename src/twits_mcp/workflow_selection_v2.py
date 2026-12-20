"""Opt-in configurations and standard snapshots without promoting active settings."""
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from . import workflow_settings as settings

CONFIGURATIONS = {'windgate-gold-v1': 'config/workflow_configurations/windgate_gold_v1.json',
                  'windgate-gold-glm-v1': 'config/workflow_configurations/windgate_gold_glm_v1_publication_pin_v2.json'}


def load(configuration=None, *, project=settings.PROJECT):
    if configuration is None:
        return settings.load_active(project=project)
    if isinstance(configuration, dict):
        return settings.validate(configuration, project=project)
    return settings.validate(settings.read(configuration), project=project)


def selected(name=None, *, project=settings.PROJECT):
    if name is None:
        return settings.load_active(project=project)
    if name not in CONFIGURATIONS:
        raise ValueError('Unknown workflow configuration: ' + name)
    return load(Path(project) / CONFIGURATIONS[name], project=project)


def snapshot(run, workflow, asset, *, configuration=None, project=settings.PROJECT, **options):
    """Reuse snapshot_run's validation/copying/sealing; only substitute its input file.

    The temporary projection contains configuration/resource bytes only. No SQL,
    keys, runtime state, inferred defaults or service endpoints are projected.
    The resulting snapshot is verified against the real immutable references.
    """
    if configuration is None:
        return settings.snapshot_run(run, workflow, asset, project=project, **options)
    config = load(configuration, project=project)
    with TemporaryDirectory(prefix='workflow-selection-') as temporary:
        root = Path(temporary)
        (root / 'config').mkdir()
        (root / settings.ACTIVE).write_bytes(settings.encoded(config))
        for resource in config['resources'].values():
            source = settings.local_path(project, resource['path'])
            target = settings.local_path(root, resource['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                continue
            try:
                os.link(source, target)
            except OSError:
                shutil.copyfile(source, target)
        settings.snapshot_run(run, workflow, asset, project=root, **options)
    return settings.verify_snapshot(run, project=project)


def freeze_runtime(run, project, *, research=False):
    """Copy source dependencies, never credential/service state, for a new runner."""
    run, project = Path(run), Path(project)
    roots = ('llm_backend', 'worldview_create', 'worldview_judge', 'src/twits_mcp')
    if research:
        roots += ('research/llm_benchmarks',)
    for folder in roots:
        sources = []
        for directory, children, names in os.walk(project / folder):
            children[:] = [n for n in children if n not in ('runtime', 'releases', 'versions', '__pycache__', 'node_modules', 'results', 'settings')]
            if folder == 'research/llm_benchmarks':children[:] = []
            sources.extend(Path(directory) / name for name in names)
        for source in sources:
            relative = source.relative_to(project)
            if (not source.is_file() or source.suffix not in ('.py', '.cjs', '.json')
                    or any(p in ('runtime', 'releases', 'versions', '__pycache__', 'node_modules') for p in relative.parts)
                    or any(p.lower() in ('_secrets', 'secrets') or p.startswith('.env') for p in relative.parts)):
                continue
            if folder == 'research/llm_benchmarks' and source.parent != project / folder:
                continue
            target = run / 'runtime' / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists():
                shutil.copyfile(source, target)


def prepare_cli(arguments=None):
    import argparse
    import importlib.util
    import sys
    from llm_backend import python_runtime
    parser = argparse.ArgumentParser(description='Offline selected-configuration preparation only')
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--configuration', type=Path, required=True)
    parser.add_argument('--configuration-sha256', required=True)
    parser.add_argument('--instrument', required=True)
    parser.add_argument('--workflow', choices=sorted(settings.WORKFLOWS), required=True)
    parser.add_argument('--start-utc', required=True)
    parser.add_argument('--end-exclusive-utc', required=True)
    parser.add_argument('--sources', type=Path)
    args = parser.parse_args(arguments)
    project = settings.PROJECT
    binding = python_runtime.select(project, args.run, new=True)
    dispatched = python_runtime.dispatch(binding, 'twits_mcp.workflow_selection',
        list(arguments) if arguments is not None else sys.argv[1:])
    if dispatched is not None:
        return dispatched
    config = load(args.configuration, project=project)
    if settings.configuration_digest(config) != args.configuration_sha256:
        raise ValueError('Selected preparation configuration mismatch')
    workflow = config['instruments'][args.instrument]['workflows'][args.workflow]
    resource = config['resources'][workflow['runner_resource']]
    path = settings.local_path(project, resource['path'])
    if resource['snapshot'] != 'copy' or not resource['path'].startswith(('worldview_create/', 'worldview_judge/')):
        raise ValueError('Selected runner must be copied workflow Python')
    spec = importlib.util.spec_from_file_location(path.parent.name + '._selected_external', path)
    runner = importlib.util.module_from_spec(spec); sys.modules[spec.name] = runner
    spec.loader.exec_module(runner)
    if args.workflow == 'worldview_judging':
        result = runner.prepare(args.run, args.instrument, args.sources, args.start_utc,
                                args.end_exclusive_utc, configuration=config, project=project)
    elif args.workflow == 'worldview_creation':
        result = runner.prepare(args.run, args.instrument, args.end_exclusive_utc,
                                start=args.start_utc, configuration=config, project=project)
    else:
        result = runner.prepare(args.run, args.instrument, args.start_utc, args.end_exclusive_utc,
                                configuration=config, project=project)
    python_runtime.record(args.run, binding)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(prepare_cli())
