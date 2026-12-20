"""V4 phrase-aware literals and explicitly typed original-text regex predicates.

OR rules -> AND groups -> OR terms. Strings keep literal semantics. Regexes
are never lemmatized. Original and normalized fields belong to the same reader
record. Old compiled policies remain owned by message_matching_v1.
"""
import copy
import json

from .message_matching_v1 import _phrase
from .message_reader_v4 import normalizer_identity
from .keyword_regex_v1 import compile_pattern, VERSION as REGEX_VERSION

VERSION = 'shared-phrase-keyword-matcher-v3'


def _term(value):
    if isinstance(value, str) and value.strip():
        return value
    if (not isinstance(value, dict) or set(value) != {'kind', 'pattern', 'field'}
            or value['kind'] != 'regex' or value['field'] != 'original'):
        raise ValueError('Term requires a literal string or {kind:regex,pattern,field:original}')
    compile_pattern(value['pattern'])
    return copy.deepcopy(value)


def _groups(groups):
    if not isinstance(groups, list) or not groups:
        raise ValueError('Nonempty AND groups required')
    output = []
    for group in groups:
        if not isinstance(group, list) or not group:
            raise ValueError('Nonempty OR term group required')
        output.append([_term(x) for x in group])
    return output


def validate_rules(rules):
    """Structural/pattern validation only: no normalization or database access."""
    if not isinstance(rules, list) or not rules:
        raise ValueError('Nonempty keyword rules required')
    result = []
    for source in rules:
        source = {'include':source} if isinstance(source, list) else source
        if not isinstance(source, dict) or 'include' not in source or set(source)-{'include','exclude','unless'}:
            raise ValueError('Rule requires include and optional exclude/unless')
        rule = {'include':_groups(source['include'])}
        for key in ('exclude','unless'):
            alternatives = source.get(key, [])
            if not isinstance(alternatives, list):
                raise ValueError('Exclusion/unless requires OR alternatives')
            rule[key] = [_groups(x) for x in alternatives]
        result.append(rule)
    return result


def compile_rules(topics, *, normalizer_id=None):
    from .search_normalization_registry_v2 import normalize_text, literal_predicate
    identity = normalizer_identity(normalizer_id)
    output=[];seen=set();original=False
    def groups(values):
        nonlocal original
        result=[]
        for group in values:
            terms=[];keys=set()
            for value in group:
                if isinstance(value,str):
                    predicate=literal_predicate(value,normalizer_id=identity)
                    if predicate is not None:
                        original=True
                        value=predicate
                        key=('regex',json.dumps(value,sort_keys=True))
                    else:
                        value=normalize_text(value,normalizer_id=identity)
                        key=('literal',value.casefold())
                else:
                    original=True
                    key=('regex',json.dumps(value,sort_keys=True))
                if key not in keys:terms.append(value);keys.add(key)
            result.append(terms)
        return result
    for topic in topics:
        tid=topic['id']
        if not isinstance(tid,str) or not tid or tid in seen:
            raise ValueError('Unique nonempty topic IDs required')
        seen.add(tid)
        rules=validate_rules(topic['keyword_rules'])
        compiled=[]
        for rule in rules:
            compiled.append({'include':groups(rule['include']),
                'exclude':[groups(x)for x in rule['exclude']],
                'unless':[groups(x)for x in rule['unless']]})
        output.append({'id':tid,'rules':compiled})
    return {'matcher_version':VERSION,'normalizer_id':identity,'regex_version':REGEX_VERSION,
        'regex_field':'original','regex_flags':['IGNORECASE'],'regex_line_bound':True,
        'requires_original_text':original,'topics':output}


def hits(record, compiled):
    if (compiled.get('matcher_version')!=VERSION or record.get('normalizer_id')!=compiled.get('normalizer_id')
            or compiled.get('regex_version')!=REGEX_VERSION):
        raise ValueError('Frozen matcher/normalized message identity mismatch')
    if (compiled.get('regex_field')!='original' or compiled.get('regex_flags')!=['IGNORECASE']
            or compiled.get('regex_line_bound')is not True):
        raise ValueError('Unsupported frozen regex policy')
    if not isinstance(record.get('normalized_text'),str):
        raise ValueError('Stored normalized text required')
    if compiled['requires_original_text']and not isinstance(record.get('text'),str):
        raise ValueError('Original text is required for typed regex rules')
    normalized=record['normalized_text'].casefold()
    lines=record.get('text','').splitlines()
    def term(value):
        if isinstance(value,str):return bool(_phrase(value).search(normalized))
        _term(value)
        pattern=compile_pattern(value['pattern'])
        return any(pattern.search(line)is not None for line in lines)
    def groups(values):return all(any(term(x)for x in group)for group in values)
    def alternatives(values):return any(groups(x)for x in values)
    return [t['id']for t in compiled['topics']if any(groups(r['include'])and
        (not alternatives(r['exclude'])or alternatives(r['unless']))for r in t['rules'])]


def retrieve_messages(database, *, topics, normalizer_id=None, **scope):
    from .message_reader_v4 import load_messages
    loaded=load_messages(database,normalized=True,normalizer_id=normalizer_id,**scope)
    identity=loaded['provenance']['normalization']['normalizer_id']
    compiled=compile_rules(topics,normalizer_id=identity)
    decisions=[{'source_id':r['source_id'],'topic_ids':hits(r,compiled)}for r in loaded['messages']]
    loaded['retrieval']={'compiled_rules':compiled,'decisions':decisions,
        'execution_mode':'eligible_window_scan','fts_prefilter':False}
    loaded['all_eligible_messages']=loaded['messages']
    loaded['messages']=[r for r,d in zip(loaded['messages'],decisions)if d['topic_ids']]
    return loaded
