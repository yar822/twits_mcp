import json
import sqlite3

import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, CHANNEL, msg
from tests.test_mcp_filtered_messages import feed, START, END
from twits_mcp import search_normalization as current
from twits_mcp import search_normalization_v1 as v1, search_normalization_v2 as v2
from twits_mcp import message_search_store_v1 as store, message_reader as reader
from twits_mcp import message_matching_v1 as matcher, message_search_index_v1 as index


@pytest.mark.parametrize('text,expected', [
    ('AI ai AGI LLM API РСБУ КСИР ИИ', 'AI ai AGI LLM API РСБУ КСИР ИИ'),
    ('M/M M&A H&M S&P Y/Y Q/Q m/m M M. A.', 'M/M M&A H&M S&P Y/Y Q/Q m/m M M. A.'),
    ('TAXES taxes tax GREED gone FELL', 'tax tax tax GREED go fall'),
    ('MEETING meetings meeting', 'meeting meeting meeting'),
    ('OPENINGS opening WARNINGS warning', 'opening opening warning warning'),
    ('LOWERS lowered lowering lower', 'lower lower lower lower'),
    ('MATTERS matter DEFENCES defence defense', 'matter matter defense defense defense'),
    ('Набиуллина Набиуллиной Набиуллину', 'набиуллина набиуллина набиуллина'),
    ('Пауэлл Пауэлла Силуанов Силуанова', 'пауэлл пауэлл силуанов силуанов'),
    ('Мосбиржа Мосбиржи Мосбирже Бессента Зеленского', 'мосбиржа мосбиржа мосбиржа бессент зеленский'),
    ('Долговой долгового долговые токены токенов', 'долговой долговой долговой токен токен'),
    ('IS ARE RAISED sanctions', 'be be raise sanction'),
])
def test_reviewed_corrections_and_family_stability(text, expected):
    actual = v2.normalize_text(text)
    assert actual.casefold() == expected.casefold()
    assert v2.normalize_text(actual) == actual


def test_protected_spans_and_ambiguity_limits():
    text = 'AI M/M S&P M&A H&M\n$AAPL #Stocks @user BTCUSD 3M $5M -3.2% 2026-12-04 https://t.me/News/123\nnot no never without не ни нет без'
    assert v2.normalize_text(text) == text
    # No global case removal, all-uppercase bypass, or unsafe unknown prediction.
    assert v2.normalize_text('квазиблаблабла fooXYZunknown') == 'квазиблаблабла fooXYZunknown'
    assert v2.normalize_text('rose ROSE') == 'rose ROSE'
    assert v2.normalize_text('стали') == v1.normalize_text('стали')
    with pytest.raises(TypeError):
        v2.normalize_text(None)


def test_versions_are_exact_reproducible_and_keywords_dispatch():
    assert v1.normalize_text('AI M/M Набиуллиной') == 'be be/be Набиуллиной'
    assert v2.manifest()['parent'] == v1.manifest()
    for module in (v1, v2):
        identity = module.manifest()['normalizer_id']
        with pytest.raises(ValueError, match='retired'):
            current.manifest(identity)
        with pytest.raises(ValueError, match='retired'):
            matcher.compile_rules([dict(id='x', keyword_rules=[[['AI']]])], normalizer_id=identity)
    with pytest.raises(ValueError, match='identity mismatch'):
        current.manifest('unrecognized')


def test_historical_worldview_controls_keep_their_declared_version():
    from worldview_create import normalized_retrieval_v1 as diagnostics
    assert diagnostics.control('AI')['normalizer_id'] == v1.manifest()['normalizer_id']
    assert diagnostics.control('AI')['normalized_text'] == 'be'
    with pytest.raises(ValueError, match='retired'):
        diagnostics.matches('AI', [[['AI']]])
    with pytest.raises(ValueError, match='identity mismatch'):
        diagnostics.compile_rules([dict(id='x', keyword_rules=[[['AI']]])], normalizer_id='')


def test_frozen_reader_closure_includes_both_normalizers_and_resolver():
    from pathlib import Path
    from worldview_create.construction_v24 import dependencies
    files = dependencies(Path(__file__).resolve().parents[1], ['src/twits_mcp/message_reader.py'])
    assert 'src/twits_mcp/search_normalization.py' in files
    assert not {'src/twits_mcp/search_normalization_v1.py', 'src/twits_mcp/search_normalization_v2.py'} & set(files)


def test_retired_backfill_fails_before_writing(baseline):
    db, _, _ = upgrade(baseline)
    for module in (v1,v2):
        with pytest.raises(ValueError, match='retired'):
            store.backfill(db,CHANNEL,'marketfeed',normalizer_id=module.manifest()['normalizer_id'])
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='message_search_text'").fetchone() is None


async def test_mcp_shared_output_and_indexed_bilingual_search(feed, monkeypatch):
    service, storage, _ = feed
    await service.get_messages('marketfeed', START, END, filtered=True)
    # Append through the producer and its accepted flag dispatcher.
    storage.upsert_messages([msg(7,
        'AI M/M TAXES: заявление Набиуллиной о решении Мосбиржи; investors seek safety as stocks climb across global markets today.', 183)])
    storage.process_duplicate_pending(CHANNEL)
    store.backfill(storage.database_path, CHANNEL, 'marketfeed')
    index.build(storage.database_path)
    from twits_mcp import server
    monkeypatch.setattr(server, 'service', service)
    for phrase in ['AI', 'M/M', 'tax', 'Набиуллиной', 'Мосбиржи']:
        response = await server.mcp.call_tool('search_messages', dict(channel='marketfeed', query=phrase,
            start=START, end=END, filtered=True, normalized=True, search_mode='normalized'))
        data = response[1] if isinstance(response, tuple) else json.loads(response[0].text)
        assert data['count'] == 1, (phrase, data)
        assert data['normalizer_id'] == current.manifest()['normalizer_id']
        assert data['messages'][0]['raw_text'].startswith('AI M/M TAXES')
        assert 'Набиуллиной' in data['messages'][0]['normalized_text']
