from __future__ import annotations

import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from telethon.tl.types import Message, MessageEntityTextUrl, MessageEntityUrl, PeerChannel

from twits_mcp.config import load_settings
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.models import ChannelMessage
from twits_mcp.relevance import TopicClassifier
from twits_mcp.service import TwitsService
from twits_mcp.storage import MessageStorage
from twits_mcp.sync import HistorySynchronizer
from twits_mcp.telegram_provider import TelegramHistoryProvider, extract_urls


ROOT = Path(__file__).resolve().parents[1]
AT = datetime(2026, 10, 19, 20, tzinfo=timezone.utc)


class FakeProvider:
    def __init__(self, messages):
        self.messages = messages
        self.requests = []

    async def iter_range(self, start, end):
        self.requests.append((start, end))
        for message in self.messages:
            if start <= message.message_datetime <= end:
                yield message


def services(tmp_path):
    configured = replace(load_settings(ROOT / "config.yaml"),
                         database_path=tmp_path / "db.sqlite3", audit_path=tmp_path / "audit.csv")
    storage = MessageStorage(configured.database_path)
    result = {}
    providers = {}
    for key in configured.channels:
        settings = configured.for_channel(key)
        messages = [ChannelMessage(settings.channel_id, 42, AT, "CoreWeave debt concerns", 1, (),
                                   ("https://x.com/financialjuice/status/123",)),
                    ChannelMessage(settings.channel_id, 41, AT, "US - CPI rises", 1, ()),
                    ChannelMessage(settings.channel_id, 40, AT - timedelta(seconds=1),
                                   "US AND AUSTRIA TO WORK ON PEACE", 1, ())]
        provider = FakeProvider(messages)
        providers[key] = provider
        result[key] = TwitsService(settings, storage, HistorySynchronizer(settings, provider, storage),
                                  InstrumentMapping(configured.mapping_path))
    for service in result.values():
        service.channel_services = result
    return result, providers, storage


async def test_channel_search_collects_untagged_news_without_cross_channel_leaks(tmp_path):
    registry, providers, storage = services(tmp_path)
    service = registry["markettwits"]
    result = await service.search_messages("marketfeed", "coreweave", AT.isoformat(), AT.isoformat())
    assert result["count"] == 1
    message = result["messages"][0]
    assert message["id"] == "-1001263412188:42"
    assert message["permalink"] == "https://t.me/marketfeed/42"
    assert message["urls"] == ["https://x.com/financialjuice/status/123"]
    assert message["raw_text"] == "CoreWeave debt concerns"
    assert message["hashtags"] == []
    assert providers["markettwits"].requests == []
    assert storage.coverage(-1001203560567) is None
    again = await service.search_messages("marketfeed", "CoreWeave", AT.isoformat(), AT.isoformat())
    assert again["sync"]["fetched"] == 0
    assert len(providers["marketfeed"].requests) == 1
    # Identical Telegram message IDs in different channels remain distinct.
    await service.search_messages("markettwits", "", AT.isoformat(), AT.isoformat())
    with storage._connect() as connection:
        assert connection.execute("SELECT count(*) FROM messages WHERE message_id=42").fetchone()[0] == 2


async def test_cursor_orders_timestamp_ties_and_freezes_window(tmp_path):
    registry, _, _ = services(tmp_path)
    service = registry["markettwits"]
    first = await service.search_messages("marketfeed", start=(AT - timedelta(days=1)).isoformat(),
                                          end=AT.isoformat(), limit=1)
    assert first["has_more"] is True
    assert first["total_matches"] == 3
    assert first["messages"][0]["id"].endswith(":42")
    second = await service.search_messages("marketfeed", limit=1, cursor=first["next_cursor"])
    assert second["messages"][0]["id"].endswith(":41")
    assert second["total_matches"] == 3
    assert second["start"] == first["start"] and second["end"] == first["end"]
    third = await service.search_messages("marketfeed", limit=1, cursor=second["next_cursor"])
    assert third["messages"][0]["id"].endswith(":40")
    assert third["next_cursor"] is None
    assert third["has_more"] is False
    assert third["count"] == 1 and third["total_matches"] == 3
    for kwargs in ({"channel": "markettwits"}, {"channel": "marketfeed", "query": "changed"},
                   {"channel": "marketfeed", "end": (AT + timedelta(days=1)).isoformat()}):
        with pytest.raises(ValueError, match="cursor"):
            await service.search_messages(cursor=first["next_cursor"], **kwargs)
    with pytest.raises(ValueError, match="cursor"):
        await service.search_messages("marketfeed", cursor="malformed")


