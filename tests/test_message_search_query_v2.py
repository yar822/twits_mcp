from datetime import timedelta
import sqlite3

import pytest

from tests.test_markettwits_content_pipeline import prepared, install as install_mt
from tests.test_message_filter_pipeline import BASE, msg
from twits_mcp import message_reader as reader, message_matching_v1 as matcher
from twits_mcp import message_search_index_v1 as index, message_search_store_v1 as store

CHANNEL = -1001203560567
SCOPE = dict(channel_id=CHANNEL,source_name='markettwits',start=BASE.isoformat(),
             end=(BASE+timedelta(days=1)).isoformat(),search_mode='normalized',normalized=True)


def populated(prepared):
    db, storage, _ = install_mt(prepared)
    storage.upsert_messages([
        msg(6,'Центральный банк повышал ставки; прибыль снизилась на -3,2%.',180,CHANNEL),
        msg(7,'Центральный банк понизил ставки; прибыль выросла на +3,2%.',181,CHANNEL),
        msg(8,'Центральный банк повышал\nставки после заседания.',182,CHANNEL),
        *[msg(i,'Компания опубликовала квартальные результаты работы подразделения '+str(i)+'.',180+i,CHANNEL) for i in range(10,60)],
    ])
    storage.process_duplicate_pending(CHANNEL)
    store.backfill(db,CHANNEL,'markettwits')
    index.build(db)
    return db, storage


def test_index_first_does_not_invoke_corpus_loader_or_materialize_nonmatches(prepared,monkeypatch):
    db, _ = populated(prepared)
    def forbidden(*args,**kwargs):
        pytest.fail('Search must not load/attach whole-window message records')
    monkeypatch.setattr(reader,'load_messages',forbidden)
    monkeypatch.setattr(reader,'read_normalized',forbidden)
    result=reader.query_messages(db,query='повышать ставки',limit=1,**SCOPE)
    assert result['total_matches']==1 and result['rows'][0]['message_id']==6
    assert result['_diagnostics']['eligible_window']>50
    assert result['_diagnostics']['normalized_candidates']==2  # newline is an FTS-only hit
    assert result['_diagnostics']['original_records_loaded']==1
    assert 'повышать' in result['normalized_records'][6]['normalized_text']


@pytest.mark.parametrize('query',['ставка','повышать ставки','-3,2%','+3,2%','%','нетсовпадений',''])
def test_index_and_scan_match_reference_and_pages(prepared,monkeypatch,query):
    db, _ = populated(prepared)
    loaded=reader.load(db,channel_id=CHANNEL,source_name='markettwits',start=BASE.isoformat(),
                       end_exclusive=(BASE+timedelta(days=1,microseconds=1)).isoformat())
    rules=matcher.compile_rules([dict(id='q',keyword_rules=[[[query]]])]) if query else None
    expected=[r for r in loaded['messages'] if rules is None or matcher.hits(r,rules)]
    expected.sort(key=lambda r:(reader.eligibility._instant(r['publication_time']),int(r['source_id'].rsplit(':',1)[-1])),reverse=True)
    expected_ids=[int(r['source_id'].rsplit(':',1)[-1]) for r in expected]
    indexed=reader.query_messages(db,query=query,limit=2,**SCOPE)
    monkeypatch.setattr(index,'candidates',lambda *args:None)
    scanned=reader.query_messages(db,query=query,limit=2,**SCOPE)
    assert indexed['total_matches']==scanned['total_matches']==len(expected_ids)
    assert [r['message_id'] for r in indexed['rows']]==[r['message_id'] for r in scanned['rows']]==expected_ids[:2]
    assert indexed['message_filter']['result_sha256']==scanned['message_filter']['result_sha256']
    if indexed['has_more']:
        binding={k:indexed['message_filter'][k] for k in ('policy_hash','build_id','result_sha256')}|{'limit':2}
        last=indexed['rows'][-1]
        page=reader.query_messages(db,query=query,limit=2,before=(last['message_datetime'],last['message_id']),expected_filter=binding,**SCOPE)
        assert [r['message_id'] for r in page['rows']]==expected_ids[2:4]


def test_nonmatching_off_page_corruption_still_blocks_counts(prepared):
    db, _ = populated(prepared)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE message_search_text SET normalized_text='corrupted off-page text' WHERE channel_id=? AND message_id=59",(CHANNEL,))
    with pytest.raises(ValueError,match='integrity mismatch'):
        reader.query_messages(db,query='повышать ставки',limit=1,**SCOPE)


def test_nonmatching_stale_original_hash_still_blocks_counts(prepared):
    db, _ = populated(prepared)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE message_filters_current SET input_hash=? WHERE channel_id=? AND message_id=59",('f'*64,CHANNEL))
    with pytest.raises(ValueError,match='Stale message/filter identity'):
        reader.query_messages(db,query='повышать ставки',limit=1,**SCOPE)


def test_inclusive_offset_window_and_duplicate_metadata(prepared):
    db, _ = populated(prepared)
    exact={**SCOPE,'start':'2026-01-01T06:00:00+03:00','end':'2026-01-01T06:00:00+03:00'}
    result=reader.query_messages(db,query='повышать ставки',**exact)
    assert [r['message_id'] for r in result['rows']]==[6]
    assert result['duplicate_counts']=={6:None}
    assert result['message_filter']['deduplication_enabled'] is False


def test_maintained_index_count_tracks_normalization_mutations(prepared):
    db, storage = populated(prepared)
    def counts():
        with sqlite3.connect(db) as c:
            return (c.execute('SELECT source_count FROM message_search_fts_metrics').fetchone()[0],
                    c.execute('SELECT COUNT(*) FROM message_search_text').fetchone()[0],
                    c.execute('SELECT COUNT(*) FROM message_search_fts_docsize').fetchone()[0])
    assert len(set(counts()))==1
    storage.upsert_messages([msg(100,'Новый банк повысил ставки после заседания совета.',400,CHANNEL)])
    storage.process_duplicate_pending(CHANNEL);store.drain(db,CHANNEL,'markettwits')
    assert len(set(counts()))==1
    with sqlite3.connect(db) as c:
        c.execute('DELETE FROM message_search_text WHERE channel_id=? AND message_id=100',(CHANNEL,))
    assert len(set(counts()))==1
    with pytest.raises(ValueError,match='missing or stale'):
        reader.query_messages(db,query='нетсовпадений',**SCOPE)


def test_one_snapshot_is_used_when_an_original_is_edited_during_candidate_lookup(prepared,monkeypatch):
    db, storage = populated(prepared)
    original=index.candidates
    edited=[]
    def during_read(*args):
        if not edited:
            edited.append(True)
            storage.upsert_messages([msg(6,'Измененный текст после начала чтения.',180,CHANNEL)])
        return original(*args)
    monkeypatch.setattr(index,'candidates',during_read)
    result=reader.query_messages(db,query='повышать ставки',**SCOPE)
    assert result['rows'][0]['message_id']==6
    assert 'повышал' in result['rows'][0]['message']
    with pytest.raises(ValueError):
        reader.query_messages(db,query='повышать ставки',**SCOPE)
