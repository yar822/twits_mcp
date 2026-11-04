"""Compatibility imports plus the unchanged worldview-specific layout wrapper."""
import copy
import json
from ._llm_backend_compat import canonical_module as _canonical_module
_canonical_module("llm_backend.prompt_layout")
from llm_backend.prompt_layout import (LEGACY, FIXED, reference_messages, prefix_hash, request_prefix_key, openrouter_messages, cache_metrics)


def fixed_messages(instructions, payload):
    dynamic = copy.deepcopy(payload)
    if 'worldview' not in dynamic:
        raise ValueError('Fixed-system layout requires an explicit frozen worldview')
    frozen = {'worldview':dynamic.pop('worldview')}
    system = instructions + '\n\nFROZEN WORLDVIEW REFERENCE DATA:\n' + json.dumps(
        frozen,ensure_ascii=False,separators=(',',':'),sort_keys=True)
    return [{'role':'system','content':system},
            {'role':'user','content':json.dumps(dynamic,ensure_ascii=False,separators=(',',':'))}]
