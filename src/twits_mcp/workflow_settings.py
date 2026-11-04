"""Active workflow choices, audited promotions and immutable run settings. No inference."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import uuid

PROJECT = Path(__file__).resolve().parents[2]
ACTIVE = Path('config/active_workflows.json')
LOG = Path('_journal/WORKFLOW_SETTINGS_CHANGELOG.jsonl')
SCHEMA = 'active-workflows-v2'
LEGACY_SCHEMA = 'active-workflows-v1'
SNAPSHOT = 'run-workflow-settings-v2'
LEGACY_SNAPSHOT = 'run-workflow-settings-v1'
WORKFLOWS = {'asset_background', 'worldview_creation', 'worldview_judging'}
SCOPE_FIELDS = {'start_utc', 'end_exclusive_utc', 'cutoff_exclusive_utc', 'as_of',
                'worldview_id', 'worldview_sha256', 'input_manifest_path', 'input_manifest_sha256'}
DEFAULT_FIELDS = {'backend', 'model', 'reasoning', 'batch_size', 'batch_max_bytes', 'concurrency', 'concurrency_cap', 'max_rate_limit_attempts',
                  'max_transport_recoveries','transport_recovery_delay_seconds','transport_probe_timeout_seconds','transport_cycle_wait_seconds','transport_no_progress_seconds',
                  'provider_slug', 'provider_response_name', 'timeout_seconds',
                  'normal_interval_ms', 'request_schedule', 'lookback_calendar_months',
                  'max_output_tokens', 'max_connect_attempts', 'max_correction_rounds',
                  'input_layout', 'output_layout', 'evidence_decisions', 'worldview_selection'}


def now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(Path(path).read_bytes())


def local_path(root, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative:
        raise ValueError('Use repository-relative paths with forward slashes')
    p = Path(relative)
    target = (Path(root) / p).resolve()
    if p.is_absolute() or '..' in p.parts or not target.is_relative_to(Path(root).resolve()):
        raise ValueError('Resource path escapes root')
    return target


def validate_v1(settings, *, project=PROJECT):
    if set(settings) != {'schema_version', 'revision', 'promoted_at_utc', 'resources', 'workflows'}:
        raise ValueError('Unsupported active settings fields')
    if settings.get('schema_version') != LEGACY_SCHEMA or set(settings['workflows']) != WORKFLOWS:
        raise ValueError('Invalid active workflow schema')
    if type(settings.get('revision')) is not int or settings['revision'] < 1:
        raise ValueError('Invalid settings revision')
    resources = settings['resources']
    def references(names):
        if not isinstance(names, list) or any(n not in resources for n in names):
            raise ValueError('Unknown resource reference')
    for workflow in settings['workflows'].values():
        if not workflow.get('version') or not workflow.get('validation_status'):
            raise ValueError('Workflow version and validation_status required')
        references(workflow['resources'])
        if 'runner_resource' in workflow and workflow['runner_resource'] not in workflow['resources']:
            raise ValueError('Runner resource must be explicitly selected by its workflow')
        validate_defaults(workflow['defaults'])
        for asset, entry in workflow['assets'].items():
            if not asset.isidentifier() or asset != asset.lower():
                raise ValueError('Use lowercase asset keys')
            references(entry['resources'])
    for name, entry in resources.items():
        path = local_path(project, entry['path'])
        if entry.get('snapshot') not in ('copy', 'reference'):
            raise ValueError('Resource snapshot must be copy or reference')
        if path.suffix.lower() not in ('.json', '.txt', '.py', '.cjs', '.md', '.yaml', '.yml'):
            raise ValueError('Unsupported settings resource type')
        if digest(path.read_bytes()) != entry['sha256']:
            raise ValueError('Resource hash mismatch: ' + name)
    for workflow in settings['workflows'].values():
        for contract in workflow.get('contracts', []):
            if contract['resource'] not in resources:
                raise ValueError('Unknown contract resource')
            value = read(local_path(project, resources[contract['resource']]['path']))
            for key in contract['keys']:
                value = value[key]
            if value != contract['equals']:
                raise ValueError('Workflow contract mismatch: ' + contract['resource'])
    return settings


def configuration_digest(settings):
    """Operational usage timestamps never change configuration identity."""
    content = json.loads(json.dumps(settings))
    content.pop('last_used_at_utc', None)
    content.pop('last_use', None)
    for entry in content.get('instruments', {}).values():
        entry.pop('last_used_at_utc', None)
        entry.pop('last_use', None)
    return digest(encoded(content))


def instrument_content(settings, instrument):
    entry = settings['instruments'][instrument]
    workflows = entry['workflows']
    names = {name for workflow in workflows.values() for name in workflow['resources']}
    return {'workflows': workflows, 'resources': {name: settings['resources'][name] for name in sorted(names)}}


def to_instrument_settings(legacy):
    if legacy['schema_version'] != LEGACY_SCHEMA:
        raise ValueError('Expected legacy settings for migration')
    instruments = {}
    assets = {asset for workflow in legacy['workflows'].values() for asset in workflow['assets']}
    for asset in sorted(assets):
        workflows = {}
        for name, workflow in legacy['workflows'].items():
            if asset not in workflow['assets']:
                continue
            entry = json.loads(json.dumps(workflow))
            asset_entry = entry.pop('assets')[asset]
            entry['resources'] = list(dict.fromkeys(entry['resources'] + asset_entry.pop('resources')))
            entry['asset_settings'] = asset_entry
            workflows[name] = entry
        instruments[asset] = {'revision': 1, 'last_updated_at_utc': legacy['promoted_at_utc'],
                              'last_used_at_utc': None, 'last_use': None, 'workflows': workflows}
    return {'schema_version': SCHEMA, 'revision': legacy['revision'],
            'last_updated_at_utc': legacy['promoted_at_utc'], 'last_used_at_utc': None,
            'last_use': None, 'resources': json.loads(json.dumps(legacy['resources'])),
            'instruments': instruments}


def validate(settings, *, project=PROJECT):
    if settings.get('schema_version') == LEGACY_SCHEMA:
        return validate_v1(settings, project=project)
    if set(settings) != {'schema_version', 'revision', 'last_updated_at_utc', 'last_used_at_utc',
                         'last_use', 'resources', 'instruments'} or settings['schema_version'] != SCHEMA:
        raise ValueError('Invalid instrument settings schema')
    if not settings['instruments']:
        raise ValueError('At least one instrument required')
    for instrument, entry in settings['instruments'].items():
        if not instrument.isidentifier() or instrument != instrument.lower():
            raise ValueError('Use lowercase instrument keys')
        if set(entry) != {'revision', 'last_updated_at_utc', 'last_used_at_utc', 'last_use', 'workflows'}:
            raise ValueError('Invalid instrument fields')
        if type(entry['revision']) is not int or entry['revision'] < 1 or set(entry['workflows']) != WORKFLOWS:
            raise ValueError('Invalid instrument revision/workflows')
        legacy_workflows = {}
        for name, workflow in entry['workflows'].items():
            value = json.loads(json.dumps(workflow))
            value['assets'] = {instrument: {**value.pop('asset_settings'), 'resources': []}}
            legacy_workflows[name] = value
        validate_v1({'schema_version': LEGACY_SCHEMA, 'revision': settings['revision'],
                     'promoted_at_utc': settings['last_updated_at_utc'], 'resources': settings['resources'],
                     'workflows': legacy_workflows}, project=project)
    for entry in [settings, *settings['instruments'].values()]:
        for field in ('last_updated_at_utc', 'last_used_at_utc'):
            value = entry[field]
            if value is None and field == 'last_used_at_utc':
                continue
            if not isinstance(value, str) or not value.endswith('Z'):
                raise ValueError('Timestamps must be UTC ISO strings ending Z')
            datetime.fromisoformat(value.replace('Z', '+00:00'))
    return settings


def validate_defaults(defaults):
    if set(defaults) - DEFAULT_FIELDS:
        raise ValueError('Unsupported default field')
    for name in ('batch_size', 'batch_max_bytes', 'concurrency', 'concurrency_cap', 'max_rate_limit_attempts',
                 'max_transport_recoveries','transport_recovery_delay_seconds','transport_probe_timeout_seconds','transport_cycle_wait_seconds','transport_no_progress_seconds', 'lookback_calendar_months', 'max_output_tokens',
                 'max_connect_attempts', 'max_correction_rounds', 'timeout_seconds'):
        if name in defaults and (type(defaults[name]) is not int or defaults[name] < 1):
            raise ValueError('Invalid positive integer setting: ' + name)
    for name in ('batch_size', 'concurrency'):
        if defaults.get(name, 1) > 20:
            raise ValueError(name + ' exceeds supported limit 20')
    if 'concurrency_cap' in defaults and (defaults['concurrency_cap']>10 or defaults.get('concurrency',1)>defaults['concurrency_cap']):
        raise ValueError('Adaptive concurrency requires start <= cap <= 10')
    if defaults.get('max_rate_limit_attempts',1)>4:
        raise ValueError('Rate-limit attempt ceiling is four')
    for key,ceiling in [('max_transport_recoveries',3),('transport_recovery_delay_seconds',300),('transport_probe_timeout_seconds',30),('transport_cycle_wait_seconds',600),('transport_no_progress_seconds',3600)]:
        if defaults.get(key,1)>ceiling:raise ValueError(key+' exceeds bounded recovery ceiling')
    if defaults.get('timeout_seconds', 1) > 1200:
        raise ValueError('timeout_seconds exceeds supported limit 1200')
    if 'normal_interval_ms' in defaults and (type(defaults['normal_interval_ms']) is not int or defaults['normal_interval_ms'] < 0):
        raise ValueError('Invalid normal_interval_ms')


def load_active(*, project=PROJECT):
    return validate(read(Path(project) / ACTIVE), project=project)


@contextmanager
def promotion_lock(project, wait_seconds=0):
    path = Path(project) / 'config/.workflow_settings.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            handle = path.open('x', encoding='utf-8')
            break
        except FileExistsError as error:
            if time.monotonic() >= deadline:
                raise ValueError('Settings promotion already locked; reconcile interrupted promotion before removing a stale lock') from error
            time.sleep(.01)
    try:
        with handle:
            handle.write(str(os.getpid()))
            handle.flush()
        yield
    finally:
        path.unlink()


def append_event(project, value):
    path = Path(project) / LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8', newline='\n') as handle:
        handle.write(json.dumps(value, ensure_ascii=False) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def promote_v1(candidate, *, reason, expected_sha256=None, project=PROJECT):
    """Compare-and-swap promotion. Durable intent precedes atomic active-file replacement."""
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('Promotion reason required')
    with promotion_lock(project):
        path = Path(project) / ACTIVE
        previous_bytes = path.read_bytes() if path.exists() else None
        previous_sha = digest(previous_bytes) if previous_bytes is not None else None
        if expected_sha256 != previous_sha:
            raise ValueError('Active settings changed; supply current expected_sha256')
        previous = json.loads(previous_bytes) if previous_bytes is not None else None
        settings = json.loads(json.dumps(candidate))
        settings.update(revision=previous['revision'] + 1 if previous else 1, promoted_at_utc=now())
        validate(settings, project=project)
        content = encoded(settings)
        event = {'promotion_id': str(uuid.uuid4()), 'at_utc': now(), 'reason': reason,
                 'previous_sha256': previous_sha, 'new_sha256': digest(content),
                 'previous_revision': previous['revision'] if previous else None,
                 'new_revision': settings['revision'],
                 'changes': {name: {'previous': previous['workflows'][name]['version'] if previous else None,
                                    'new': entry['version']} for name, entry in settings['workflows'].items()},
                 'resource_changes': {name: {'previous': (previous or {}).get('resources', {}).get(name),
                                             'new': settings['resources'].get(name)}
                                      for name in sorted(set(settings['resources']) | set((previous or {}).get('resources', {})))
                                      if settings['resources'].get(name) != (previous or {}).get('resources', {}).get(name)},
                 'workflow_settings_changes': {name: {'previous': (previous or {}).get('workflows', {}).get(name), 'new': entry}
                    for name, entry in settings['workflows'].items()
                    if entry != (previous or {}).get('workflows', {}).get(name)},
                 'execution_authorized': False}
        append_event(project, dict(event, event='promotion_intent'))
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            append_event(project, dict(event, event='promotion_failed'))
            raise
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        append_event(project, dict(event, event='promotion_applied'))
        return settings


def atomic_write(path, content):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def promote(candidate, *, reason, instrument=None, expected_sha256=None,
            expected_configuration_sha256=None, project=PROJECT):
    if candidate.get('schema_version') == LEGACY_SCHEMA:
        if (Path(project) / ACTIVE).exists() and read(Path(project) / ACTIVE)['schema_version'] != LEGACY_SCHEMA:
            raise ValueError('Cannot downgrade active instrument settings')
        return promote_v1(candidate, reason=reason, expected_sha256=expected_sha256, project=project)
    if not isinstance(reason, str) or not reason.strip():
        raise ValueError('Promotion reason required')
    with promotion_lock(project):
        path = Path(project) / ACTIVE
        previous_bytes = path.read_bytes() if path.exists() else None
        previous = json.loads(previous_bytes) if previous_bytes is not None else None
        previous_hash = digest(previous_bytes) if previous_bytes is not None else None
        previous_config_hash = configuration_digest(previous) if previous else None
        if expected_configuration_sha256 is not None:
            matches = expected_configuration_sha256 == previous_config_hash
        else:
            matches = expected_sha256 == previous_hash
        if not matches:
            raise ValueError('Active settings changed; supply current expected configuration hash')
        migration = previous is not None and previous['schema_version'] == LEGACY_SCHEMA
        baseline = to_instrument_settings(previous) if migration else previous
        settings = json.loads(json.dumps(candidate))
        if baseline:
            if instrument is None or instrument not in settings.get('instruments', {}):
                raise ValueError('Promotion requires an explicit configured instrument')
            if set(settings['instruments']) - set(baseline['instruments']) - {instrument}:
                raise ValueError('Cannot add an unrelated instrument')
            for key in baseline['instruments']:
                if key != instrument:
                    if key not in settings['instruments'] or instrument_content(settings, key) != instrument_content(baseline, key):
                        raise ValueError('Promotion would change another instrument: ' + key)
                    settings['instruments'][key] = baseline['instruments'][key]
        stamp = now()
        settings.update(revision=previous['revision'] + 1 if previous else 1, last_updated_at_utc=stamp,
                        last_used_at_utc=(baseline or {}).get('last_used_at_utc'), last_use=(baseline or {}).get('last_use'))
        targets = [instrument] if baseline else list(settings['instruments'])
        for key in targets:
            old = (baseline or {}).get('instruments', {}).get(key)
            settings['instruments'][key].update(revision=(old['revision'] + (0 if migration else 1)) if old else 1,
                last_updated_at_utc=stamp, last_used_at_utc=(old or {}).get('last_used_at_utc'), last_use=(old or {}).get('last_use'))
        used_resources = {name for entry in settings['instruments'].values()
                          for workflow in entry['workflows'].values() for name in workflow['resources']}
        used_resources.update(contract['resource'] for entry in settings['instruments'].values()
                              for workflow in entry['workflows'].values() for contract in workflow.get('contracts', []))
        settings['resources'] = {name: value for name, value in settings['resources'].items() if name in used_resources}
        validate(settings, project=project)
        event = {'promotion_id': str(uuid.uuid4()), 'at_utc': stamp, 'reason': reason,
                 'instrument': instrument, 'previous_revision': previous['revision'] if previous else None,
                 'new_revision': settings['revision'], 'previous_sha256': previous_hash,
                 'new_sha256': digest(encoded(settings)), 'configuration_sha256': configuration_digest(settings),
                 'previous_instrument': (baseline or {}).get('instruments', {}).get(instrument),
                 'new_instrument': settings['instruments'].get(instrument),
                 'resource_changes': {name: {'previous': (baseline or {}).get('resources', {}).get(name), 'new': settings['resources'].get(name)}
                    for name in sorted(set(settings['resources']) | set((baseline or {}).get('resources', {})))
                    if settings['resources'].get(name) != (baseline or {}).get('resources', {}).get(name)},
                 'execution_authorized': False}
        append_event(project, dict(event, event='promotion_intent'))
        try:
            atomic_write(path, encoded(settings))
        except BaseException:
            append_event(project, dict(event, event='promotion_failed'))
            raise
        append_event(project, dict(event, event='promotion_applied'))
        return settings



def verify_snapshot(run, *, project=PROJECT):
    """Resume uses saved copies, never the active settings or changed original prompts."""
    folder = Path(run).resolve() / 'settings'
    manifest = read(folder / 'manifest.json')
    if manifest['schema_version'] not in (SNAPSHOT, LEGACY_SNAPSHOT):
        raise ValueError('Unknown run settings snapshot')
    for path, expected in manifest['files'].items():
        if digest(local_path(folder, path).read_bytes()) != expected:
            raise ValueError('Run settings snapshot changed: ' + path)
    resolved = read(folder / 'resolved_settings.json')
    for entry in resolved['resources'].values():
        if entry['snapshot'] == 'reference' and digest(local_path(project, entry['path']).read_bytes()) != entry['sha256']:
            raise ValueError('External run resource changed: ' + entry['path'])
    return resolved


def snapshot_run(run, workflow, asset, *, overrides=None, scope=None, resume=False, project=PROJECT):
    """Prepare settings before a new run. Existing folders require explicit verified resume."""
    run = Path(run).resolve()
    if resume:
        resolved = verify_snapshot(run, project=project)
        if resolved['workflow'] != workflow or resolved['asset'] != asset:
            raise ValueError('Resume workflow/asset mismatch')
        if (overrides is not None and overrides != resolved['overrides']) or (scope is not None and scope != resolved['scope']):
            raise ValueError('Resume cannot change frozen overrides or scope')
        return resolved
    if run.exists():
        raise ValueError('New run requires a new directory; use resume for a saved snapshot')
    overrides, scope = dict(overrides or {}), dict(scope or {})
    if set(overrides) - DEFAULT_FIELDS or set(scope) - SCOPE_FIELDS:
        raise ValueError('Unsupported run override or scope field')
    validate_defaults(overrides)
    active_bytes = (Path(project) / ACTIVE).read_bytes()
    active = validate(json.loads(active_bytes), project=project)
    if active['schema_version'] == LEGACY_SCHEMA:
        if workflow not in active['workflows'] or asset not in active['workflows'][workflow]['assets']:
            raise ValueError('No active workflow/asset configuration')
        selected = active['workflows'][workflow]
        asset_entry = selected['assets'][asset]
        names = list(dict.fromkeys(selected['resources'] + asset_entry['resources']))
        instrument_revision = None
    else:
        if asset not in active['instruments'] or workflow not in active['instruments'][asset]['workflows']:
            raise ValueError('No active workflow/instrument configuration')
        selected = active['instruments'][asset]['workflows'][workflow]
        asset_entry = selected['asset_settings']
        names = selected['resources']
        instrument_revision = active['instruments'][asset]['revision']
    if asset_entry.get('prepared_prefix_worldview_sha256') and scope.get('worldview_sha256') not in (None, asset_entry['prepared_prefix_worldview_sha256']):
        raise ValueError('Prepared prefix belongs to a different worldview; prepare and pin a new pairing')
    resources = {name: active['resources'][name] for name in names}
    resolved = {'schema_version': SNAPSHOT, 'created_at_utc': now(),
                'active_settings_sha256': digest(active_bytes), 'configuration_sha256': configuration_digest(active),
                'active_revision': active['revision'], 'instrument_revision': instrument_revision,
                'workflow': workflow, 'workflow_version': selected['version'], 'asset': asset,
                'instrument': asset,
                'instrument_configuration_sha256': digest(encoded(instrument_content(active, asset))) if instrument_revision else None,
                'validation_status': selected['validation_status'], 'scope': scope, 'overrides': overrides,
                'effective_settings': {**selected['defaults'], **overrides},
                'asset_settings': {k: v for k, v in asset_entry.items() if k != 'resources'},
                'resources': json.loads(json.dumps(resources)), 'execution_authorized': False}
    run.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=run.parent) as temporary:
        stage = Path(temporary) / 'run'
        folder = stage / 'settings'
        folder.mkdir(parents=True)
        (folder / 'active_workflows.json').write_bytes(active_bytes)
        for name, entry in resolved['resources'].items():
            if entry['snapshot'] == 'copy':
                content = local_path(project, entry['path']).read_bytes()
                if digest(content) != entry['sha256']:
                    raise ValueError('Resource changed during snapshot: ' + name)
                relative = 'files/' + entry['path']
                target = local_path(folder, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                entry['run_path'] = 'settings/' + relative
        (folder / 'resolved_settings.json').write_bytes(encoded(resolved))
        manifest = {'schema_version': SNAPSHOT, 'files': {
            p.relative_to(folder).as_posix(): digest(p.read_bytes()) for p in folder.rglob('*') if p.is_file()}}
        (folder / 'manifest.json').write_bytes(encoded(manifest))
        stage.rename(run)
    return verify_snapshot(run, project=project)


def mark_run_used(run, *, project=PROJECT, dry_run=False):
    """Call at real processing start/resume, not validation/preparation or dry runs."""
    resolved = verify_snapshot(run, project=project)
    if dry_run:
        return {'recorded': False, 'reason': 'dry_run'}
    with promotion_lock(project, wait_seconds=2):
        path = Path(project) / ACTIVE
        active = read(path)
        if active['schema_version'] != SCHEMA or resolved['asset'] not in active['instruments']:
            raise ValueError('Usage requires configured instrument settings v2')
        stamp = now()
        usage = {'at_utc': stamp, 'run': str(Path(run).resolve()), 'instrument': resolved['asset'],
                 'workflow': resolved['workflow'], 'workflow_version': resolved['workflow_version'],
                 'snapshot_revision': resolved['active_revision'],
                 'instrument_revision': resolved.get('instrument_revision'),
                 'snapshot_settings_sha256': resolved['active_settings_sha256'],
                 'snapshot_configuration_sha256': resolved.get('configuration_sha256'),
                 'active_revision_at_use': active['revision'],
                 'current_instrument_revision_at_use': active['instruments'][resolved['asset']]['revision'],
                 'used_current_instrument_settings': resolved.get('instrument_configuration_sha256') == digest(encoded(instrument_content(active, resolved['asset'])))}
        before = configuration_digest(active)
        active.update(last_used_at_utc=stamp, last_use=usage)
        active['instruments'][resolved['asset']].update(last_used_at_utc=stamp, last_use=usage)
        assert configuration_digest(active) == before
        with (Path(run) / 'settings_use.jsonl').open('a', encoding='utf-8') as handle:
            handle.write(json.dumps(usage) + '\n')
        atomic_write(path, encoded(active))
        return dict(usage, recorded=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=PROJECT)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('validate')
    sub.add_parser('identity')
    sub.add_parser('migrate')
    promote_parser = sub.add_parser('promote')
    promote_parser.add_argument('--candidate', type=Path, required=True)
    promote_parser.add_argument('--reason', required=True)
    promote_parser.add_argument('--expected-sha256')
    promote_parser.add_argument('--expected-configuration-sha256')
    promote_parser.add_argument('--instrument', required=True)
    for command in ('snapshot', 'resume'):
        p = sub.add_parser(command)
        p.add_argument('--run', type=Path, required=True)
        p.add_argument('--workflow', choices=sorted(WORKFLOWS), required=True)
        p.add_argument('--instrument', '--asset', dest='asset', required=True)
        p.add_argument('--overrides', type=Path)
        p.add_argument('--scope', type=Path)
    used = sub.add_parser('mark-used')
    used.add_argument('--run', type=Path, required=True)
    used.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    if args.command == 'validate':
        result = load_active(project=args.project)
    elif args.command == 'identity':
        active = read(args.project / ACTIVE)
        print(json.dumps({'configuration_sha256': configuration_digest(active), 'file_sha256': digest((args.project / ACTIVE).read_bytes())}))
        return
    elif args.command == 'migrate':
        legacy = read(args.project / ACTIVE)
        candidate = to_instrument_settings(legacy)
        if 'settings_resolver' in candidate['resources']:
            candidate['resources']['settings_resolver'].update(sha256=digest(Path(__file__).read_bytes()), version=SCHEMA)
        result = promote(candidate, instrument='gold', reason='Migrate unchanged workflow choices to instrument settings v2', expected_sha256=digest((args.project / ACTIVE).read_bytes()), project=args.project)
    elif args.command == 'mark-used':
        result = mark_run_used(args.run, project=args.project, dry_run=args.dry_run)
    elif args.command == 'promote':
        result = promote(read(args.candidate), reason=args.reason, instrument=args.instrument,
            expected_sha256=args.expected_sha256, expected_configuration_sha256=args.expected_configuration_sha256, project=args.project)
    else:
        result = snapshot_run(args.run, args.workflow, args.asset,
            overrides=read(args.overrides) if args.overrides else None, scope=read(args.scope) if args.scope else None,
            resume=args.command == 'resume', project=args.project)
    print(json.dumps({'status': 'ok', 'revision': result.get('revision', result.get('active_revision')),
                      'workflow_version': result.get('workflow_version'), 'recorded': result.get('recorded'), 'new_model_calls': 0}))


if __name__ == '__main__':
    main()
