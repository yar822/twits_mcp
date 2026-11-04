"""Add direct Python OpenRouter transport without modifying earlier factories."""
from llm_backend.relay_transport_v2 import make_executor as previous

def make_executor(*,binding,scheduler=None,transport=None,**options):
    if binding['backend']=='openrouter':
        if transport!='openrouter_python':raise ValueError('OpenRouter requires direct Python transport')
        from llm_backend.adapters.openrouter_relay_v3 import OpenRouter
        return OpenRouter(binding,scheduler,options['scheduler_lease'],
            connect_timeout_ms=options.get('connect_timeout_ms',30000))
    if transport=='openrouter_python':raise ValueError('OpenRouter transport requires OpenRouter binding')
    return previous(binding=binding,scheduler=scheduler,transport=transport,**options)
