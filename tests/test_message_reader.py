from datetime import timedelta
import json
import sqlite3

import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, msg, CHANNEL, BASE, HEADLINE
from tests.test_mcp_filtered_messages import feed, START, END
from tests.test_markettwits_content_pipeline import prepared, install as install_mt
from twits_mcp import message_reader as reader, message_matching_v1 as matcher
from twits_mcp import message_search_store_v1 as store, message_search_index_v1 as index
from twits_mcp.search_normalization import normalize_text


def ready(baseline):
    db, storage, output = upgrade(baseline)
    store.backfill(db, CHANNEL, 'marketfeed')
    return db, storage, output


def test_shared_reader_uses_eligibility_and_stored_text_without_computation(baseline, monkeypatch):
    db, _, _ = ready(baseline)
    import twits_mcp.search_normalization as normalizer
    monkeypatch.setattr(normalizer, 'normalize_text', lambda *a: pytest.fail('Reader must not lemmatize'))
    scope = dict(channel_id=CHANNEL, source_name='marketfeed', start='2026-01-01', end_exclusive='2026-01-02')
    data = reader.load(db, **scope)
    assert len(data['messages']) == 1 and len(data['excluded']) == 2
    record = data['messages'][0]
    assert record['text'] == HEADLINE and record['normalized_text'] != HEADLINE
    assert data['provenance']['normalization']['count'] == 1
    assert data['provenance']['reader_version'] == reader.VERSION
    assert 'normalized_text' not in reader.load(db, normalized=False, **scope)['messages'][0]
    selected = reader.load(db, selected=[dict(message_id=2, text=HEADLINE)], **scope)
    assert selected['messages'][0]['message_id'] == 2
    with pytest.raises(ValueError, match='identity mismatch'):
        reader.load(db, normalizer_id='different-version', **scope)


def test_bulk_reader_checks_all_records_and_retains_source_identity(prepared):
    db, _, _ = install_mt(prepared)
    source = -1001203560567
    store.backfill(db, source, 'markettwits')
    scope = dict(channel_id=source, source_name='markettwits', start='2026-01-01', end_exclusive='2026-01-02')
    data = reader.load(db, **scope)
    assert len(data['messages']) == 2 and len(data['excluded']) == 3
    assert data['messages'][0]['normalized_text'] == data['messages'][1]['normalized_text']
    with sqlite3.connect(db) as c:
        c.execute('DELETE FROM message_search_text WHERE channel_id=? AND message_id=1', (source,))
    with pytest.raises(ValueError, match='missing or stale'):
        reader.load(db, **scope)


def test_literal_rules_keep_boolean_exclusions_and_frozen_execution(monkeypatch):
    topics = [dict(id='rates', keyword_rules=[dict(include=[['raised rates','raising rates','повышать ставки'],['bank','банк']],
        exclude=[[['not','не']]], unless=[[['confirmed','подтверждено']]])])]
    rules = matcher.compile_rules(topics)
    records = [dict(normalized_text=normalize_text(text), normalizer_id=rules['normalizer_id'])
        for text in ['Bank raised rates', 'Банк повышал ставки', 'Bank not raising rates',
                     'Bank not raising rates; confirmed', 'Banker raised rates', 'Bank raised\nrates']]
    import twits_mcp.search_normalization as normalizer
    monkeypatch.setattr(normalizer, 'normalize_text', lambda *a: pytest.fail('Frozen matching must not lemmatize'))
    assert [matcher.hits(r,rules) for r in records] == [['rates'],['rates'],[],['rates'],[],[]]
    with pytest.raises(ValueError,match='identity mismatch'):
        matcher.hits({**records[0], 'normalizer_id':'another-version'},rules)
    assert json.loads(json.dumps(rules)) == rules


def test_common_retrieval_returns_originals_and_auditable_selection(baseline):
    db, _, _ = ready(baseline)
    data = matcher.retrieve_messages(db, channel_id=CHANNEL, source_name='marketfeed',
        start='2026-01-01', end_exclusive='2026-01-02', topics=[dict(id='safe',keyword_rules=[[['investor seek safety']]])])
    assert len(data['messages']) == len(data['all_eligible_messages']) == 1
    assert data['messages'][0]['text'] == HEADLINE
    assert data['retrieval']['decisions'] == [dict(source_id='marketfeed:2',topic_ids=['safe'])]


