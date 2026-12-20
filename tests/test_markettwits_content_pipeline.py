from datetime import datetime, timedelta, timezone
import json
import sqlite3

import pytest

from twits_mcp.models import ChannelMessage
from twits_mcp.storage import MessageStorage
from twits_mcp.duplicate_filter_store import build, text_hash
from twits_mcp.duplicate_filter_incremental_v1 import migrate
from twits_mcp import message_filter_pipeline_v1 as feed
from twits_mcp import markettwits_filter_pipeline_v1 as mt
from twits_mcp.message_loader_v2 import load_messages
from twits_mcp.message_loader_query import query_messages

BASE=datetime(2026,1,1,tzinfo=timezone.utc)
NEWS='ОПЕК+ повысит добычу в сентябре и возьмет паузу до конца года — BBG'
PRICE='⬆️ #BTC > $64000'
REVIEW='#обзор Данные Glassnode по рынку криптовалют.'
AD='#реклама Приходите на наш новый финансовый курс.'
ENGLISH='Gold rises as investors seek safety after uncertainty grows across global markets today.'


def message(mid,text,minute=0,channel=mt.CHANNEL):
    return ChannelMessage(channel,mid,BASE+timedelta(minutes=minute),text,1,())


def export_fixture(db,path):
    expected={1:('keep',None,[]),2:('keep',None,[]),3:('skip','price_only',['price_only']),
              4:('skip','review_tag',['review_tag']),5:('skip','advertisement',['advertisement'])}
    with sqlite3.connect(db) as raw,sqlite3.connect(path) as out:
        out.execute('CREATE TABLE message_filter_results(message_id INTEGER,publication_time TEXT,source_text_sha256 TEXT,decision TEXT,skip_reason TEXT,all_skip_reasons TEXT)')
        for mid,at,text in raw.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=?',(mt.CHANNEL,)):
            decision,reason,reasons=expected[mid]
            out.execute('INSERT INTO message_filter_results VALUES (?,?,?,?,?,?)',(mid,at,text_hash(text),decision,reason,json.dumps(reasons)))


@pytest.fixture
def prepared(tmp_path,monkeypatch):
    # Keep historical v4 integration scenarios explicit after the review-tag reversal.
    legacy,_=mt.load_settings(mt.ROOT/'config/filter_markettwits.json')
    legacy['rules']['excluded_tags']['обзор']='review_tag'
    legacy['rules']['excluded_tags']['today']='today_tag'
    config=tmp_path/'legacy_filter.json'
    config.write_text(json.dumps(legacy,ensure_ascii=False),encoding='utf-8')
    monkeypatch.setattr(mt,'CONFIG',config)
    db=tmp_path/'raw.sqlite3';storage=MessageStorage(db)
    storage.upsert_messages([message(1,NEWS),message(2,NEWS,1),message(3,PRICE,2),message(4,REVIEW,3),message(5,AD,4),
        message(1,ENGLISH,channel=feed.digest.CHANNEL),message(2,ENGLISH,1,feed.digest.CHANNEL)])
    build(db,tmp_path/'old');migrate(db)
    feed.prepare(db,tmp_path/'feed');feed.install(db,tmp_path/'feed')
    export=tmp_path/'reviewed.sqlite3';export_fixture(db,export)
    out=tmp_path/'mt';mt.prepare(db,out,export)
    return db,storage,out


def install(prepared):
    db,storage,out=prepared
    result=mt.install(db,out)
    assert result['other_sources_exactly_preserved']
    return db,storage,out


def flags(db):
    with sqlite3.connect(db) as c:
        return c.execute('SELECT * FROM message_filters_current WHERE channel_id=? ORDER BY message_id',(mt.CHANNEL,)).fetchall()


def read(db):
    return load_messages(db,channel_id=mt.CHANNEL,source_name='markettwits',start='2025-01-01',end_exclusive='2027-01-01')