async def test_search_default_cap_and_total_across_pages_after_download(tmp_path):
    registry, providers, storage = services(tmp_path)
    service = registry["markettwits"]
    channel_id = registry["marketfeed"].settings.channel_id
    providers["marketfeed"].messages = [
        ChannelMessage(channel_id, ident, AT, "Straße 100%_ growth", 1, ())
        for ident in range(1, 53)
    ] + [ChannelMessage(channel_id, 53, AT, "unrelated", 1, ()),
         ChannelMessage(channel_id, 54, AT + timedelta(seconds=1), "Straße 100%_ growth", 1, ())]
    storage.upsert_messages([
        ChannelMessage(service.settings.channel_id, 99, AT, "Straße 100%_ growth", 1, ())])
    first = await service.search_messages("marketfeed", "STRASSE 100%_", AT.isoformat(), AT.isoformat())
    assert first["count"] == len(first["messages"]) == 50
    assert first["total_matches"] == 52
    assert first["has_more"] and first["truncated"]
    assert first["sync"]["fetched"] == 53  # Collection is not capped by the response limit.
    assert first["messages"][0]["id"].endswith(":52")
    second = await service.search_messages("marketfeed", "STRASSE 100%_", cursor=first["next_cursor"])
    assert second["count"] == 2 and second["total_matches"] == 52
    assert not second["has_more"] and second["next_cursor"] is None
    assert second["sync"]["fetched"] == 0
    all_messages = await service.search_messages("marketfeed", "", AT.isoformat(), AT.isoformat())
    assert all_messages["count"] == 50 and all_messages["total_matches"] == 53
    missing = await service.search_messages("marketfeed", "missing", AT.isoformat(), AT.isoformat())
    assert missing["count"] == missing["total_matches"] == 0
    assert missing["messages"] == [] and missing["next_cursor"] is None


@pytest.mark.parametrize("limit", [0, 51, 1000, True, 1.5, "50"])
async def test_search_invalid_limit_rejected_before_download(tmp_path, limit):
    registry, providers, _ = services(tmp_path)
    with pytest.raises(ValueError, match="between 1 and 50"):
        await registry["markettwits"].search_messages("marketfeed", limit=limit)
    assert providers["marketfeed"].requests == []


async def test_search_mcp_schema_and_total_matches(tmp_path, monkeypatch):
    from twits_mcp import server

    registry, _, _ = services(tmp_path)
    monkeypatch.setattr(server, "service", registry["markettwits"])
    tool = next(t for t in await server.mcp.list_tools() if t.name == "search_messages")
    limit = tool.inputSchema["properties"]["limit"]
    assert limit["default"] == limit["maximum"] == 50
    assert limit["minimum"] == 1
    response = await server.mcp.call_tool("search_messages", {
        "channel": "marketfeed", "start": AT.isoformat(), "end": AT.isoformat(), "limit": 1})
    data = response[1] if isinstance(response, tuple) else json.loads(response[0].text)
    assert data["count"] == 1 and data["total_matches"] == 2


async def test_get_messages_downloads_full_period_and_pages_1000(tmp_path):
    registry, providers, storage = services(tmp_path)
    service = registry["markettwits"]
    channel_id = registry["marketfeed"].settings.channel_id
    providers["marketfeed"].messages = [
        ChannelMessage(channel_id, ident, AT, f"Original text #{ident}", 1, ())
        for ident in range(1, 1002)
    ] + [ChannelMessage(channel_id, 1002, AT - timedelta(seconds=1), "Before period", 1, ())]
    storage.upsert_messages([
        ChannelMessage(service.settings.channel_id, 9999, AT, "Other channel", 1, ())])
    first = await service.get_messages("marketfeed", AT.isoformat(), AT.isoformat())
    assert first["count"] == len(first["messages"]) == 1000
    assert first["total_matches"] == first["sync"]["fetched"] == 1001
    assert first["sync"]["requested_range_covered"] is True
    assert first["has_more"] and first["truncated"]
    assert first["messages"][0]["raw_text"] == "Original text #1001"
    assert first["messages"][0]["permalink"] == "https://t.me/marketfeed/1001"
    second = await service.get_messages("marketfeed", cursor=first["next_cursor"])
    assert second["count"] == 1 and second["total_matches"] == 1001
    assert second["messages"][0]["id"].endswith(":1")
    assert second["start"] == first["start"] and second["end"] == first["end"]
    assert second["sync"]["fetched"] == 0
    assert not second["has_more"] and second["next_cursor"] is None
    ids = [message["id"] for page in (first, second) for message in page["messages"]]
    assert len(ids) == len(set(ids)) == 1001
    assert providers["markettwits"].requests == []
    # A newly requested extension downloads only uncovered history.
    providers["marketfeed"].messages.append(
        ChannelMessage(channel_id, 1003, AT + timedelta(seconds=1), "New period", 1, ()))
    extended = await service.get_messages(
        "marketfeed", AT.isoformat(), (AT + timedelta(seconds=1)).isoformat(), limit=1)
    assert extended["total_matches"] == 1002
    assert extended["messages"][0]["raw_text"] == "New period"
    assert len(providers["marketfeed"].requests) == 2


