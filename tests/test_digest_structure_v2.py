import json
from pathlib import Path
import pytest
from twits_mcp.marketfeed_digest_v2 import classify
from twits_mcp import filter_digest_settings_v2 as settings


def test_settings_only_headings_and_two_counts():
    d=settings.load_rules().document
    assert set(d)=={'schema_version','compilation_headings','session_headings','mover_headings','minimum_narrative_sections','minimum_company_reports'}
    for old in ['market_open_regions','company_update_terms','domain_groups','reaction_patterns']:assert old not in d


@pytest.mark.parametrize('text',[
    'EPS rises after the company reports strong revenue growth.',
    'US EU ASIA APAC stocks and oil trade higher.',
    'CEO discusses layoffs, mergers, dividends and buybacks.',
    'Gold rises after traders digest the latest report.',
    'Market wrap: Gold rallies after the Fed decision.',
])
def test_financial_words_regions_and_labels_alone_never_exclude(text):
    assert classify(text)['decision']=='keep'


def test_separate_reports_without_financial_keyword_list():
    text='AFRICA PRE-MARKET MOVERS\n\n$AAA +2%: Opens a new distribution center in another country.\n\n$BBB -1%: Delays the release of its next product until winter.\n\n$CCC +3%: Completes the expansion of a factory at its main site.'
    assert classify(text)['decision']=='skip'
    assert classify(text.replace('AFRICA PRE-MARKET MOVERS','🇺🇸US PRE-MARKET MOVERS🇺🇸'))['decision']=='skip'
    assert classify(text.replace('$BBB','$AAA').replace('$CCC','$AAA'))['decision']=='keep'
    grid='PRE-MARKET MOVERS\n\n$AAA +2%\n$BBB -1%\n$CCC +3%'
    assert classify(grid)['decision']=='keep'


def test_common_event_protection_and_multi_topic_single_asset():
    text='PRE-MARKET MOVERS\n\n'+'\n\n'.join(f'${t} gains after the same Fed decision lowered discount rates.' for t in ['AAA','BBB','CCC'])
    assert classify(text)['decision']=='keep'
    # A format-labelled digest can contain independent stories within one asset.
    text='NEWS DIGEST\n\n- An oil producer opens a new offshore drilling project today.\n\n- A separate refinery closes following a major equipment incident.\n\n- Another exporter changes its shipping arrangements for next month.'
    assert classify(text)['decision']=='skip'


def test_market_open_inside_analysis_and_advertising_is_not_a_heading():
    text='Shares of this company surged at the market open after its report.\n\nThe same company improved its production forecast for next year.\n\nInvestors welcomed this forecast and continued buying its shares.'
    assert classify(text)['decision']=='keep'
    text='GOOD MORNING TO EVERYONE:\n\nThis option buyer purchased a position before the company announcement.\n\nThe same position gained substantially during the next trading day.\n\nThis trader benefited from that single successful investment decision.'
    assert classify(text)['decision']=='keep'
    text='WEEKEND MARKETS UPDATE:\n\n#GOLD 4000 +1%\n#OIL 80 -2%\n#DOW 50000 +3%\n\nMarkets reacted to the same ceasefire announcement throughout the day.\n\nTrading remained thin and choppy during the entire weekend session.\n\n#GOLD #OIL #DOW #MARKETS #TRADING #WEEKEND #UPDATES ...'
    assert classify(text)['decision']=='keep'
    text='A subscriber bought the shares at the market open yesterday.\n\nThat investment increased in value over the next several hours.\n\nThe trade illustrates the substantial risks of this strategy.'
    assert classify(text)['decision']=='keep'


@pytest.mark.parametrize('change',[
 lambda d:d.update(market_open_regions=['US']),lambda d:d.update(schema_version=1),
 lambda d:d.update(minimum_narrative_sections=True),lambda d:d.update(minimum_company_reports=2),
 lambda d:d.update(compilation_headings=[]),lambda d:d.update(mover_headings=['movers','MOVERS']),
])
def test_strict_schema_rejects_old_vocabulary_and_invalid_values(tmp_path,change):
    d=settings.load_rules().document.copy();change(d);p=tmp_path/'filter_digest.json';p.write_text(json.dumps(d))
    with pytest.raises(ValueError):settings.load_rules(p)
