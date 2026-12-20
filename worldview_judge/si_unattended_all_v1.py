"""Run the frozen dated USD/RUB Judge v1.1 series through the two-source Relay engine."""
import argparse
import importlib
import json
from pathlib import Path
import subprocess
import sys

from llm_backend.files import now, save
from llm_backend.relay_transport import resolve_transport

from . import si_unattended_pilot_v1 as pilot
from .si_unattended_pilot_v1 import (
    PROJECT, WORKFLOW, State, batch_ids, frozen_module_path, instant, policy_exclusions,
    read, report, resource, run_lock, send_zcode, sha, status, validate_config,
)

VERSION = 'si-unattended-all-v1.0-batch20'
BOOTSTRAP = pilot.BOOTSTRAP.replace('si_unattended_pilot_v1 import worker_main',
                                   'si_unattended_all_v1 import worker_main')


def copy_inputs(run, source, manifest):
    inputs = run / 'inputs'
    inputs.mkdir()
    (inputs / 'template_manifest.json').write_bytes(source.read_bytes())
    for name, expected in manifest['files'].items():
        path = (source.parent / name).resolve()
        target = (inputs / name).resolve()
        if not path.is_relative_to(source.parent) or not target.is_relative_to(inputs):
            raise ValueError('Unsafe SI template file path')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(path.read_bytes())
        if sha(target) != expected:
            raise ValueError(f'SI template file changed: {name}')
    return inputs


def prepare(run, asset, sources, start, end, *, overrides=None, project=PROJECT):
    from twits_mcp import workflow_settings as settings
    from llm_backend.relay_backend_v8 import freeze

    run, project, sources = (Path(path).resolve() for path in (run, project, sources))
    if asset != 'si' or overrides:
        raise ValueError('Use the exact sealed SI cohort and selected settings')
    with settings.promotion_lock(project):
        active = settings.load_active(project=project)
        workflow = active['instruments'][asset]['workflows'][WORKFLOW]
        selected_runner = workflow['runner_resource']
        if active['resources'][selected_runner]['sha256'] != sha(__file__):
            raise ValueError('Wrong selected SI runner')
        manifest_hash = sha(sources)
        if manifest_hash != workflow['asset_settings']['template_manifest_sha256']:
            raise ValueError('Select the exact verified SI template')
        manifest = read(sources)
        if sha(sources) != manifest_hash or manifest['asset'] != asset or (
                instant(start), instant(end)) != (instant(manifest['start_utc']), instant(manifest['end_exclusive_utc'])):
            raise ValueError('SI template asset, hashes or dates differ from run scope')
        resolved = settings.snapshot_run(run, WORKFLOW, asset, scope=dict(
            start_utc=start, end_exclusive_utc=end, input_manifest_path=str(sources),
            input_manifest_sha256=manifest_hash), project=project)

    asset_settings = resolved['asset_settings']
    prompt_path = resource(run, resolved, asset_settings['judge_prompt_resource'])
    validator = resolved['resources']['judge_validator']
    if (sha(prompt_path) != manifest['prompt_sha256'] or validator['sha256'] != manifest['validator_sha256']
            or asset_settings['normalizer_id'] != manifest['normalizer_id']):
        raise ValueError('SI prompt, validator or normalizer binding mismatch')
    capabilities_path = resource(run, resolved, asset_settings['judge_capabilities_resource'])
    capabilities = read(capabilities_path)
    if capabilities['runner'] != VERSION:
        raise ValueError('SI runner capability mismatch')
    relay = freeze(resolved['effective_settings'], openrouter_policy=read(
        resource(run, resolved, 'openrouter_relay_profile')))
    config = validate_config(resolved['effective_settings'], capabilities, validator['version'], binding=relay)
    if (config['backend'], config['model'], config['reasoning']) != ('zcode_cli', 'GLM-5.3', 'low'):
        raise ValueError('Unexpected SI backend binding')
    if config['batch_size'] != manifest['batch_size'] or config['batch_max_bytes'] != manifest['batch_max_bytes']:
        raise ValueError('SI batch settings mismatch')
    scheduler_policy = read(resource(run, resolved, 'backend_scheduler_profile'))
    if (config['max_connect_attempts'] != scheduler_policy['maxConnectionAttempts'] or
            config['transport_cycle_wait_seconds'] * 1000 != scheduler_policy['failedTaskCycleWaitMs'] or
            config['transport_no_progress_seconds'] * 1000 != scheduler_policy['nativeProgressTimeoutMs']):
        raise ValueError('SI recovery policy mismatch')

    inputs = copy_inputs(run, sources, manifest)
    if sha(inputs / 'template_manifest.json') != manifest_hash:
        raise ValueError('SI template manifest changed during preparation')
    weeks = manifest['weeks']
    rows = [json.loads(line) for line in (inputs / 'sources.jsonl').read_text(encoding='utf-8').splitlines()]
    names = set()
    for entry in weeks.values():
        entry['prefix'] = 'inputs/' + entry['prefix']
        names.update(entry['topics'])
    source_weeks, channels, indexed = {}, {}, {}
    for row in rows:
        sid, metadata = row['source_id'], row['metadata']
        key, channel = metadata['judge_week'], metadata['channel_id']
        week = weeks[key]
        when = instant(metadata['publication_time'])
        if (sid in indexed or sid != metadata['origin_source_id'] * 2 + channel
                or channel != {'marketfeed': 0, 'markettwits': 1}[metadata['source']]
                or metadata['worldview_sha256'] != week['worldview_sha256']
                or metadata['worldview_id'] != week['worldview_id']
                or not max(instant(week['week_start_utc']), instant(week['worldview_cutoff_exclusive_utc']))
                <= when < min(instant(week['week_end_exclusive_utc']),
                             instant(manifest['source_ends_exclusive_utc'][metadata['source']]))):
            raise ValueError(f'SI source or date binding mismatch: {sid}')
        source_weeks[str(sid)] = key
        channels[str(sid)] = channel
        indexed[sid] = dict(text=row['text'], metadata=json.dumps(metadata))
    initial = batch_ids(list(indexed), indexed, config['batch_size'], config['batch_max_bytes'])
    if len(rows) != manifest['total_sources'] or initial != read(inputs / 'initial_batches.json'):
        raise ValueError('SI template batch plan cannot be reproduced')
    save(inputs / 'reference.json', {'topics': [{'name': name} for name in sorted(names)]})

    runtime = run / 'runtime'
    runtime.mkdir()
    for entry in resolved['resources'].values():
        if entry['snapshot'] == 'copy' and Path(entry['path']).suffix in ('.py', '.cjs'):
            target = runtime / frozen_module_path(entry['path'])
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((run / entry['run_path']).read_bytes())
    for directory in (path for path in runtime.rglob('*') if path.is_dir()):
        (directory / '__init__.py').touch(exist_ok=True)
    (runtime / 'bootstrap.py').write_text(BOOTSTRAP, encoding='utf-8')
    protocol = dict(
        version=VERSION, created_at_utc=now(), asset=asset, project=str(project),
        workflow_version=resolved['workflow_version'], validator_version=validator['version'],
        validator_module='worldview_judge.light_contract_v291',
        worldview_version='usdrub-worldview-v1-two-source (eleven dated snapshots)', worldview_sha256=manifest_hash,
        cutoff_exclusive_utc='per headline and weekly prefix', worldview_available_at_utc='per weekly prefix',
        start_utc=start, end_exclusive_utc=end, total_sources=len(rows), initial_requests=len(initial),
        weekly_context=dict(weeks=weeks, source_weeks=source_weeks), reference='inputs/reference.json',
        effective_settings=config, batch_max_bytes=config['batch_max_bytes'],
        capabilities_path=capabilities_path.relative_to(run).as_posix(),
        settings_revision=resolved['active_revision'], instrument_revision=resolved['instrument_revision'],
        effective_overrides=resolved['overrides'], runner_resource=selected_runner,
        resource_hashes={name: entry['sha256'] for name, entry in resolved['resources'].items()},
        original_input_sha256=manifest_hash, application='retrospective_publication_time',
        api_transport=resolve_transport(read(resource(run, resolved, 'backend_relay_transport'))['default_transport']),
        scheduler_client_contract='relay-rpc-v1', scheduler_policy=scheduler_policy,
        shared_rate_runtime=str(project / 'llm_backend/runtime'), relay_backend=relay,
        source_channels=channels, prior_reports={}, normalizer_id=manifest['normalizer_id'],
        keyword_retrieval=dict(worldview_sha256=manifest_hash, manifest='inputs/template_manifest.json'),
        sonnet_backup=None, published=False, activated=False,
    )
    protocol['frozen_files'] = {path.relative_to(run).as_posix(): sha(path)
        for folder in (run / 'settings', runtime, inputs) for path in folder.rglob('*') if path.is_file()}
    save(run / 'protocol.json', protocol)
    (run / 'protocol.sha256').write_text(sha(run / 'protocol.json'), encoding='ascii')
    with run_lock(run):
        state = State(run)
        try:
            state.initialize(rows)
        finally:
            state.close()
    return verify(run)


