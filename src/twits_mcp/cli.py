from __future__ import annotations

import asyncio
import argparse

from .config import load_settings
from .storage import MessageStorage
from .sync_v2 import HistorySynchronizer
from .telegram_provider import TelegramHistoryProvider


async def run(channel: str | None = None) -> None:
    settings = load_settings()
    configured = settings.for_channel(channel)
    storage = MessageStorage(settings.database_path)
    provider = TelegramHistoryProvider(settings)
    try:
        result = await HistorySynchronizer(configured, provider.for_channel(configured), storage).sync_all()
        print(
            f"{configured.channel_title} sync complete: {result['fetched']} messages fetched "
            f"across {len(result['ranges'])} range(s)."
        )
    finally:
        await provider.disconnect()


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill a configured Telegram channel")
    parser.add_argument("--channel", help="Configured channel key; defaults to markettwits")
    args = parser.parse_args()
    asyncio.run(run(args.channel))


if __name__ == "__main__":
    main()
