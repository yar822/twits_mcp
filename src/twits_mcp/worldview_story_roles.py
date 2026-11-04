"""Opt-in Gold v2.2 significance/causal-role experiment; no trading decisions."""
import copy

from . import worldview_protocol as base
from . import worldview_story_simple as simple

VERSION = 'worldview-story-judge-v2.2'
STAGES = simple.STAGES
wire_worldview = simple.wire_worldview
enrich_target = simple.enrich_target
ROLES = {'D': 'driver_change', 'M': 'transmission_observation', 'T': 'temporary_catalyst', 'C': 'context'}
SCOPES = ('fed_policy', 'us_employment', 'us_inflation', 'us_growth_demand',
          'treasury_yields', 'market_rate_expectations', 'treasury_funding', 'usd',
          'geopolitics_energy', 'fiscal_confidence', 'central_bank_gold',
          'gold_investment_flows', 'other', 'unknown')


def prompt(stage, instrument, criteria):
    if stage != 'judge':
        return simple.prompt(stage, instrument, criteria)
    return '\n'.join((base.COMMON, f'Instrument: {instrument}.', criteria,
        '''Assess NEW information against the frozen Gold stories, not subsequent prices or returns. Materiality, direction, credibility, novelty, causal role and confidence are separate. No trading permissions, TTL, gate recovery or price thresholds are requested. Use each target and its OWN earlier records/context only; never peer targets. Historical worldview examples are conditional context, not new facts.
Use ONE fixed JSON schema for EVERY strength:
{"r":[{"i":0,"s":"L","t":0,"d":"U","r":"U","k":"C","c":"R","er":"C","sc":"unknown","a":[],"u":[],"e":null,"why":"Routine comment without a new driver"}]}
s H/M/L/P = high/medium/low/pending; t primary topic integer (-1 new driver, -2 none); d P/N/M/U = positive/negative/mixed/unclear USD Gold direction; r S/C/M/U/? = supports/challenges/mixed/unchanged/uncertain hypothesis relation; k F/R/C/U = fundamental/market_reaction/context/uncertain; c C/R/U/D/Q = confirmed/reported/unconfirmed/denied/unclear. why is 1-120 characters for EVERY result.
er is causal evidence role, independent of importance and existing impact_kind:
D driver_change: a concrete decision, consequential first authoritative guidance, materially surprising actual national data, or structural funding/physical demand/supply change capable of changing an active Gold driver. Guidance need not be an executed rate decision. Do not require a later Gold move. Official status alone does not make routine comments a driver change.
M transmission_observation: observed Treasury/real-yield/USD level, market rate odds, or attributed asset reaction. These measure transmission/repricing, not automatically a new policy/data cause. A record yield level alone is normally medium, even if adverse. A move reporting a material systemic dislocation may be high with concrete supporting facts, not just 'highest' or 'sharp'.
T temporary_catalyst: a discrete tactical auction/funding/flow event, distinguished from a structural regime/driver change. A routine auction tail or stop-through with no abnormal market-access/financing consequence is low/medium, not high simply because the number is adverse. Structural funding-program changes are D, not routine auction T.
C context: forecasts, calendars, routine reassurance, unchanged boilerplate, recaps or insufficient new causal information. Never high solely as context. Significant new measured reactions can be M rather than context.
sc is the PRIMARY originating scope, not the broad downstream effect: fed_policy, us_employment, us_inflation, us_growth_demand, treasury_yields, market_rate_expectations, treasury_funding, usd, geopolitics_energy, fiscal_confidence, central_bank_gold, gold_investment_flows, other, unknown. Actual payrolls use us_employment even though they may affect Fed rates. A yield level uses treasury_yields, not fed_policy. Market hike odds use market_rate_expectations. Authoritative Fed guidance uses fed_policy. Do not merge these scopes or assert that newer evidence invalidates older evidence. No lifetime/precedence decisions are made here.
HIGH calibration: a material unexpected change relative to stated expectations/prior facts, with concrete scale or consequential authoritative content and a credible Gold mechanism. A large national employment/inflation surprise or meaningful Fed-path guidance can be HIGH absent an observed Gold reaction. First official guidance that changes the expected reaction function/path can be HIGH without numerical rates. Conversely, a small surprise, unchanged data, ordinary remarks, high yield print alone, routine auction, analyst estimate or repeat is not HIGH. Do not target a number of highs or infer importance from trade performance. A higher headline count is not evidence of more independent events.
New role/scope fields do not change novelty: inherit validated dedup_assessment. If novelty is uncertain, high is not allowed; use P when this blocks a material judgment. H requires new/update, k F/R, t not none; a known-story high fundamental needs an applicable pattern. High can be directionally mixed/unclear or unconfirmed: credibility and importance remain separate. Never invent an expected baseline or require directional certainty to retain material news.
a lists applicable integer j pattern aliases from worldview.pattern_aliases; u lists uncertain/contradicted ones. They are disjoint, total max 6. Opposite inference only via supplied same-mechanic links and conditions. Pattern directions, opposite sources and conservative LOW channel confidence are expanded locally; do not output those fields. Competing channels do not add independent votes; net direction can be mixed/unclear. No numerical return forecast or equal-opposite move size.
e is a current quote_spans integer index or null; H requires an index. Never write/paraphrase a quote or cite an earlier/peer target as current evidence. Exact source citation does not prove the interpretation.
Return every fixed field for every target. Do not add n,p,ts,x,src,event IDs, confidence estimates, state-clearing instructions or trading actions.'''))


def decode(stage, raw, payload):
    if stage != 'judge':
        return simple.decode(stage, raw, payload)
    cleaned = copy.deepcopy(raw)
    originals = raw.get('r', []) if isinstance(raw, dict) else []
    if isinstance(cleaned, dict) and isinstance(cleaned.get('r'), list):
        for r in cleaned['r']:
            if isinstance(r, dict):
                r.pop('er', None); r.pop('sc', None)
    good, errors = simple.decode(stage, cleaned, payload)
    for i in list(good):
        try:
            r = next(r for r in originals if isinstance(r, dict) and type(r.get('i')) is int and r['i'] == i)
            role, scope = r.get('er'), r.get('sc')
            if role not in ROLES or scope not in SCOPES:
                raise ValueError('Required evidence_role/state_scope codes invalid or missing')
            if role != 'C' and scope == 'unknown':
                raise ValueError('Non-context role requires a concrete scope or other')
            if role == 'C' and r['s'] == 'H':
                raise ValueError('Context cannot be high')
            good[i].update(evidence_role=ROLES[role], state_scope=scope,
                evidence_role_basis='source-semantic model judgment; not trading permission or state precedence')
        except (KeyError, ValueError, TypeError, StopIteration) as exc:
            good.pop(i, None); errors[i] = str(exc)[:160]
    return good, errors
