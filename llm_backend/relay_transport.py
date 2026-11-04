"""Shared executor selection. Relay admission and scheduling are unchanged."""
import json
from pathlib import Path

DEFAULT_TRANSPORT='python_api'
SUPPORTED=('python_api','zcode_node')

def resolve_transport(value=None, *, project=None):
    if value is None:
        profile=Path(project or Path(__file__).resolve().parents[1])/'config/relay_transport.json'
        if profile.exists():
            settings=json.loads(profile.read_bytes())
            if set(settings)!={'default_transport'}:raise ValueError('Invalid Relay transport defaults')
            value=settings['default_transport']
        else:value=DEFAULT_TRANSPORT
    if value not in SUPPORTED:raise ValueError('Unsupported Relay HTTP transport')
    return value

def make_executor(*, transport=None, **options):
    selected=resolve_transport(transport)
    if selected=='python_api':
        from llm_backend.adapters.python_api_relay_v1 import PythonAPI
        return PythonAPI(**{k:v for k,v in options.items() if k in
            ('scheduler_lease','scheduler_policy','connect_timeout_ms','scheduler','connection_factory')})
    from llm_backend.adapters.zcode_relay_v1 import ZCodeCLI
    return ZCodeCLI(**{k:v for k,v in options.items() if k not in ('scheduler','connection_factory')})
