"""Versioned literal retrieval over shared stored RU/EN text, not regex rewriting."""
from functools import lru_cache
import re

from .message_reader import normalizer_identity

VERSION = 'shared-normalized-literal-matcher-v1'


def _groups(groups, identity):
    from .search_normalization import normalize_text
    if not isinstance(groups, list) or not groups:
        raise ValueError('Require nonempty AND groups of literal OR phrases')
    result = []
    for group in groups:
        if not isinstance(group, list) or not group:
            raise ValueError('Require nonempty literal OR phrases')
        values = []
        for phrase in group:
            if not isinstance(phrase, str) or not phrase.strip():
                raise ValueError('Require nonempty literal phrases')
            # Canonical text is produced by precisely the same pinned normalizer.
            values.append(normalize_text(phrase, normalizer_id=identity))
        result.append(values)
    return result


def compile_rules(topics, *, normalizer_id=None):
    """JSON-serializable compiled literals can be frozen with a run's inputs."""
    identity = normalizer_identity(normalizer_id)
    compiled = []
    seen = set()
    for topic in topics:
        tid = topic['id']
        if not isinstance(tid, str) or not tid or tid in seen:
            raise ValueError('Require unique nonempty topic IDs')
        seen.add(tid)
        rules = []
        if not isinstance(topic['keyword_rules'], list) or not topic['keyword_rules']:
            raise ValueError('Require nonempty keyword rules')
        for source in topic['keyword_rules']:
            source = dict(include=source) if isinstance(source, list) else source
            if not isinstance(source, dict) or 'include' not in source or set(source)-{'include', 'exclude', 'unless'}:
                raise ValueError('Rule requires include and optional exclude/unless')
            rule = dict(include=_groups(source['include'], identity))
            for name in ('exclude', 'unless'):
                alternatives = source.get(name, [])
                if not isinstance(alternatives, list):
                    raise ValueError('Require OR alternatives for '+name)
                rule[name] = [_groups(g, identity) for g in alternatives]
            rules.append(rule)
        compiled.append(dict(id=tid, rules=rules))
    return dict(matcher_version=VERSION, normalizer_id=identity, topics=compiled)


@lru_cache(maxsize=16384)
def _phrase(phrase):
    # Horizontal whitespace is flexible; a phrase does not bridge paragraphs.
    parts = re.split(r'([^\S\r\n]+)', phrase.casefold())
    pattern = ''.join(r'[^\S\r\n]+' if part and part.isspace() and '\n' not in part and '\r' not in part
                      else re.escape(part) for part in parts)
    left = r'(?<!\w)' if re.match(r'\w', phrase[0]) else ''
    right = r'(?!\w)' if re.match(r'\w', phrase[-1]) else ''
    return re.compile(left+pattern+right)


def hits(record, compiled):
    """Match stored data without running message lemmatization, including on resume."""
    if compiled.get('matcher_version') != VERSION or record.get('normalizer_id') != compiled.get('normalizer_id'):
        raise ValueError('Frozen matcher/normalized message identity mismatch')
    if not isinstance(record.get('normalized_text'), str):
        raise ValueError('Stored normalized text required')
    text = record['normalized_text'].casefold()
    def groups_hit(groups):
        return all(any(_phrase(phrase).search(text) for phrase in group) for group in groups)
    def any_hit(alternatives):
        return any(groups_hit(groups) for groups in alternatives)
    return [topic['id'] for topic in compiled['topics'] if any(
        groups_hit(rule['include']) and (not any_hit(rule['exclude']) or any_hit(rule['unless']))
        for rule in topic['rules'])]


def retrieve_messages(database, *, topics, normalizer_id=None, **scope):
    """Common new Background/judge retrieval API; evidence text stays original."""
    from .message_reader import load_messages
    loaded = load_messages(database, normalized=True, normalizer_id=normalizer_id, **scope)
    identity = loaded['provenance']['normalization']['normalizer_id']
    rules = compile_rules(topics, normalizer_id=identity)
    decisions = [dict(source_id=r['source_id'], topic_ids=hits(r, rules)) for r in loaded['messages']]
    loaded['retrieval'] = dict(compiled_rules=rules, decisions=decisions)
    loaded['all_eligible_messages'] = loaded['messages']
    loaded['messages'] = [r for r, decision in zip(loaded['messages'], decisions) if decision['topic_ids']]
    return loaded
