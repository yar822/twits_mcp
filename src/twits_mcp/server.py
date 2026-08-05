from __future__ import annotations

import argparse
from typing import Annotated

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
    datetime: Annotated[
        str | None,
        Field(
            description=(
                "ISO-8601 end time converted to UTC; a value without an offset is "
                "interpreted as UTC. Defaults to current UTC time"
            )
        ),
    ] = None,
    days: Annotated[int, Field(ge=1, le=3650, description="Calendar days to look back")] = 1,
) -> dict:
    """Return relevant MarketTwits messages, newest first.

    Relevance is defined exclusively by the instrument-to-hashtag links in
    instrument_hashtags.csv. An optional exchange prefix is discarded, and
    SI1! is treated as USDRUB. Each returned message is formatted as
    ``[22-Jul-26 19:27 UTC] message text``.
    """
    return await service.asset_twits(instrument, datetime, days)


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
