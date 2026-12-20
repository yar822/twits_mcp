import builtins
import sqlite3

import pytest

from tests.test_message_filter_pipeline import baseline, upgrade, CHANNEL
from twits_mcp import search_normalization as current
from twits_mcp import search_normalization_v1 as v1, search_normalization_v2 as v2
from twits_mcp import search_normalization_v3 as v3
from twits_mcp import message_matching_v1 as matching, message_search_store_v1 as store
from twits_mcp import message_reader as reader


@pytest.mark.parametrize('text,expected', [
    ('SANCTIONS bonds taxes', 'sanction bond tax'),
    ('CREW CREWS', 'CREW crew'),
    ('ETF ETFS IPO IPOS', 'ETF etf IPO ipo'),
    ('ASKED GROWING MIXED FIXED WORST STRAIGHT REGARDING', 'ASKED GROWING MIXED FIXED WORST STRAIGHT REGARDING'),
    ('sales rates stocks funds assets buying cutting', 'sales rates stocks funds assets buying cutting'),
    ('AI AWS UPS GS CS ET FARS HHS JOLTS EPS BPS', 'AI AWS UPS GS CS ET FARS HHS JOLTS EPS BPS'),
    ('Санкции акции доходности', 'санкция акция доходность'),
    ('Набиуллиной Сбера допэмиссии бондов', 'Набиуллиной Сбера допэмиссии бондов'),
    ('стали марки марка среднего среднем ставки прибыли данных', 'стали марки марка среднего среднем ставки прибыли данных'),
    ('Маска', 'Маска'),
    ('долговой токены', 'долговой токены'),
    ('квазиблаблабла fooXYZunknown', 'квазиблаблабла fooXYZunknown'),
])
def test_conservative_policy(text, expected):
    assert current.normalize_text(text) == expected
    assert current.normalize_text(expected) == expected


def test_order_notation_and_negation_survive_mixed_language_text():
    text = 'AI M/M S&P M&A H&M\n$AAPL #санкции @user BTCUSD 3M $5M -3.2% 2026-12-04 https://t.me/News/123\nnot no never without не ни нет без'
    assert current.normalize_text(text) == text
    assert current.normalize_text('SANCTIONS и акции выросли') == 'sanction и акция вырасти'
    assert current.manifest()['version'] == v3.VERSION
    assert 'simplemma' not in current.manifest()['packages']
    with pytest.raises(TypeError):
        current.normalize_text(None)


def test_new_policy_does_not_import_or_run_simplemma(monkeypatch):
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name == 'simplemma' or name.startswith('simplemma.'):
            pytest.fail('Conservative v3 must not use Simplemma')
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, '__import__', guarded)
    v3.word_form.cache_clear()
    assert current.normalize_text('GROWING sanctions Байдена') == 'GROWING sanction Байдена'


def test_explicit_vocabulary_handles_uncovered_forms_without_text_rewriting():
    def record(text):
        return dict(normalized_text=current.normalize_text(text), normalizer_id=current.manifest()['normalizer_id'])
    rules = matching.compile_rules([dict(id='x', keyword_rules=[[['raised rates', 'raising rates', 'ставка', 'ставки', 'Набиуллина', 'Набиуллиной']]])])
    for text in ['Bank raised rates', 'Bank raising rates', 'ставки снизились', 'Набиуллиной']:
        assert matching.hits(record(text), rules) == ['x']
    assert record('Набиуллиной')['normalized_text'] == 'Набиуллиной'
    # These are intentional recall limits, not invented lemma replacements.
    for text, query in [('ASKED', 'ask'), ('SALES', 'sale'), ('ставки', 'ставка'), ('Набиуллиной', 'Набиуллина')]:
        rule = matching.compile_rules([dict(id='x', keyword_rules=[[[query]]])])
        assert matching.hits(record(text), rule) == []


def test_active_api_rejects_retired_identities():
    for module in (v1,v2):
        with pytest.raises(ValueError,match='retired'):
            current.normalize_text('AI',normalizer_id=module.manifest()['normalizer_id'])
    assert current.normalize_text('GROWING')=='GROWING'


def test_frozen_reader_closure_contains_v3_and_wordnet_resource_module():
    from pathlib import Path
    from worldview_create.construction_v24 import dependencies
    files = dependencies(Path(__file__).resolve().parents[1], ['src/twits_mcp/message_reader.py'])
    assert {'src/twits_mcp/search_normalization_v3.py', 'src/twits_mcp/noun_plurals_v1.py'} <= set(files)


def test_no_active_import_of_retired_normalizers():
    import ast
    from pathlib import Path
    tree=ast.parse(Path(current.__file__).read_text(encoding='utf8'))
    names=[alias.name for node in ast.walk(tree) if isinstance(node,ast.ImportFrom) for alias in node.names]
    assert not {'search_normalization_v1','search_normalization_v2'} & set(names)
