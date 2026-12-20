from datetime import timedelta
import sqlite3

import pytest

from tests.test_markettwits_content_pipeline import prepared, install as install_mt
from tests.test_message_filter_pipeline import BASE, msg
from tests.test_message_filter_pipeline import baseline
from tests.test_mcp_filtered_messages import feed, START, END
from twits_mcp import search_normalization_v3 as v3, search_normalization_v4 as v4
from twits_mcp import message_matching_v3 as matcher, message_reader_v4 as reader
from twits_mcp import message_search_store_v2 as store, message_search_index_v1 as index

CHANNEL = -1001203560567


def compiled(query):
    return matcher.compile_rules([dict(id='q', keyword_rules=[[[query]]])])


def hit(text, query):
    return bool(matcher.hits(dict(text=text, normalized_text=v4.normalize_text(text),
                                normalizer_id=v4.manifest()['normalizer_id']), compiled(query)))


@pytest.mark.parametrize('family,pairs', v4.FAMILIES)
def test_reviewed_phrase_family_and_component_preservation(family, pairs):
    query = ' '.join(pairs[0])
    for pair in pairs:
        text = 'Сообщили о ' + ' '.join(pair) + '.'
        assert hit(text, query)
        assert v4.normalize_text(text) == v3.normalize_text(text)
        assert not hit('X' + ' '.join(pair), query)
        assert not hit(' '.join(pair) + 'X', query)
        assert not hit('\n'.join(pair), query)


@pytest.mark.parametrize('text', ['банка огурцов', 'в банке варенье', 'банкомат России',
    'Банк Россия', 'банки России', 'Эльвире Набиуллине', 'Эльвира Набиуллин',
    'юаневой ликвидность', 'юаневое варенье'])
def test_ambiguous_near_name_and_nonfinancial_negatives(text):
    assert not any(hit(text, ' '.join(pairs[0])) for _, pairs in v4.FAMILIES)
    assert v4.normalize_text(text) == v3.normalize_text(text)


@pytest.mark.parametrize('text,query', [('в Банке России','Россия'),
    ('Эльвирой Набиуллиной','Набиуллиной'), ('юаневой ликвидности','юаневой'),
    ('SANCTIONS bonds taxes','sanction'), ('AI AWS UPS GS','AI')])
def test_generic_queries_keep_previous_matches(text, query):
    assert hit(text, query)
    assert v4.normalize_text(text) == v3.normalize_text(text)


def test_explicit_original_event_predicates_keep_currency_unit_distinction():
    from research.normalization.russian_candidate_20261209_v1.evaluation import FX_RULES
    rules = matcher.compile_rules(FX_RULES)
    def selected(text):
        return bool(matcher.hits(dict(text=text,normalized_text=v4.normalize_text(text),
            normalizer_id=v4.manifest()['normalizer_id']), rules))
    assert selected('Рубль вырос.')
    assert selected('Цифровой рубль обсуждается. USD/RUB вырос до 90.')
    assert not selected('Прибыль банка выросла до 600 млрд рублей')
    assert not selected('Цифровой рубль вырос в популярности')


def test_versioned_store_read_search_and_incremental_dual_write(prepared, monkeypatch):
    db, storage, _ = install_mt(prepared)
    storage.upsert_messages([msg(6,'Сообщили в Банке России о решении.',180,CHANNEL),
                             msg(7,'Обсуждалась юаневой ликвидности стоимость.',181,CHANNEL)])
    storage.process_duplicate_pending(CHANNEL)
    store.backfill(db,CHANNEL,'markettwits')
    index.build(db)
    scope=dict(channel_id=CHANNEL,source_name='markettwits',start=BASE.isoformat(),
               end=(BASE+timedelta(days=1)).isoformat(),search_mode='normalized',normalized=True)
    result=reader.query_messages(db,query='Банк России',**scope)
    assert [r['message_id'] for r in result['rows']] == [6]
    assert result['message_filter']['phrase_original_predicate']
    assert not result['message_filter']['fts_used']
    assert reader.query_messages(db,query='Россия',**scope)['total_matches'] == 1
    assert reader.query_messages(db,query='решение',**scope)['message_filter']['fts_used']
    storage.upsert_messages([msg(6,'Новое заявление Банком России.',180,CHANNEL)])
    storage.process_duplicate_pending(CHANNEL)
    store.drain(db,CHANNEL,'markettwits')
    with sqlite3.connect(db) as c:
        for identity in (v3.manifest()['normalizer_id'],v4.manifest()['normalizer_id']):
            assert c.execute('SELECT COUNT(*) FROM message_search_text WHERE message_id=6 AND normalizer_id=? AND source_text_sha256=?',
                             (identity,v3.sha('Новое заявление Банком России.'))).fetchone()[0] == 1
        with pytest.raises(sqlite3.IntegrityError,match='retired'):
            c.execute("INSERT INTO message_search_normalizers VALUES('ru-en-search-normalization-v2:bad','{}','now')")
    monkeypatch.setattr(store,'normalize_text',lambda *a,**kw:pytest.fail('Read must not normalize messages'))
    assert reader.query_messages(db,query='Банк России',**scope)['total_matches']==1


async def test_mcp_v4_fields_cursor_and_download_producer(feed,monkeypatch):
    service,storage,provider=feed
    from twits_mcp.sync_v2 import HistorySynchronizer
    service.normalization_version='v4'
    service.synchronizer=HistorySynchronizer(service.settings,provider,storage)
    store.backfill(storage.database_path,service.settings.channel_id,'marketfeed')
    first=await service.get_messages('marketfeed',START,END,limit=1,filtered=True,normalized=True)
    assert first['normalizer_id']==v4.manifest()['normalizer_id']
    second=await service.get_messages('marketfeed',limit=1,filtered=True,normalized=True,cursor=first['next_cursor'])
    assert second['count']==1
    assert service.get_message_by_id('marketfeed',2,normalized=True)['message']['normalizer_id']==first['normalizer_id']
    from twits_mcp import server
    monkeypatch.setattr(server,'service',service)
    response=await server.mcp.call_tool('search_messages',dict(channel='marketfeed',query='Gold',
        start=START,end=END,filtered=True,normalized=True,search_mode='normalized'))
    import json
    data=response[1] if isinstance(response,tuple) else json.loads(response[0].text)
    assert data['normalizer_id']==first['normalizer_id']
    assert data['count']==2


def test_parent_projection_reuse_and_identity_pin(prepared,monkeypatch):
    db,storage,_=install_mt(prepared)
    from twits_mcp import message_search_store_v1 as old
    old.backfill(db,CHANNEL,'markettwits')
    monkeypatch.setattr(store,'normalize_text',lambda *a,**kw:pytest.fail('Existing parent must be reused'))
    assert store.backfill(db,CHANNEL,'markettwits')['processed']==2
    assert compiled('Банк России')['requires_original_text']
    pinned=matcher.compile_rules([dict(id='q',keyword_rules=[[["Банк России"]]])],
                                 normalizer_id=v3.manifest()['normalizer_id'])
    assert not pinned['requires_original_text']
    assert not compiled(r'банк.*')['requires_original_text']
    # A running legacy producer still feeds v4 after the additive migration.
    storage.upsert_messages([msg(9,'Новое заявление в Банке России.',190,CHANNEL)])
    storage.process_duplicate_pending(CHANNEL)
    old.drain(db,CHANNEL,'markettwits')
    with sqlite3.connect(db) as c:
        versions={r[0] for r in c.execute('SELECT normalizer_id FROM message_search_text WHERE message_id=9')}
    assert versions=={v3.manifest()['normalizer_id'],v4.manifest()['normalizer_id']}
