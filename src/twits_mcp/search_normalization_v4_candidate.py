"""Offline RU phrase candidate. Not registered with the active v3 resolver/store.

Finite reviewed phrases disambiguate local context. Outside those phrases v3's
known-only, unanimous-lemma policy applies unchanged. No synonym/aspect merging.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from . import search_normalization_v3 as baseline

VERSION = 'ru-en-search-normalization-v4-candidate1-ru-phrases'
BANK_CASES = frozenset(('банк', 'банка', 'банке', 'банку', 'банком'))
# Only concordant female full-name phrases. Bare surnames remain ambiguous/OOV;
# in particular Набиуллине can refer to masculine Набиуллин and is not included.
FULL_NAME_PAIRS = frozenset((('эльвира', 'набиуллина'), ('эльвиры', 'набиуллиной'),
    ('эльвире', 'набиуллиной'), ('эльвиру', 'набиуллину'),
    ('эльвирой', 'набиуллиной'), ('эльвирою', 'набиуллиной')))
YUAN_LIQUIDITY_PAIRS = frozenset((('юаневая', 'ликвидность'),
    ('юаневой', 'ликвидности'), ('юаневую', 'ликвидность'),
    ('юаневой', 'ликвидностью'), ('юаневою', 'ликвидностью'),
    ('юаневый', 'ликвидность')))


@lru_cache(maxsize=1)
def manifest():
    body = dict(version=VERSION, status='offline_candidate_not_active', parent=baseline.manifest(),
                implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                bank_cases=sorted(BANK_CASES), full_name_pairs=sorted(FULL_NAME_PAIRS),
                yuan_liquidity_pairs=sorted(YUAN_LIQUIDITY_PAIRS),
                phrase_policy='adjacent complete word spans separated by horizontal whitespace only',
                unknown_or_ambiguous='v3 preserved outside reviewed phrase contexts',
                english='unchanged v3', synonym_translation_aspect_expansion=False)
    body['normalizer_id'] = VERSION + ':' + baseline.sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


def normalize_text(text, *, normalizer_id=None):
    identity = manifest()['normalizer_id']
    if normalizer_id is not None and normalizer_id != identity:
        raise ValueError('Candidate normalizer identity mismatch')
    if not isinstance(text, str):
        raise TypeError('Normalization requires original text')
    tokens = list(baseline.TOKEN.finditer(text))
    output = []; cursor = 0; i = 0
    while i < len(tokens):
        word = tokens[i]; pair_output = None
        if i+1 < len(tokens):
            second = tokens[i+1]; gap = text[word.end():second.start()]
            pair = (word[0].casefold(), second[0].casefold())
            if gap and re.fullmatch(r'[^\S\r\n]+', gap):
                if pair[0] in BANK_CASES and pair[1] == 'россии':
                    pair_output = 'банк'+gap+'россии'
                elif pair in FULL_NAME_PAIRS:
                    pair_output = 'эльвира'+gap+'набиуллина'
                elif pair in YUAN_LIQUIDITY_PAIRS:
                    pair_output = 'юаневый'+gap+'ликвидность'
        output.append(text[cursor:word.start()])
        if pair_output is not None:
            output.append(pair_output); cursor = tokens[i+1].end(); i += 2
        else:
            output.append(baseline.word_form(word[0])); cursor = word.end(); i += 1
    output.append(text[cursor:])
    return ''.join(output)
