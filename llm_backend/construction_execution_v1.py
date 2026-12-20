"""Construction config capability using the existing durable single-request executor."""
from .execution_v5 import ExecutionConfig as BaseConfig, execute, build_body, ExecutionFailure, UnresolvedRequest


class ExecutionConfig(BaseConfig):
    def __post_init__(self):
        if self.backend != 'codex_cli':
            return super().__post_init__()
        if ((self.model, self.reasoning_effort, self.provider_slug) != ('gpt-6.1-sol', 'medium', 'codex-cli')
                or type(self.timeout_seconds) is not int or not 1 <= self.timeout_seconds <= 1200
                or self.max_output_tokens != 32768):
            raise ValueError('Require Sol Medium with the existing native CLI output allowance')


def make_executor(*, binding, scheduler=None, transport=None, **options):
    if binding['backend'] == 'codex_cli':
        if transport != 'codex_cli':
            raise ValueError('Frozen native Codex transport required')
        from .adapters.codex_construction_v1 import CodexConstruction
        return CodexConstruction(binding, scheduler, options['scheduler_lease'])
    from .relay_transport_v6 import make_executor as previous
    return previous(binding=binding, scheduler=scheduler, transport=transport, **options)
