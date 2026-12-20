"""Validate every applied judge parameter against the frozen runner capabilities."""
from .unattended_state_v2 import MAX_CORRECTIONS

VERSION = 'light-unattended-config-v1.7-user-effort'


def validate(config, capabilities, validator_version, *, binding=None):
    rules=capabilities['parameters']
    missing=set(rules)-set(config);unknown=set(config)-set(rules)
    if missing or unknown:
        raise ValueError(f'Judge parameters missing={sorted(missing)}, unsupported={sorted(unknown)}')
    for name,rule in rules.items():
        value=config[name]
        if config['backend']=='openrouter' and name in ('model','reasoning','provider_slug','provider_response_name'):
            if not isinstance(value,str) or not value.strip():
                raise ValueError('Explicit OpenRouter parameter required: '+name)
            continue
        if rule['type']=='integer':
            if type(value)is not int or value<rule['minimum'] or ('maximum'in rule and value>rule['maximum']):
                raise ValueError(f'Unsupported {name}={value!r}; supported bounds {rule}')
        elif rule['type']=='string':
            values=[validator_version]if rule.get('binding')=='selected_validator'else rule['values']
            if not isinstance(value,str)or value not in values:
                raise ValueError(f'Unsupported {name}={value!r}; supported values {values}')
        else:raise ValueError('Unknown capability rule type: '+name)
    if rules['max_correction_rounds']['maximum']!=MAX_CORRECTIONS:
        raise ValueError('Checkpoint safety ceiling and runner capabilities disagree')
    # Match the selected existing transport's own supported bounds before dispatch.
    from llm_backend.execution_v6 import ExecutionConfig
    from llm_backend.adapters.zcode import ZCodeCLI
    ExecutionConfig(backend=config['backend'],model=config['model'],provider_slug=config['provider_slug'],
        provider_response_name=config['provider_response_name'],reasoning_effort=config['reasoning'],
        timeout_seconds=config['timeout_seconds'],max_output_tokens=config['max_output_tokens'],
        **__import__('llm_backend.relay_backend_v8',fromlist=['execution_kwargs']).execution_kwargs(binding))
    if config['backend']=='zcode_cli':
        ZCodeCLI(normal_interval_ms=config['normal_interval_ms'],max_connect_attempts=config['max_connect_attempts'])
    return dict(config)
