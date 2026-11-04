"""Backend-aware Relay executor selection; legacy transport factory is immutable."""
from llm_backend.relay_transport import resolve_transport, make_executor as legacy_executor


def make_executor(*, binding, scheduler=None, transport=None, **options):
    if binding['backend'] == 'claude_cli':
        if transport != 'claude_cli':
            raise ValueError('Claude binding requires Claude CLI transport')
        from llm_backend.adapters.claude_relay_v1 import ClaudeCLI
        return ClaudeCLI(binding=binding, scheduler=scheduler,
                         scheduler_lease=options['scheduler_lease'])
    if transport == 'claude_cli':
        raise ValueError('ZCode binding cannot use Claude transport')
    return legacy_executor(transport=transport, scheduler=scheduler, **options)