def test_install_disables_duplicates_and_preserves_feed(prepared):
    db,storage,out=prepared
    with sqlite3.connect(db) as c:c.execute('CREATE INDEX preserved_duplicate_lookup ON message_filters_current(channel_id,duplicate_of_message_id,input_datetime)')
    with mt.connect(db) as c:before=mt.others_identity(c)
    install(prepared)
    with mt.connect(db) as c:
        assert mt.others_identity(c)==before
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='preserved_duplicate_lookup'").fetchone()
        assert c.execute('SELECT count(*) FROM message_duplicates_current WHERE channel_id=?',(mt.CHANNEL,)).fetchone()[0]==0
        assert [tuple(r) for r in c.execute('SELECT message_id,duplicate_decision,skip_processing FROM message_filters_current WHERE channel_id=? ORDER BY message_id',(mt.CHANNEL,))]==[(1,'not_applied',0),(2,'not_applied',0),(3,'not_applied',1),(4,'not_applied',1),(5,'not_applied',1)]
    assert [r['source_id'] for r in read(db)['messages']]==['markettwits:1','markettwits:2']
    assert (out/'previous_markettwits_filters.sqlite3').exists()
    assert mt.install(db,out)['status']=='already_installed'
    assert feed.audit(db)['missing']==0


def test_mcp_query_metadata_counts_and_cursor(prepared):
    db,_,_=install(prepared)
    result=query_messages(db,channel_id=mt.CHANNEL,start='2026-01-01',end='2026-01-02',limit=1)
    assert result['total_matches']==2 and result['has_more']
    info=result['message_filter']
    assert info['counts']==dict(raw_matches=5,eligible_matches=2,digest_excluded=0,duplicate_excluded=0,content_excluded=3)
    assert info['deduplication_enabled'] is False and info['threshold_percent'] is None
    assert result['duplicate_counts']=={2:None}
    identity={k:info[k] for k in ('policy_hash','build_id','result_sha256')}|dict(limit=1)
    second=query_messages(db,channel_id=mt.CHANNEL,start='2026-01-01',end='2026-01-02',limit=1,before=(result['rows'][0]['message_datetime'],2),expected_filter=identity)
    assert second['rows'][0]['message_id']==1 and not second['has_more']
    mf=query_messages(db,channel_id=feed.digest.CHANNEL,start='2026-01-01',end='2026-01-02',limit=2)
    assert mf['total_matches']==1 and mf['message_filter']['threshold_percent']==80
    assert mf['duplicate_counts']=={1:1}


def test_incremental_append_fence_and_unchanged_history(prepared):
    db,storage,_=install(prepared);old=flags(db)
    storage.duplicate_download_fence(mt.CHANNEL,BASE,BASE+timedelta(days=1),'active')
    storage.upsert_messages([message(6,NEWS,20),message(7,PRICE,21)])
    assert storage.process_duplicate_pending(mt.CHANNEL)['status']=='download_incomplete'
    with pytest.raises(ValueError):read(db)
    storage.extend_coverage(mt.CHANNEL,BASE,BASE+timedelta(days=1))
    assert storage.process_duplicate_pending(mt.CHANNEL)['processed_total']==2
    assert flags(db)[:5]==old
    assert [r['source_id'] for r in read(db)['messages']]==['markettwits:1','markettwits:2','markettwits:6']


def test_incremental_edit_backfill_delete_without_rewriting_others(prepared):
    db,storage,_=install(prepared);old={r[1]:r for r in flags(db)}
    storage.upsert_messages([message(1,'#today Просто шутка'),message(8,NEWS,-60)])
    with sqlite3.connect(db) as c:c.execute('DELETE FROM messages WHERE channel_id=? AND message_id=2',(mt.CHANNEL,))
    with pytest.raises(ValueError):read(db)
    result=storage.process_duplicate_pending(mt.CHANNEL)
    assert result['processed_total']==3
    updated={r[1]:r for r in flags(db)}
    assert 2 not in updated and updated[1][-1]==1
    assert all(updated[i]==old[i] for i in [3,4,5])
    assert [r['source_id'] for r in read(db)['messages']]==['markettwits:8']
    with mt.connect(db) as c:
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(mt.CHANNEL,)).fetchone()
        assert (state['message_count'],state['kept_count'],state['skipped_count'])==(5,1,4)


