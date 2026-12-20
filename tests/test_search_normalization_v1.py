from datetime import timedelta
import json
import sqlite3

import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, msg, CHANNEL, BASE, HEADLINE
from tests.test_mcp_filtered_messages import feed, START, END
from tests.test_markettwits_content_pipeline import prepared, install as install_mt
from twits_mcp import message_search_store_v1 as store
from twits_mcp.search_normalization import normalize_text, manifest, sha


def test_languages_inflections_and_evidence_protection():
    from twits_mcp.search_normalization_v1 import normalize_text, manifest
    assert normalize_text("Санкции повысили ставки, цены выросли. Не снижали НДС.") == "санкция повысить ставка, цена вырасти. Не снижать НДС."
    assert normalize_text("SANCTIONS RAISED RATES; raising rates") == "sanction raise rate; raise rate"
    text = "US FED BTCUSD IMOEX $AAPL #Stocks @user 10.5% -3,2% 2026-12-04 https://t.me/News/123\nnot no never without не ни нет без"
    assert normalize_text(text) == text
    assert normalize_text("квазиблаблабла fooXYZunknown") == "квазиблаблабла fooXYZunknown"
    assert normalize_text("sanctions") == normalize_text("sanction")
    assert normalize_text("ставками") == normalize_text("ставка")
    assert manifest()["normalizer_id"].startswith("ru-en-search-normalization-v1:")


def rows(db, channel=CHANNEL):
    with store.connect(db, True) as c:
        return c.execute("SELECT * FROM messages WHERE channel_id=? ORDER BY message_id", (channel,)).fetchall()


def test_backfill_is_eligible_only_idempotent_and_preserves_originals(baseline):
    db, storage, _ = upgrade(baseline)
    with sqlite3.connect(db) as c:
        original = c.execute("SELECT * FROM messages ORDER BY channel_id,message_id").fetchall()
        flags = c.execute("SELECT * FROM message_filters_current ORDER BY channel_id,message_id").fetchall()
    first = store.backfill(db, CHANNEL, "marketfeed")
    assert first["processed"] == first["eligible"] == 1
    assert store.backfill(db, CHANNEL, "marketfeed")["processed"] == 0
    record = store.read_records(db, CHANNEL, [rows(db)[1]])[2]
    assert record["source_text_sha256"] == sha(HEADLINE)
    assert record["normalized_text"] != HEADLINE
    with pytest.raises(ValueError, match="eligible"):
        store.read_records(db, CHANNEL, [rows(db)[0]])
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT * FROM messages ORDER BY channel_id,message_id").fetchall() == original
        assert c.execute("SELECT * FROM message_filters_current ORDER BY channel_id,message_id").fetchall() == flags


def test_queue_edits_inserts_views_and_missing_coverage(baseline):
    db, storage, _ = upgrade(baseline)
    store.backfill(db, CHANNEL, "marketfeed")
    storage.upsert_messages([msg(4, "Sanctions raised rates and reduced imports across global markets today.", 180)])
    with pytest.raises(ValueError, match="pending"):
        store.drain(db, CHANNEL, "marketfeed")
    storage.process_duplicate_pending(CHANNEL)
    assert store.drain(db, CHANNEL, "marketfeed")["processed"] == 1
    newest = rows(db)[-1]
    assert "sanction raised rates" in store.read_records(db, CHANNEL, [newest])[4]["normalized_text"]
    with sqlite3.connect(db) as c:
        c.execute("UPDATE messages SET views_count=99 WHERE channel_id=? AND message_id=4", (CHANNEL,))
        assert c.execute("SELECT COUNT(*) FROM message_search_pending").fetchone()[0] == 0
        c.execute("UPDATE messages SET message='Edited original' WHERE channel_id=? AND message_id=4", (CHANNEL,))
    with pytest.raises(ValueError):
        store.read_records(db, CHANNEL, [newest])
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT COUNT(*) FROM message_search_text WHERE message_id=4").fetchone()[0] == 1


def test_markettwits_uses_its_content_only_loader(prepared):
    db, _, _ = install_mt(prepared)
    report = store.backfill(db, -1001203560567, "markettwits")
    assert report["eligible"] == report["processed"] == 2
    values = store.read_records(db, -1001203560567, rows(db, -1001203560567)[:2])
    assert "повысить" in values[1]["normalized_text"]
    assert values[1]["normalized_text"] == values[2]["normalized_text"]
    with pytest.raises(ValueError, match="eligible"):
        store.read_records(db, -1001203560567, rows(db, -1001203560567)[2:3])


async def test_mcp_fields_pagination_literal_search_and_defaults(feed, monkeypatch):
    service, storage, _ = feed
    raw = await service.get_messages("marketfeed", START, END, filtered=True)
    assert all("normalized_text" not in m for m in raw["messages"])
    store.backfill(storage.database_path, CHANNEL, "marketfeed")
    first = await service.get_messages("marketfeed", START, END, limit=1, filtered=True, normalized=True)
    assert first["normalizer_id"] == manifest()["normalizer_id"]
    message = first["messages"][0]
    assert message["raw_text"] == HEADLINE
    assert message["normalized_text"] == normalize_text(HEADLINE)
    assert message["source_text_sha256"] == sha(HEADLINE)
    page = await service.get_messages("marketfeed", limit=1, filtered=True, normalized=True, cursor=first["next_cursor"])
    assert page["count"] == 1 and not page["has_more"]
    with pytest.raises(ValueError, match="cursor"):
        await service.get_messages("marketfeed", limit=1, filtered=True, cursor=first["next_cursor"])
    with pytest.raises(ValueError, match="requires filtered"):
        await service.get_messages("marketfeed", START, END, normalized=True)
    # Output selection does not silently change existing substring search.
    result = await service.search_messages("marketfeed", "climbs", START, END, filtered=True, normalized=True)
    assert result["count"] == 2
    assert service.get_message_by_id("marketfeed", 2, normalized=True)["message"]["normalized_text"] == normalize_text(HEADLINE)
    from twits_mcp import server
    monkeypatch.setattr(server, "service", service)
    tools = {t.name: t for t in await server.mcp.list_tools()}
    for name in ("get_messages", "search_messages", "get_message_by_id"):
        assert tools[name].inputSchema["properties"]["normalized"]["default"] is False
    response = await server.mcp.call_tool("get_messages", dict(channel="marketfeed", start=START, end=END, filtered=True, normalized=True))
    data = response[1] if isinstance(response, tuple) else json.loads(response[0].text)
    assert data["messages"][0]["normalized_text"] == normalize_text(HEADLINE)


