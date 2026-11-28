"""Conservative English noun plurals backed by a frozen WordNet 3.0 lexicon.

Unknown words, known noun lemmas and ambiguous candidates remain unchanged.
This is not a stemmer, synonym mapper, POS tagger or event classifier.
"""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

RESOURCE = Path(__file__).with_name('dedup_plural_lexicon_v1.json')
VERSION = 'wordnet-noun-plurals-v1'
EXPECTED_SHA256 = '08a1e7f3b16a29b0a689a445091a40e82008a05c1ebd5cb4fc3a47bbc6672a1a'


@lru_cache(maxsize=1)
def lexicon():
    raw = RESOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != EXPECTED_SHA256:
        raise ValueError('Plural lexicon hash changed')
    data = json.loads(raw)
    if data['version'] != VERSION:
        raise ValueError('Unexpected plural lexicon version')
    return frozenset(data['nouns']), data['exceptions']


@lru_cache(maxsize=65536)
def singularize(word):
    if not re.fullmatch('[a-z]+', word):
        return word
    nouns, exceptions = lexicon()
    # Protect gas/news/analysis/status and ambiguous lexical forms such as
    # rates/stocks: without context those are also dictionary noun lemmas.
    if word in nouns:
        return word
    if word in exceptions:
        return exceptions[word]
    candidates = set()
    for suffix, replacement in [('s',''),('ses','s'),('ves','f'),('ves','fe'),
            ('ies','y'),('xes','x'),('zes','z'),('ches','ch'),('shes','sh'),('men','man')]:
        if word.endswith(suffix):
            candidate = word[:-len(suffix)] + replacement
            if candidate in nouns:
                candidates.add(candidate)
    return next(iter(candidates)) if len(candidates) == 1 else word


def resource_identity():
    return {'version':VERSION,'sha256':hashlib.sha256(RESOURCE.read_bytes()).hexdigest(),
        'license':'WordNet 3.0; see WORDNET_LICENSE'}
