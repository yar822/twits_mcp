"""Prepare the selected native weekly Judge with an exact local Background binding."""
import argparse
from pathlib import Path
import sys
from unittest.mock import patch

from llm_backend import python_runtime
from twits_mcp import workflow_selection, workflow_settings as settings
from twits_mcp.weekly_wind_background_v1 import snapshot
from twits_mcp.weekly_wind_inputs import workflow, workflow_identity
from worldview_create import background_publication

from .job import selected_runner


def prepare(run, asset, source, plan, *, project=settings.PROJECT):
    owner_project = Path(project).resolve()
    active, selected, original = workflow(project, asset, 'worldview_judging', plan['active_workflow_sha256'])
    replacements = {}
    local = set()
    for item in plan['local_background'].values():
        key = item['resource_key']
        ref = {field: item[field] for field in ('path', 'sha256')}
        if all(original[key][field] == ref[field] for field in ref):
            continue
        descriptor, _, _ = snapshot(ref, project=project)
        if descriptor['published_at_utc'] is not None:
            raise ValueError('Native weekly override requires a locally accepted Background extension')
        parent = {field: original[key][field] for field in ('path', 'sha256')}
        while descriptor.get('schema') == 'weekly-cumulative-background-v1':
            ref_parent = descriptor['parent']
            if ref_parent == parent:
                break
            descriptor, _, _ = snapshot(ref_parent, project=project)
        else:
            raise ValueError('Native weekly Background does not extend the selected Judge input')
        replacements[key] = {**original[key], **ref}
        local.add((ref['path'], ref['sha256']))
    effective = original | replacements
    if not replacements or workflow_identity(selected, effective) != plan['workflow_sha256']:
        raise ValueError('Weekly native Judge effective workflow binding changed')
    config = dict(active, resources=active['resources'] | replacements)
    original_snapshot = settings.snapshot_run
    public_read = background_publication.read_snapshot

    def snapshot_run(target, name, instrument, *, project=settings.PROJECT, **options):
        if Path(project).resolve() != owner_project:
            return original_snapshot(target, name, instrument, project=project, **options)
        if (target, name, instrument) != (run, 'worldview_judging', asset):
            raise ValueError('Unexpected workflow in local weekly Judge preparation')
        return workflow_selection.snapshot(target, name, instrument, configuration=config, project=project, **options)

    def read_background(ref, *, project=settings.PROJECT):
        if (ref['path'], ref['sha256']) in local:
            return snapshot(ref, project=project)
        return public_read(ref, project=project)

    # This subprocess runs preparation only. The native runtime is frozen and resumed normally.
    with patch.object(settings, 'load_active', return_value=config), patch.object(settings, 'snapshot_run', snapshot_run), \
            patch.object(background_publication, 'read_snapshot', read_background):
        driver = selected_runner(asset, project=project)
        return driver.prepare(run, asset, source, plan['start_utc'], plan['end_exclusive_utc'], project=project)


def main(arguments=None):
    from twits_mcp.weekly_wind_preparation import sealed_read

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--asset', choices=('btc', 'mx'), required=True)
    parser.add_argument('--sources', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args(arguments)
    binding = python_runtime.select(settings.PROJECT, args.run, new=True)
    dispatched = python_runtime.dispatch(binding, 'worldview_judge.weekly_wind_native_v1',
                                         arguments if arguments is not None else sys.argv[1:])
    if dispatched is not None:
        return dispatched
    prepare(args.run.resolve(), args.asset, args.sources, sealed_read(args.plan))
    python_runtime.record(args.run, binding)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
