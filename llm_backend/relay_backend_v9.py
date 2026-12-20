"""Caller-selected effort bindings, preserving the existing Relay account gates."""
import copy
import hashlib
import json
from pathlib import Path

from .efforts_v2 import validate
from .relay_backend_v5 import freeze as old_freeze, verify as old_verify
from .relay_backend_v6 import scheduler, key_path, ACCOUNT, PROFILE


def freeze(config, **options):
    effort = validate(config['backend'], config['model'], config['reasoning'])
    if config['backend'] == 'codex_cli':
        if config['provider_slug'] != 'codex-cli':
            raise ValueError('Codex CLI provider required')
        profile = json.loads(PROFILE.read_bytes())
        if profile['backend'] != 'codex_cli':
            raise ValueError('Codex profile required')
        executable = Path(profile['cli_executable']).resolve()
        return dict(backend='codex_cli', account_id=ACCOUNT, model=config['model'],
                    reasoning=effort, cli_executable=str(executable),
                    cli_sha256=hashlib.sha256(executable.read_bytes()).hexdigest())
    # Reuse the established route, account, executable and output validation.
    if config['backend'] == 'openrouter' and options.get('openrouter_policy') is not None:
        options = dict(options)
        document = copy.deepcopy(options['openrouter_policy'])
        selected = document['models'].get(config['model'])
        if selected is not None:
            selected['reasoning'] = 'low'
        options['openrouter_policy'] = document
    binding = old_freeze({**config, 'reasoning': 'low'}, **options)
    if binding['backend'] == 'openrouter':
        binding['profile']['reasoning'] = effort
    else:
        binding.update(model=config['model'], reasoning=effort)
    return binding


def verify(binding, **options):
    if binding['backend'] == 'openrouter':
        profile = binding['profile']
        validate('openrouter', profile['model'], profile['reasoning'])
        original = copy.deepcopy(binding)
        original['profile']['reasoning'] = 'low'
        return old_verify(original, **options)
    validate(binding['backend'], binding['model'], binding['reasoning'])
    if binding['backend'] == 'codex_cli':
        if (binding['account_id'] != ACCOUNT or
                hashlib.sha256(Path(binding['cli_executable']).read_bytes()).hexdigest() != binding['cli_sha256']):
            raise ValueError('Frozen Codex account or executable changed')
    else:
        old_verify(binding, **options)


def execution_kwargs(binding):
    return {}
