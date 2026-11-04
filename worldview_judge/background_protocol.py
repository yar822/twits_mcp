"""Opt-in judge extension for source-grounded observed-price explanations."""
import copy
import re

from twits_mcp import worldview_story_grouped as base
from worldview_create.background import ASSETS

VERSION = 'worldview-story-judge-v2.5-background-v1'
STAGES = base.STAGES
wire_worldview = base.wire_worldview
enrich_target = base.enrich_target
STATUSES = {'E': 'explained_move', 'P': 'price_only', 'N': 'no_observed_move', 'U': 'uncertain'}
KINDS = {'attributed_move', 'retrospective_explanation', 'counterexample'}
DIRECTIONS = {'up', 'down', 'flat', 'mixed', 'unclear'}

EXTENSION = '''
SOURCE BACKGROUND METADATA (required independently of materiality/novelty/impact_kind):
Keep all existing judge fields, and add bg to EVERY judge result, even Low, context,
repeat or pending. bg examines only the ORIGINAL CURRENT SOURCE(S), not worldview,
earlier reports, a baseline or another target. It extracts source reporting, NOT
your own economic explanation. Do not let bg change the ordinary judge criteria.
bg is a list with exactly one entry per own source. For a singleton m=0. For an
event_packet, m is the zero-based index in event_packet.members (never baseline).
Never combine separate packet members into an explanation absent from any one.
Each entry has EXACT fields {"m":0,"s":"E","o":[{"k":"attributed_move",
"d":"down","move":"Gold fell 1%","cause":"higher yields",
"link":"Gold fell 1% because of higher yields","time":null}]}.
s: E explained_move, P price_only, N no_observed_move, U uncertain. o must be empty
for P/N/U; E requires 1-3 observations. k is attributed_move,
retrospective_explanation, or counterexample. d is up/down/flat/mixed/unclear and
describes the move actually being explained, NOT your forecast or judge direction.
move and cause are exact continuous source quotations, <=500 characters each.
link is one exact continuous source quotation <=1800 characters containing BOTH
move and cause. Read full source text, including later digest passages, not only
the first 1120 characters/quote_spans. Never regenerate, fix spelling, translate,
add ellipses or borrow a cause from other supplied text. time is null unless the
source explicitly states the move's period; then copy an exact source phrase
within link (<=120 chars). Do not infer an event date from publication time.
E requires the supplied instrument explicitly named in the source and an observed
realized price move/current price response explicitly linked to a reason. Include
digests, retrospective explanations and explicit counterexamples/no reaction.
Technical buying/profit-taking and attributed uncertain explanations are allowed.
For 'Gold finds support after a selloff driven by hawkish policy', explain the
selloff as down/retrospective; do not claim hawkish policy caused the support.
P: Gold rises/falls/holds a quoted price but no source-linked reason. Concurrent
Gold/USD/yield price lists and vague 'markets watch/await' are not an explanation;
use P or U, not E merely because a macro event is nearby.
N: reserve ounces, ETF flows/AUM, mining-company earnings (including Gold Fields),
gold medals, forecasts/targets and future conditional moves without a realized
instrument-price explanation. Their economic importance does not make them E.
Gold can be important without a price reaction; leave the materiality judgment
independent. Source-state pressure/flatness can be E if the source actually links
that observed response to a reason. Do not require a NEW fundamental cause or
independent event: retrospective recaps can be useful background.
No output summaries, causal weights, price predictions, merged episodes or new
metadata fields beyond bg. If linkage is not clear, choose U instead of inventing it.
'''


def prompt(stage, instrument, criteria):
    text = base.prompt(stage, instrument, criteria)
    return text + ('\n' + EXTENSION if stage == 'judge' else '')


def sources(target):
    packet = target.get('event_packet')
    return packet['members'] if packet else [dict(
        id=target.get('source_id'), at=target['at'], text=target['text'])]


def span(text, quote, limit):
    if not isinstance(quote, str) or not quote.strip() or len(quote) > limit:
        raise ValueError('Background quotation missing or too long')
    start = text.find(quote)
    if start < 0:
        raise ValueError('Background quotation is not an exact own-source substring')
    if text.find(quote, start + 1) >= 0:
        raise ValueError('Background quotation is ambiguous; use a longer unique quotation')
    return {'text': quote, 'start': start, 'end': start + len(quote)}


def decode_metadata(raw, target, instrument='GC1!'):
    own = sources(target)
    if not isinstance(raw, list) or len(raw) != len(own):
        raise ValueError('bg requires exactly one entry per own source')
    output, seen = [], set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {'m', 's', 'o'}:
            raise ValueError('Background entry requires m,s,o')
        m, status, observations = item['m'], item['s'], item['o']
        if type(m) is not int or not 0 <= m < len(own) or m in seen:
            raise ValueError('Background member index invalid or duplicate')
        seen.add(m)
        if status not in STATUSES or not isinstance(observations, list):
            raise ValueError('Background status/observations invalid')
        if (status == 'E' and not 1 <= len(observations) <= 3) or (status != 'E' and observations):
            raise ValueError('Only E has 1-3 background observations')
        text, expanded = own[m]['text'], []
        for observation in observations:
            if not isinstance(observation, dict) or set(observation) != {'k', 'd', 'move', 'cause', 'link', 'time'}:
                raise ValueError('Background observation fields invalid')
            if observation['k'] not in KINDS or observation['d'] not in DIRECTIONS:
                raise ValueError('Background kind/direction invalid')
            link = span(text, observation['link'], 1800)
            if instrument not in ASSETS or not re.search(ASSETS[instrument], link['text'], re.I):
                raise ValueError('Background link must explicitly mention the supplied asset')
            if observation['move'] == observation['cause']:
                raise ValueError('Move and cause must be distinct source quotations')
            # Locate move/cause within that exact passage, not some other occurrence.
            parts = {}
            for name in ('move', 'cause'):
                value = observation[name]
                relative = span(link['text'], value, 500)
                parts[name] = {**relative, 'start': link['start'] + relative['start'],
                               'end': link['start'] + relative['end']}
            time = observation['time']
            if time is not None:
                time = span(link['text'], time, 120)
                time = {**time, 'start': link['start'] + time['start'], 'end': link['start'] + time['end']}
            expanded.append({'kind': observation['k'], 'direction': observation['d'],
                             'move': parts['move'], 'cause': parts['cause'],
                             'link': link, 'reported_period': time})
        output.append({'member_index': m, 'source_id': own[m].get('id'),
                       'publication_time': own[m]['at'], 'status': STATUSES[status],
                       'eligible': status == 'E', 'observations': expanded})
    return sorted(output, key=lambda r: r['member_index'])


def decode(stage, raw, payload):
    if stage != 'judge':
        return base.decode(stage, raw, payload)
    cleaned = copy.deepcopy(raw)
    original = raw.get('r', []) if isinstance(raw, dict) else []
    if isinstance(cleaned, dict) and isinstance(cleaned.get('r'), list):
        for row in cleaned['r']:
            if isinstance(row, dict):
                row.pop('bg', None)
    good, errors = base.decode(stage, cleaned, payload)
    for target in payload['targets']:
        i = target['i']
        if i not in good:
            continue
        try:
            row = next(r for r in original if isinstance(r, dict) and r.get('i') == i)
            good[i]['asset_background'] = decode_metadata(row.get('bg'), target, payload['worldview'].get('instrument', 'GC1!'))
            good[i]['background_schema_version'] = VERSION
        except (KeyError, ValueError, TypeError, StopIteration) as exc:
            good.pop(i, None)
            errors[i] = str(exc)[:160]
    return good, errors