def verify(run):
    p = pilot.verify(run)
    if p['version'] != VERSION or p['worldview_sha256'] != sha(Path(run) / 'inputs/template_manifest.json'):
        raise ValueError('SI series protocol or manifest mismatch')
    return p


def completed_outcome(run, request, source_map, names, contract):
    p = read(Path(run) / 'protocol.json')
    keys = {p['weekly_context']['source_weeks'][str(sid)] for sid in json.loads(request['sources'])}
    if len(keys) != 1:
        raise ValueError('SI request crosses a frozen worldview/week boundary')
    week = p['weekly_context']['weeks'][keys.pop()]
    return pilot.completed_outcome(run, request, source_map, set(week['topics']), contract)


def worker_main(run, arguments):
    from twits_mcp.workflow_settings import mark_run_used, snapshot_run
    from .relay_engine_mx_v2 import run as scheduled_run

    parser = argparse.ArgumentParser()
    parser.add_argument('--key-file', type=Path)
    args = parser.parse_args(arguments)
    p = verify(run)
    snapshot_run(run, WORKFLOW, p['asset'], resume=True, project=p['project'])
    try:
        mark_run_used(run, project=p['project'])
    except Exception as error:
        save(Path(run) / 'usage_tracking_warning.json', dict(at_utc=now(),
            error_type=type(error).__name__, recorded_in_active_settings=False))
    result = scheduled_run(run, importlib.import_module(__name__), key_file=args.key_file)
    print(json.dumps({key: result[key] for key in ('status', 'accepted', 'pending', 'untouched')}))
    if result['status'] in ('failed', 'blocked_backend'):
        return 3
    if result['status'] == 'stopped_after_active':
        return 4
    return 2 if result['pending'] else 0


def launch(run, key_file=None):
    run = Path(run).resolve()
    verify(run)
    command = [sys.executable, '-I', str(run / 'runtime/bootstrap.py'), str(run)]
    if key_file is not None:
        command.extend(['--key-file', str(Path(key_file).resolve())])
    return subprocess.run(command, cwd=run / 'runtime', check=False).returncode