async def test_missing_corrupt_and_version_changed_fail_without_lazy_writes(feed, monkeypatch):
    service, storage, _ = feed
    await service.get_messages("marketfeed", START, END, filtered=True)
    with pytest.raises(ValueError, match="not installed"):
        await service.get_messages("marketfeed", START, END, filtered=True, normalized=True)
    store.backfill(storage.database_path, CHANNEL, "marketfeed")
    first = await service.get_messages("marketfeed", START, END, limit=1, filtered=True, normalized=True)
    with sqlite3.connect(storage.database_path) as c:
        c.execute("DELETE FROM message_search_text WHERE channel_id=? AND message_id=5", (CHANNEL,))
    with pytest.raises(ValueError, match="missing or stale"):
        await service.get_messages("marketfeed", START, END, filtered=True, normalized=True)
    store.backfill(storage.database_path, CHANNEL, "marketfeed")
    with sqlite3.connect(storage.database_path) as c:
        c.execute("UPDATE message_search_text SET normalized_text='corrupted'")
    with pytest.raises(ValueError, match="integrity"):
        await service.get_messages("marketfeed", START, END, filtered=True, normalized=True)
    from twits_mcp import search_normalization as normalizer
    old = normalizer.manifest()
    monkeypatch.setattr(normalizer, "manifest", lambda *args, **kwargs: {**old, "normalizer_id": "new-version"})
    with pytest.raises(ValueError, match="cursor"):
        await service.get_messages("marketfeed", limit=1, filtered=True, normalized=True, cursor=first["next_cursor"])


async def test_completed_download_automatically_drains_and_cached_reads_do_not(feed, monkeypatch):
    service, storage, _ = feed
    store.backfill(storage.database_path, CHANNEL, 'marketfeed')
    result = await service.get_messages('marketfeed', START, END, filtered=True, normalized=True)
    assert result['sync']['normalization']['status'] == 'idle'
    assert result['count'] == 2
    def forbidden(*args, **kwargs):
        raise AssertionError('Cached reads must not run normalization')
    monkeypatch.setattr(store, 'drain', forbidden)
    assert (await service.get_messages('marketfeed', START, END, filtered=True, normalized=True))['count'] == 2


def test_newly_eligible_queue_delete_and_distinct_source_identity(prepared):
    db, storage, _ = install_mt(prepared)
    mt = -1001203560567
    store.backfill(db, mt, 'markettwits')
    store.backfill(db, CHANNEL, 'marketfeed')
    # Same numeric ID is independently bound to its channel and original hash.
    ru = store.read_records(db, mt, rows(db, mt)[:1])[1]
    en = store.read_records(db, CHANNEL, rows(db, CHANNEL)[:1])[1]
    assert ru['source_text_sha256'] != en['source_text_sha256']
    # MT text edits can be reconciled incrementally by its existing producer.
    storage.upsert_messages([msg(3, 'Цены акций выросли после решения по ставке.', 2, mt)])
    storage.process_duplicate_pending(mt)
    assert store.drain(db, mt, 'markettwits')['processed'] == 1
    value = store.read_records(db, mt, rows(db, mt)[2:3])[3]
    assert 'акция вырасти' in value['normalized_text']
    with sqlite3.connect(db) as c:
        c.execute('DELETE FROM messages WHERE channel_id=? AND message_id=3', (mt,))
    storage.process_duplicate_pending(mt)
    store.drain(db, mt, 'markettwits')
    with sqlite3.connect(db) as c:
        assert c.execute('SELECT COUNT(*) FROM message_search_pending WHERE channel_id=?', (mt,)).fetchone()[0] == 0
        assert c.execute('SELECT COUNT(*) FROM message_search_text WHERE channel_id=? AND message_id=3', (mt,)).fetchone()[0] == 1


def test_exact_normalized_lookup_rejects_mismatched_flag_build(baseline):
    db, _, _ = upgrade(baseline)
    store.backfill(db, CHANNEL, 'marketfeed')
    with sqlite3.connect(db) as c:
        c.execute("UPDATE message_filters_current SET build_id='unaccepted-build' WHERE channel_id=? AND message_id=2", (CHANNEL,))
    with pytest.raises(ValueError, match='current eligibility'):
        store.read_records(db, CHANNEL, [rows(db)[1]])


def test_backfill_waits_only_for_transient_readiness_and_preserves_policy_errors(monkeypatch):
    calls = []
    sleeps = []
    monkeypatch.setattr(store.time, 'sleep', sleeps.append)
    def transient():
        calls.append(True)
        if len(calls) == 1:
            raise ValueError('Source download incomplete')
        return 'ready'
    assert store.after_readiness(transient) == 'ready'
    assert sleeps == [2]
    def policy_error():
        raise ValueError('Filter settings changed; reconciliation required')
    with pytest.raises(ValueError, match='settings changed'):
        store.after_readiness(policy_error)
    assert sleeps == [2]
