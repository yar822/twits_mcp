"""Pattern and read-only archive contract for construction background."""
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
import sqlite3

import pytest

from worldview_create.background import explanation_spans, get_asset_background
from twits_mcp.config import load_settings
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.models import ChannelMessage
from twits_mcp.service import TwitsService
from twits_mcp.storage import MessageStorage


@pytest.mark.parametrize("text", [
    "Spot Gold falls over 1%, to $4,551.10.",
    "Gold extends losses to nearly 2%.",
    "Gold down nearly 3%, to $4,464.15.",
    "Gold falls after reaching a record.",
    "Gold fell 3%. The dollar rose after hawkish Fed comments.",
    "Gold falls 1%.\nOil rises because of supply disruptions.",
    "Gold bars found after police raid on former prosecutor.",
    "Gold could fall because of higher yields.",
    "Gold is expected to rally after Fed rate cuts.",
])
def test_price_only_and_unrelated_reports_are_excluded(text):
    assert explanation_spans(text, "GC1!") == []


@pytest.mark.parametrize("text", [
    "Gold fell as hawkish comments lifted yields.",
    "Gold finds support after a 3% selloff driven by Warsh’s hawkish policy stance.",
    "Market News Digest: Hawkish Warsh comments drove Fed repricing and higher yields, while Gold fell.",
    "• Fed repricing hits bonds and gold — 2Y Treasury yield jumped to 4.33% as spot gold fell below $4,500/oz",
    "Higher yields pushed gold lower.",
    "Gold remained unchanged despite hawkish Fed comments.",
    "Золото падает на фоне роста доходности облигаций.",
    "Markets digest\nOil rose 2%. Gold declined because of higher yields. Stocks were steady.",
])
def test_explanations_include_digests_retrospective_and_counterexamples(text):
    spans = explanation_spans(text, "GC1!")
    assert spans
    assert all(text[s["start"]:s["end"]] == s["text"] for s in spans)


@pytest.mark.parametrize("instrument,text", [
    ("BTCUSD", "Bitcoin fell because of ETF outflows."),
    ("BRN1!", "Brent rose on fears over supply disruptions."),
    ("NQ1!", "Nasdaq fell amid rising yields."),
    ("MX1!", "IMOEX rallied after rate cuts."),
    ("USDRUB", "The ruble fell due to sanctions."),
])
def test_supported_assets(instrument, text):
    assert explanation_spans(text, instrument)


def archive(tmp_path):
    storage = MessageStorage(tmp_path / "archive.sqlite3")
    rows = [
        (1, "2026-08-28T00:00:00Z", "Gold fell because of higher yields."),
        (2, "2026-08-28T00:00:00.000001Z", "Gold fell 1%."),
        (3, "2026-08-28T23:59:59.999999Z", "Digest: Gold fell as Fed policy lifted yields."),
        (4, "2026-08-29T00:00:00Z", "Gold finds support after a selloff driven by hawkish policy."),
        (5, "2026-08-31T00:34:05Z", "Gold finds support after a 3% selloff driven by Warsh’s hawkish policy stance."),
    ]
    storage.upsert_messages([
        ChannelMessage(channel, ident, datetime.fromisoformat(stamp), text, 1, (), ())
        for channel in (-1001263412188, -1001203560567) for ident, stamp, text in rows])
    storage.extend_coverage(-1001263412188, datetime(2026, 8, 28, tzinfo=timezone.utc),
                            datetime(2026, 9, 1, tzinfo=timezone.utc))
    return storage


def query(storage, **kwargs):
    args = dict(database=storage.database_path, instrument="GC1!", channel="marketfeed",
                channel_id=-1001263412188, username="marketfeed", start="2026-08-28T00:00:00Z",
                end="2026-08-31T23:59:59.999999Z", as_of="2026-09-01T00:00:00Z", version="v1")
    args.update(kwargs)
    return get_asset_background(**args)


