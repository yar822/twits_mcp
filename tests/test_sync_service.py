from __future__ import annotations

import csv
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

from twits_mcp.config import Settings
from twits_mcp.hashtags import extract_hashtags
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.models import ChannelMessage
from twits_mcp.service import TwitsService
from twits_mcp.storage import MessageStorage
from twits_mcp.sync import HistorySynchronizer, parse_datetime


UTC = timezone.utc
CHANNEL_ID = -1001203560567


class FakeProvider:
    def __init__(self, messages: list[ChannelMessage]):
        self.messages = messages
        self.requests: list[tuple[datetime, datetime]] = []

    async def iter_range(self, start: datetime, end: datetime):
        self.requests.append((start, end))
        for item in sorted(self.messages, key=lambda value: value.message_datetime, reverse=True):
            if start <= item.message_datetime <= end:
                yield item


class InterruptedProvider:
    def __init__(self, messages: list[ChannelMessage], stop_after: int):
        self.messages = messages
        self.stop_after = stop_after

    async def iter_range(self, start: datetime, end: datetime):
        for index, item in enumerate(self.messages):
            if index == self.stop_after:
                raise asyncio.CancelledError()
            yield item


def settings(tmp_path: Path) -> Settings:
    return Settings(
        project_root=tmp_path,
        channel_id=CHANNEL_ID,
        channel_title="MarketTwits",
        channel_username="markettwits",
        history_start="2024-01-01T00:00:00Z",
        database_path=tmp_path / "data" / "messages.sqlite3",
        audit_path=tmp_path / "data" / "download_control.csv",
        mapping_path=tmp_path / "mapping.csv",
        session_path=tmp_path / "data" / "telegram_user",
        max_results=1000,
        host="127.0.0.1",
        port=8020,
    )


def item(message_id: int, at: datetime, text: str) -> ChannelMessage:
    return ChannelMessage(CHANNEL_ID, message_id, at, text, 50, extract_hashtags(text))


async def test_service_fetches_missing_window_then_uses_local_coverage(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text(
        "instrument,hashtag\nWBD,#WBD\n", encoding="utf-8"
    )
    requested_at = datetime.now(UTC) - timedelta(hours=1)
    provider = FakeProvider(
        [
            item(10, requested_at - timedelta(hours=2), "🇺🇸#PSKY #WBD\nMerger approved"),
            item(11, requested_at - timedelta(hours=1), "#P911 unrelated"),
        ]
    )
    storage = MessageStorage(configured.database_path)
    synchronizer = HistorySynchronizer(configured, provider, storage)
    service = TwitsService(
        configured, storage, synchronizer, InstrumentMapping(configured.mapping_path)
    )

    first = await service.asset_twits("wbd", requested_at.isoformat(), 1)
    second = await service.asset_twits("WBD", requested_at.isoformat(), 1)

    assert first["count"] == 1
    assert " UTC] " in first["messages"][0]
    assert first["messages"][0].endswith("🇺🇸#PSKY #WBD\nMerger approved")
    assert first["requested_at"].endswith("Z")
    assert first["sync"]["fetched"] == 2
    assert second["sync"]["fetched"] == 0
    assert len(provider.requests) == 1
    with configured.audit_path.open(newline="", encoding="utf-8") as handle:
        audit = list(csv.DictReader(handle))
    assert len(audit) == 1
    assert audit[0]["messages_requested"] == "2"
    assert audit[0]["status"] == "success"


async def test_extending_coverage_fetches_only_missing_side(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    storage = MessageStorage(configured.database_path)
    provider = FakeProvider([])
    synchronizer = HistorySynchronizer(configured, provider, storage)
    end = datetime.now(UTC) - timedelta(days=2)

    await synchronizer.ensure_range(end - timedelta(days=2), end)
    await synchronizer.ensure_range(end - timedelta(days=3), end)

    assert len(provider.requests) == 2
    assert provider.requests[1][0] == end - timedelta(days=3)
    assert provider.requests[1][1] == end - timedelta(days=2)


async def test_concurrent_requests_do_not_download_same_range_twice(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    storage = MessageStorage(configured.database_path)
    provider = FakeProvider([])
    synchronizer = HistorySynchronizer(configured, provider, storage)
    end = datetime.now(UTC) - timedelta(hours=1)
    start = end - timedelta(days=1)

    await asyncio.gather(
        synchronizer.ensure_range(start, end),
        synchronizer.ensure_range(start, end),
    )

    assert provider.requests == [(start, end)]


async def test_interrupted_fetch_flushes_partial_batch_and_records_failure(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    end = datetime.now(UTC) - timedelta(hours=1)
    messages = [
        item(index + 1, end - timedelta(minutes=index), f"message {index} #WBD")
        for index in range(505)
    ]
    storage = MessageStorage(configured.database_path)
    synchronizer = HistorySynchronizer(
        configured, InterruptedProvider(messages, stop_after=503), storage
    )

    try:
        await synchronizer.ensure_range(end - timedelta(days=1), end)
    except asyncio.CancelledError:
        pass

    assert storage.coverage(CHANNEL_ID) is None
    with storage._connect() as connection:
        assert connection.execute("SELECT count(*) FROM messages").fetchone()[0] == 503
    with configured.audit_path.open(newline="", encoding="utf-8") as handle:
        audit = list(csv.DictReader(handle))
    assert audit[-1]["messages_requested"] == "503"
    assert audit[-1]["status"] == "failure"
    assert audit[-1]["last_message_id"] != ""


def test_parse_datetime_normalizes_all_inputs_to_utc() -> None:
    assert parse_datetime("2026-07-22T19:00:00").isoformat() == "2026-07-22T19:00:00+00:00"
    assert parse_datetime("2026-07-22T22:00:00+03:00").isoformat() == (
        "2026-07-22T19:00:00+00:00"
    )
