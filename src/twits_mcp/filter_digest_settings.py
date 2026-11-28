"""Strict digest vocabulary settings and versioned matcher assembly."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

SETTINGS_PATH=Path(__file__).resolve().parents[2]/'config/filter_digest.json'
THRESHOLDS=frozenset(('price_board_min_rows','price_board_max_prose_words','minimum_story_words',
 'minimum_common_catalyst_blocks','minimum_reaction_blocks','long_report_min_characters',
 'long_report_min_words','long_report_min_blocks','minimum_distinct_domains','minimum_separator_lines',
 'minimum_bullet_lines','minimum_distinct_companies','minimum_company_updates','header_line_limit',
 'minimum_roundup_blocks','minimum_distinct_subjects','subject_prefix_words','minimum_roundup_domains'))
LISTS=frozenset(('digest_markers','roundup_prefixes','roundup_word_prefixes','market_open_regions',
 'roundup_mentions','mover_regions','mover_sessions','company_update_terms','company_update_patterns',
 'catalyst_terms','reaction_terms','reaction_patterns','housekeeping_prefixes'))
STRINGS=frozenset(('market_open_label','mover_qualifier','mover_label'))


def canonical(data):
    return json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def _unique(pairs):
    d={}
    for key,value in pairs:
        if key in d:raise ValueError(f'Duplicate digest setting: {key}')
        d[key]=value
    return d


def _string(value):
    if not isinstance(value,str) or not value.strip() or len(value)>256:
        raise ValueError('Digest vocabulary entries must be nonempty strings <=256 characters')


def _strings(values,allow_empty=False):
    if not isinstance(values,list) or (not values and not allow_empty):raise ValueError('Digest vocabulary requires a list')
    for value in values:_string(value)
    if len(values)!=len(set(values)):raise ValueError('Duplicate digest vocabulary entry')


def load_document(path=None):
    data=json.loads(Path(path or SETTINGS_PATH).read_text(encoding='utf8'),object_pairs_hook=_unique)
    expected=LISTS|STRINGS|{'schema_version','greeting','domain_groups','thresholds'}
    if not isinstance(data,dict) or set(data)!=expected or type(data['schema_version']) is not int or data['schema_version']!=1:
        raise ValueError('Invalid filter_digest.json schema/keys')
    for k in LISTS:_strings(data[k],k.endswith('_patterns'))
    for k in STRINGS:_string(data[k])
    if not isinstance(data['greeting'],dict) or set(data['greeting'])!={'prefix','suffix'}:raise ValueError('Invalid greeting settings')
    for value in data['greeting'].values():_string(value)
    groups=data['domain_groups']
    if not isinstance(groups,list) or not groups:raise ValueError('Domain groups required')
    names=[]
    for g in groups:
        if not isinstance(g,dict) or set(g)!={'name','terms','patterns'}:raise ValueError('Invalid domain group')
        _string(g['name']);_strings(g['terms']);_strings(g['patterns'],True);names.append(g['name'])
    if len(names)!=len(set(names)):raise ValueError('Duplicate domain name')
    t=data['thresholds']
    if not isinstance(t,dict) or set(t)!=THRESHOLDS or any(type(v) is not int or v<=0 for v in t.values()):
        raise ValueError('Digest thresholds must contain all supported positive integers')
    compile_document(canonical(data))  # Validate regex fragments before any processing.
    return data


def _phrase(s):
    return r'\s+'.join(re.escape(w) for w in s.split())


def _union(items,phrase=False):
    return '|'.join((_phrase(s) if phrase else re.escape(s)) for s in items)


def _word_match(terms,patterns=()):
    return re.compile(r'\b(?:'+_union(terms)+('|'+'|'.join(patterns) if patterns else '')+r')\b',re.I)


@lru_cache(maxsize=8)
def compile_document(serialized):
    d=json.loads(serialized)
    marker=re.compile(r'\b(?:'+_union(d['digest_markers'],True)+r')\b',re.I)
    heading=re.compile(r'^\W*(?:'+_union(d['roundup_prefixes'],True)+r'|(?:'+_union(d['roundup_word_prefixes'],True)+r')\b|(?:'+
                       _union(d['market_open_regions'],True)+r')\s+'+_phrase(d['market_open_label'])+r'\s*:|'+
                       _phrase(d['greeting']['prefix'])+r'\s+\w+\s+'+_phrase(d['greeting']['suffix'])+r')|\b(?:'+
                       _union(d['roundup_mentions'],True)+r')\b',re.I)
    mover=re.compile(r'^\W*(?:(?:'+_union(d['mover_regions'])+r')\W+)?(?:'+_union(d['mover_sessions'])+
                     r')\s+(?:'+_phrase(d['mover_qualifier'])+r'\s+)?'+_phrase(d['mover_label'])+r'\b',re.I)
    try:
        return SimpleNamespace(document=d,sha256=hashlib.sha256(serialized.encode('utf8')).hexdigest(),
          thresholds=d['thresholds'],MARKER=marker,HEADING=heading,MOVER=mover,
          UPDATE=_word_match(d['company_update_terms'],d['company_update_patterns']),
          DOMAINS=[_word_match(g['terms'],g['patterns']) for g in d['domain_groups']],
          CAUSE=re.compile(r'\b(?:'+_union(d['catalyst_terms'])+r')\s+((?:\w+\s+){0,3}\w+)',re.I),
          REACTION=_word_match(d['reaction_terms'],d['reaction_patterns']),
          CALENDAR=re.compile(r'^\W*(?:'+_union(d['housekeeping_prefixes'])+r')\b',re.I))
    except re.error as exc:raise ValueError(f'Invalid digest pattern: {exc}') from exc


def load_rules(path=None):
    return compile_document(canonical(load_document(path)))


@lru_cache(maxsize=4)
def _cached(path,mtime,size):
    return load_rules(path)


def default_rules():
    stat=SETTINGS_PATH.stat()
    return _cached(str(SETTINGS_PATH),stat.st_mtime_ns,stat.st_size)
