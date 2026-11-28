"""Add a pinned Codex subscription binding to the existing Relay backends."""
import hashlib
import json
from pathlib import Path

from .relay_backend_v5 import execution_kwargs, key_path
from .relay_backend_v5 import freeze as previous_freeze
from .relay_backend_v5 import scheduler as previous_scheduler
from .relay_backend_v5 import verify as previous_verify

PROFILE = Path(__file__).parent / 'config/codex_luna_low.json'
ACCOUNT = hashlib.sha256(b'local-chatgpt-login').hexdigest()


def freeze(config, **options):
    if config['backend'] != 'codex_cli':
        return previous_freeze(config, **options)
    if (config['model'] != 'gpt-6.1-terra' or config['reasoning'] != 'low'
            or config['provider_slug'] != 'codex-cli'):
        raise ValueError('Codex Judge requires Terra 6.1 Low')
    profile = json.loads(PROFILE.read_bytes())
    executable = Path(profile['cli_executable']).resolve()
    if profile['backend'] != 'codex_cli' or profile['reasoning'] != 'low':
        raise ValueError('Invalid Codex execution profile')
    return dict(backend='codex_cli', account_id=ACCOUNT,
                model=config['model'], reasoning='low', cli_executable=str(executable),
                cli_sha256=hashlib.sha256(executable.read_bytes()).hexdigest())


def verify(binding, **options):
    if binding['backend'] != 'codex_cli':
        return previous_verify(binding, **options)
    if (binding['account_id'] != ACCOUNT or binding['model'] != 'gpt-6.1-terra'
            or binding['reasoning'] != 'low'
            or hashlib.sha256(Path(binding['cli_executable']).read_bytes()).hexdigest()
            != binding['cli_sha256']):
        raise ValueError('Frozen Codex identity or executable differs')


def scheduler(binding, runtime, *, key_file=None):
    if binding['backend'] != 'codex_cli':
        return previous_scheduler(binding, runtime, key_file=key_file)
    from .relay.client import Scheduler
    runtime = Path(runtime).resolve()
    gate = runtime / 'codex_cli/accounts' / binding['account_id']
    gate.mkdir(parents=True, exist_ok=True)
    return Scheduler(gate, endpoint=runtime / 'relay/endpoint.json')
