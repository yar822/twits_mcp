from datetime import datetime, timedelta, timezone
import json
import sqlite3
from types import SimpleNamespace

import pytest

from twits_mcp.duplicate_filter_store import build
from twits_mcp.duplicate_filter_incremental_v1 import (
    migrate, drain, process_batch, download_fence, audit, connect, require_ready,
)
from twits_mcp.overlap_dedup_v13 import filter_sources
from twits_mcp.storage import MessageStorage
from twits_mcp.models import ChannelMessage
from twits_mcp.sync import HistorySynchronizer

TEXT='Company reports strong demand growth across all regions after recent expansion'
BASE=datetime(2026,1,1,tzinfo=timezone.utc)


def msg(mid,minutes=0,text=TEXT):
    return ChannelMessage(1,mid,BASE+timedelta(minutes=minutes),text,1,())


@pytest.fixture
def prepared(tmp_path):
    db=tmp_path/'raw.db';storage=MessageStorage(db)
    storage.upsert_messages([msg(1)])
    build(db,tmp_path/'baseline');migrate(db)
    return db,storage


def flags(db):
    with sqlite3.connect(db) as c:
        return c.execute('SELECT * FROM message_duplicates_current ORDER BY channel_id,message_id').fetchall()


def test_append_preserves_history_boundary_and_no_chaining(prepared):
    db,s=prepared;old=flags(db)
    s.upsert_messages([msg(3,121),msg(2,120)])
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(2,)
        assert c.execute('SELECT status FROM message_duplicate_filter_state').fetchone()==('current',)
        assert c.execute('SELECT count(*) FROM message_duplicates_ready').fetchone()==(1,)
    assert drain(db,1)['processed_total']==2
    assert flags(db)[0]==old[0]
    assert [(r[1],r[4],r[6]) for r in flags(db)]==[(1,'keep',None),(2,'skip',1),(3,'keep',None)]
    assert drain(db,1)['processed_total']==0
    assert audit(db)['missing_flags']==0


def test_batch_results_equal_full_replay(prepared):
    db,s=prepared
    messages=[msg(i,i*6,text=TEXT if i%3 else 'Central bank announces a new monetary policy framework today') for i in range(2,70)]
    for begin in range(0,len(messages),7):
        s.upsert_messages(list(reversed(messages[begin:begin+7])))
        assert drain(db,1)['status']=='idle'
    rows=[{'source_id':f'1:{m.message_id}','publication_time':m.message_datetime.isoformat(), 'text':m.text} for m in [msg(1)]+messages]
    kept,skipped,_=filter_sources(rows,scorer='rapidfuzz')
    expected={int(r['source_id'].split(':')[1]):('keep',None) for r in kept}
    expected.update({int(r['source_id'].split(':')[1]):('skip',int(r['duplicate_of'].split(':')[1])) for r in skipped})
    assert {r[1]:(r[4],r[6]) for r in flags(db)}==expected


@pytest.mark.parametrize('mutation',[
    "UPDATE messages SET message='edited' WHERE message_id=1",
    "DELETE FROM messages WHERE message_id=1",
    "INSERT INTO messages VALUES(1,99,'2025-12-31T23:59:00Z','old backfill',0,'[]','[]')",
])
def test_historical_changes_hold_without_rewriting_flags(prepared,mutation):
    db,s=prepared;old=flags(db)
    with sqlite3.connect(db) as c:c.execute(mutation)
    assert drain(db,1)['status']=='reconciliation_required'
    assert flags(db)==old
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT count(*) FROM duplicate_filter_pending WHERE kind='reconcile'").fetchone()==(1,)
        assert c.execute('SELECT count(*) FROM message_duplicates_ready').fetchone()==(0,)


def test_failed_transaction_retains_queue_and_checkpoint(prepared):
    db,s=prepared;old=flags(db);s.upsert_messages([msg(2,1)])
    with sqlite3.connect(db) as c:
        c.execute("CREATE TRIGGER simulate_crash BEFORE DELETE ON duplicate_filter_pending BEGIN SELECT RAISE(ABORT,'simulated crash'); END")
    result=drain(db,1)
    assert result['status']=='processing_error' and flags(db)==old
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(1,)
        assert c.execute('SELECT batch_count FROM duplicate_filter_runtime').fetchone()==(0,)
        c.execute('DROP TRIGGER simulate_crash')
    assert drain(db,1)['processed_total']==1


