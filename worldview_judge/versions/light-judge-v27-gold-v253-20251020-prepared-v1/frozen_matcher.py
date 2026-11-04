"""Versioned singular/plural noun matching; no stemming or worldview edits."""
import re

VERSION = 'worldview-retrieval-noun-inflections-v1'
# Explicit common event/market nouns. Never strip arbitrary trailing s/es:
# that would damage names, acronyms and words such as gas/news.
FAMILIES = tuple((s, s+'s') for s in (
    'attack','auction','bank','drone','flow','fund','inflow','missile',
    'outflow','purchase','redemption','reserve','sanction','strike','tariff','withdrawal'))
FORMS = {form:family for family in FAMILIES for form in family}


def phrase_pattern(phrase):
    parts=[]
    end=0
    for token in re.finditer(r'[A-Za-z]+',phrase):
        parts.append(re.escape(phrase[end:token.start()]))
        family=FORMS.get(token.group().lower())
        parts.append('(?:'+'|'.join(map(re.escape,family))+')' if family else re.escape(token.group()))
        end=token.end()
    parts.append(re.escape(phrase[end:]))
    return r'(?<!\w)'+''.join(parts)+r'(?!\w)'


def compiled(topics):
    return [(t['id'],[[re.compile('(?:'+'|'.join(phrase_pattern(s) for s in group)+')',re.I)
                        for group in rule] for rule in t['keyword_rules']]) for t in topics]


def hits(text,rules):
    return [i for i,alternatives in rules if any(all(group.search(text) for group in rule) for rule in alternatives)]


def matches(text,rules):
    return bool(hits(text,compiled([{'id':'test','keyword_rules':rules}])))
