"""Bounded weekly input adapter for the existing Oil, NQ and SI Relay engines."""
import json
from importlib import import_module
from pathlib import Path
import sys

from llm_backend import python_runtime
from llm_backend.files import now, save
from twits_mcp import workflow_settings as settings
from .job import frozen_protocol

VERSION = 'weekly-wind-forward-judge-v1'
DRIVERS = {
    'oil': ('oil_unattended_v1', 'oil_judge_capabilities'),
    'ndx': ('nq_unattended_v1', 'nq_judge_capabilities'),
    'si': ('si_unattended_all_v1', 'si_judge_series_cap'),
}


def prepare(run, asset, plan, *, project):
    from twits_mcp.weekly_wind_sources import digest
    from llm_backend.relay_backend_v8 import freeze
    from llm_backend.relay_transport import resolve_transport

    workflow = 'worldview_judging'
    with settings.promotion_lock(project):
        active = settings.load_active(project=project)
        selected = active['instruments'][asset]['workflows'][workflow]
        if digest(dict(workflow=selected, resources={k: active['resources'][k] for k in selected['resources']})) != plan['workflow_sha256']:
            raise ValueError('Selected Judge resource binding changed before snapshot')
        resolved = settings.snapshot_run(run, workflow, asset, project=project, scope=dict(
            start_utc=plan['start_utc'], end_exclusive_utc=plan['end_exclusive_utc'],
            input_manifest_sha256=digest(plan)))
    module, capabilities_name = DRIVERS[asset]
    driver = import_module('worldview_judge.' + module)
    resource = lambda key: driver.resource(run, resolved, key)
    sha = driver.sha
    validator = resolved['resources']['judge_validator']
    caps = resource(capabilities_name)
    relay = freeze(resolved['effective_settings'], openrouter_policy=driver.read(resource('openrouter_relay_profile')))
    config = driver.validate_config(
        resolved['effective_settings'], driver.read(caps), validator['version'], binding=relay)
    scheduler = driver.read(resource('backend_scheduler_profile'))
    if (config['batch_size'] != 20 or config['max_connect_attempts'] != scheduler['maxConnectionAttempts']
            or config['transport_cycle_wait_seconds'] * 1000 != scheduler['failedTaskCycleWaitMs']
            or config['transport_no_progress_seconds'] * 1000 != scheduler['nativeProgressTimeoutMs']):
        raise ValueError('Weekly Judge limits differ from the selected recovery policy')
    binding = python_runtime.select(project, run, new=True)
    inputs, runtime = run / 'inputs', run / 'runtime'
    inputs.mkdir()
    runtime.mkdir()
    rows = plan['rows']
    if not rows:
        raise ValueError('An empty verified selection requires no Judge process')
    for row in rows:
        wire = {key: row[key] for key in ('source_id', 'text')}
        if asset == 'si':
            wire['channel_id'] = row['metadata']['channel_id']
        if len(json.dumps(dict(sources=[wire]), ensure_ascii=False).encode()) > config['batch_max_bytes']:
            raise ValueError('Single weekly original exceeds the Judge payload bound')
    writer = driver.pilot.write_rows if asset == 'si' else driver.write_rows
    writer(inputs / 'sources.jsonl', rows)
    save(inputs / 'source_plan.json', {k: v for k, v in plan.items() if k != 'rows'})
    (inputs / 'prefix.txt').write_bytes(plan['prefix'].encode())
    save(inputs / 'reference.json', {'topics': [{'name': name} for name in plan['topics']]})
    for entry in resolved['resources'].values():
        if entry['snapshot'] == 'copy' and Path(entry['path']).suffix in ('.py', '.cjs'):
            target = runtime / driver.frozen_module_path(entry['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((run / entry['run_path']).read_bytes())
    # Freeze the adapter and the exact selected driver dependencies without copying runtime state.
    (runtime / 'worldview_judge' / Path(__file__).name).write_bytes(Path(__file__).read_bytes())
    for directory in (path for path in runtime.rglob('*') if path.is_dir()):
        (directory / '__init__.py').touch(exist_ok=True)
    bootstrap = """import hashlib
import json
import sys
from pathlib import Path
run = Path(sys.argv[1]).resolve()
raw = (run/'protocol.json').read_bytes()
if hashlib.sha256(raw).hexdigest() != (run/'protocol.sha256').read_text().strip():
    raise ValueError('Frozen protocol hash mismatch')
for name, expected in json.loads(raw)['frozen_files'].items():
    path = (run/name).resolve()
    if not path.is_relative_to(run) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('Frozen weekly Judge file changed: ' + name)
sys.path.insert(0, str(run/'runtime'))
from worldview_judge.weekly_wind_forward_v1 import worker
raise SystemExit(worker(run))
"""
    (runtime / 'bootstrap.py').write_text(bootstrap, encoding='utf-8')
    world = plan['worldview']
    week = dict(plan['week'], prefix='inputs/prefix.txt', topics=plan['topics'])
    protocol = dict(version=VERSION, created_at_utc=now(), asset=asset, project=str(project),
        workflow_version=resolved['workflow_version'], validator_module='worldview_judge.light_contract_v291',
        validator_version=validator['version'], worldview_version=world['construction_version'],
        worldview_sha256=world['worldview_sha256'], cutoff_exclusive_utc=world['evidence_end_exclusive_utc'],
        worldview_available_at_utc=world['available_at_utc'],
        start_utc=plan['start_utc'], end_exclusive_utc=plan['end_exclusive_utc'], total_sources=len(rows),
        weekly_context=dict(weeks={'weekly': week}, source_weeks={str(r['source_id']): 'weekly' for r in rows}),
        reference='inputs/reference.json', effective_settings=config, batch_max_bytes=config['batch_max_bytes'],
        capabilities_path=caps.relative_to(run).as_posix(), settings_revision=resolved['active_revision'],
        instrument_revision=resolved['instrument_revision'], effective_overrides=resolved['overrides'],
        resource_hashes={name: entry['sha256'] for name, entry in resolved['resources'].items()},
        api_transport=resolve_transport(driver.read(resource('backend_relay_transport'))['default_transport']),
        scheduler_client_contract='relay-rpc-v1', scheduler_policy=scheduler,
        shared_rate_runtime=str(project / 'llm_backend/runtime'), relay_backend=relay,
        source_channels={str(r['source_id']): r['metadata']['channel_id'] for r in rows} if asset == 'si' else {},
        prior_reports={}, published=False, activated=False)
    protocol['frozen_files'] = {path.relative_to(run).as_posix(): sha(path)
        for folder in (run / 'settings', runtime, inputs) for path in folder.rglob('*') if path.is_file()}
    save(run / 'protocol.json', protocol)
    (run / 'protocol.sha256').write_text(sha(run / 'protocol.json'), encoding='ascii')
    with driver.run_lock(run):
        state = driver.State(run)
        try:
            state.initialize(rows)
        finally:
            state.close()
    python_runtime.record(run, binding)
    return protocol


def verify(run):
    protocol = frozen_protocol(run)
    if protocol['version'] != VERSION or protocol['asset'] not in DRIVERS:
        raise ValueError('Wrong weekly Judge protocol')
    from llm_backend.relay_backend_v8 import verify as verify_backend
    verify_backend(protocol['relay_backend'])
    return protocol


def run_engine(run, **options):
    from types import SimpleNamespace
    protocol = verify(run)
    name, _ = DRIVERS[protocol['asset']]
    driver = import_module('worldview_judge.' + name)
    if protocol['asset'] == 'si':
        from .relay_engine_mx_v2 import run as execute
    else:
        from .relay_engine_oil_v1 import run as execute
    adapter = SimpleNamespace(verify=verify, **{name: getattr(driver, name) for name in
        ('policy_exclusions', 'sha', 'batch_ids', 'read', 'completed_outcome', 'send_zcode', 'report')})
    return execute(run, adapter, **options)


def worker(run):
    protocol = verify(run)
    settings.snapshot_run(run, 'worldview_judging', protocol['asset'], resume=True, project=protocol['project'])
    try:
        settings.mark_run_used(run, project=protocol['project'])
    except Exception as error:
        save(run / 'usage_tracking_warning.json', dict(at_utc=now(), error_type=type(error).__name__))
    result = run_engine(run)
    print(json.dumps({key: result[key] for key in ('status', 'accepted', 'pending')}))
    return 3 if result['status'] in ('failed', 'blocked_backend') else (2 if result['pending'] else 0)


def main(arguments=None):
    import argparse
    from twits_mcp.weekly_wind_preparation import sealed_read

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--asset', choices=DRIVERS, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    args = parser.parse_args(arguments)
    project = settings.PROJECT
    binding = python_runtime.select(project, args.run, new=True)
    dispatched = python_runtime.dispatch(binding, 'worldview_judge.weekly_wind_forward_v1',
                                         arguments if arguments is not None else sys.argv[1:])
    if dispatched is not None:
        return dispatched
    prepare(args.run, args.asset, sealed_read(args.plan), project=project)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

