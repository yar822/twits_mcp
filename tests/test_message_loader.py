import sqlite3
import pytest
from tests.test_message_filter_pipeline import baseline, upgrade, CHANNEL, HEADLINE, DIGEST, msg
from twits_mcp.message_loader import load_messages


def load(db, **kwargs):
    return load_messages(db,channel_id=CHANNEL,source_name='marketfeed',
        start='2026-01-01',end_exclusive='2026-01-02',**kwargs)


def test_combined_flags_and_originals_with_no_writes(baseline):
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c: before=c.execute('SELECT * FROM message_filters_current').fetchall()
    result=load(db)
    assert [r['source_id']for r in result['messages']]==['marketfeed:2']
    assert result['messages'][0]['text']==HEADLINE
    assert [r['filter']['message_id']for r in result['excluded']]==[1,3]
    assert result['provenance']['counts']=={'input':3,'eligible':1,'excluded':2}
    with sqlite3.connect(db) as c: assert c.execute('SELECT * FROM message_filters_current').fetchall()==before


def test_selected_duplicate_not_replaced_by_anchor(baseline):
    db,s,out=upgrade(baseline)
    result=load(db,selected=[{'source_id':3,'text':HEADLINE,'reason':'saved'}])
    assert result['messages']==[]
    assert result['excluded'][0]['filter']['duplicate_of_message_id']==2
    original={'source_id':'marketfeed:2','text':HEADLINE,'reason':'saved','decision':'uncertain'}
    assert load(db,selected=[original])['messages']==[original]


@pytest.mark.parametrize('records',[
    [{'source_id':99,'text':'missing'}],
    [{'source_id':2,'text':'edited'}],
    [{'source_id':'other:2','text':HEADLINE}],
    [{'source_id':2,'text':HEADLINE}]*2,
    [{'source_id':2,'text':HEADLINE,'publication_time':'2026-01-01T00:02:00Z'}],
])
def test_invalid_selected_evidence_fails_closed(baseline,records):
    db,s,out=upgrade(baseline)
    with pytest.raises(ValueError):load(db,selected=records)


def test_pending_new_data_holds_then_download_hook_refreshes(baseline):
    db,s,out=upgrade(baseline)
    s.upsert_messages([msg(4,DIGEST,180),msg(5,HEADLINE,181)])
    with pytest.raises(ValueError):load(db)
    assert s.process_duplicate_pending(CHANNEL)['processed_total']==2
    assert [r['source_id']for r in load(db)['messages']]==['marketfeed:2','marketfeed:5']


def test_exact_utc_boundaries_and_other_channel(baseline):
    db,s,out=upgrade(baseline)
    r=load_messages(db,channel_id=CHANNEL,source_name='marketfeed',start='2026-01-01T03:01:00+03:00',end_exclusive='2026-01-01T00:02:00Z')
    assert len(r['messages'])==1 and not r['excluded']
    r=load_messages(db,channel_id=2,source_name='another_source',start='2026-01-01',end_exclusive='2026-01-02')
    assert r['messages'][0]['text']==DIGEST
    assert all(r['digest_decision']=='not_applied'for r in r['provenance']['messages'])


def test_stale_hash_and_absent_filter_rows_rejected(baseline):
    db,s,out=upgrade(baseline)
    with sqlite3.connect(db) as c:c.execute("UPDATE message_filters_current SET input_hash='bad' WHERE channel_id=? AND message_id=2",(CHANNEL,))
    with pytest.raises(ValueError,match='Stale'):load(db)
    with sqlite3.connect(db) as c:c.execute('DELETE FROM message_filters_current WHERE channel_id=? AND message_id=2',(CHANNEL,))
    with pytest.raises(ValueError):load(db)


def test_reading_saved_flags_does_not_require_scorer_package(baseline,monkeypatch):
    db,s,out=upgrade(baseline)
    from twits_mcp import overlap_dedup_v13
    monkeypatch.setattr(overlap_dedup_v13,'rapidfuzz_module',lambda:pytest.fail('Reading saved flags must not execute scorer'))
    assert len(load(db)['messages'])==1
