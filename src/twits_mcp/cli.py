from __future__ import annotations

import asyncio

from .config import load_settings
from .storage import MessageStorage
from .sync import HistorySynchronizer
from .telegram_provider import TelegramHistoryProvider


async def run() -> None:
    settings = load_settings()
    storage = MessageStorage(settings.database_path)
    provider = TelegramHistoryProvider(settings)
    try:
        result = await HistorySynchronizer(settings, provider, storage).sync_all()
        print(
            f"MarketTwits sync complete: {result['fetched']} messages fetched "
            f"across {len(result['ranges'])} range(s)."
        )
    finally:
        await provider.disconnect()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
