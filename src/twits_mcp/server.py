from __future__ import annotations

import argparse
from typing import Annotated, Literal

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from .config import load_settings
from .mapping import InstrumentMapping
from .service import TwitsService
from .storage import MessageStorage
from .sync import HistorySynchronizer
from .telegram_provider import TelegramHistoryProvider


settings = load_settings()
storage = MessageStorage(settings.database_path)
provider = TelegramHistoryProvider(settings)
synchronizer = HistorySynchronizer(settings, provider, storage)
service = TwitsService(settings, storage, synchronizer, InstrumentMapping(settings.mapping_path))

mcp = FastMCP(
    name="MarketTwits Telegram Archive",
    instructions=(
        "Search locally archived @markettwits messages using the instrument-to-hashtag "
        "mapping CSV. Missing date ranges are fetched from Telegram automatically."
    ),
)


@mcp.tool()
async def asset_twits(
    instrument: Annotated[
        str,
        Field(
            description=(
                "Market instrument from instrument_hashtags.csv, optionally using "
                "EXCHANGE:SYMBOL. SI1! is treated as USDRUB"
            )
        ),
    ],
    start: Annotated[
        str | None,
        Field(
            description=(
                "Inclusive ISO-8601 UTC window start. Values without an offset are "
                "interpreted as UTC. When omitted, start is end minus days"
            )
        ),
    ] = None,
    end: Annotated[
        str | None,
        Field(
            description=(
                "Inclusive ISO-8601 UTC window end. Values without an offset are "
                "interpreted as UTC. Defaults to current UTC time"
            )
        ),
    ] = None,
    days: Annotated[
        int | None,
        Field(ge=1, le=3650, description="Legacy lookback used only when start is omitted"),
    ] = 5,
    format: Annotated[
        Literal["text", "structured"],
        Field(description="Text output or structured message objects"),
    ] = "text",
) -> dict:
    """Return relevant MarketTwits messages, newest first.

    Relevance is defined exclusively by the instrument-to-hashtag links in
    instrument_hashtags.csv. An optional exchange prefix is discarded, and
    SI1! is treated as USDRUB. Both range boundaries are inclusive.
    Text messages use ``[22-Jul-26 19:27 UTC] message text``; structured messages
    contain a stable ID, ISO-8601 UTC timestamp, cleaned body, and hashtags.
    """
    return await service.asset_twits(instrument, start, end, days, format)


def main() -> None:
    parser = argparse.ArgumentParser(description="MarketTwits archive MCP server")
    parser.add_argument(
        "transport", choices=["stdio", "streamable-http"], default="stdio", nargs="?"
    )
    parser.add_argument("--host", default=settings.host)
    parser.add_argument("--port", type=int, default=settings.port)
    args = parser.parse_args()
    if args.transport == "stdio":
        mcp.run()
    else:
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
