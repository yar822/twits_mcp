"""Relay adapters that preserve caller-selected effort on the wire."""
from .relay_transport import make_executor as zcode_executor
from .relay_backend_v8 import verify


def make_executor(*, binding, scheduler=None, transport=None, **options):
    verify(binding)
    backend = binding['backend']
    expected = {'claude_cli': 'claude_cli', 'codex_cli': 'codex_cli', 'openrouter': 'openrouter_python'}
    if backend in expected and transport != expected[backend]:
        raise ValueError('Transport differs from the frozen backend')
    if backend == 'claude_cli':
        from .adapters.claude_relay_v2 import ClaudeCLI
        return ClaudeCLI(binding, scheduler, options['scheduler_lease'])
    if backend == 'codex_cli':
        from .adapters.codex_judge_relay_v2 import CodexJudge
        return CodexJudge(binding, scheduler, options['scheduler_lease'])
    if backend == 'openrouter':
        from .adapters.openrouter_relay_v5 import OpenRouter
        return OpenRouter(binding, scheduler, options['scheduler_lease'],
                          connect_timeout_ms=options.get('connect_timeout_ms', 30000))
    return zcode_executor(transport=transport, scheduler=scheduler, **options)