def test_cutoffs_offsets_channel_and_no_archive_changes(tmp_path):
    storage = archive(tmp_path)
    with sqlite3.connect(storage.database_path) as c:
        before = list(c.iterdump())
    result = query(storage, start="2026-08-28T03:00:00+03:00", as_of="2026-08-29T00:00:00Z")
    assert [m["id"] for m in result["messages"]] == ["-1001263412188:3", "-1001263412188:1"]
    assert result["coverage"]["complete"]
    assert result["new_model_calls"] == result["telegram_fetches"] == 0
    assert result["start"] == "2026-08-28T00:00:00Z"
    # Inclusive end and exclusive as_of differ at exactly the same timestamp.
    assert query(storage, end="2026-08-28T00:00:00Z")["count"] == 1
    assert query(storage, as_of="2026-08-28T00:00:00Z")["count"] == 0
    assert query(storage)["count"] == 4  # Later explanation is eligible only when published.
    with sqlite3.connect(storage.database_path) as c:
        assert list(c.iterdump()) == before


def test_gaps_and_empty_effective_window(tmp_path):
    storage = archive(tmp_path)
    result = query(storage, start="2026-08-27T00:00:00Z")
    assert not result["coverage"]["complete"]
    assert result["coverage"]["gaps"] == [{"start": "2026-08-27T00:00:00Z", "end": "2026-08-27T23:59:59.999999Z"}]
    assert query(storage, as_of="2026-08-27T00:00:00Z")["coverage"]["effective_end"] is None


def test_service_uses_selected_channel_and_normalization_without_sync(tmp_path):
    storage = archive(tmp_path)
    settings = replace(load_settings(Path(__file__).resolve().parents[1] / "config.yaml"),
                       database_path=storage.database_path)

    class NoSync:
        def __getattr__(self, name):
            raise AssertionError("Background must not synchronize or classify")

    services = {key: TwitsService(settings.for_channel(key), storage, NoSync(),
                                InstrumentMapping(settings.mapping_path)) for key in settings.channels}
    for service in services.values():
        service.channel_services = services
    result = services["markettwits"].get_asset_background(
        "COMEX:GC1!", "marketfeed", "2026-08-28", "2026-08-29", "2026-08-29", "v1")
    assert result["instrument"] == "GC1!" and result["channel"] == "marketfeed"
    assert result["count"] == 2
    with pytest.raises(ValueError, match="unknown channel"):
        services["markettwits"].get_asset_background("GC1!", "unknown", "2026-08-28", "2026-08-29", "2026-08-29")
    with pytest.raises(ValueError, match="channel"):
        services["markettwits"].get_asset_background("GC1!", "", "2026-08-28", "2026-08-29", "2026-08-29")


@pytest.mark.parametrize("kwargs", [
    {"instrument": "UNKNOWN"}, {"start": "bad"}, {"end": "2026-08-01"}, {"as_of": ""},
])
def test_invalid_requests(tmp_path, kwargs):
    with pytest.raises(ValueError):
        query(archive(tmp_path), **kwargs)


async def test_mcp_background_schema_and_call_without_server_or_network(tmp_path, monkeypatch):
    import importlib.util
    import json
    import socket
    from twits_mcp import config

    storage = archive(tmp_path)
    root = Path(__file__).resolve().parents[1]
    settings = replace(config.load_settings(root / "config.yaml"), database_path=storage.database_path)
    monkeypatch.setattr(config, "load_settings", lambda: settings)

    def no_network(*args, **kwargs):
        pytest.fail("Background must not contact Telegram or an LLM")

    monkeypatch.setattr(socket, "create_connection", no_network)
    spec = importlib.util.spec_from_file_location("twits_mcp._background_test_server", root / "src/twits_mcp/server.py")
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    tools = {t.name: t for t in await server.mcp.list_tools()}
    assert set(tools["get_asset_background"].inputSchema["required"]) == {"instrument", "channel", "start", "end", "as_of"}
    result = await server.mcp.call_tool("get_asset_background", {
        "instrument": "GC1!", "channel": "marketfeed", "start": "2026-08-28T00:00:00Z",
        "end": "2026-08-31T23:59:59.999999Z", "as_of": "2026-08-29T00:00:00Z", "version": "v1"})
    body = json.loads(result[0].text)
    assert body["count"] == 2
    assert body["new_model_calls"] == body["telegram_fetches"] == 0