async def test_mcp_normalized_search_same_representation_with_and_without_fts(feed, monkeypatch):
    service, storage, _ = feed
    await service.get_messages('marketfeed', START, END, filtered=True)
    store.backfill(storage.database_path, CHANNEL, 'marketfeed')
    base = dict(channel='marketfeed', query='investor seek safety', start=START,end=END,filtered=True,normalized=True)
    assert (await service.search_messages(**base))['count'] == 0
    scan = await service.search_messages(**base,search_mode='normalized',limit=1)
    assert scan['total_matches'] == 2 and scan['count'] == 1
    assert not scan['message_filter']['fts_used']
    assert scan['messages'][0]['raw_text'] == HEADLINE
    assert index.build(storage.database_path)['documents'] == 2
    indexed = await service.search_messages(**base,search_mode='normalized',limit=1)
    assert indexed['message_filter']['fts_used'] and indexed['messages'] == scan['messages']
    page = await service.search_messages('marketfeed',base['query'],filtered=True,normalized=True,
        search_mode='normalized',limit=1,cursor=indexed['next_cursor'])
    assert page['count'] == 1 and not page['has_more']
    with pytest.raises(ValueError,match='cursor'):
        await service.search_messages('marketfeed',base['query'],filtered=True,normalized=True,limit=1,cursor=indexed['next_cursor'])
    with pytest.raises(ValueError,match='requires filtered'):
        await service.search_messages('marketfeed','rates',START,END,search_mode='normalized')
    no_output = await service.search_messages('marketfeed',base['query'],START,END,filtered=True,search_mode='normalized')
    assert no_output['count'] == 2 and 'normalized_text' not in no_output['messages'][0]
    from twits_mcp import server
    monkeypatch.setattr(server,'service',service)
    tool = next(t for t in await server.mcp.list_tools() if t.name=='search_messages')
    assert tool.inputSchema['properties']['search_mode']['default'] == 'original'
    response = await server.mcp.call_tool('search_messages',{**base,'search_mode':'normalized'})
    value = response[1] if isinstance(response,tuple) else json.loads(response[0].text)
    assert value['count'] == 2


def test_fts_incremental_updates_and_signs_do_not_change_exact_matching(prepared):
    db, storage, _ = install_mt(prepared)
    channel = -1001203560567
    store.backfill(db,channel,'markettwits')
    index.build(db)
    storage.upsert_messages([msg(6,'Банк повышал ставки; прибыль снизилась на -3,2%.',180,channel)])
    storage.process_duplicate_pending(channel)
    store.drain(db,channel,'markettwits')
    scope = dict(channel_id=channel,source_name='markettwits',start=BASE.isoformat(),end=(BASE+timedelta(days=1)).isoformat(),search_mode='normalized')
    result=reader.query_messages(db,query='повышать ставки',normalized=True,**scope)
    assert result['total_matches'] == 1 and result['rows'][0]['message_id'] == 6
    assert reader.query_messages(db,query='-3,2%',**scope)['total_matches'] == 1
    assert reader.query_messages(db,query='+3,2%',**scope)['total_matches'] == 0
    assert reader.query_messages(db,query='%',**scope)['total_matches'] == 1
    with sqlite3.connect(db) as c:
        c.execute('DELETE FROM message_search_text WHERE channel_id=? AND message_id=1',(channel,))
    with pytest.raises(ValueError,match='missing or stale'):
        reader.query_messages(db,query='повышать ставки',limit=1,**scope)


def test_partial_or_damaged_index_cannot_hide_matches(baseline):
    db, _, _ = ready(baseline)
    index.build(db)
    scope = dict(channel_id=CHANNEL,source_name='marketfeed',start='2026-01-01',end='2026-01-02',
                 search_mode='normalized',query='investor seek safety')
    with sqlite3.connect(db) as c:
        c.execute("UPDATE message_search_fts_state SET status='building'")
    scanned = reader.query_messages(db,**scope)
    assert scanned['total_matches'] == 1 and not scanned['message_filter']['fts_used']
    with sqlite3.connect(db) as c:
        c.execute("UPDATE message_search_fts_state SET status='ready'")
        c.execute("INSERT INTO message_search_fts(message_search_fts) VALUES('delete-all')")
    with pytest.raises(ValueError,match='index coverage mismatch'):
        reader.query_messages(db,**scope)
    index.build(db,rebuild=True)
    assert reader.query_messages(db,**scope)['total_matches'] == 1


def test_fts_drives_candidate_join_without_optimizer_statistics(baseline):
    db, _, _ = ready(baseline)
    index.build(db)
    with sqlite3.connect(db) as c:
        c.execute('DELETE FROM sqlite_stat1')
        c.execute('ANALYZE sqlite_schema')
        plan = c.execute('EXPLAIN QUERY PLAN '+index.MATCH_SQL,
                         ('"investor"',CHANNEL,reader.normalizer_identity())).fetchall()
    assert 'message_search_fts' in plan[0][3] and 'VIRTUAL TABLE' in plan[0][3]
    assert 'message_filters' not in plan[0][3]
    assert index.candidates(db,CHANNEL,reader.normalizer_identity(),'investor') == {2}


def test_source_change_between_loader_and_attachment_fails_closed(baseline, monkeypatch):
    db, _, _ = ready(baseline)
    original = reader.eligibility.load_messages
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        with sqlite3.connect(db) as c:
            c.execute("UPDATE message_duplicate_filter_state SET computed_at_utc='changed' WHERE channel_id=?",(CHANNEL,))
        return result
    monkeypatch.setattr(reader.eligibility,'load_messages',changed)
    with pytest.raises(ValueError,match='eligibility changed during shared reading'):
        reader.load(db,channel_id=CHANNEL,source_name='marketfeed',start='2026-01-01',end_exclusive='2026-01-02')
