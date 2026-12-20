"""Versioned v4 entry point; v3 pins remain exact, retired v1/v2 stay rejected."""
from . import search_normalization_v3 as v3, search_normalization_v4 as v4

sha=v3.sha


def implementation(normalizer_id=None):
    if normalizer_id is None:
        return v4
    if isinstance(normalizer_id,str) and normalizer_id.startswith(('ru-en-search-normalization-v1:','ru-en-search-normalization-v2:')):
        raise ValueError('Normalizer retired from active services')
    for module in (v3,v4):
        if isinstance(normalizer_id,str) and normalizer_id.startswith(module.VERSION+':'):
            if normalizer_id==module.manifest()['normalizer_id']:
                return module
            break
    raise ValueError('Normalizer identity mismatch; require exact supported version')


def manifest(normalizer_id=None):
    return implementation(normalizer_id).manifest()


def normalize_text(text,*,normalizer_id=None):
    return implementation(normalizer_id).normalize_text(text)


def literal_predicate(phrase,*,normalizer_id=None):
    module=implementation(normalizer_id)
    return module.literal_predicate(phrase) if module is v4 else None
