"""Opt-in event-packet judging, with exact source and originating-scope validation."""
import re

from . import worldview_harness as h
from . import worldview_story_roles as roles
from . import worldview_story_roles_context as previous

VERSION = 'worldview-story-judge-v2.4-grouped'
STAGES = roles.STAGES
wire_worldview = roles.wire_worldview


def is_treasury_auction(text):
    """Bounded actual US auction-result format; not calendars or corporate auctions."""
    return bool(re.search(r'^\s*US\s+\d+[- ](?:YEAR|YR|MONTH|WEEK)\s+(?:NOTE|BOND|BILL)\s+AUCTION\b', text, re.I)
                and re.search(r'\bBID-TO-COVER\b', text, re.I)
                and re.search(r'\bHIGH YIELD\b', text, re.I))


def validate_packet(target):
    packet = target.get('event_packet')
    if packet is None:
        return
    members, baseline = packet['members'], packet['baseline']
    if not 1 <= len(members) <= 12 or len(baseline) > 4:
        raise ValueError('Bounded packet requires 1-12 members and at most four baseline sources')
    ids = [r['id'] for r in [*members, *baseline]]
    if len(ids) != len(set(ids)):
        raise ValueError('Duplicate packet source')
    times = [h.utc(r['at']) for r in members]
    if times != sorted(times) or times[-1] != h.utc(target['at']):
        raise ValueError('Group cutoff must equal latest chronological member, not first publication')
    if any(h.utc(r['at']) >= times[0] for r in baseline):
        raise ValueError('Baseline must strictly predate first group member')
    if times[-1][:10] != times[0][:10]:
        raise ValueError('Do not merge repeated incidents across different UTC days')
    if target['text'] != '\n\n'.join(r['text'] for r in members):
        raise ValueError('Group text must contain exact members only, without synthesized facts')


def enrich_target(target):
    if not target.get('event_packet'):
        previous.enrich_target(target)
        return
    validate_packet(target)
    spans, sources = [], []
    for source in target['event_packet']['members']:
        # Multiple exact spans per member; member attribution never guessed from text.
        for offset in range(0, min(len(source['text']), 1120), 140):
            spans.append(source['text'][offset:offset + 140])
            sources.append({'id': source['id'], 'at': source['at']})
    target['quote_spans'] = spans
    target['quote_sources'] = sources


def prompt(stage, instrument, criteria):
    text = previous.prompt(stage, instrument, criteria)
    if stage != 'judge':
        return text
    start = text.index('Use target.cached_source_context')
    end = text.index('\nNew role/scope fields', start)
    text = text[:start] + '''EVENT PACKETS: when target.event_packet exists, this target IS ONE consolidated event, NOT the latest headline alone. Members are exact chronological reports of the same dated episode, available by target.at; baseline contains strictly pre-event facts/forecasts. Judge the members COLLECTIVELY against baseline. Repeated wording INSIDE one packet is supporting context, not a reason to erase the episode as a recap. The packet is counted once, not once per member. Its cutoff is when the last supplied member appeared: never backdate its full judgment to the earliest fragment. Individual targets without a packet keep the ordinary headline semantics. Never borrow peer target facts, later reports or later returns.
Separate evidence of a changed driver from mere tone. For a policy speech, integrate WHO speaks and the decision setting (baseline), assessment of inflation progress, adequacy of existing restraint, and priority/conditional action (members). Together these can establish consequential authoritative guidance without numeric rate promises. A chair's combined rejection of meaningful disinflation and adequate restraint, with inflation prioritized, can materially challenge a hold/easing baseline and qualify as HIGH/D/fed_policy. A lone 2% reaffirmation, conditional slogan, forecast or routine official comment does not. Do not downgrade a coherent consequential packet merely because each fragment alone is short or no decision was executed. Do not invent a promised hike, consensus surprise or probabilities. Subsequent market-odds repricing stays a separate M/market_rate_expectations observation.
For debt-management news, compare an entire official program expansion (new size, maturity coverage, implementation date) against the pre-event baseline. A substantial quantified expansion of scheduled long-end support may be HIGH/D/treasury_funding through liquidity/term-premium channels without being QE. Evaluate that concrete scale and coverage, not the later Gold return. An unsized initial fragment alone can be insufficient, while its later quantified same-day packet establishes materiality. A known program's single $6bn operation, a forecast becoming an operation within stated program capacity, or later disappointment need not be HIGH. A previous official minimum is not a maximum; a promotional 'tripled' denominator must not replace the latest known official terms. Never call buybacks money creation, debt cancellation, guaranteed real-yield relief or automatically reduced net debt supply. Separate capacity/program decisions from reaction. Unknown surprise is not evidence of surprise; never force an existing directional pattern when its conditions are unestablished.
AUCTION SCOPE AND DIRECTION: actual US Treasury auction results originate in treasury_funding, even when the report contains a high yield. Their routine causal role is T, not a new Fed decision. treasury_yields is for standalone market yield observations, not issuance auction outcomes. Source-format scope validation rejects mis-scoped auction rows. Assess the result versus the when-issued/expected yield: stop-through means stronger auction pricing/lower financing yield versus that baseline; a tail means weaker pricing/higher financing yield. The absolute high-yield level cannot reverse that incremental sign. Gold direction may be unclear/mixed if transmission is not established; do not assert negative simply because an otherwise strong auction has a high absolute yield. Routine auctions remain low/medium without concrete abnormal financing consequences.''' + text[end:]
    return text.replace(
        'e is a current quote_spans integer index or null; H requires an index. Never write/paraphrase a quote or cite an earlier/peer target as current evidence.',
        'e is an own quote_spans index or null; H requires an index. In a packet, spans come from its exact event members, never baseline or peers. Each span has a local source ID/time. Cite the member establishing the consequential fact. Never invent/paraphrase a quote.')


def decode(stage, raw, payload):
    good, errors = roles.decode(stage, raw, payload)
    if stage != 'judge':
        return good, errors
    for target in payload['targets']:
        i = target['i']
        if i not in good:
            continue
        try:
            validate_packet(target)
            row = good[i]
            if is_treasury_auction(target['text']):
                if row['state_scope'] != 'treasury_funding':
                    raise ValueError('US Treasury auction result requires sc=treasury_funding (origin, not yield transmission)')
                row['state_scope_validation'] = 'actual_us_treasury_auction_source_format'
            if target.get('event_packet'):
                packet = target['event_packet']
                spans, sources = list(target['quote_spans']), list(target['quote_sources'])
                checked = {**target}; enrich_target(checked)
                if spans != checked['quote_spans'] or sources != checked['quote_sources']:
                    raise ValueError('Packet evidence attribution must match exact source spans')
                index = row.get('evidence_span_index')
                row.update(judgment_unit='event_group', event_group_id=packet['event_group_id'],
                    source_headline_ids=[r['id'] for r in packet['members']],
                    baseline_source_ids=[r['id'] for r in packet['baseline']],
                    earliest_publication_time_utc=packet['members'][0]['at'],
                    classification_context_cutoff_utc=target['at'],
                    evidence_source=sources[index] if index is not None else None,
                    novelty_basis='source_reviewed_event_packet_not_replayed_llm_dedup',
                    first_high_available_at_utc=None)
            else:
                row['judgment_unit'] = 'headline'
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            good.pop(i, None); errors[i] = str(exc)[:160]
    return good, errors
