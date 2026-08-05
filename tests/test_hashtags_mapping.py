from __future__ import annotations

from pathlib import Path

import pytest

from twits_mcp.hashtags import extract_hashtags
from twits_mcp.mapping import (
    InstrumentMapping,
    normalize_instrument,
    read_instrument_aliases,
)


def test_extracts_unicode_hashtags_without_duplicates() -> None:
    text = "⚠️🇷🇺#Россия #иран #РОССИЯ #GC1!"
    assert extract_hashtags(text) == ("#Россия", "#иран", "#GC1")


def test_mapping_is_case_insensitive_and_supports_multiple_tags(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text(
        "instrument,hashtag\nBRENT,#ормуз\nbrent,нефть\nWBD,#WBD\n",
        encoding="utf-8",
    )

    assert InstrumentMapping(path).hashtags_for("brent") == ("#ормуз", "#нефть")


def test_unmapped_instrument_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")

    with pytest.raises(ValueError, match="no hashtag mapping"):
        InstrumentMapping(path).hashtags_for("AAPL")


def test_mapping_accepts_and_ignores_frequency_column(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text(
        "instrument,hashtag,frequency\nBTCUSD,#btc,6722\nBTCUSD,#крипто,19217\n",
        encoding="utf-8-sig",
    )

    assert InstrumentMapping(path).hashtags_for("BTCUSD") == ("#btc", "#крипто")


def test_mapping_rejects_non_utf8_cyrillic(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_bytes("instrument,hashtag\nMX1!,#россия\n".encode("cp1251"))

    with pytest.raises(ValueError, match="encoded as UTF-8"):
        InstrumentMapping(path).hashtags_for("MX1!")


def test_mapping_rejects_unexpected_columns(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text("instrument,hashtag,notes\nWBD,#WBD,test\n", encoding="utf-8")

    with pytest.raises(ValueError, match="optional frequency"):
        InstrumentMapping(path).hashtags_for("WBD")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("CME_MINI:NQ1!", "NQ1!"),
        ("RUS:MX1!", "MX1!"),
        ("ICEEUR:BRN1!", "BRN1!"),
        ("BITSTAMP:BTCUSD", "BTCUSD"),
        ("COMEX:GC1!", "GC1!"),
        ("RUS:SI1!", "USDRUB"),
        ("SI1!", "USDRUB"),
    ],
)
def test_normalize_instrument_drops_exchange_and_applies_alias(
    value: str, expected: str
) -> None:
    assert normalize_instrument(value) == expected


def test_prefixed_si_futures_uses_usdrub_mapping(tmp_path: Path) -> None:
    path = tmp_path / "mapping.csv"
    path.write_text("instrument,hashtag\nUSDRUB,#rub\n", encoding="utf-8")

    assert InstrumentMapping(path).hashtags_for("RUS:SI1!") == ("#rub",)


def test_reads_instrument_aliases_from_json(tmp_path: Path) -> None:
    path = tmp_path / "aliases.json"
    path.write_text('{" si1! ": " usdrub "}', encoding="utf-8")

    assert read_instrument_aliases(path) == {"SI1!": "USDRUB"}
