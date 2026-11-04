"""Conservative file-only compaction of identical structured BTC CPI/PPI prints.

Never changes model labels or suppresses a newly supplied release component.
"""
import re
from decimal import Decimal

from .btc_worldview_pilot import release_family
from .worldview_harness import load, order, rows, save

MONTH_WORDS = 'JAN JANUARY FEB FEBRUARY MAR MARCH APR APRIL MAY JUN JUNE JUL JULY AUG AUGUST SEP SEPT SEPTEMBER OCT OCTOBER NOV NOVEMBER DEC DECEMBER'.split()
MONTHS = {word:word[:3] for word in MONTH_WORDS}


def reference_month(text):
    found = {MONTHS[word] for word in re.findall(r'[A-Z]+',text.upper()) if word in MONTHS}
    return next(iter(found)) if len(found)==1 else None


def release_facts(text):
    text = text.upper()
    allowed = set('US U S UNITED STATES CORE CPI PPI HEADLINE M Y MOM YOY EST EXP FORECAST PREV PREVIOUS ACTUAL MACRO BREAKING'.split())
    words = set(re.findall(r'[A-Z]+', text))
    # Free-form commentary may add facts outside the numeric schema. Only
    # structured prints with known labels can establish automatic equivalence.
    if words - allowed - set(MONTHS):
        return {}
    if not release_family(text) or re.search(
            r'BIGGEST|HIGHEST|UNROUNDED|SUPERCORE|BECAUSE|DRIVES|REVISED|AFTER|AHEAD|DUE', text):
        return {}
    dimensions = list(re.finditer(r'M/M|Y/Y|\bMOM\b|\bYOY\b', text))
    facts = {}; section = 'headline'; previous = 0
    for i, match in enumerate(dimensions):
        prefix = text[previous:match.start()]
        if 'CORE' in prefix:
            section = 'core'
        elif 'HEADLINE' in prefix or 'CPI' in prefix or 'PPI' in prefix:
            section = 'headline'
        body = text[match.end():dimensions[i+1].start() if i+1<len(dimensions) else len(text)]
        actual = re.search(r'[+-]?\d+(?:\.\d+)?', body)
        if not actual:
            return {}
        dimension = 'mom' if match.group() in ('M/M','MOM') else 'yoy'
        stem = section + ':' + dimension
        values = {'actual': actual.group()}
        for name, pattern in [('forecast',r'(?:EST\.?|EXP\.?|FORECAST)\s*[:.]?\s*([+-]?\d+(?:\.\d+)?)'),
                              ('prior',r'PREV(?:IOUS)?\.?\s*[:.]?\s*([+-]?\d+(?:\.\d+)?)')]:
            found = re.search(pattern, body)
            if found:
                values[name] = found.group(1)
        for name, value in values.items():
            key = stem + ':' + name
            value = str(Decimal(value).normalize())
            if key in facts and facts[key] != value:
                return {}  # Ambiguous/multi-period text cannot prove a repeat.
            facts[key] = value
        previous = match.end()
    return facts


def compact(judgments):
    kept = []; candidates = {}; suppressed = []
    for row in sorted(judgments, key=order):
        facts = release_facts(row['text']) if row['strength']=='high' else {}
        key = (row['publication_time'][:10], reference_month(row['text']),
               release_family(row['text']), row.get('impact_kind'))
        prior = next((p for p, known in candidates.get(key, [])
                      if facts and all(known.get(k)==v for k,v in facts.items())), None)
        if prior:
            suppressed.append({'id':row['id'],'canonical_id':prior['id'],
                'publication_time':row['publication_time'], 'canonical_publication_time':prior['publication_time'],
                'reason':'Every parsed release actual/forecast/prior value exists unchanged in one earlier high report.',
                'facts':facts,'original_model_strength':row['strength']})
        else:
            kept.append(row)
            if facts:
                candidates.setdefault(key, []).append((row, facts))
    return kept, suppressed


def refine(root):
    import json
    original = [json.loads(line) for line in (root/'judgments.jsonl').read_text(encoding='utf8').splitlines()]
    kept, suppressed = compact(original)
    rows(root/'refined/judgments.jsonl', kept)
    rows(root/'refined/high.jsonl', [r for r in kept if r['strength']=='high'])
    save(root/'refined/release_duplicates.json', suppressed)
    save(root/'refined/summary.json', {'retained':len(kept),'high':sum(r['strength']=='high' for r in kept),
        'suppressed_release_repeats':len(suppressed),'original_model_decisions_unchanged':True,'extra_LLM_calls':0})
    return kept, suppressed
