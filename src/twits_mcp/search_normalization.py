"""Single version resolver for new preparations and shared message access.

Only conservative v3 is supported by active services. Historical versions live
in their immutable source/frozen artifacts and archived derived data.
"""
from . import search_normalization_v3 as v3

sha = v3.sha


def implementation(normalizer_id=None):
    if normalizer_id is None:
        return v3
    if isinstance(normalizer_id, str) and normalizer_id.startswith(('ru-en-search-normalization-v1:', 'ru-en-search-normalization-v2:')):
        raise ValueError('Normalizer retired from active services; rebuild with conservative v3 or use frozen historical artifacts')
    if normalizer_id == v3.manifest()['normalizer_id']:
        return v3
    raise ValueError('Normalizer identity mismatch; use the frozen inputs or explicitly prepare a new version')


def manifest(normalizer_id=None):
    return implementation(normalizer_id).manifest()


def normalize_text(text, *, normalizer_id=None):
    return implementation(normalizer_id).normalize_text(text)
