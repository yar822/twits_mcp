"""OpenRouter routing bindings plus preserved Claude/ZCode identity handling."""
import math
from pathlib import Path
from llm_backend.relay_backend_v1 import freeze as previous_freeze,verify as previous_verify,scheduler as previous_scheduler

FIELDS={'schema','key_file','model','provider_slug','provider_response_name','quantization',
        'input_price_cap_per_million','output_price_cap_per_million','context_window',
        'max_output_tokens','reasoning_enabled','allow_fallbacks'}

def freeze(config,*,openrouter_policy=None,**options):
    if config['backend']!='openrouter':return previous_freeze(config,**options)
    p=openrouter_policy
    if not isinstance(p,dict) or set(p)!=FIELDS or p['schema']!='openrouter-relay-binding-v1':
        raise ValueError('Explicit frozen OpenRouter routing profile required')
    if any(config[k]!=p[k]for k in ('model','provider_slug','provider_response_name')):
        raise ValueError('OpenRouter model/provider does not match its selected profile')
    if p['allow_fallbacks']is not False or p['reasoning_enabled']is not False or config['reasoning']!='low':
        raise ValueError('This OpenRouter profile pins non-reasoning mode with no fallback')
    for k in ('input_price_cap_per_million','output_price_cap_per_million'):
        if type(p[k])not in(int,float) or not math.isfinite(p[k]) or p[k]<0:raise ValueError('Explicit finite price caps required')
    if (type(p['context_window'])is not int or p['context_window']<1 or type(p['max_output_tokens'])is not int
        or not 1<=config['max_output_tokens']<=p['max_output_tokens']<=128000):raise ValueError('OpenRouter output/context limits invalid')
    key=Path(p['key_file'])
    if key.is_absolute() or '..'in key.parts or not key.parts:raise ValueError('Project-relative key path required')
    return dict(backend='openrouter',profile=dict(p))

def verify(binding,**options):
    if binding['backend']!='openrouter':return previous_verify(binding,**options)
    p=binding['profile']
    freeze(dict(backend='openrouter',model=p['model'],provider_slug=p['provider_slug'],
        provider_response_name=p['provider_response_name'],reasoning='low',max_output_tokens=p['max_output_tokens']),openrouter_policy=p)

def execution_kwargs(binding):
    if not binding or binding['backend']!='openrouter':return {}
    return {k:binding['profile'][k]for k in ('quantization','input_price_cap_per_million','output_price_cap_per_million')}

def key_path(binding,project,key_file=None):
    if key_file is not None:return Path(key_file).resolve()
    if binding['backend']=='openrouter':return Path(project)/binding['profile']['key_file']
    if binding['backend']=='zcode_cli':return Path(project)/'_secrets/zcode_api.txt'
    return None

def scheduler(binding,runtime,*,key_file=None):
    if binding['backend']!='openrouter':return previous_scheduler(binding,runtime,key_file=key_file)
    from llm_backend import rate_limit
    from llm_backend.relay.client import Scheduler
    if key_file is None:raise ValueError('OpenRouter key file must be resolved locally')
    key=Path(key_file).read_text(encoding='utf-8-sig').strip()
    if not 20<=len(key)<=300 or any(c.isspace()for c in key):raise ValueError('Invalid OpenRouter key file')
    rate_limit.RUNTIME_DIRECTORY=Path(runtime).resolve()
    gate=rate_limit.api_key_rate_directory('openrouter',key);gate.mkdir(parents=True,exist_ok=True)
    return Scheduler(gate,endpoint=Path(runtime).resolve()/'relay/endpoint.json')
