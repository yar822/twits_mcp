from twits_mcp.btc_worldview_pilot import improve_earlier_candidates, purchase, release_family
from twits_mcp.worldview_harness import Week, make_tasks, Policy


def row(i, text, hour='12', day='14'):
    return {'id':f'marketfeed:{i}', 'publication_time':f'2026-10-{day}T{hour}:30:{i:02d}Z',
            'text':text, 'earlier_ids':[]}


def test_release_candidates_supply_full_print_and_never_future_or_foreign_only():
    rows=[row(1,'US CPI: 3.7% y/y est 3.6%; CORE CPI 0.3% m/m est 0.2%'),
          row(2,'US CORE CPI MOM ACTUAL 0.3% (FORECAST 0.2%)'),
          row(3,'US CORE CPI MOM ACTUAL 0.3% (FORECAST 0.2%)'),
          row(4,'CHINA CPI YOY 0.9% est 1.0%')]
    improve_earlier_candidates(rows)
    assert rows[0]['earlier_ids']==[]
    assert rows[0]['id'] in rows[2]['earlier_ids']
    assert rows[1]['id'] in rows[2]['earlier_ids']
    assert rows[-1]['earlier_ids']==[]
    assert release_family('US PPI YOY ACTUAL 6.3%')=='US_PPI'
    assert release_family('US CPI YOY ACTUAL 3.7%')=='US_CPI'
    assert release_family('CHINA CPI YOY ACTUAL 0.9%') is None


def test_buyer_history_links_same_purchase_and_new_quantity_without_suppression():
    rows=[row(1,'STRIVE ACQUIRES 3,311 BTC, TOTAL HOLDINGS 32,773',day='13'),
          row(2,"STRIVE BUYS 3,311 BITCOIN WORTH $275 MILLION",day='13'),
          row(3,'STRIVE ACQUIRES 2,822 BITCOIN, TOTAL HOLDINGS 35,595')]
    improve_earlier_candidates(rows)
    assert purchase(rows[0]['text'])==('STRIVE','3311')
    assert rows[1]['earlier_ids']==[rows[0]['id']]
    assert set(rows[2]['earlier_ids'])=={rows[0]['id'],rows[1]['id']}
    assert len(rows)==3  # Retrieval must never drop a distinct purchase.


def test_judge_receives_opt_in_dedup_prior_alias():
    a=row(1,'STRIVE ACQUIRES 3311 BTC',day='13');b=row(2,'STRIVE ACQUIRES 2822 BTC')
    b['earlier_ids']=[a['id']]
    week=Week({'id':'test','start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
               'history':[],'messages':[a,b]})
    week.results['dedup'][b['id']]={'novelty':'update','prior_id':a['id']}
    data={'worldview':{'topics':[{'id':'buying','hypothesis':'Buying adds demand'}]},'judge_uses_dedup_context':True}
    task=make_tasks(week,'judge','main',[b],data,Policy())[0]
    assert task.payload['targets'][0]['dedup_assessment']=={'novelty':'update','prior_alias':0}
    assert task.payload['targets'][0]['earlier'][0]['text']==a['text']


def test_gold_release_retrieval_does_not_apply_btc_buyer_preferences():
    a=row(1,'STRIVE ACQUIRES 3311 BTC',day='13')
    b=row(2,'STRIVE ACQUIRES 2822 BTC')
    improve_earlier_candidates([a,b],include_purchases=False)
    assert b['earlier_ids']==[]
