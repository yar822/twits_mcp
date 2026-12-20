"""Guarded ordered RU/EN search projection; v1 remains immutable.

This is conservative dictionary normalization, not contextual disambiguation.
Reviewed aliases are deliberately explicit; unknown Russian guesses stay off.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from . import search_normalization_v1 as legacy

VERSION = 'ru-en-search-normalization-v2'
# Recognize spans before individual words; preserve punctuation and source case.
TOKEN = re.compile(r'https?://\S+|[#@$][\w.!:/-]+|(?<!\w)[A-Za-z]+(?:[&/][A-Za-z]+)+(?!\w)|\w+(?:[’\x27-]\w+)*', re.UNICODE)
ACRONYMS = legacy.ACRONYMS | frozenset('AI AGI API LLM NLP EPS BPS IPO SEC CEO CFO COO CTO PMI ISM NFP PBOC BOE RBA RBNZ BOE BIS WTO WHO NATO РСБУ МСФО КСИР ИИ'.split())
# Single-letter dictionary guesses corrupt units, initials and structured forms.
# No blanket uppercase protection: most MarketFeed prose is uppercase.
ENGLISH = {
    'taxes': 'tax', 'tax': 'tax', 'greed': 'greed', 'gone': 'go',
    'fell': 'fall',
    # Prefer the noun family for ambiguous -ing forms in context-free retrieval.
    # We do not claim to distinguish a verbal "meeting" from a noun.
    'meeting': 'meeting', 'meetings': 'meeting',
    'opening': 'opening', 'openings': 'opening',
    'warning': 'warning', 'warnings': 'warning',
    'lower': 'lower', 'lowers': 'lower', 'lowered': 'lower', 'lowering': 'lower',
    'matter': 'matter', 'matters': 'matter',
    'defence': 'defense', 'defences': 'defense',
}
# Shared entity vocabulary, not a workflow/instrument-specific alias layer.
ENTITY_FAMILIES = {
    'набиуллина': 'набиуллина набиуллиной набиуллину набиуллиною',
    'пауэлл': 'пауэлл пауэлла пауэллу пауэллом пауэлле',
    'силуанов': 'силуанов силуанова силуанову силуановым силуанове',
    'мосбиржа': 'мосбиржа мосбиржи мосбирже мосбиржу мосбиржей мосбиржею',
    'бессент': 'бессент бессента бессенту бессентом бессенте',
    'зеленский': 'зеленский зеленского зеленскому зеленским зеленском',
}
RUSSIAN = {form: canonical for canonical, forms in ENTITY_FAMILIES.items() for form in forms.split()}
RUSSIAN.update({form: 'долговой' for form in 'долговой долгового долговому долговым долговом долговая долговую долговою долговое долговые долговых долговыми'.split()})
RUSSIAN.update({form: 'токен' for form in 'токен токена токену токеном токене токены токенов токенам токенами токенах'.split()})


@lru_cache(maxsize=1)
def manifest():
    parent = legacy.manifest()
    body = dict(version=VERSION, parent=parent,
                implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                tokenizer=TOKEN.pattern, protected_acronyms=sorted(ACRONYMS),
                english_overrides=ENGLISH, russian_overrides=RUSSIAN,
                protections='v1 envelopes plus alphabetic slash/ampersand spans and single letters',
                ambiguity='noun-priority reviewed families; no automatic unknown Russian predictions; no contextual POS claims')
    body['normalizer_id'] = VERSION + ':' + legacy.sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


@lru_cache(maxsize=131072)
def word_form(word):
    lower = word.casefold()
    if len(word) == 1 or word.upper() in ACRONYMS or lower in legacy.NEGATION:
        return word
    if re.fullmatch('[A-Za-z]+', word):
        return ENGLISH.get(lower, legacy.word_form(word))
    if re.fullmatch('[А-Яа-яЁё]+', word):
        return RUSSIAN.get(lower, legacy.word_form(word))
    return word


def normalize_text(text):
    manifest()
    if not isinstance(text, str):
        raise TypeError('Normalization requires original text')
    return TOKEN.sub(lambda match: word_form(match[0]), text)
