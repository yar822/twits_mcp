import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from twits_mcp.events import build_events, identity, same_fact
from twits_mcp.market_events import flow_period, period


def message(i, text, minutes=0, channel="marketfeed"):
    return {"id": i, "channel": channel, "text": text,
            "ts": (datetime(2026, 10, 15, 12, tzinfo=timezone.utc) + timedelta(minutes=minutes)).isoformat(),
            "permalink": f"https://t.me/{channel}/{i}"}


@pytest.mark.parametrize("a,b", [
    ("EIA CRUDE INVENTORIES ACTUAL 3.5M FORECAST 2M", "API CRUDE INVENTORIES ACTUAL 3.5M FORECAST 2M"),
    ("EIA CRUDE INVENTORIES ACTUAL 3.5M", "EIA GASOLINE INVENTORIES ACTUAL 3.5M"),
    ("GOLD RESERVES RISE 25 TONNES", "GOLD RESERVES RISE 25 KG"),
    ("BITCOIN ETF INFLOWS $25M", "BITCOIN ETF INFLOWS $25B"),
    ("BITCOIN ETF INFLOWS $25M", "BITCOIN ETF OUTFLOWS $25M"),
    ("EIA CRUDE INVENTORIES ACTUAL .15M", "EIA CRUDE INVENTORIES ACTUAL 15M"),
    ("EIA CRUDE ACTUAL 1M FORECAST 2M PREVIOUS 3M", "EIA CRUDE ACTUAL 1M PREVIOUS 2M FORECAST 3M"),
    ("IRAN SAYS HORMUZ IS OPEN FOR SHIPPING AND TRANSIT TO INTERNATIONAL PARTNERS", "IRAN SAYS HORMUZ IS CLOSED FOR SHIPPING AND TRANSIT TO INTERNATIONAL PARTNERS"),
    ("CHINA GOLD HOLDINGS ROSE TO 250 TONNES IN AUGUST", "POLAND GOLD HOLDINGS ROSE TO 250 TONNES IN AUGUST"),
    ("BITCOIN LONGS LIQUIDATED $250M", "BITCOIN SHORTS LIQUIDATED $250M"),
    ("SEC APPROVES SPOT BITCOIN ETF OPTIONS", "SEC APPROVES SPOT BITCOIN ETF STAKING"),
])
def test_metric_publisher_scale_direction_and_status_are_protected(a, b):
    assert not same_fact(a, b)


def test_oil_inventory_publisher_and_reserve_agency_remain_separate():
    msgs = [message(1, "EIA CRUDE INVENTORIES ACTUAL -8.557M FORECAST 0.15M"),
            message(2, "EIA GASOLINE INVENTORIES ACTUAL 3.518M FORECAST -0.911M", 1),
            message(3, "EIA CRUDE CUSHING INVENTORIES ACTUAL 1.862M", 2),
            message(4, "API CRUDE INVENTORIES ACTUAL -11.12M FORECAST 1.9M"),
            message(5, "IEA RELEASES 400 MILLION BARRELS FROM EMERGENCY STOCKS"),
            message(6, "US SPR RELEASES 172 MILLION BARRELS FROM STRATEGIC RESERVES")]
    result = build_events(msgs, instrument="BRN1!")
    assert result["grouped_event_count"] == 4
    eia = next(e for e in result["events"] if 1 in e["source_ids"])
    assert eia["source_ids"] == [1, 2, 3]
    assert len(eia["facts"]) == 3 and eia["materiality"] == "high"
    assert all(u["new_fact_indices"] for u in eia["updates"])


def test_hormuz_reversal_fixed_windows_channels_and_named_sites():
    msgs = [message(1, "IRAN: STRAIT OF HORMUZ IS CLOSED TO SHIPPING"),
            message(2, "IRAN: STRAIT OF HORMUZ IS OPEN TO SHIPPING", 10),
            message(3, "IRAN: STRAIT OF HORMUZ IS OPEN TO SHIPPING", 15),
            message(4, "IRAN: STRAIT OF HORMUZ IS CLOSED TO SHIPPING", 125),
            message(5, "IRAN: STRAIT OF HORMUZ IS OPEN TO SHIPPING", channel="other")]
    result = build_events(msgs, instrument="BRN1!")
    event = next(e for e in result["events"] if 1 in e["source_ids"])
    assert event["source_ids"] == [1, 2, 3]
    assert len(event["facts"]) == 2
    assert event["updates"][1]["new_fact_indices"] == [1]
    assert event["updates"][2]["repeat_only"]
    assert result["grouped_event_count"] == 3
    assert identity("DRONES ATTACK RAS TANURA IN SAUDI ARABIA", "BRN1!")[0] != identity(
        "DRONES ATTACK JUBAIL IN SAUDI ARABIA", "BRN1!")[0]