async def test_get_messages_cursor_filters_and_empty_period(tmp_path):
    registry, providers, _ = services(tmp_path)
    service = registry["markettwits"]
    first = await service.get_messages("marketfeed", AT.isoformat(), AT.isoformat(), limit=1)
    for kwargs in ({"channel": "markettwits"},
                   {"channel": "marketfeed", "end": (AT + timedelta(days=1)).isoformat()}):
        with pytest.raises(ValueError, match="cursor"):
            await service.get_messages(cursor=first["next_cursor"], **kwargs)
    with pytest.raises(ValueError, match="cursor"):
        await service.get_messages("marketfeed", cursor="malformed")
    # Offset boundaries normalize to UTC; date-only boundaries mean midnight.
    offset = AT.astimezone(timezone(timedelta(hours=3))).isoformat()
    same = await service.get_messages("marketfeed", offset, offset)
    assert same["total_matches"] == 2 and same["start"] == first["start"]
    empty = await service.get_messages("marketfeed", "2026-10-19", "2026-10-19")
    assert empty["count"] == empty["total_matches"] == 0
    assert empty["messages"] == [] and empty["next_cursor"] is None
    assert not empty["has_more"]


@pytest.mark.parametrize("kwargs", [
    {}, {"start": AT.isoformat()}, {"end": AT.isoformat()},
    {"start": (AT + timedelta(seconds=1)).isoformat(), "end": AT.isoformat()},
    {"start": "bad-date", "end": AT.isoformat()},
    *[{"start": AT.isoformat(), "end": AT.isoformat(), "limit": limit}
      for limit in (0, 1001, True, 1.5, "1000")],
])
async def test_get_messages_invalid_arguments_do_not_download(tmp_path, kwargs):
    registry, providers, _ = services(tmp_path)
    with pytest.raises(ValueError):
        await registry["markettwits"].get_messages("marketfeed", **kwargs)
    assert providers["marketfeed"].requests == []


@pytest.mark.parametrize("channel", [None, "", "unknown", "@marketfeed"])
async def test_get_messages_requires_exact_channel(tmp_path, channel):
    registry, providers, _ = services(tmp_path)
    with pytest.raises(ValueError, match="channel"):
        await registry["markettwits"].get_messages(channel, AT.isoformat(), AT.isoformat())
    assert all(not provider.requests for provider in providers.values())


async def test_get_messages_mcp_schema_and_call(tmp_path, monkeypatch):
    from twits_mcp import server

    registry, _, _ = services(tmp_path)
    monkeypatch.setattr(server, "service", registry["markettwits"])
    tool = next(t for t in await server.mcp.list_tools() if t.name == "get_messages")
    assert tool.inputSchema["required"] == ["channel"]
    assert "query" not in tool.inputSchema["properties"]
    limit = tool.inputSchema["properties"]["limit"]
    assert limit["default"] == limit["maximum"] == 1000 and limit["minimum"] == 1
    response = await server.mcp.call_tool("get_messages", {
        "channel": "marketfeed", "start": AT.isoformat(), "end": AT.isoformat()})
    data = response[1] if isinstance(response, tuple) else json.loads(response[0].text)
    assert data["count"] == data["total_matches"] == 2
    assert data["sync"]["fetched"] == 2