def test_fence_defers_reverse_download_and_survives_reopen(prepared):
    db,s=prepared;start='2026-01-01T00:01:00Z';end='2026-01-01T01:00:00Z'
    download_fence(db,1,start,end,'active')
    s.upsert_messages([msg(3,60)])
    assert drain(db,1)['status']=='download_incomplete'
    download_fence(db,1,start,end,'interrupted')
    s=MessageStorage(db);s.upsert_messages([msg(2,1)])
    assert drain(db,1)['status']=='download_incomplete'
    download_fence(db,1,start,end,'finished')
    assert drain(db,1)['processed_total']==2


def test_views_only_idempotent_upserts_and_audit_repair(prepared):
    db,s=prepared;s.upsert_messages([msg(1)])
    with sqlite3.connect(db) as c:
        c.execute('UPDATE messages SET views_count=10')
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(0,)
    s.upsert_messages([msg(2,1)])
    with sqlite3.connect(db) as c:c.execute('DELETE FROM duplicate_filter_pending')
    assert audit(db,True)['missing_flags']==1
    assert drain(db,1)['processed_total']==1
    assert audit(db)['missing_flags']==0


def test_wrong_engine_hash_blocks_processing(prepared):
    db,s=prepared;s.upsert_messages([msg(2,1)])
    with sqlite3.connect(db) as c:c.execute("UPDATE message_duplicate_filter_state SET policy_hash='invalid'")
    assert drain(db,1)['status']=='processing_error'
    assert len(flags(db))==1


def test_readiness_missing_rows_and_legacy_rebuild_blocked(prepared,tmp_path):
    db,s=prepared
    with connect(db) as c:
        c.execute('BEGIN');assert require_ready(c,1)['policy_hash']
    s.upsert_messages([msg(2,1)])
    with connect(db) as c:
        c.execute('BEGIN')
        with pytest.raises(ValueError,match='Unprocessed'):require_ready(c,1)
        assert require_ready(c,1,end='2026-01-01T00:00:00Z')
    with pytest.raises(ValueError,match='legacy full replacement is blocked'):
        build(db,tmp_path/'obsolete_rebuild')


def test_concurrent_drains_serialize_and_migration_idempotent(prepared):
    from concurrent.futures import ThreadPoolExecutor
    db,s=prepared;s.upsert_messages([msg(2,1)])
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:drain(db,1),range(2)))
    assert sum(r['processed_total'] for r in results)==1
    old=flags(db);assert migrate(db)['status']=='already_enabled';assert flags(db)==old


async def test_download_hook_orders_across_multiple_committed_batches(prepared,tmp_path):
    db,s=prepared
    class Provider:
        async def iter_range(self,start,end):
            for i in range(503,1,-1):yield msg(i,i)
    settings=SimpleNamespace(audit_path=tmp_path/'audit.csv',channel_id=1,history_start='2026-01-01T00:00:00Z',matching='hashtags')
    sync=HistorySynchronizer(settings,Provider(),s)
    result=await sync.ensure_range(BASE+timedelta(minutes=1),BASE+timedelta(minutes=504))
    assert result['duplicate_filter']['processed_total']==502
    assert audit(db)['missing_flags']==0
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT count(*) FROM duplicate_filter_downloads').fetchone()==(0,)
        assert c.execute('SELECT count(*) FROM duplicate_filter_pending').fetchone()==(0,)


async def test_interrupted_download_waits_for_full_coverage_before_recovery(prepared,tmp_path):
    import asyncio
    db,s=prepared
    class Provider:
        fail=True
        async def iter_range(self,start,end):
            yield msg(3,3)
            if self.fail:raise asyncio.CancelledError()
            yield msg(2,2)
    provider=Provider()
    settings=SimpleNamespace(audit_path=tmp_path/'audit.csv',channel_id=1,history_start='2026-01-01T00:00:00Z',matching='hashtags')
    sync=HistorySynchronizer(settings,provider,s)
    with pytest.raises(asyncio.CancelledError):
        await sync.ensure_range(BASE+timedelta(minutes=1),BASE+timedelta(minutes=4))
    assert drain(db,1)['status']=='download_incomplete'
    provider.fail=False
    result=await sync.ensure_range(BASE+timedelta(minutes=1),BASE+timedelta(minutes=4))
    assert result['duplicate_filter']['processed_total']==2
    assert audit(db)['missing_flags']==0