def test_gold_official_and_research_estimates_periods_and_price_market():
    keys = [identity(text, "GC1!")[0] for text in [
        "PBOC: CHINA GOLD RESERVES RISE BY 25 TONNES IN AUGUST",
        "GOLDMAN ON GOLD: ESTIMATES CENTRAL BANK PURCHASES OF 79 TONNES IN AUGUST",
        "GOLDMAN ON GOLD: ESTIMATES CENTRAL BANK PURCHASES OF 79 TONNES IN SEPTEMBER",
        "SPOT GOLD TRADES ABOVE $4200", "COMEX GOLD FUTURES TRADE ABOVE $4200"]]
    assert len(set(keys)) == 5
    assert period("US BITCOIN ETFS HAD INFLOWS ON AUGUST 19, HIGHEST SINCE MAY 4") == "august19"
    assert period("US BITCOIN ETFS HAD THEIR LARGEST INFLOWS SINCE OCTOBER 6, 2025") == "unspecified"
    assert flow_period("US BITCOIN ETFS ATTRACT $3.5B IN AUGUST INFLOWS") == "month-aug"
    assert flow_period("US BITCOIN ETFS ATTRACT $3.5B ON MONDAY") == "day-monday"


def test_crypto_incident_treasury_forecast_and_etf_product_separation():
    btc = "BTCUSD"
    assert identity("BINANCE HALTS WITHDRAWALS AFTER A HACK", btc)[0] != identity("BYBIT HALTS WITHDRAWALS AFTER A HACK", btc)[0]
    assert identity("STRATEGY BUYS 250 BITCOIN", btc)[0] != identity("METAPLANET BUYS 250 BITCOIN", btc)[0]
    assert identity("SEC APPROVES BLACKROCK SPOT BITCOIN ETF", btc)[0] != identity("SEC APPROVES BLACKROCK BITCOIN ETF OPTIONS", btc)[0]
    assert identity("CITI RAISES BITCOIN TARGET TO $113000 ON ETF INFLOWS", btc)[0].startswith("crypto:forecast:")
    assert identity("SAYLOR PREDICTS BITCOIN WILL HIT $100000", btc)[0].startswith("crypto:forecast:")
    # An unrelated oil quote containing 'US' and '10-year' is not a Treasury release.
    assert not identity("US GOLD HITS 10-YEAR HIGH", "GC1!")[0].startswith("macro:us-treasury:")


def test_regional_rules_are_opt_in_by_asset_and_mixed_digests_stay_separate():
    text = "EIA CRUDE INVENTORIES ACTUAL 3M"
    assert identity(text, "BRN1!")[0].startswith("oil:inventory:")
    assert not identity(text, "MX1!")[0].startswith("oil:")
    assert identity("Market News Digest: EIA CRUDE INVENTORIES ACTUAL 3M", "BRN1!")[0] == "mixed"


def test_real_archive_components_flows_and_purchase_updates_survive():
    rows = json.loads((Path(__file__).parent / "fixtures/marketfeed_commodity_events.json").read_text(encoding="utf-8"))
    by_id = {m["id"]: m for m in rows}
    oil = build_events([by_id[i] for i in (1058238, 1058239, 1058241, 1058941, 1058944, 1058945, 1058946)], instrument="BRN1!")
    assert oil["grouped_event_count"] == 2  # API and EIA remain separate releases
    eia = next(e for e in oil["events"] if 1058941 in e["source_ids"])
    assert eia["message_count"] == 4 and len(eia["facts"]) == 4
    assert all(u["new_fact_indices"] for u in eia["updates"])
    gold = build_events([by_id[i] for i in (1060315, 1060316, 1060318, 1060320)], instrument="GC1!")
    group, = gold["events"]
    assert group["message_count"] == 4
    assert any("79 TONNES" in f["text"] for f in group["facts"])
    assert any("25 TONNES" in f["text"] for f in group["facts"])
    assert next(u for u in group["updates"] if u["source_id"] == 1060316)["repeat_only"]
    btc = build_events([by_id[i] for i in (1060210, 1060211, 1060212, 1060216, 1060218)], instrument="BTCUSD")
    group, = btc["events"]
    assert group["message_count"] == 5
    assert any("848,517" in f["text"] for f in group["facts"])
    assert next(u for u in group["updates"] if u["source_id"] == 1060218)["new_fact_indices"]
    assert any("$3 BILLION" in f["text"] for f in group["facts"])
    corrected = build_events([by_id[i] for i in (1021707, 1021708)], instrument="BTCUSD")
    assert corrected["grouped_event_count"] == 2  # distinct reporting dates, same dollar amount
    for result in (oil, gold, btc, corrected):
        assert sum(e["message_count"] for e in result["events"]) == result["raw_message_count"]


def test_real_hormuz_opening_does_not_suppress_continuing_blockade():
    rows = json.loads((Path(__file__).parent / "fixtures/marketfeed_commodity_events.json").read_text(encoding="utf-8"))
    selected = [m for m in rows if m["id"] in {938324, 938389, 938391, 938397}]
    event, = build_events(selected, instrument="BRN1!")["events"]
    assert event["message_count"] == 4
    update = next(u for u in event["updates"] if u["source_id"] == 938391)
    assert update["new_fact_indices"]
    assert any("BLOCKADE WILL REMAIN" in event["facts"][i]["text"] for i in update["new_fact_indices"])
    assert event["first_seen"] == "2026-04-17T12:51:25Z"
