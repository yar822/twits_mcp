"""Story-v2 wire extension: several channels, validated pattern/opposite links."""
import copy

from . import worldview_protocol as base

VERSION = 'worldview-story-judge-v2'
STAGES = base.STAGES
wire_worldview = base.wire_worldview

EXTENSION = '''Story-v2 rules: stories are understandable event narratives, mechanics are shared transmission channels. One target may relate to several stories, but is one headline/event observation, never independent votes. Historical reaction sizes are illustrative; never copy, negate, average or predict a percentage return. Importance, credibility, novelty, direction and confidence are separate.
Use the supplied current headline and own earlier facts to evaluate significance and applicability of each pattern. Earlier historical examples provide conditional context, not current facts or future price confirmation. High requires a material new consequence/surprise or significant attributed market reaction. Routine reserve releases, forecasts, generic Iran/Fed remarks, a price tick or keyword match alone are insufficient. High is permitted with net direction mixed/unclear. Most hours may have no high event.
Use opposite inference only via a supplied opposite_pattern_link, in the SAME mechanic, when its conditions hold. Reverse a mechanism, not the net story effect. A hypothetical pattern or inferred opposite of a hypothesis stays low confidence. Assess priced expectations, regime, timing, growth/funding and offsets. If conditions are unknown, mark channel applicability uncertain; if contradicted, mark contradicted. Do not infer equal strength or move size. Iran haven and oil/rate channels may oppose each other; shared USD/rates/buyback observations are not additive shocks. With opposing channels keep net direction mixed/unclear unless current facts establish a stronger net channel or explicitly report the gold reaction; historical move sizes are never weights.
Preserve base judge fields and add REQUIRED ts:[topic indices] and x:[channel objects]. ts lists all related stories; t remains the best-supported primary index, or -1 for new_driver, -2 for none. Each channel is {"t":0,"p":"pattern_id","d":"P","b":"O","c":"M","z":"A","src":null}. p must be a supplied pattern in that story. d uses P/N/M/U. b O applies the pattern as stated (not independently proved causality), I explicitly infers the opposite via its linked source, U is uncertain application. c L/M is conditional directional confidence, not materiality. z A applies conditions, U unknown, X contradicted. I requires src equal to p's opposite_pattern_id; never use a circular ancestry, exceed supplied pair confidence, or present inference as observed evidence. A pattern whose basis is inferred_opposite requires b I. For z U/X or b U, channel d must U and no opposite source is asserted. For an applicable O/I channel d must equal its pattern direction. x may be empty for context/pending/new_driver. A known-story high fundamental needs at least one applicable channel. Unknown new drivers can be kept/judged without inventing known patterns. No added return-size or event-ID fields. Canonical event identity remains unresolved unless externally validated; earlier references are not automatically event IDs.'''


def prompt(stage, instrument, criteria):
    result = base.prompt(stage, instrument, criteria)
    if stage == 'selection':
        return result + '\nBoolean matches only nominate candidates. Unmatched direct gold/new-driver escape candidates must receive independent semantic consideration. Multiple topic indices are permitted; do not restrict yourself to lexical matches.'
    return result + ('\n' + EXTENSION if stage == 'judge' else '')