def test_changed_settings_fails_closed_preserving_queue(prepared,tmp_path,monkeypatch):
    db,storage,_=install(prepared);old=flags(db)
    doc,_=mt.load_settings();doc['rules']['excluded_tags']['extra']='extra_tag'
    config=tmp_path/'changed.json';config.write_text(json.dumps(doc),encoding='utf-8')
    monkeypatch.setattr(mt,'CONFIG',config)
    storage.upsert_messages([message(6,NEWS,20)])
    assert storage.process_duplicate_pending(mt.CHANNEL)['status']=='processing_error'
    assert flags(db)==old
    with pytest.raises(ValueError,match='migration'):read(db)
    with sqlite3.connect(db) as c:assert c.execute('SELECT count(*) FROM duplicate_filter_pending WHERE channel_id=?',(mt.CHANNEL,)).fetchone()[0]==1


def test_staged_raw_change_and_tampered_flags_fail_closed(prepared):
    db,storage,out=prepared;old=flags(db)
    storage.upsert_messages([message(1,'Changed original text')])
    with pytest.raises(ValueError):mt.install(db,out)
    assert flags(db)==old


def test_atomic_rollback_preserves_all_sources(prepared,monkeypatch):
    db,_,out=prepared;old=flags(db);original=mt.others_identity;calls=[]
    def wrong_after(c):
        value=original(c);calls.append(1)
        if len(calls)>1:value['unexpected']='test failure'
        return value
    monkeypatch.setattr(mt,'others_identity',wrong_after)
    with pytest.raises(ValueError,match='another source'):mt.install(db,out)
    assert flags(db)==old
    with mt.connect(db) as c:assert not mt.installed(c)


def test_missing_flags_and_edited_flag_hash_are_not_keeps(prepared):
    db,_,_=install(prepared)
    with sqlite3.connect(db) as c:c.execute('UPDATE message_filters_current SET input_hash="wrong" WHERE channel_id=? AND message_id=1',(mt.CHANNEL,))
    with pytest.raises(ValueError,match='Stale'):read(db)
    with sqlite3.connect(db) as c:c.execute('DELETE FROM message_filters_current WHERE channel_id=? AND message_id=1',(mt.CHANNEL,))
    with pytest.raises(ValueError,match='missing'):read(db)


def test_strict_settings(tmp_path):
    doc,_=mt.load_settings();doc['rules']['deduplication_enabled']=True
    p=tmp_path/'bad.json';p.write_text(json.dumps(doc),encoding='utf-8')
    with pytest.raises(ValueError,match='disabled'):mt.load_settings(p)


def test_review_tag_reversal_migrates_history_and_new_downloads(prepared,tmp_path,monkeypatch):
    db,storage,_=install(prepared)
    active=mt.ROOT/'config/filter_markettwits.json'
    settings,_=mt.load_settings(active)
    assert 'обзор' not in settings['rules']['excluded_tags']
    assert 'today' not in settings['rules']['excluded_tags']
    monkeypatch.setattr(mt,'CONFIG',active)
    with pytest.raises(ValueError,match='migration required'):read(db)
    export=tmp_path/'revised.sqlite3'
    with sqlite3.connect(db) as raw,sqlite3.connect(export) as out:
        out.execute('CREATE TABLE message_filter_results(message_id INTEGER,publication_time TEXT,source_text_sha256 TEXT,decision TEXT,skip_reason TEXT,all_skip_reasons TEXT)')
        for mid,at,text in raw.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=?',(mt.CHANNEL,)):
            d=mt.classifier.classify(text,settings['rules'])
            out.execute('INSERT INTO message_filter_results VALUES (?,?,?,?,?,?)',(mid,at,text_hash(text),d['decision'],d['skip_reason'],json.dumps(d['all_skip_reasons'])))
    stage=tmp_path/'revised'
    mt.prepare(db,stage,export)
    assert mt.install(db,stage)['other_sources_exactly_preserved']
    assert [r['source_id'] for r in read(db)['messages']]==['markettwits:1','markettwits:2','markettwits:4']
    storage.upsert_messages([message(6,REVIEW,20),message(7,'#обзор '+AD,21),message(8,'#обзор '+PRICE,22),
        message(9,'#today '+NEWS,23),message(10,'#today '+AD,24)])
    assert storage.process_duplicate_pending(mt.CHANNEL)['processed_total']==5
    kept={r['source_id'] for r in read(db)['messages']}
    assert 'markettwits:6' in kept and not kept & {'markettwits:7','markettwits:8'}
    assert 'markettwits:9' in kept and 'markettwits:10' not in kept


