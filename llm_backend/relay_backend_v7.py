"""Explicit Sol Medium construction identity; existing Terra/other bindings unchanged."""
import hashlib
import json
from pathlib import Path
from .relay_backend_v6 import freeze as previous_freeze, verify as previous_verify
from .relay_backend_v6 import scheduler, key_path, execution_kwargs, ACCOUNT, PROFILE


def freeze(config, **options):
    if config['backend'] != 'codex_cli' or config['model'] != 'gpt-6.1-sol':
        return previous_freeze(config, **options)
    if config['reasoning'] != 'medium' or config['provider_slug'] != 'codex-cli':
        raise ValueError('Sol construction requires explicit Medium reasoning')
    profile = json.loads(PROFILE.read_bytes())
    if profile['backend'] != 'codex_cli':raise ValueError('Codex CLI profile required')
    executable = Path(profile['cli_executable']).resolve()
    return dict(backend='codex_cli', account_id=ACCOUNT, model='gpt-6.1-sol', reasoning='medium',
                cli_executable=str(executable), cli_sha256=hashlib.sha256(executable.read_bytes()).hexdigest())


def verify(binding, **options):
    if binding.get('model') != 'gpt-6.1-sol':
        return previous_verify(binding, **options)
    if (binding['backend'] != 'codex_cli' or binding['account_id'] != ACCOUNT or binding['reasoning'] != 'medium'
            or hashlib.sha256(Path(binding['cli_executable']).read_bytes()).hexdigest() != binding['cli_sha256']):
        raise ValueError('Frozen Sol identity/effort/executable changed')
