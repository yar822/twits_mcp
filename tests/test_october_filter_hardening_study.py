import pytest
from research.llm_benchmarks.gold_october_filter_hardening_study_v1 import price_only,fiscal_scope


@pytest.mark.parametrize('text',[
    'GOLD UP 2% AT $4,000/OZ',
    'SPOT GOLD HITS NEW RECORD HIGH OF $4,100 PER OUNCE',
    'ICYMI: GOLD FALLS MORE THAN 2% TO $4,000',
])
def test_plain_price_templates_can_be_rule_classified(text):
    assert price_only(text)


@pytest.mark.parametrize('text',[
    'Gold recovers above $4,000 after CME raises margin requirements',
    'Gold jumps 2% as US CPI falls below forecasts',
    'China ends its gold tax break',
    'Gold ETF holdings rise 2% to a record high',
    'Gold reserves hit record highs at central banks',
    'Gold trading halted after a major exchange outage',
    '43% of managers call long gold the most crowded trade',
    'Fed unexpectedly cuts rates by 50bps',
])
def test_driver_information_is_never_treated_as_bare_gold_price(text):
    assert not price_only(text)


@pytest.mark.parametrize('text,expected',[
    ('US Treasury sets quarterly refunding at $125bn',True),
    ('US budget deficit reaches $284bn',True),
    ('Moody\'s downgrades US credit rating',True),
    ('China finance ministry auctions special Treasury bonds',False),
    ('ByteDance plans $23bn AI spending to keep pace with US rivals',False),
    ('US trade deficit with the EU exceeds deficit with China',False),
])
def test_fiscal_scope_targets_issuer_and_public_finances(text,expected):
    assert fiscal_scope(text)is expected


def test_copy_normalization_preserves_new_numbers_negation_and_modality():
    from research.llm_benchmarks.gold_october_filter_hardening_conservative_v1 import normalized_copy
    from twits_mcp.text_dedup import text_key
    key=lambda text:text_key(normalized_copy(text))
    assert key('BREAKING: U.S. GOVT spending rises 2 pct')==key('US government spending rises 2%')
    assert key('US tariffs rise 10%')!=key('US tariffs rise 20%')
    assert key('US will impose tariffs')!=key('US may impose tariffs')
    assert key('US will impose tariffs')!=key('US will not impose tariffs')
    assert key('US tariffs rise 10%')!=key('China tariffs rise 10%')
