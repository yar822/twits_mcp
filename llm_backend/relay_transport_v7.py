"""Add the existing-lease Codex Judge transport."""
from .relay_transport_v6 import make_executor as previous

def make_executor(*, binding, scheduler=None, transport=None, **options):
    if binding["backend"] == "codex_cli":
        if transport != "codex_cli":
            raise ValueError("Codex requires its frozen native transport")
        from .adapters.codex_judge_relay_v1 import CodexJudge
        return CodexJudge(binding, scheduler, options["scheduler_lease"])
    return previous(binding=binding, scheduler=scheduler, transport=transport, **options)
