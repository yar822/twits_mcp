"""Small story-v2 judge contract; source/novelty/link metadata expanded locally."""
from . import worldview_protocol as base
from . import worldview_story_protocol as rich

VERSION = 'worldview-story-judge-v2.1'
STAGES = base.STAGES


def patterns(worldview):
    return [(i, p) for i, t in enumerate(worldview['topics'])
            for key in ('high_positive_patterns', 'high_negative_patterns') for p in t[key]]


def wire_worldview(worldview):
    wire = base.wire_worldview(worldview)
    # Only judge/dedup worldview has full patterns; selection has small cards.
    if all('high_positive_patterns' in t for t in worldview['topics']):
        wire['pattern_aliases'] = [{'j': j, 't': i, 'pattern_id': p['pattern_id']}
                                   for j, (i, p) in enumerate(patterns(worldview))]
    return wire


def enrich_target(target):
    """Exact continuous current-source spans, never synthesized evidence."""
    target['quote_spans'] = [target['text'][i:i + 140] for i in range(0, min(len(target['text']), 1120), 140)]


def prompt(stage, instrument, criteria):
    if stage != 'judge':
        text = base.prompt(stage, instrument, criteria)
        if stage == 'selection':
            text += ('\nKEEP specific Gold reactions attributed to inflation, rates, USD, conflict or flows; '
                     'they are worldview evidence, not generic price ticks. KEEP concrete macro bridges even without Gold named. '
                     'Do not label a new measured reaction mere context because the fundamental release is earlier. '
                     'Forecasts and routine commentary can remain context. Use own target only; a topic match is not automatically keep.')
        return text
    # Do not append the old judge contract: one fixed schema for every strength.
    return '\n'.join((base.COMMON, f'Instrument: {instrument}.', criteria,
        '''Judge only materiality, net Gold direction, hypothesis relation and applicable patterns. Novelty and earlier references come from validated dedup_assessment; DO NOT output novelty or earlier aliases. Read own earlier facts only. Do not use peer targets. If dedup novelty is uncertain, high is not allowed: use P when this prevents a material judgment.
One FIXED JSON schema for EVERY result, including low and pending:
{"r":[{"i":0,"s":"L","t":0,"d":"U","r":"U","k":"C","c":"R","a":[],"u":[],"e":null,"why":"Routine comment"}]}
s H/M/L/P = high/medium/low/pending. t primary topic index (-1 new driver, -2 none). d P/N/M/U = positive/negative/mixed/unclear USD Gold direction. r S/C/M/U/? = supports/challenges/mixed/unchanged/uncertain relative to the hypothesis, not attention. k F/R/C/U = fundamental/market_reaction/context/uncertain. c C/R/U/D/Q = confirmed/reported/unconfirmed/denied/unclear. why is 1-120 characters for every result.
a is a list of integer j aliases from worldview.pattern_aliases whose current conditions APPLY. u is a list of j aliases whose applicability is UNKNOWN or CONTRADICTED; do not put them in a. Empty arrays are valid. Never output pattern IDs, channel direction, confidence or opposite sources: these are expanded from the validated frozen framework. Conditional directional confidence defaults conservatively to low, not an estimate of return size. Related stories are derived from primary topic and selected patterns.
e is an integer index into THIS target.quote_spans or null. High requires an index; other strengths may choose a supporting span or null. Choose the span that contains the current fact. Do not write or paraphrase a quote. Exact quote text is attached locally; semantic support still needs source review.
High requires consequential NEW/UPDATE information or a significant attributed Gold market reaction, k F/R, t not none, and a known-story fundamental must have at least one applicable pattern in a. Routine remarks, analyst forecasts, recap, existing reserve balances and price ticks are insufficient. High is not automatically directional or actionable. Most hours can have no high.
Apply only supplied patterns and conditional opposite links in the SAME mechanic. Do not reverse total story effects or assume equal move sizes. Iran haven and oil/rate channels can oppose; use mixed/unclear net direction absent current evidence establishing dominance. Historical returns are conditional context, never forecasts/weights/current evidence. Do not confuse nominal with real yields or buybacks with QE. Preserve uncertainty.
Example significant reaction (assuming topic 1): {"i":0,"s":"H","t":1,"d":"N","r":"S","k":"R","c":"R","a":[],"u":[],"e":0,"why":"Reported sharp Gold decline attributed to new inflation data"}.
Example uncertain conditions (assuming valid pattern alias 0): {"i":1,"s":"M","t":0,"d":"U","r":"?","k":"F","c":"U","a":[],"u":[0],"e":null,"why":"Specific report; competing transmission channels unresolved"}.
Return all fixed fields for every target; no ts, x, n, p, src, numerical forecasts or event IDs.'''))


