"""Loss-preserving v4: conservative v3 text plus finite original phrase families.

No contextual rewriting of component words. Shared v4 compilers consult
literal_predicate; ordinary words and all original-text access remain unchanged.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from . import search_normalization_v3 as baseline

VERSION = 'ru-en-search-normalization-v4-phrase-aware'
BANK_CASES = ('банк', 'банка', 'банке', 'банку', 'банком')
FULL_NAME_PAIRS = (('эльвира','набиуллина'),('эльвиры','набиуллиной'),
    ('эльвире','набиуллиной'),('эльвиру','набиуллину'),
    ('эльвирой','набиуллиной'),('эльвирою','набиуллиной'))
YUAN_PAIRS = (('юаневая','ликвидность'),('юаневой','ликвидности'),
    ('юаневую','ликвидность'),('юаневой','ликвидностью'),
    ('юаневою','ликвидностью'),('юаневый','ликвидность'))


def _pattern(pairs):
    # Every explicit raw phrase is anchored and horizontal/line bounded.
    return r'(?<!\w)(?:'+'|'.join(re.escape(a)+r'[^\S\r\n]{1,3}'+re.escape(b) for a,b in pairs)+r')(?!\w)'


FAMILIES = (
    ('bank_of_russia', tuple((form,'россии') for form in BANK_CASES)),
    ('elvira_nabiullina', FULL_NAME_PAIRS),
    ('yuan_liquidity', YUAN_PAIRS),
)


def literal_predicate(phrase):
    """Explicit versioned query policy, not inferred regex-looking syntax."""
    key = tuple(re.split(r'[^\S\r\n]+',phrase.strip().casefold()))
    for family,pairs in FAMILIES:
        if key in pairs:
            return dict(kind='regex',pattern=_pattern(pairs),field='original')
    return None


@lru_cache(maxsize=1)
def manifest():
    parent = baseline.manifest()
    body = dict(version=VERSION,parent=parent,
        implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        text_projection='exact conservative v3, no component-word losses',
        query_phrase_families={key:[list(pair) for pair in pairs] for key,pairs in FAMILIES},
        query_policy='finite full-phrase aliases on original text; no arbitrary regex inference',
        unknown_or_ambiguous='v3 unchanged; no bare surname or generic suffix guessing',
        synonym_translation_aspect_expansion=False)
    body['normalizer_id']=VERSION+':'+baseline.sha(json.dumps(body,sort_keys=True,ensure_ascii=False))
    return body


def normalize_text(text):
    manifest()
    return baseline.normalize_text(text)
