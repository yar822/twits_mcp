"""GLM-5.4 direct Z.ai transports on the existing Relay admission contract."""
from .relay_transport import resolve_transport
from .relay_transport_v8 import make_executor as previous
from .relay_backend_v9 import verify


def make_executor(*, binding, scheduler=None, transport=None, **options):
    if binding['backend'] != 'zcode_cli':
        return previous(binding=binding, scheduler=scheduler, transport=transport, **options)
    verify(binding)
    selected = resolve_transport(transport)
    if selected == 'python_api':
        from .adapters.python_api_relay_v2 import PythonAPI
        return PythonAPI(scheduler=scheduler, **{k: v for k, v in options.items()
            if k in ('scheduler_lease', 'scheduler_policy', 'connect_timeout_ms', 'connection_factory')})
    from .adapters.zcode_relay_v2 import ZCodeCLI
    return ZCodeCLI(**{k: v for k, v in options.items() if k not in ('scheduler', 'connection_factory')})
