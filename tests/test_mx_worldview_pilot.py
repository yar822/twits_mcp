import copy
import json
import sqlite3

import pytest

from twits_mcp.mx_worldview_pilot import prepare, earlier_candidates, source_hash
from twits_mcp.worldview_harness import digest, save, freeze, Policy


def fixture(tmp_path):
    root=tmp_path/'worldview'
    driver={'id':'geopolitics_diplomacy','name':'Diplomacy','mechanism':'Substantive peace progress can support MX',
        'prominence':'dominant','state':'contested','linkage':'inferred_transmission',
        'keywords':['переговоры'],'insufficient_for_high':['Routine rhetoric'], 'uncertainty':'Unconfirmed claims',
        'high_positive_patterns':[{'text':'Substantive agreement','basis':'hypothesis','evidence_ids':['old:1']}],
        'high_negative_patterns':[], 'market_reaction_patterns':[]}
    document={'result':{'asset':'MX1!','cutoff_exclusive_utc':'2026-10-12T00:00:00Z','summary':'Frozen summary',
        'drivers':[driver],'uncertainties':['Conditional transmission']},'source_review':{'decision':'accept'},
        'model':'construction-model','available_at_utc':'2026-10-21T00:00:00Z'}
    save(root/'worldview.json',document)
    save(root/'topic_cards.json',{'asset':'MX1!','cutoff_exclusive_utc':'2026-10-12T00:00:00Z',
        'worldview_hash':source_hash(document),'topics':[{'id':driver['id'],'hypothesis':driver['mechanism'],'keywords':['переговоры']}]})
    profile=tmp_path/'profile.json'
    save(profile,{'instrument':'MX1!','version':'test-v1','channels':{'-1':'markettwits','-2':'marketfeed'},
        'criteria':{s:'Synthetic MX criteria' for s in ('selection','dedup','judge')}})
    database=tmp_path/'cached.sqlite3'
    with sqlite3.connect(database) as c:
        c.execute('CREATE TABLE messages(channel_id INTEGER,message_id INTEGER,message_datetime TEXT,message TEXT)')
        c.execute('CREATE TABLE sync_coverage_ranges(channel_id INTEGER,covered_from TEXT,covered_to TEXT)')
        c.executemany('INSERT INTO messages VALUES (?,?,?,?)',[
            (-1,1,'2026-10-11T10:00:00Z','Россия: переговоры отменены'),
            (-1,2,'2026-10-12T10:00:00Z','Россия: переговоры подтверждены'),
            (-2,2,'2026-10-12T11:00:00Z','Negotiations confirmed'),
            (-1,3,'2026-10-19T10:00:00Z','Must never be visible')])
    return root,profile,database


def test_preparation_preserves_reviewed_criteria_source_ids_and_utc(tmp_path):
    root,profile,database=fixture(tmp_path)
    before=(root/'worldview.json').read_bytes()
    data=prepare(root,profile,database,'2026-10-12T03:00:00+03:00','2026-10-19T00:00:00Z')
    freeze(data,tmp_path/'run',Policy())
    assert (root/'worldview.json').read_bytes()==before
    spec=data['weeks'][0]
    assert [r['id'] for r in spec['messages']]==['markettwits:2','marketfeed:2']
    assert spec['messages'][0]['earlier_ids']==['markettwits:1']
    assert len(spec['history'])==1 and data['provenance']['Telegram_requests']==0
    topic=data['worldview']['topics'][0]
    assert topic['hypothesis']=='Substantive peace progress can support MX'
    assert topic['high_positive_patterns']==[{'text':'Substantive agreement','basis':'hypothesis'}]
    assert 'high_positive_patterns' not in data['selection_worldview']['topics'][0]