def test_content_reader_does_not_invoke_optional_scorer(prepared,monkeypatch):
    db,_,_=install(prepared)
    def forbidden():raise AssertionError('Content-only read invoked fuzzy scorer')
    monkeypatch.setattr(feed.engine,'rapidfuzz_module',forbidden)
    assert len(read(db)['messages'])==2
    result=query_messages(db,channel_id=mt.CHANNEL,start='2026-01-01',end='2026-01-02')
    assert result['total_matches']==2 and result['duplicate_counts']=={1:None,2:None}


def test_marketfeed_download_hook_keeps_existing_dedup_policy(prepared):
    db,storage,_=install(prepared);old_mt=flags(db)
    storage.upsert_messages([message(3,ENGLISH,20,feed.digest.CHANNEL)])
    assert storage.process_duplicate_pending(feed.digest.CHANNEL)['processed_total']==1
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT duplicate_decision,duplicate_of_message_id FROM message_filters_current WHERE channel_id=? AND message_id=3',(feed.digest.CHANNEL,)).fetchone()==('skip',1)
    assert flags(db)==old_mt


def test_policy_migration_invalidates_old_cursor_identity(prepared):
    db,_,out=prepared
    old=query_messages(db,channel_id=mt.CHANNEL,start='2026-01-01',end='2026-01-02',limit=1)
    identity={k:old['message_filter'][k] for k in ('policy_hash','build_id','result_sha256')}|dict(limit=1)
    mt.install(db,out)
    with pytest.raises(ValueError,match='restart pagination'):
        query_messages(db,channel_id=mt.CHANNEL,start='2026-01-01',end='2026-01-02',limit=1,expected_filter=identity)


async def test_mcp_service_download_search_and_pagination(prepared):
    from dataclasses import replace
    from twits_mcp.config import load_settings
    from twits_mcp.mapping import InstrumentMapping
    from twits_mcp.service import TwitsService
    from twits_mcp.sync import HistorySynchronizer
    db,storage,out=install(prepared);old=flags(db)
    settings=replace(load_settings(mt.ROOT/'config.yaml').for_channel('markettwits'),database_path=db,audit_path=out.parent/'audit.csv')
    class Provider:
        async def iter_range(self,start,end):
            for row in [message(6,NEWS,20),message(7,PRICE,21)]:
                if start<=row.message_datetime<=end:yield row
    service=TwitsService(settings,storage,HistorySynchronizer(settings,Provider(),storage),InstrumentMapping(settings.mapping_path))
    first=await service.get_messages('markettwits',BASE.isoformat(),(BASE+timedelta(hours=4)).isoformat(),limit=1,filtered=True)
    assert first['total_matches']==3 and first['messages'][0]['id']==f'{mt.CHANNEL}:6'
    assert first['messages'][0]['duplicate_count'] is None
    assert first['sync']['duplicate_filter']['processed_total']==2
    assert flags(db)[:5]==old
    second=await service.get_messages('markettwits',limit=1,cursor=first['next_cursor'],filtered=True)
    assert second['messages'][0]['id']==f'{mt.CHANNEL}:2'
    third=await service.get_messages('markettwits',limit=1,cursor=second['next_cursor'],filtered=True)
    assert third['messages'][0]['id']==f'{mt.CHANNEL}:1' and not third['has_more']
    searched=await service.search_messages('markettwits','ОПЕК',BASE.isoformat(),(BASE+timedelta(hours=4)).isoformat(),limit=2,filtered=True)
    assert searched['total_matches']==3 and all(m['duplicate_count'] is None for m in searched['messages'])
    excluded=await service.search_messages('markettwits','#BTC',BASE.isoformat(),(BASE+timedelta(hours=4)).isoformat(),filtered=True)
    assert excluded['total_matches']==0 and excluded['message_filter']['counts']['content_excluded']==2
    raw=await service.get_messages('markettwits',BASE.isoformat(),(BASE+timedelta(hours=4)).isoformat())
    assert raw['total_matches']==7 and all('duplicate_count' not in m for m in raw['messages'])
