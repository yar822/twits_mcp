"""Ordered RU/EN search text. Original evidence and duplicate policies are untouched."""
from functools import lru_cache
import hashlib
from importlib import metadata
import json
from pathlib import Path
import re

VERSION = 'ru-en-search-normalization-v1'
PACKAGES = {'pymorphy3': '2.0.6', 'pymorphy3-dicts-ru': '2.4.417150.4580142',
            'simplemma': '1.1.2', 'dawg2-python': '0.9.0'}
# Match protected envelopes before words. Punctuation, signs, numbers and line
# boundaries outside word spans are retained, never sorted or deduplicated.
TOKEN = re.compile(r'https?://\S+|[#@$][\w.!:/-]+|\w+(?:[\u2019\u0027-]\w+)*', re.UNICODE)
ACRONYMS = frozenset('US USA UK EU UN IMF ECB FED BOJ CBR GDP CPI PPI PCE ETF OPEC '
                     'BTC ETH USD EUR RUB CNY JPY GBP IMOEX MOEX RTS MICEX MMVB NASDAQ '
                     'ЦБ ЦБР РФ США ЕС ООН МВФ ВВП НДС ММВБ РТС'.split())
NEGATION = frozenset(('не', 'ни', 'нет', 'без', 'not', 'no', 'nor', 'never', 'without'))


def sha(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


@lru_cache(maxsize=1)
def manifest():
    import pymorphy3_dicts_ru
    import simplemma
    versions = {name: metadata.version(name) for name in PACKAGES}
    if versions != PACKAGES:
        raise ValueError('Normalization dependency versions differ; install the pinned dependencies')
    paths = [(f'ru/{p.name}', p) for p in sorted(Path(pymorphy3_dicts_ru.get_path()).iterdir()) if p.is_file()]
    en = Path(simplemma.__file__).parent / 'strategies/dictionaries/data/en.plzma'
    paths.append(('en/en.plzma', en))
    # Pin installed implementation bytes as well as dictionary files.
    for package in ('pymorphy3', 'simplemma', 'dawg2-python'):
        dist = metadata.distribution(package)
        paths.extend((f'{package}/{f.as_posix()}', Path(dist.locate_file(f)))
                     for f in dist.files or [] if str(f).endswith('.py'))
    resources = {name: hashlib.sha256(p.read_bytes()).hexdigest() for name, p in paths}
    body = dict(version=VERSION, packages=versions, resources=resources,
                implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                russian='known dictionary parses; highest score; conflicting tied lemmas retain surface',
                english='simplemma en greedy=false', tokenizer='ordered-word-spans-v1',
                protections='URLs, tags, cashtags, mentions, numeric/mixed identifiers, acronym allowlist, negation',
                unknown='surface preserved', stopword_removal=False)
    body['normalizer_id'] = VERSION + ':' + sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


@lru_cache(maxsize=1)
def russian():
    import pymorphy3
    import pymorphy3_dicts_ru
    # Ignore ambient dictionary-path overrides: the manifest names these bytes.
    return pymorphy3.MorphAnalyzer(path=pymorphy3_dicts_ru.get_path())


@lru_cache(maxsize=131072)
def word_form(word):
    import simplemma
    lower = word.casefold()
    if lower in NEGATION or word.upper() in ACRONYMS:
        return word
    if re.fullmatch('[А-Яа-яЁё]+', word):
        parses = [p for p in russian().parse(lower) if p.is_known]
        if not parses:
            return word
        top = max(p.score for p in parses)
        forms = {p.normal_form for p in parses if p.score == top}
        return next(iter(forms)) if len(forms) == 1 else word
    if re.fullmatch('[A-Za-z]+', word):
        lemma = simplemma.lemmatize(lower, lang='en', greedy=False)
        return lemma if lemma != lower else word
    return word


def normalize_text(text):
    """Use this exact function for private keyword phrases as well as messages."""
    manifest()
    if not isinstance(text, str):
        raise TypeError('Normalization requires original text')
    return TOKEN.sub(lambda match: word_form(match[0]), text)
