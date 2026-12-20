"""Direct MX aliases must reach review without adding broad macro routing."""
import json
from pathlib import Path

import pytest

from worldview_create.evidence_candidates_universal_v11 import stratum

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('text,expected', [
    ('Индекс ММВБ вырос после решения ЦБ', True),
    ('MICEX rose after the announcement', True),
    ('Акции РФ растут благодаря дивидендам', True),
    ('Акциями России интересуются инвесторы', True),
    ('индекс мсбиржи снижается', True),
    ('ИндексМосбиржи вырос', True),
    ('#акции #россия Рынок акций падает из-за ставки ЦБ', True),
    ('#акции #россия Фондовый рынок отыграл падение', True),
    ('#акции #россия Движение индекса определили госбанки', True),
    ('#акции #россия #индексы #рынки Компания выплатила дивиденды', False),
    ('#акции Фондовый рынок растет', False),
    ('#россия Фондовый рынок растет', False),
    ('Нефть, санкции и решение ФРС', False),
    ('MOEX reports exchange earnings', False),
])
def test_aliases_and_asset_context(text, expected):
    for source in ('markettwits', 'marketfeed'):
        profile = json.loads((ROOT / f'config/worldview_construction/mx_background_candidates_v4_{source}.json').read_text(encoding='utf-8'))
        assert (stratum(text, profile) != 'outside_retrieval') is expected
