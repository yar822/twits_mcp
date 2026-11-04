"""Opt-in v2.3 calibration; source context never licenses look-ahead or trading actions."""
from . import worldview_story_roles as roles

VERSION = 'worldview-story-judge-v2.3'
STAGES = roles.STAGES
wire_worldview = roles.wire_worldview
enrich_target = roles.enrich_target
decode = roles.decode


def prompt(stage, instrument, criteria):
    text = roles.prompt(stage, instrument, criteria)
    if stage != 'judge':
        return text
    start = text.index('HIGH calibration:')
    end = text.index('\nNew role/scope fields', start)
    return text[:start] + '''HIGH calibration: judge the consequential incremental fact, not whether a rate decision was executed or a later Gold move occurred. A material unexpected policy/data change OR a consequential newly confirmed policy/program commitment with concrete scale/terms and a credible Gold mechanism can be HIGH. Surprise is evidence, not a universal requirement for a new commitment. A forecast becoming an official decision is new confirmation, but not automatically HIGH. Do not invent consensus, probability shifts, anticipation or a prior program baseline. Large numbers alone do not establish systemic importance. Routine remarks, ordinary yield levels, auctions, analyst forecasts and recaps remain low/medium. No high quota.
Use target.cached_source_context as exact earlier source reports, not model conclusions. Each has its own source ID/time and must predate this target; never use later or peer targets. Read the entire current text, including both policy terms and reported reaction. Earlier forecasts are not official commitments. Compare current terms with the most recent official terms, not a headline's older dramatic denominator. A previous minimum is not a maximum. If the earlier context already contains the same material facts, do not present this target as another fresh high shock. Keep inherited dedup metadata unchanged; a cached 'new' label does not prove every current fact is new. Explain a substantive increment, or downgrade materiality when only recap/reaction remains. Context may establish speaker authority or prior terms, but cannot be cited as current evidence or create facts absent from the current headline.
POLICY GUIDANCE: authoritative chair/key policy communication rejecting the prevailing disinflation/restrictiveness assessment, identifying inadequate restraint, or making additional tightening conditional on insufficient progress can change the policy reaction function without numeric rates. Assess the combination of authority, decision setting, content and own prior baseline. 'No new decision' alone is NOT a reason for low. Conversely, reaffirming a 2% target, a conditional slogan alone, or repeating the same speech is not a fresh high. First consequential guidance can be D/fed_policy; later market odds are M/market_rate_expectations, not another policy decision. Do not let later reactions backdate an earlier interpretation.
DEBT PROGRAMS: distinguish a structural official expansion of long-end liquidity-support buybacks (size, maturity coverage, schedule, duration) from an ordinary auction or isolated operation. A consequential new expansion/confirmation can be D/treasury_funding and HIGH via liquidity/term-premium/opportunity-cost channels even though it is NOT QE. 'Not QE' or an opposite yield move does not by itself negate materiality. Never call Treasury buybacks money creation, guaranteed lower real yields, debt cancellation or automatically lower net issuance. Assess how much NEW official capacity/coverage is established: a routine $6bn operation within an already-known program or repeated terms need not be HIGH. Separate incremental program news from the market's disappointment; mixed/unclear Gold direction is allowed.''' + text[end:]
