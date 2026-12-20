"""Conservative ordered RU/EN text: noun plurals and unanimous dictionary lemmas.

Unknown/ambiguous forms stay as written. Entity aliases belong to explicit search
vocabulary, not global text rewrites. No English verb/adjective lemmatization.
"""
from functools import lru_cache
import hashlib
from importlib import metadata
import json
from pathlib import Path
import re

from . import noun_plurals_v1 as nouns

VERSION = 'ru-en-search-normalization-v3-conservative'
PACKAGES = {'pymorphy3': '2.0.6', 'pymorphy3-dicts-ru': '2.4.417150.4580142',
            'dawg2-python': '0.9.0'}
TOKEN = re.compile(r'https?://\S+|[#@$][\w.!:/-]+|(?<!\w)[A-Za-z]+(?:[&/][A-Za-z]+)+(?!\w)|\w+(?:[’\x27-]\w+)*', re.UNICODE)
ACRONYMS = frozenset(('US USA UK EU UN IMF ECB FED BOJ CBR GDP CPI PPI PCE ETF OPEC '
    'BTC ETH USD EUR RUB CNY JPY GBP IMOEX MOEX RTS MICEX MMVB NASDAQ '
    'ЦБ ЦБР РФ США ЕС ООН МВФ ВВП НДС ММВБ РТС '
    'AI AGI API LLM NLP EPS BPS IPO SEC CEO CFO COO CTO PMI ISM NFP PBOC BOE RBA RBNZ BIS WTO WHO NATO '
    'РСБУ МСФО КСИР ИИ ET AWS UPS GS CS HHS FARS JOLTS').split())
NEGATION = frozenset(('не', 'ни', 'нет', 'без', 'not', 'no', 'nor', 'never', 'without'))


def sha(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


@lru_cache(maxsize=1)
def manifest():
    import pymorphy3_dicts_ru
    versions = {name: metadata.version(name) for name in PACKAGES}
    if versions != PACKAGES:
        raise ValueError('Normalization dependency versions differ; install the pinned dependencies')
    nouns.lexicon()  # Validate the frozen resource, not just its declared identity.
    paths = [(f'ru/{p.name}', p) for p in sorted(Path(pymorphy3_dicts_ru.get_path()).iterdir()) if p.is_file()]
    for package in ('pymorphy3', 'dawg2-python'):
        dist = metadata.distribution(package)
        paths.extend((f'{package}/{f.as_posix()}', Path(dist.locate_file(f)))
                     for f in dist.files or [] if str(f).endswith('.py'))
    body = dict(version=VERSION, packages=versions,
                resources={name: hashlib.sha256(p.read_bytes()).hexdigest() for name, p in paths},
                implementation_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                english_implementation_sha256=hashlib.sha256(Path(nouns.__file__).read_bytes()).hexdigest(),
                english_resource=nouns.resource_identity(),
                project_resources={f'src/twits_mcp/{name}': hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                                   for name in ('dedup_plural_lexicon_v1.json', 'WORDNET_LICENSE')},
                english='frozen conservative WordNet noun singularization only',
                russian='known dictionary analyses only; all distinct normal forms must agree',
                unknown_or_ambiguous='original surface preserved',
                tokenizer=TOKEN.pattern, protected_acronyms=sorted(ACRONYMS), negation=sorted(NEGATION),
                protections='URLs, tags, cashtags, mentions, numeric/mixed identifiers, slash/ampersand spans, single letters',
                entity_aliases=False, stopword_removal=False)
    body['normalizer_id'] = VERSION + ':' + sha(json.dumps(body, sort_keys=True, ensure_ascii=False))
    return body


@lru_cache(maxsize=1)
def russian():
    import pymorphy3
    import pymorphy3_dicts_ru
    return pymorphy3.MorphAnalyzer(path=pymorphy3_dicts_ru.get_path())


@lru_cache(maxsize=131072)
def word_form(word):
    lower = word.casefold()
    if len(word) == 1 or word.upper() in ACRONYMS or lower in NEGATION:
        return word
    if re.fullmatch('[A-Za-z]+', word):
        lemma = nouns.singularize(lower)
    elif re.fullmatch('[А-Яа-яЁё]+', word):
        forms = {p.normal_form for p in russian().parse(lower) if p.is_known}
        if len(forms) != 1:
            return word
        lemma = next(iter(forms))
    else:
        return word
    return lemma if lemma != lower else word


def normalize_text(text):
    manifest()
    if not isinstance(text, str):
        raise TypeError('Normalization requires original text')
    return TOKEN.sub(lambda match: word_form(match[0]), text)
