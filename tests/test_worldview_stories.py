from pathlib import Path
import copy

import pytest

from twits_mcp.worldview_builder import load
from twits_mcp.worldview_stories import matching_rules, validate_spec


SPEC = Path('config/worldview_construction/gold_stories_v2.json')


def matches(text):
    spec = load(SPEC)
    return {s['id'] for s in spec['stories'] if matching_rules(text, s, spec['term_groups'])}


@pytest.mark.parametrize('text', [
    'China retail sales accelerate',
    'China equity ETF inflows surge',
    'Bitcoin ETFs record outflows',
    'Retail investors buy semiconductor funds',
    'Iran', 'Fed', 'inflows', 'China',
    'Goldman Sachs sees equity inflows',
])
def test_unrelated_entities_or_isolated_terms_do_not_select(text):
    assert not matches(text)


@pytest.mark.parametrize('text,story', [
    ('Chinese GOLD-backed ETFs see net inflows', 'gold_investment_demand'),
    ('GLD redemptions surge', 'gold_investment_demand'),
    ('Gold heads for worst quarter as retail frenzy fades', 'gold_investment_demand'),
    ('Gold rises as Mideast tensions spur safe-haven flows', 'iran_war_hormuz'),
    ('Iran closes Hormuz shipping route after attacks', 'iran_war_hormuz'),
    ('Fed raises rates unexpectedly', 'us_rates_treasury_yields'),
    ('US Treasury doubles bond buybacks', 'us_rates_treasury_yields'),
    ('DXY plunges after intervention', 'us_dollar'),
    ('Gold gains as fiscal concerns rise', 'fiscal_currency_confidence'),
    ("China gold reserves 77.47m fine troy oz: central bank", 'central_bank_gold_buying'),
    ('Central bank buys gold to diversify reserves', 'central_bank_gold_buying'),
])
def test_complete_alternatives_and_non_gold_macro_routes(text, story):
    assert story in matches(text)


def test_known_event_has_related_stories_not_multiple_event_ids():
    result = matches('Gold surges as US Treasury doubles long-dated bond buybacks, sending Treasury yields and the dollar lower.')
    assert {'us_rates_treasury_yields', 'us_dollar'} <= result
    assert 'fiscal_currency_confidence' not in result  # No confidence fact supplied.


def test_valuation_is_not_an_official_purchase_match_and_windows_are_bounded():
    assert 'central_bank_gold_buying' not in matches('China gold holdings $323.52 billion vs $350.08 billion: central bank')
    assert not matches('Gold rose. ' + 'Unrelated ' * 65 + 'Equity ETF inflows surged.')


def test_reviewed_source_references_and_group_validation():
    # No dependency on private cached analysis files for schema verification.
    spec = load(SPEC)
    ids = {i for s in spec['stories'] for i in s['evidence_ids']}
    ids |= {i for s in spec['stories'] for f in ('high_positive_patterns', 'high_negative_patterns', 'reaction_examples') for p in s[f] for i in p['evidence_ids']}
    parent = {'result': {'asset': 'GD', 'drivers': [{'id': i} for i in {i for s in spec['stories'] for i in s['derived_from']}]},
              'evidence': {i: {} for i in ids}}
    assert validate_spec(spec, parent)
    changed = copy.deepcopy(spec)
    changed['stories'][0]['retrieval']['any_of'][0]['all_of'] = ['iran_scope']
    with pytest.raises(ValueError, match='two distinct'):
        validate_spec(changed, parent)
    changed = copy.deepcopy(spec)
    changed['stories'][0]['evidence_ids'] = ['unknown:1']
    with pytest.raises(ValueError, match='reviewed evidence'):
        validate_spec(changed, parent)