def decode(stage, raw, payload):
    if stage != 'judge':
        return base.decode(stage, raw, payload)
    cleaned = copy.deepcopy(raw)
    original = raw.get('r', []) if isinstance(raw, dict) else []
    if isinstance(cleaned, dict) and isinstance(cleaned.get('r'), list):
        for row in cleaned['r']:
            if isinstance(row, dict):
                row.pop('ts', None)
                row.pop('x', None)
    good, errors = base.decode(stage, cleaned, payload)
    topics = payload['worldview']['topics']
    for ident in list(good):
        try:
            row = next(r for r in original if isinstance(r, dict) and r.get('i') == ident)
            selected, channels = row.get('ts'), row.get('x')
            if (not isinstance(selected, list) or not 1 <= len(selected) <= len(topics) + 1
                    or any(type(t) is not int or not -2 <= t < len(topics) for t in selected)
                    or len(set(selected)) != len(selected) or row['t'] not in selected
                    or -2 in selected and len(selected) != 1):
                raise ValueError('Invalid related story indices')
            if not isinstance(channels, list) or len(channels) > 6:
                raise ValueError('Invalid channel list')
            expanded, seen = [], set()
            for channel in channels:
                if not isinstance(channel, dict) or set(channel) != {'t', 'p', 'd', 'b', 'c', 'z', 'src'}:
                    raise ValueError('Invalid channel fields')
                t = channel['t']
                if type(t) is not int or t not in selected or not 0 <= t < len(topics):
                    raise ValueError('Channel story not supplied/related')
                topic = topics[t]
                patterns = {p['pattern_id']: p for key in ('high_positive_patterns', 'high_negative_patterns') for p in topic[key]}
                pattern = patterns.get(channel['p'])
                if not pattern or channel['p'] in seen:
                    raise ValueError('Unknown/duplicate pattern')
                seen.add(channel['p'])
                if channel['b'] not in ('O', 'I', 'U') or channel['c'] not in ('L', 'M') or channel['z'] not in ('A', 'U', 'X'):
                    raise ValueError('Invalid application/confidence code')
                if pattern['basis'] == 'hypothesis' and channel['c'] != 'L':
                    raise ValueError('Hypothetical pattern requires low directional confidence')
                expected_direction = 'P' if pattern['direction'] == 'positive' else 'N'
                uncertain = channel['z'] != 'A' or channel['b'] == 'U'
                if channel['d'] != ('U' if uncertain else expected_direction):
                    raise ValueError('Channel direction conflicts with pattern or applicability')
                if uncertain:
                    if channel['src'] is not None or channel['b'] != 'U':
                        raise ValueError('Uncertain application cannot assert an inference')
                elif channel['b'] == 'I':
                    if channel['src'] != pattern['opposite_pattern_id']:
                        raise ValueError('Opposite inference needs its linked source')
                    source = patterns.get(channel['src'])
                    pair = next((p for p in topic['opposite_pattern_links'] if pattern['pattern_id'] in (p['positive_pattern_id'], p['negative_pattern_id'])), None)
                    if source is None or pair is None or source['basis'] == 'inferred_opposite':
                        raise ValueError('Missing/circular opposite source')
                    direction = 'positive_to_negative' if source['direction'] == 'positive' else 'negative_to_positive'
                    maximum = pair['confidence'][direction]['level']
                    if channel['c'] == 'M' and (maximum == 'low' or source['basis'] == 'hypothesis'):
                        raise ValueError('Opposite confidence exceeds conditional evidence')
                elif channel['src'] is not None or pattern['basis'] == 'inferred_opposite':
                    raise ValueError('Inferred pattern cannot be presented as observed application')
                expanded.append({'story_id': topic['id'], 'pattern_id': pattern['pattern_id'],
                    'mechanic_id': pattern['mechanic_id'], 'direction': {'P':'positive','N':'negative','M':'mixed','U':'unclear'}[channel['d']],
                    'application_basis': {'O':'pattern_applied','I':'inferred_opposite','U':'uncertain'}[channel['b']],
                    'inferred_from_pattern_id': channel['src'], 'confidence': {'L':'low','M':'medium'}[channel['c']],
                    'applicability': {'A':'conditions_apply','U':'uncertain','X':'contradicted'}[channel['z']],
                    'magnitude_symmetry': 'not_assumed', 'expected_return_percent': None})
            if good[ident]['strength'] == 'high' and good[ident]['impact_kind'] == 'fundamental' and row['t'] >= 0 and not any(c['applicability'] == 'conditions_apply' for c in expanded):
                raise ValueError('Known-story high fundamental needs an applicable pattern')
            good[ident].update(related_stories=[topics[t]['id'] if t >= 0 else 'new_driver' if t == -1 else 'none' for t in selected],
                               channels=expanded, canonical_event_id=None, expected_return_percent=None,
                               magnitude_symmetry='not_assumed')
        except (ValueError, TypeError, KeyError, StopIteration) as exc:
            good.pop(ident, None)
            errors[ident] = str(exc)[:160]
    return good, errors
