from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from twits_mcp.models import ChannelMessage
from twits_mcp.storage import MessageStorage


UTC = timezone.utc


def message(message_id: int, hour: int, text: str, hashtags: tuple[str, ...]) -> ChannelMessage:
    return ChannelMessage(
        channel_id=-1001203560567,
        message_id=message_id,
        message_datetime=datetime(2026, 7, 22, hour, tzinfo=UTC),
        text=text,
        views_count=100,
        hashtags=hashtags,
    )


def test_upsert_and_relevant_query_are_newest_first(tmp_path: Path) -> None:
    storage = MessageStorage(tmp_path / "messages.sqlite3")
    storage.upsert_messages(
        [
            message(1, 18, "old #WBD", ("#WBD",)),
            message(2, 20, "new #WBD #PSKY", ("#WBD", "#PSKY")),
            message(3, 21, "other #P911", ("#P911",)),
        ]
    )

    rows, truncated = storage.relevant_messages(
        -1001203560567,
        ("#wbd", "#psky"),
        datetime(2026, 7, 22, 0, tzinfo=UTC),
        datetime(2026, 7, 23, 0, tzinfo=UTC),
        10,
    )

    assert [row["message_id"] for row in rows] == [2, 1]
    assert truncated is False


def test_fresh_values_replace_existing_message_and_hashtags(tmp_path: Path) -> None:
    storage = MessageStorage(tmp_path / "messages.sqlite3")
    storage.upsert_messages([message(1, 18, "old #WBD", ("#WBD",))])
    storage.upsert_messages([message(1, 18, "edited #PSKY", ("#PSKY",))])

    old_rows, _ = storage.relevant_messages(
        -1001203560567,
        ("#wbd",),
        datetime(2026, 7, 22, 0, tzinfo=UTC),
        datetime(2026, 7, 23, 0, tzinfo=UTC),
        10,
    )
    new_rows, _ = storage.relevant_messages(
        -1001203560567,
        ("#psky",),
        datetime(2026, 7, 22, 0, tzinfo=UTC),
        datetime(2026, 7, 23, 0, tzinfo=UTC),
        10,
    )

    assert old_rows == []
    assert new_rows[0]["message"] == "edited #PSKY"