async def test_marketfeed_relevance_and_raw_search_are_separate(tmp_path):
    registry, _, _ = services(tmp_path)
    service = registry["markettwits"]
    result = await service.asset_twits("CME_MINI:NQ1!", start=AT.isoformat(), end=AT.isoformat(),
                                       channel="marketfeed", format="structured")
    assert result["matching"] == "text"
    assert result["hashtags"] == []
    assert result["messages"][0]["match_reasons"]
    assert result["messages"][0]["text"] == "CoreWeave debt concerns"
    raw = await service.search_messages("marketfeed", "", (AT - timedelta(days=1)).isoformat(), AT.isoformat())
    assert raw["count"] == 3
    with pytest.raises(ValueError, match="unknown channel"):
        await service.asset_twits("NQ1!", channel="unconfigured")
    assert service.list_channels()["default_channel"] == "markettwits"
    assert len(service.list_channels()["channels"]) == 2
    assert "#ai_credit" in result["messages"][0]["topic_tags"]
    assert result["messages"][0]["relevance"]["tier"] == "direct"
    assert result["messages"][0]["classification_id"]
    assert result["messages"][0]["hashtags"] == []
    direct = await service.asset_twits("NQ1!", start=AT.isoformat(), end=AT.isoformat(),
                                       channel="marketfeed", format="structured", min_relevance="direct")
    assert direct["count"] == 1
    assert result["count"] == 2  # US CPI is available at the default macro threshold.
    assert all("topic_tags" in m for m in raw["messages"])
    assert service.list_topics("RUS:SI1!")["instruments"]["USDRUB"]["#ruble_policy"] == "direct"


async def test_events_view_routes_channel_and_preserves_raw_default(tmp_path):
    registry, providers, _ = services(tmp_path)
    service = registry["markettwits"]
    kwargs = dict(start=AT.isoformat(), end=AT.isoformat(), channel="marketfeed", format="structured")
    raw = await service.asset_twits("NQ1!", **kwargs)
    events = await service.asset_twits("NQ1!", **kwargs, view="events", min_materiality="high")
    assert raw["view"] == "raw" and raw["count"] == 2
    assert events["count"] == 1
    assert events["messages"][0]["source_ids"] == ["-1001263412188:42"]
    assert events["event_summary"]["raw_message_count"] == 2
    assert events["messages"][0]["source_links"] == ["https://t.me/marketfeed/42"]
    assert providers["markettwits"].requests == []
    text = await service.asset_twits("NQ1!", **{**kwargs, "format": "text"}, view="events")
    assert any("HIGH" in message for message in text["messages"])
    for invalid in ({"view": "bad"}, {"min_materiality": "high"},
                    {"view": "events", "min_materiality": "bad"}):
        with pytest.raises(ValueError):
            await service.asset_twits("NQ1!", **kwargs, **invalid)


async def test_oil_event_view_passes_instrument_through_channel_routing(tmp_path):
    registry, providers, _ = services(tmp_path)
    settings = registry["marketfeed"].settings
    providers["marketfeed"].messages = [
        ChannelMessage(settings.channel_id, 1, AT, "EIA CRUDE OIL INVENTORIES ACTUAL -8.557M", 1, ()),
        ChannelMessage(settings.channel_id, 2, AT, "EIA GASOLINE INVENTORIES ACTUAL 3.518M", 1, ()),
    ]
    result = await registry["markettwits"].asset_twits("BRN1!", channel="marketfeed",
        start=AT.isoformat(), end=AT.isoformat(), view="events", format="structured")
    assert result["event_summary"]["raw_message_count"] == 2
    assert result["count"] == 1
    assert result["messages"][0]["event_family"].startswith("oil:inventory:eia:")


