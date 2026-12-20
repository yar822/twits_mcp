"""Opt-in execution protocol for newly prepared native and forward Judge runs."""
import argparse
import importlib
import json
from pathlib import Path
import re
import sys
from types import SimpleNamespace

from llm_backend.files import now
from twits_mcp import workflow_settings as settings

from . import sonnet_1301_v1 as backup
from .job import frozen_protocol, sha
from .unattended_state_v2 import State

CONFIG = 'config/judge_sonnet_1301_v1.json'
VERSION = 'headline-judge-execution-sonnet-1301-v1'
MODULES = (
    'worldview_judge/judge_execution_v1.py', 'worldview_judge/sonnet_1301_v1.py',
    'worldview_judge/relay_engine_sonnet_1301_v1.py', 'worldview_judge/sonnet_backup_v1.py',
    'llm_backend/adapters/claude_relay_v2.py', 'llm_backend/adapters/claude.py',
)
DRIVERS = frozenset('worldview_judge.' + name for name in (
    'unattended_v29', 'unattended_v30', 'btc_unattended_v1_2', 'mx_unattended_v1_4',
    'oil_unattended_v1', 'nq_unattended_v1', 'si_unattended_all_v1', 'weekly_wind_forward_v1',
))
BOOTSTRAP = '''import hashlib
import json
from pathlib import Path
import sys

run = Path(sys.argv[1]).resolve()
raw = (run/'protocol.json').read_bytes()
if hashlib.sha256(raw).hexdigest() != (run/'protocol.sha256').read_text().strip():
    raise ValueError('Frozen protocol hash mismatch')
for name, expected in json.loads(raw)['frozen_files'].items():
    path = (run/name).resolve()
    if not path.is_relative_to(run) or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('Frozen Judge file changed: ' + name)
sys.path.insert(0, str(run/'runtime'))
from worldview_judge.judge_execution_v1 import worker
raise SystemExit(worker(run, sys.argv[2:]))
'''


def configured(project):
    config_path = Path(project)/CONFIG
    if not config_path.is_file():
        return None
    content = config_path.read_bytes()
    config = json.loads(content)
    if set(config) != {'schema', 'enabled'} or config['schema'] != backup.VERSION or type(config['enabled']) is not bool:
        raise ValueError('Invalid shared Judge backup activation settings')
    return settings.digest(content) if config['enabled'] else None


def adopt(run, *, project=settings.PROJECT, policy=None, expected_activation=None):
    """Seal after preparation and before any Judge execution or public job receipt."""
    run = Path(run).resolve()
    activation = configured(project) if policy is None else None
    if expected_activation is not None and activation != expected_activation:
        raise ValueError('Shared Judge policy changed since the preparation claim')
    if policy is None and activation is None:
        return None
    protocol = frozen_protocol(run)
    if protocol.get('execution_protocol_version') == VERSION:
        return protocol
    primary = protocol['effective_settings']
    if primary['backend'] != 'zcode_cli' or not primary['model'].startswith('GLM-'):
        return None
    if primary['batch_size'] != 20:
        raise ValueError('The shared Judge policy requires the selected batch size of 20')
    with StateView(run) as state:
        if state.requests() or any(row['status'] != 'untouched' for row in state.all_sources()):
            raise ValueError('Existing Judge execution requires its own audited continuation')
    original = run/'runtime/bootstrap.py'
    old_runtime = original.read_text(encoding='utf-8')
    match = re.search(r'^from (worldview_judge\.\w+) import worker(?:_main)?\s*$', old_runtime, re.M)
    name = match.group(1) if match else None
    if name not in DRIVERS or not (run/'runtime'/Path(*name.split('.')).with_suffix('.py')).is_file():
        raise ValueError('The frozen Judge bootstrap does not identify a supported driver')
    if name.endswith('.weekly_wind_forward_v1'):
        seed_name = 'seed_validation_mx_v2' if protocol['asset'] == 'si' else 'seed_validation_oil_v1'
    elif protocol['asset'] in ('mx', 'si'):
        seed_name = 'seed_validation_mx_v2'
    elif protocol['asset'] in ('oil', 'ndx'):
        seed_name = 'seed_validation_oil_v1'
    else:
        seed_name = 'seed_validation_v3'
    if not (run/'runtime/worldview_judge'/f'{seed_name}.py').is_file():
        raise ValueError('The selected primary Judge seed validator is missing')
    config = policy or backup.binding()
    protocol['frozen_files'] = {name.replace('\\', '/'): value for name, value in protocol['frozen_files'].items()}
    for name_relative in MODULES:
        target = run/'runtime'/name_relative
        if not target.is_file():
            settings.atomic_write(target, (Path(project)/name_relative).read_bytes())
        protocol['frozen_files'][target.relative_to(run).as_posix()] = sha(target)
    ancestor = run/'inputs/execution_parent_protocol.json'
    settings.atomic_write(ancestor, (run/'protocol.json').read_bytes())
    protocol['frozen_files'][ancestor.relative_to(run).as_posix()] = sha(ancestor)
    parent_bootstrap = run/'inputs/execution_parent_bootstrap.py'
    settings.atomic_write(parent_bootstrap, original.read_bytes())
    protocol['frozen_files'][parent_bootstrap.relative_to(run).as_posix()] = sha(parent_bootstrap)
    protocol.update(execution_protocol_version=VERSION, sonnet_backup=None,
                    sonnet_1301_backup=dict(config, driver_module=name, seed_module='worldview_judge.'+seed_name,
                                           activation_sha256=activation))
    settings.atomic_write(original, BOOTSTRAP.encode())
    protocol['frozen_files']['runtime/bootstrap.py'] = sha(original)
    backup.write(run/'protocol.json', protocol)
    settings.atomic_write(run/'protocol.sha256', sha(run/'protocol.json').encode())
    return frozen_protocol(run)