def test_preparation_refuses_unreviewed_or_mismatched_worldview(tmp_path):
    root,profile,database=fixture(tmp_path)
    document=json.loads((root/'worldview.json').read_text());document['source_review']['decision']='reject'
    save(root/'worldview.json',document)
    with pytest.raises(ValueError,match='accepted MX worldview'):
        prepare(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')


def test_unicode_candidates_never_use_a_future_record():
    records=[{'id':str(i),'publication_time':f'2026-10-12T0{i}:00:00Z','text':'Переговоры подтверждены дипломатами'} for i in range(3)]
    earlier_candidates(records)
    assert records[0]['earlier_ids']==[]
    assert records[1]['earlier_ids']==['0']
    assert set(records[2]['earlier_ids'])=={'0','1'}


def test_si_adapter_binds_reviewed_asset_patterns_sources_and_direction(tmp_path):
    from twits_mcp.si_worldview_pilot import prepare as prepare_si
    root,profile,database=fixture(tmp_path)
    document=json.loads((root/'worldview.json').read_text());document['result']['asset']='USDRUB'
    driver=document['result']['drivers'][0]
    driver.update(id='official_fx_operations',mechanism='Net FX purchases can support USD/RUB')
    driver['high_positive_patterns']=[{'text':'Material net FX purchase increase','basis':'hypothesis','evidence_ids':['old:1']}]
    save(root/'worldview.json',document)
    cards=json.loads((root/'topic_cards.json').read_text())
    cards.update(asset='USDRUB',worldview_hash=source_hash(document),topics=[{'id':driver['id'],'hypothesis':driver['mechanism'],'keywords':['FX']}])
    save(root/'topic_cards.json',cards)
    settings=json.loads(profile.read_text());settings['instrument']='USDRUB';save(profile,settings)
    before=(root/'worldview.json').read_bytes()
    data=prepare_si(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')
    freeze(data,tmp_path/'run',Policy())
    assert data['instrument']=='USDRUB'
    assert data['worldview']['topics'][0]['high_positive_patterns']==[{'text':'Material net FX purchase increase','basis':'hypothesis'}]
    assert 'high_positive_patterns' not in data['selection_worldview']['topics'][0]
    assert data['provenance']['positive_direction']=='USD/RUB up; ruble weaker'
    assert data['provenance']['raw_by_channel']=={'markettwits':1,'marketfeed':1}
    assert (root/'worldview.json').read_bytes()==before
    with pytest.raises(ValueError,match='accepted MX worldview'):
        prepare(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')


def test_btc_adapter_preserves_framework_and_excludes_other_channels(tmp_path):
    from twits_mcp.btc_worldview_pilot import prepare as prepare_btc
    root,profile,database=fixture(tmp_path)
    document=json.loads((root/'worldview.json').read_text());document['result']['asset']='BTC'
    save(root/'worldview.json',document)
    cards=json.loads((root/'topic_cards.json').read_text())
    cards.update(asset='BTC',worldview_hash=source_hash(document));save(root/'topic_cards.json',cards)
    settings=json.loads(profile.read_text());settings.update(instrument='BTCUSD',channels={'-1001263412188':'marketfeed'})
    save(profile,settings)
    with sqlite3.connect(database) as c:
        c.execute('UPDATE messages SET channel_id=-1001263412188 WHERE channel_id=-2')
    before=(root/'worldview.json').read_bytes()
    data=prepare_btc(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')
    freeze(data,tmp_path/'run',Policy())
    assert data['instrument']=='BTCUSD' and data['channel']=='marketfeed'
    assert data['provenance']['raw_by_channel']=={'marketfeed':1}
    assert [r['id'] for r in data['weeks'][0]['messages']]==['marketfeed:2']
    assert data['weeks'][0]['history']==[]
    assert data['worldview']['source_worldview_hash']==source_hash(document)
    assert data['provenance']['positive_direction']=='BTC/USD up'
    assert (root/'worldview.json').read_bytes()==before
    settings['channels']['-1']='markettwits';save(profile,settings)
    with pytest.raises(ValueError,match='Market Feed only'):
        prepare_btc(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')


def test_gold_adapter_preserves_reviewed_gd_mechanisms_and_usd_direction(tmp_path):
    from twits_mcp.gold_worldview_pilot import prepare as prepare_gold
    root,profile,database=fixture(tmp_path)
    document=json.loads((root/'worldview.json').read_text());document['result']['asset']='GD'
    driver=document['result']['drivers'][0]
    driver.update(id='dollar_and_yields',mechanism='Hawkish surprises can pressure USD gold')
    driver['high_negative_patterns']=[{'text':'New hawkish policy surprise','basis':'hypothesis','evidence_ids':['old:1']}]
    save(root/'worldview.json',document)
    cards=json.loads((root/'topic_cards.json').read_text())
    cards.update(asset='GD',worldview_hash=source_hash(document),topics=[{'id':driver['id'],'hypothesis':driver['mechanism'],'keywords':['Fed']}])
    save(root/'topic_cards.json',cards)
    settings=json.loads(profile.read_text());settings.update(instrument='GC1!',channels={'-1001263412188':'marketfeed'})
    save(profile,settings)
    with sqlite3.connect(database) as c:
        c.execute('UPDATE messages SET channel_id=-1001263412188 WHERE channel_id=-2')
    before=(root/'worldview.json').read_bytes()
    data=prepare_gold(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')
    freeze(data,tmp_path/'run',Policy())
    assert data['instrument']=='GC1!' and data['channel']=='marketfeed'
    assert data['judge_uses_dedup_context']
    assert data['provenance']['positive_direction']=='USD gold price up'
    assert data['provenance']['raw_by_channel']=={'marketfeed':1}
    assert data['worldview']['topics'][0]['high_negative_patterns']==[{'text':'New hawkish policy surprise','basis':'hypothesis'}]
    assert data['selection_worldview']['topics'][0]['id']=='dollar_and_yields'
    assert (root/'worldview.json').read_bytes()==before
    settings['channels']['-1']='markettwits';save(profile,settings)
    with pytest.raises(ValueError,match='Market Feed only'):
        prepare_gold(root,profile,database,'2026-10-12T00:00:00Z','2026-10-19T00:00:00Z')
