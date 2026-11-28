"""Small, format-only settings for the digest filter."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
from types import SimpleNamespace

SETTINGS_PATH=Path(__file__).resolve().parents[2]/'config/filter_digest.json'
KEYS={'schema_version','compilation_headings','session_headings','mover_headings','minimum_narrative_sections','minimum_company_reports'}


def canonical(d):return json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(',',':'))


def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError(f'Duplicate digest setting: {k}')
        d[k]=v
    return d


def normalize_heading(text):return re.sub(r'[\W_]+',' ',text.lower()).strip()


@lru_cache(maxsize=8)
def compile_document(serialized):
    d=json.loads(serialized)
    return SimpleNamespace(document=d,sha256=hashlib.sha256(serialized.encode()).hexdigest(),
        headings=tuple(normalize_heading(x) for x in d['compilation_headings']),
        sessions=tuple(normalize_heading(x) for x in d['session_headings']),
        movers=tuple(normalize_heading(x) for x in d['mover_headings']),
        minimum_sections=d['minimum_narrative_sections'],minimum_companies=d['minimum_company_reports'])


def load_rules(path=None):
    d=json.loads(Path(path or SETTINGS_PATH).read_text(encoding='utf8'),object_pairs_hook=_unique)
    if not isinstance(d,dict) or set(d)!=KEYS or type(d['schema_version']) is not int or d['schema_version']!=2:
        raise ValueError('filter_digest.json requires the simplified schema_version2 keys')
    for key in ('compilation_headings','session_headings','mover_headings'):
        values=d[key]
        if not isinstance(values,list) or not values or any(not isinstance(v,str) or not normalize_heading(v) or len(v)>120 for v in values):
            raise ValueError('Digest headings must be nonempty plain-text lists')
        if len(set(map(normalize_heading,values)))!=len(values):raise ValueError('Duplicate normalized heading')
    for key in ('minimum_narrative_sections','minimum_company_reports'):
        if type(d[key]) is not int or d[key]<3:raise ValueError('Digest section/report minimum must be an integer >=3')
    return compile_document(canonical(d))


@lru_cache(maxsize=4)
def _cached(path,mtime,size):return load_rules(path)


def default_rules():
    s=SETTINGS_PATH.stat();return _cached(str(SETTINGS_PATH),s.st_mtime_ns,s.st_size)
