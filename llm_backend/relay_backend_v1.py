"""Freeze non-secret backend identity; resolve account-scoped Relay gates."""
import hashlib
import json
from pathlib import Path
from llm_backend.files import digest
from llm_backend.adapters.claude import standalone_cli

MODELS = ('claude-sonnet-4-6', 'claude-haiku-5-5', 'claude-sonnet-5-5')


def account_identity(account_file=None):
    account = json.loads(Path(account_file or Path.home()/'.claude.json').read_bytes())['oauthAccount']
    if not account.get('accountUuid') or not account.get('organizationUuid'):
        raise ValueError('Claude account identity is unavailable')
    if account.get('hasExtraUsageEnabled') is not False:
        raise ValueError('Claude subscription requires extra usage disabled')
    return digest(dict(backend='claude_cli', account=account['accountUuid'], organization=account['organizationUuid']))


def freeze(config, *, cli=None, account_file=None):
    if config['backend'] == 'zcode_cli':
        return dict(backend='zcode_cli')
    if config['backend'] != 'claude_cli' or config['model'] not in MODELS or config['reasoning'] != 'low':
        raise ValueError('Unsupported Relay backend/model/effort binding')
    executable = Path(cli or standalone_cli()).resolve()
    return dict(backend='claude_cli', account_id=account_identity(account_file),
                cli_executable=str(executable), cli_sha256=hashlib.sha256(executable.read_bytes()).hexdigest())


def verify(binding, *, account_file=None):
    if binding['backend'] == 'claude_cli':
        if binding['account_id'] != account_identity(account_file):
            raise ValueError('Claude account changed; prepare an audited continuation')
        if hashlib.sha256(Path(binding['cli_executable']).read_bytes()).hexdigest() != binding['cli_sha256']:
            raise ValueError('Claude executable changed; prepare an audited continuation')


def scheduler(binding, runtime, *, key_file=None):
    from llm_backend.relay.client import Scheduler
    from llm_backend import rate_limit
    runtime = Path(runtime).resolve()
    if binding['backend'] == 'claude_cli':
        gate = runtime/'claude_cli/accounts'/binding['account_id']
    elif binding['backend'] == 'zcode_cli':
        rate_limit.RUNTIME_DIRECTORY = runtime
        key = Path(key_file).read_text(encoding='utf-8-sig').strip()
        gate = rate_limit.api_key_rate_directory('zcode_cli', key)
    else:
        raise ValueError('Unsupported Relay backend')
    gate.mkdir(parents=True, exist_ok=True)
    if binding['backend'] == 'claude_cli':
        # Drain legacy clients before cutover. Retain their recorded protected
        # stop/cooldown on first account-gate creation; never clear old state.
        legacy = runtime/'claude_cli/state.json'
        if legacy.exists():
            previous = json.loads(legacy.read_bytes())
            imported = {k: previous[k] for k in ('fatal','blockedUntilMs','lastStartMs') if k in previous}
            if imported:
                imported['relay_account_migration'] = dict(source_sha256=hashlib.sha256(legacy.read_bytes()).hexdigest())
                try:
                    with (gate/'state.json').open('x',encoding='utf8') as stream:
                        stream.write(json.dumps(imported))
                except FileExistsError:pass
    return Scheduler(gate, endpoint=runtime/'relay/endpoint.json')
