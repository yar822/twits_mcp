"""Frozen per-model ordered OpenRouter routes; prior backends remain unchanged."""
import copy
from llm_backend.relay_backend_v2 import freeze as previous_freeze, verify as previous_verify
from llm_backend.relay_backend_v2 import scheduler, key_path, execution_kwargs


def freeze(config, *, openrouter_policy=None, **options):
    if config['backend'] != 'openrouter':
        return previous_freeze(config, **options)
    document = openrouter_policy
    if not isinstance(document, dict) or document.get('schema') != 'openrouter-model-routes-v2':
        raise ValueError('Versioned ordered OpenRouter model settings required')
    model = config['model']
    if model not in document['models']:
        raise ValueError('OpenRouter model has no explicit routing profile')
    selected = document['models'][model]
    route = selected['provider']
    order = route['order']
    names = selected['provider_response_names']
    if (not isinstance(order, list) or not order or any(not isinstance(v, str) or not v.strip() for v in order)
        or len(set(order)) != len(order) or route != dict(order=order, only=order, allow_fallbacks=True)
        or not isinstance(names, list) or len(names) != len(order)
        or any(not isinstance(v, str) or not v.strip() for v in names)):
        raise ValueError('Ordered providers and response identities must be explicit')
    # Reuse the original finite-cap, output, reasoning and local-key validation.
    p = dict(schema='openrouter-relay-binding-v1', key_file=document['key_file'], model=model,
             provider_slug=order[0], provider_response_name=names[0], quantization=None,
             input_price_cap_per_million=selected['input_price_cap_per_million'],
             output_price_cap_per_million=selected['output_price_cap_per_million'],
             context_window=selected['context_window'], max_output_tokens=selected['max_output_tokens'],
             reasoning_enabled=selected['reasoning_enabled'], allow_fallbacks=False)
    binding = previous_freeze(config, openrouter_policy=p)
    binding['profile'].update(schema='openrouter-relay-binding-v2', allow_fallbacks=True,
                              provider_order=copy.deepcopy(order), provider_response_names=copy.deepcopy(names))
    return binding


def verify(binding, **options):
    if binding['backend'] != 'openrouter':
        return previous_verify(binding, **options)
    p = binding['profile']
    selected = {k: p[k] for k in ('input_price_cap_per_million', 'output_price_cap_per_million',
                                  'context_window', 'max_output_tokens', 'reasoning_enabled')}
    selected.update(provider=dict(order=p['provider_order'], only=p['provider_order'], allow_fallbacks=True),
                    provider_response_names=p['provider_response_names'])
    document = dict(schema='openrouter-model-routes-v2', key_file=p['key_file'], models={p['model']: selected})
    expected = freeze(dict(backend='openrouter', model=p['model'], provider_slug=p['provider_slug'],
                          provider_response_name=p['provider_response_name'], reasoning='low',
                          max_output_tokens=p['max_output_tokens']), openrouter_policy=document)
    if expected != binding:
        raise ValueError('Frozen ordered OpenRouter binding differs from validated profile')
