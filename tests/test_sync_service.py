from __future__ import annotations

import csv
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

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

    first = await service.asset_twits("wbd", end=requested_at.isoformat(), days=1)
    second = await service.asset_twits("WBD", end=requested_at.isoformat(), days=1)

    assert first["count"] == 1
    assert " UTC] " in first["messages"][0]
    assert first["messages"][0].endswith("#PSKY #WBD Merger approved")
    assert "\n" not in first["messages"][0]
    assert first["start"].endswith("Z")
    assert first["end"].endswith("Z")
    assert first["sync"]["fetched"] == 2
    assert second["sync"]["fetched"] == 0
    assert len(provider.requests) == 1
    with configured.audit_path.open(newline="", encoding="utf-8") as handle:
        audit = list(csv.DictReader(handle))
    assert len(audit) == 1
    assert audit[0]["messages_requested"] == "2"
    assert audit[0]["status"] == "success"


async def test_service_uses_inclusive_start_and_end(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")
    start = datetime(2026, 7, 22, 18, tzinfo=UTC)
    end = datetime(2026, 7, 22, 20, tzinfo=UTC)
    provider = FakeProvider(
        [
            item(1, start, "at start #WBD"),
            item(2, end - timedelta(seconds=1), "before end #WBD"),
            item(3, end, "at end #WBD"),
        ]
    )
    storage = MessageStorage(configured.database_path)
    service = TwitsService(
        configured,
        storage,
        HistorySynchronizer(configured, provider, storage),
        InstrumentMapping(configured.mapping_path),
    )

    result = await service.asset_twits(
        "WBD", start=start.isoformat(), end=end.isoformat(), days=7
    )

    assert result["days"] is None
    assert result["count"] == 3
    assert result["messages"][0].endswith("at end #WBD")
    assert result["messages"][1].endswith("before end #WBD")
    assert result["messages"][2].endswith("at start #WBD")


async def test_window_parameter_precedence_and_defaults(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")
    storage = MessageStorage(configured.database_path)
    service = TwitsService(
        configured,
        storage,
        HistorySynchronizer(configured, FakeProvider([]), storage),
        InstrumentMapping(configured.mapping_path),
    )
    fixed_end = datetime.now(UTC) - timedelta(days=10)

    end_only = await service.asset_twits("WBD", end=fixed_end.isoformat())
    one_day = await service.asset_twits("WBD", end=fixed_end.isoformat(), days=1)
    before = datetime.now(UTC)
    neither = await service.asset_twits("WBD")
    start_only = await service.asset_twits("WBD", start=before.isoformat(), days=1)
    after = datetime.now(UTC)

    assert parse_datetime(end_only["end"]) - parse_datetime(end_only["start"]) == timedelta(days=5)
    assert end_only["days"] == 5
    assert parse_datetime(one_day["end"]) - parse_datetime(one_day["start"]) == timedelta(days=1)
    assert one_day["days"] == 1
    assert parse_datetime(neither["end"]) - parse_datetime(neither["start"]) == timedelta(days=5)
    assert neither["days"] == 5
    assert parse_datetime(start_only["start"]) == before
    assert before <= parse_datetime(start_only["end"]) <= after
    assert start_only["days"] is None


async def test_structured_output_is_stable_clean_and_complete(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")
    start = datetime(2026, 7, 22, 18, tzinfo=UTC)
    end = start + timedelta(hours=1)
    text = (
        "🇺🇸⚠️#WBD  Headline\n\nDetails"
        "\n\n(*признана экстремистской и запрещена)"
    )
    provider = FakeProvider([item(42, start, text)])
    storage = MessageStorage(configured.database_path)
    service = TwitsService(
        configured,
        storage,
        HistorySynchronizer(configured, provider, storage),
        InstrumentMapping(configured.mapping_path),
    )

    result = await service.asset_twits(
        "WBD", start=start.isoformat(), end=end.isoformat(), format="structured"
    )

    assert result["truncated"] is False
    assert result["messages"] == [
        {
            "id": f"{CHANNEL_ID}:42",
            "ts": "2026-07-22T18:00:00Z",
            "text": "⚠️ Headline Details",
            "hashtags": ["#WBD"],
            "raw_text": text,
            "channel": "markettwits",
            "channel_id": CHANNEL_ID,
            "permalink": "https://t.me/markettwits/42",
            "urls": [],
            "match_reasons": ["hashtag:#wbd"],
        }
    ]


async def test_service_rejects_empty_or_reversed_window(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")
    storage = MessageStorage(configured.database_path)
    service = TwitsService(
        configured,
        storage,
        HistorySynchronizer(configured, FakeProvider([]), storage),
        InstrumentMapping(configured.mapping_path),
    )

    with pytest.raises(ValueError, match="start must not be later"):
        await service.asset_twits(
            "WBD", start="2026-07-22T21:00:00Z", end="2026-07-22T20:00:00Z"
        )


async def test_equal_start_and_end_requests_exact_timestamp(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    configured.mapping_path.write_text("instrument,hashtag\nWBD,#WBD\n", encoding="utf-8")
    at = datetime(2026, 7, 22, 20, tzinfo=UTC)
    provider = FakeProvider([item(9, at, "exact #WBD")])
    storage = MessageStorage(configured.database_path)
    service = TwitsService(
        configured,
        storage,
        HistorySynchronizer(configured, provider, storage),
        InstrumentMapping(configured.mapping_path),
    )

    result = await service.asset_twits("WBD", start=at.isoformat(), end=at.isoformat())

    assert result["count"] == 1
    assert result["messages"][0].endswith("exact #WBD")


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


async def test_disjoint_coverage_does_not_hide_middle_gap(tmp_path: Path) -> None:
    configured = settings(tmp_path)
    storage = MessageStorage(configured.database_path)
    provider = FakeProvider([])
    synchronizer = HistorySynchronizer(configured, provider, storage)
    start = datetime(2026, 7, 20, tzinfo=UTC)

    await synchronizer.ensure_range(start, start + timedelta(days=1))
    await synchronizer.ensure_range(start + timedelta(days=2), start + timedelta(days=3))
    await synchronizer.ensure_range(start, start + timedelta(days=3))

    assert provider.requests[2] == (
        start + timedelta(days=1),
        start + timedelta(days=2),
    )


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
