"""Ordered OpenRouter routes with uncapped prices and provider-default reasoning."""
import copy
from llm_backend.relay_backend_v3 import freeze as previous_freeze,verify as previous_verify
from llm_backend.relay_backend_v3 import scheduler,key_path


def freeze(config, *, openrouter_policy=None, **options):
    if config['backend']!='openrouter':return previous_freeze(config,**options)
    document=openrouter_policy
    if not isinstance(document,dict) or document.get('schema')!='openrouter-model-routes-v3':
        raise ValueError('Simplified OpenRouter model settings required')
    model=config['model']
    selected=document['models'].get(model)
    fields={'provider','provider_response_names','context_window','max_output_tokens','reasoning'}
    if not isinstance(selected,dict) or set(selected)!=fields or selected['reasoning']!='default' or config['reasoning']!='default':
        raise ValueError('OpenRouter uses provider-default reasoning and no price caps')
    # Reuse route/identity/path/output validation without carrying the temporary
    # compatibility fields into the frozen binding or the request.
    temporary=copy.deepcopy(document);temporary['schema']='openrouter-model-routes-v2'
    temporary['models']={model:copy.deepcopy(selected)}
    entry=temporary['models'][model];entry.pop('reasoning')
    entry.update(input_price_cap_per_million=0,output_price_cap_per_million=0,reasoning_enabled=False)
    binding=previous_freeze({**config,'reasoning':'low'},openrouter_policy=temporary)
    p=binding['profile']
    for name in ('input_price_cap_per_million','output_price_cap_per_million','reasoning_enabled'):p.pop(name)
    p.update(schema='openrouter-relay-binding-v3',reasoning='default')
    return binding


def verify(binding,**options):
    if binding['backend']!='openrouter':return previous_verify(binding,**options)
    p=binding['profile']
    selected={k:p[k]for k in ('context_window','max_output_tokens','reasoning')}
    selected.update(provider=dict(order=p['provider_order'],only=p['provider_order'],allow_fallbacks=True),
                    provider_response_names=p['provider_response_names'])
    expected=freeze(dict(backend='openrouter',model=p['model'],provider_slug=p['provider_slug'],
                        provider_response_name=p['provider_response_name'],reasoning='default',
                        max_output_tokens=p['max_output_tokens']),
                    openrouter_policy=dict(schema='openrouter-model-routes-v3',key_file=p['key_file'],models={p['model']:selected}))
    if expected!=binding:raise ValueError('Frozen simplified OpenRouter profile differs')


def execution_kwargs(binding):
    # Defaults in the versioned executor omit pricing and reasoning on the wire.
    return {}
