from twits_mcp.btc_worldview_refine import release_facts, compact


def record(i, text):
    return {'id':str(i),'publication_time':f'2026-10-14T12:30:{i:02d}Z','text':text,
            'strength':'high','impact_kind':'fundamental'}


def test_structured_prints_compact_only_unchanged_components():
    a=record(1,'US CPI (SEPT.) CORE: M/M: 0.3% (EXP. 0.2%, PREV. 0.3%) Y/Y: 2.6% (EXP. 2.5%, PREV. 2.4%) HEADLINE M/M: 0.6% (EXP. 0.6%, PREV. 0.4%) Y/Y: 3.7% (EXP. 3.6%, PREV. 3.4%)')
    b=record(2,'US CPI (M/M) SEP: 0.6 % (EST 0.6%; PREV 0.4%) - CPI (Y/Y): 3.7% (EST 3.6%; PREV 3.4%) - CORE CPI (M/M): 0.3%(EST 0.2%; PREV 0.3%) - CORE CPI (Y/Y): 2.6% (EST 2.5%; PREV 2.4%)')
    assert release_facts(a['text'])==release_facts(b['text'])
    kept, suppressed=compact([a,b])
    assert kept==[a] and suppressed[0]['canonical_id']=='1'
    # Different actual, expected or prior values are meaningful updates.
    for before,after in [('0.3%','0.4%'),('EST 0.2%','EST 0.1%'),('PREV 2.4%','PREV 2.3%')]:
        changed=record(3,b['text'].replace(before,after))
        assert len(compact([a,changed])[0])==2
    assert release_facts('US SUPERCORE CPI YOY 3.13% PREVIOUS 3.02%')=={}
    assert release_facts('US PPI YOY 6.3%, BIGGEST GAIN SINCE 2022')=={}
    assert len(compact([a,record(4,b['text'].replace('SEP:', 'AUG:'))])[0])==2


def test_country_day_and_market_reaction_never_conflated():
    a=record(1,'US CORE CPI MOM ACTUAL 0.3% (FORECAST 0.2%, PREVIOUS 0.3%)')
    foreign=record(2,'CHINA CORE CPI MOM ACTUAL 0.3% (FORECAST 0.2%, PREVIOUS 0.3%)')
    later=record(3,a['text']);later['publication_time']='2026-11-14T12:30:03Z'
    reaction=record(4,a['text']);reaction['impact_kind']='market_reaction'
    assert len(compact([a,foreign,later,reaction])[0])==4