async def test_major_view_is_oil_only_causal_cached_and_not_event_priority(tmp_path):
    from twits_mcp.oil_major import OilMajorJudge
    registry, providers, _ = services(tmp_path)
    feed = registry["marketfeed"]
    providers["marketfeed"].messages = [
        ChannelMessage(feed.settings.channel_id, 1, AT - timedelta(minutes=1), "IRAN SAYS HORMUZ IS OPEN TO SHIPPING", 1, ()),
        ChannelMessage(feed.settings.channel_id, 2, AT, "IRAN CLOSES HORMUZ TO ALL TANKERS", 1, ()),
        ChannelMessage(feed.settings.channel_id, 3, AT + timedelta(seconds=1), "IRAN: HORMUZ SHIPPING SECURITY IS IMPORTANT", 1, ()),
    ]
    seen = []
    def transport(payload):
        seen.append(payload)
        major = "CLOSES" in payload["current_update"]["text"]
        return {"update_type": "action" if major else "commentary", "consequence": major, "specificity": major, "novelty": "new",
                "channel": "market_access" if major else "none", "credibility": "official_statement",
                "claim_status": "claimed", "new_information": "Route closure" if major else "Routine remark",
                "reason": "New shipping restriction" if major else "No concrete change",
                "evidence": payload["current_update"]["text"]}, {"cost": .001}
    feed.oil_major_judge = OilMajorJudge(tmp_path / "major.sqlite3", transport=transport)
    kwargs = dict(channel="marketfeed", start=AT.isoformat(), end=(AT + timedelta(seconds=2)).isoformat(),
                  view="major", format="structured", major_source="single")
    result = await registry["markettwits"].asset_twits("BRN1!", **kwargs)
    assert result["count"] == 1 and result["messages"][0]["id"].endswith(":2")
    assert result["major_summary"]["raw_updates"] == 2 and result["major_summary"]["complete"]
    assert result["event_summary"] is None and result["review_pending"] == []
    assert seen[0]["prior_updates"][0]["id"].endswith(":1")
    assert "IMPORTANT" not in json.dumps(seen[0])
    text = await registry["markettwits"].asset_twits("BRN1!", **{**kwargs, "format": "text"})
    assert "MAJOR" in text["messages"][0]
    assert text["major_summary"]["new_api_calls"] == 0 and text["major_summary"]["cache_hits"] == 2
    assert providers["markettwits"].requests == []
    with pytest.raises(ValueError, match="oil-only"):
        await registry["markettwits"].asset_twits("NQ1!", **kwargs)
    with pytest.raises(ValueError, match="seven days"):
        await feed.asset_twits("BRN1!", start=(AT - timedelta(days=8)).isoformat(), end=AT.isoformat(), view="major", major_source="single")
    with pytest.raises(ValueError, match="min_materiality"):
        await feed.asset_twits("BRN1!", **{**kwargs, "min_materiality": "high"})


async def test_major_failure_is_pending_and_marked_incomplete(tmp_path):
    from twits_mcp.oil_major import OilMajorJudge
    registry, providers, _ = services(tmp_path)
    feed = registry["marketfeed"]
    providers["marketfeed"].messages = [ChannelMessage(feed.settings.channel_id, 1, AT,
        "IRAN CLOSES HORMUZ TO ALL TANKERS", 1, ())]
    def fail(payload):
        raise RuntimeError("OpenRouter HTTP 503")
    feed.oil_major_judge = OilMajorJudge(tmp_path / "major.sqlite3", transport=fail)
    result = await feed.asset_twits("BRN1!", start=AT.isoformat(), end=AT.isoformat(), view="major", major_source="single")
    assert result["count"] == 0 and result["truncated"] is True
    assert not result["major_summary"]["complete"]
    assert result["major_summary"]["minor_updates"] == 0
    assert result["review_pending"][0]["major"] is None


def test_old_config_remains_supported_and_new_config_validates(tmp_path):
    import yaml

    raw = yaml.safe_load((ROOT / "config.yaml").read_text())
    raw["telegram"] = raw["telegram"]["channels"]["markettwits"]
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(raw))
    settings = load_settings(path)
    assert settings.for_channel().channel_id == -1001203560567
    with pytest.raises(ValueError, match="unknown channel"):
        settings.for_channel("marketfeed")
    raw = yaml.safe_load((ROOT / "config.yaml").read_text())
    raw["telegram"]["channels"]["marketfeed"]["channel_id"] = -1001203560567
    path.write_text(yaml.safe_dump(raw))
    with pytest.raises(ValueError, match="unique"):
        load_settings(path)