class StateView(State):
    def __init__(self, path):
        super().__init__(path, readonly=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def run_engine(run, **options):
    from .relay_engine_sonnet_1301_v1 import run as execute

    protocol = frozen_protocol(run)
    root = Path(run) / backup.ROOT
    result = backup.merge(Path(run), root, protocol, protocol['sonnet_1301_backup']) if (root/backup.POOL/'SUMMARY.json').is_file() else None
    if result and result[0]['pending'] == 0:
        return dict(backup.read(Path(run)/'summary.json'), accepted=result[0]['accepted'], pending=0)
    driver = importlib.import_module(protocol['sonnet_1301_backup']['driver_module'])
    verify = driver.verify
    if driver.__name__.endswith('.weekly_wind_forward_v1'):
        driver = importlib.import_module('worldview_judge.'+driver.DRIVERS[protocol['asset']][0])
    adapter = SimpleNamespace(verify=verify, **{name: getattr(driver, name) for name in
        ('policy_exclusions', 'sha', 'batch_ids', 'read', 'completed_outcome', 'send_zcode', 'report')})
    return execute(run, adapter, **options)


def worker(run, arguments):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key-file', type=Path)
    args = parser.parse_args(arguments)
    protocol = frozen_protocol(run)
    settings.snapshot_run(run, 'worldview_judging', protocol['asset'], resume=True, project=protocol['project'])
    try:
        settings.mark_run_used(run, project=protocol['project'])
    except Exception as exc:
        backup.write(run/'usage_tracking_warning.json', dict(at_utc=now(), error_type=type(exc).__name__))
    result = run_engine(run, key_file=args.key_file)
    if protocol.get('reprint_review') and result['status'] == 'completed' and not result['pending']:
        from .reprint_review_v1 import write_queue
        from .unattended_state_v2 import run_lock

        review_owner = run/'processing_owner'
        review_owner.mkdir(exist_ok=True)
        with run_lock(review_owner):
            pool = run/backup.ROOT/backup.POOL
            manifest = backup.read(pool/'SUMMARY.json')
            review_input = run/'processed_pool/judgments.jsonl'
            review_input.parent.mkdir(exist_ok=True)
            settings.atomic_write(review_input, (pool/'judgments.jsonl').read_bytes())
            result['reprint_review_candidates'] = write_queue(run, manifest, protocol['reprint_review'])
    print(json.dumps({k: result[k] for k in ('status', 'accepted', 'pending')}))
    return 3 if result['status'] in ('failed', 'blocked_backend') else (2 if result['pending'] else 0)


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', required=True, type=Path)
    args = parser.parse_args(arguments)
    if adopt(args.run) is None:
        parser.error('Enable the shared policy before sealing a newly prepared GLM Judge run')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
