"""Backend-neutral message layout and provider-specific prefix-cache accounting."""
import copy
import hashlib
import json

LEGACY = 'legacy'
FIXED = 'fixed_system_v1'


def reference_messages(instructions, reference, payload):
    """Generic fixed reference prefix; changing state/evidence stays in user data.

    Unlike fixed_messages this does not require a headline/worldview schema.
    Preserve fixed_messages unchanged for existing frozen headline recipes.
    """
    if not isinstance(instructions,str) or not instructions.strip():
        raise ValueError('Explicit nonempty instructions required')
    return [
        {'role':'system','content':instructions+'\n\nFROZEN REFERENCE DATA:\n'+json.dumps(
            reference,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False)},
        {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'),sort_keys=True,allow_nan=False)},
    ]




def prefix_hash(messages):
    content=messages[0]['content']
    if isinstance(content,list):content=''.join(b['text'] for b in content if b['type']=='text')
    return hashlib.sha256(content.encode('utf8')).hexdigest()


def request_prefix_key(body, provider):
    return hashlib.sha256(json.dumps({'model':body['model'],'provider':provider,
        'prefix':prefix_hash(body['messages'])},sort_keys=True).encode()).hexdigest()


def openrouter_messages(messages, model, provider):
    result=copy.deepcopy(messages)
    # Other routes use implicit caching. Do not send unsupported controls merely
    # because a model belongs to a family with some cache-capable snapshots.
    alibaba_models={'deepseek/deepseek-v3.2','qwen/qwen3-max','qwen/qwen-plus',
        'qwen/qwen3.6-plus','qwen/qwen3-coder-plus','qwen/qwen3-coder-flash'}
    if model.startswith('anthropic/') or provider.startswith('anthropic') or (
            provider.startswith('alibaba') and model in alibaba_models):
        result[0]['content']=[{'type':'text','text':result[0]['content'],
                              'cache_control':{'type':'ephemeral'}}]
    return result


def cache_metrics(usage, *, shape):
    if shape=='openrouter':
        details=usage.get('prompt_tokens_details') or {}
        read=details.get('cached_tokens');write=details.get('cache_write_tokens')
        total=usage.get('prompt_tokens')
    else:
        read=usage.get('cache_read_input_tokens');write=usage.get('cache_creation_input_tokens')
        # Anthropic reports uncached input separately; preserve the raw counters
        # too so compatible providers' accounting can be audited independently.
        total=(sum(usage[k] for k in ('input_tokens','cache_read_input_tokens','cache_creation_input_tokens'))
               if all(isinstance(usage.get(k),int) for k in ('input_tokens','cache_read_input_tokens','cache_creation_input_tokens')) else None)
    return dict(cache_read_tokens=read,cache_write_tokens=write,total_input_tokens=total,
        cache_hit=read>0 if isinstance(read,int) else None,cache_read_reported=read is not None,
        cache_write_reported=write is not None,raw_usage=copy.deepcopy(usage))
