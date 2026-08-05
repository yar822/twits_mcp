from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from twits_mcp.models import ChannelMessage
from twits_mcp.storage import MessageStorage
from twits_mcp.tags_export import export_hashtag_frequencies


def stored_message(message_id: int, hashtags: tuple[str, ...]) -> ChannelMessage:
    return ChannelMessage(
        channel_id=-1001203560567,
        message_id=message_id,
        message_datetime=datetime(2026, 7, 22, message_id, tzinfo=timezone.utc),
        text=" ".join(hashtags),
        views_count=10,
        hashtags=hashtags,
    )


def test_export_counts_messages_and_preserves_assignments(tmp_path: Path) -> None:
    database = tmp_path / "messages.sqlite3"
    storage = MessageStorage(database)
    storage.upsert_messages(
        [
            stored_message(1, ("#BTC", "#крипто")),
            stored_message(2, ("#BTC",)),
            stored_message(3, ("#нефть",)),
        ]
    )
    mapping = tmp_path / "mapping.csv"
    mapping.write_text(
        "instrument,hashtag\nBTCUSD,#btc\nUNMAPPED,#крипто\n",
        encoding="utf-8",
    )
    output = tmp_path / "tags" / "instrument_hashtags.draft.csv"

    result = export_hashtag_frequencies(database, mapping, output)

    with output.open(newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    assert list(rows[0]) == ["instrument", "hashtag", "frequency"]
    assert rows[0] == {"instrument": "BTCUSD", "hashtag": "#btc", "frequency": "2"}
    assert rows[1] == {"instrument": "UNMAPPED", "hashtag": "#крипто", "frequency": "1"}
    assert rows[2] == {"instrument": "UNMAPPED", "hashtag": "#нефть", "frequency": "1"}
    assert result["distinct_hashtags"] == 3


def test_existing_output_assignments_take_precedence_on_rerun(tmp_path: Path) -> None:
    database = tmp_path / "messages.sqlite3"
    storage = MessageStorage(database)
    storage.upsert_messages([stored_message(1, ("#золото",))])
    mapping = tmp_path / "mapping.csv"
    mapping.write_text("instrument,hashtag\nUNMAPPED,#золото\n", encoding="utf-8")
    output = tmp_path / "tags" / "instrument_hashtags.draft.csv"
    output.parent.mkdir()
    output.write_text(
        "instrument,hashtag,frequency\nGC1!,#золото,0\n", encoding="utf-8"
    )

    export_hashtag_frequencies(database, mapping, output)

    with output.open(newline="", encoding="utf-8-sig") as handle:
        row = next(csv.DictReader(handle))
    assert row == {"instrument": "GC1!", "hashtag": "#золото", "frequency": "1"}