def decode(stage, raw, payload):
    if stage != 'judge':
        return base.decode(stage, raw, payload)
    catalog = patterns(payload['worldview'])
    good, errors = {}, {}
    results = raw.get('r', []) if isinstance(raw, dict) else []
    if not isinstance(results, list):
        results = []
    for target in payload['targets']:
        i = target['i']
        try:
            matches = [r for r in results if isinstance(r, dict) and type(r.get('i')) is int and r['i'] == i]
            if len(matches) != 1:
                raise ValueError('Missing/duplicate result')
            row = matches[0]
            if set(row) != {'i', 's', 't', 'd', 'r', 'k', 'c', 'a', 'u', 'e', 'why'}:
                raise ValueError('Use fixed v2.1 fields i,s,t,d,r,k,c,a,u,e,why')
            if not isinstance(row['why'], str) or not 1 <= len(row['why']) <= 120:
                raise ValueError('Short justification required')
            if (type(row['t']) is not int or not -2 <= row['t'] < len(payload['worldview']['topics'])):
                raise ValueError('Invalid primary topic')
            used = []
            channels = []
            related = [row['t']]
            for field in ('a', 'u'):
                if not isinstance(row[field], list) or len(row[field]) > 6:
                    raise ValueError('Pattern aliases must be small integer lists')
                for j in row[field]:
                    if type(j) is not int or not 0 <= j < len(catalog) or j in used:
                        raise ValueError('Invalid/duplicate pattern alias')
                    used.append(j)
                    t, pattern = catalog[j]
                    related.append(t)
                    active = field == 'a'
                    inferred = active and pattern['basis'] == 'inferred_opposite'
                    channels.append({'t': t, 'p': pattern['pattern_id'],
                                     'd': ('P' if pattern['direction'] == 'positive' else 'N') if active else 'U',
                                     'b': ('I' if inferred else 'O') if active else 'U',
                                     'c': 'L', 'z': 'A' if active else 'U',
                                     'src': pattern['opposite_pattern_id'] if inferred else None})
            if len(used) > 6:
                raise ValueError('At most six channels')
            dedup = target.get('dedup_assessment', {})
            novelty = dedup.get('novelty', 'uncertain')
            alias = dedup.get('prior_alias')
            n = {'new': 'N', 'update': 'U', 'repeat': 'R', 'uncertain': 'Q'}.get(novelty)
            if n is None:
                raise ValueError('Invalid supplied novelty')
            if row['s'] == 'H' and novelty not in ('new', 'update'):
                raise ValueError('High requires validated new/update novelty; otherwise pending')
            e = row['e']
            quote = ''
            if e is not None:
                if type(e) is not int or not 0 <= e < len(target.get('quote_spans', [])):
                    raise ValueError('High needs own quote_spans index')
                quote = target['quote_spans'][e]
                if not quote or len(quote) > 140 or quote not in target['text']:
                    raise ValueError('Invalid source quote span')
            elif row['s'] == 'H':
                raise ValueError('High needs own quote_spans index')
            legacy = {k: row[k] for k in ('i', 's', 't', 'd', 'r', 'k', 'c')}
            legacy.update(n=n, p=[alias] if novelty in ('update', 'repeat') else [],
                          ts=list(dict.fromkeys(related)), x=channels)
            if row['s'] in ('H', 'P'):
                legacy['why'] = row['why']
            if row['s'] == 'H':
                legacy['e'] = quote
            own = {**payload, 'targets': [target]}
            accepted, rejected = rich.decode('judge', {'r': [legacy]}, own)
            if i in rejected:
                raise ValueError(rejected[i])
            value = accepted[i]
            value.update(reason=row['why'], novelty_basis='validated_dedup_stage',
                         evidence=quote, evidence_span_index=e,
                         channel_confidence_basis='conservative_low_policy_default_not_model_estimate')
            good[i] = value
        except (ValueError, KeyError, TypeError) as exc:
            errors[i] = str(exc)[:160]
    return good, errors