def test_existing_database_migration_preserves_messages(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as connection:
        connection.execute("""CREATE TABLE messages (channel_id INTEGER, message_id INTEGER,
            message_datetime TEXT, message TEXT, views_count INTEGER, hashtags_json TEXT,
            PRIMARY KEY(channel_id,message_id))""")
        connection.execute("INSERT INTO messages VALUES (1,2,?, 'legacy text',0,'[]')", (AT.isoformat(),))
    for _ in range(2):
        storage = MessageStorage(path)
        with storage._connect() as connection:
            row = connection.execute("SELECT * FROM messages").fetchone()
            assert row["message"] == "legacy text" and json.loads(row["urls_json"]) == []


def test_entity_urls_survive_utf16_offsets_and_hidden_links():
    message = Message(id=1, peer_id=PeerChannel(123), date=AT,
                      message="😀 Read https://example.org",
                      entities=[MessageEntityTextUrl(offset=3, length=4, url="https://hidden.example"),
                                MessageEntityUrl(offset=8, length=19)])
    assert set(extract_urls(message)) == {"https://example.org", "https://hidden.example"}


async def test_shared_provider_verifies_channels_and_keeps_one_client(tmp_path):
    from telethon.tl.types import Channel

    configured = load_settings(ROOT / "config.yaml")
    provider = TelegramHistoryProvider(configured)

    class FakeClient:
        def __init__(self):
            self.requests = []

        async def get_entity(self, username):
            self.requests.append(username)
            return Channel(id=1263412188 if username == "marketfeed" else 1203560567,
                           title=username, photo=None, date=AT)

    client = FakeClient()
    provider._client = client
    feed = configured.for_channel("marketfeed")
    assert (await provider._connect(feed))[0] is client
    assert (await provider._connect(configured))[0] is client
    await provider._connect(feed)
    assert client.requests == ["marketfeed", "markettwits"]
    with pytest.raises(RuntimeError, match="ID mismatch"):
        await provider._connect(replace(feed, channel_id=-1000000000001))


async def test_one_mcp_session_closing_does_not_disconnect_another():
    provider = TelegramHistoryProvider(load_settings(ROOT / "config.yaml"))
    disconnected = []

    async def disconnect():
        disconnected.append(True)

    provider.disconnect = disconnect
    async with provider.session():
        async with provider.session():
            assert provider._session_users == 2
        assert provider._session_users == 1
        assert disconnected == []
    assert disconnected == [True]


def test_text_rules_capture_credit_news_and_exclude_generic_politics():
    classifier = TopicClassifier(ROOT)
    def relevant(text):
        return classifier.relevance(classifier.classify(text), "NQ1!")
    assert relevant("COREWEAVE CREDIT DEFAULT SWAPS HIT RECORD")
    assert relevant("ORACLE DEBT CONCERNS")
    assert relevant("US - CPI Y/Y 3.7%")
    assert relevant("FED'S WARSH: SKEPTICAL ABOUT PREDICTING ACTIONS")
    assert relevant("BARCLAYS: FED TO RAISE RATES IN DECEMBER")
    assert relevant("U.S. INDUSTRIAL PRODUCTION BEATS EXPECTATIONS")
    assert relevant("US SEPTEMBER CORE CPI HIGHER")
    assert not relevant("ITALY CPI HARMONISED RISES")
    assert not relevant("THE US AND AUSTRIA TO WORK ON ADVANCING PEACE")
    assert not relevant("An example of unrelated news")


async def test_provider_includes_exact_end_and_uses_original_post_time():
    configured = load_settings(ROOT / "config.yaml").for_channel("marketfeed")
    provider = TelegramHistoryProvider(configured)
    exact = Message(id=1060570, peer_id=PeerChannel(1263412188), date=AT,
                    message="Original post", views=10)
    later = Message(id=1060571, peer_id=PeerChannel(1263412188), date=AT + timedelta(seconds=1),
                    message="Too late", views=10)

    class Client:
        async def iter_messages(self, entity, offset_date):
            assert offset_date == AT + timedelta(seconds=1)
            yield later
            yield exact

    async def connect(settings):
        return Client(), object()

    provider._connect = connect
    rows = [message async for message in provider.iter_range(AT, AT)]
    assert len(rows) == 1
    assert rows[0].message_id == 1060570
    assert rows[0].message_datetime == AT
    assert rows[0].channel_id == -1001263412188


async def test_sync_reports_clamped_coverage_and_search_is_literal(tmp_path):
    registry, _, _ = services(tmp_path)
    service = registry["markettwits"]
    result = await service.search_messages("marketfeed", "%", AT.isoformat(), AT.isoformat())
    assert result["count"] == 0  # '%' is not a LIKE wildcard.
    result = await service.search_messages("marketfeed", start="2020-01-01T00:00:00Z",
                                           end="2020-01-02T00:00:00Z")
    assert result["sync"]["effective_start"] is None
    assert result["sync"]["requested_range_covered"] is False
