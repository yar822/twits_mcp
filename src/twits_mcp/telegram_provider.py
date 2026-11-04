from __future__ import annotations

import os
import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from .config import Settings
from .hashtags import extract_hashtags
from .models import ChannelMessage


class TelegramHistoryProvider:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = None
        self._entities = {}
        self._connect_lock = asyncio.Lock()
        self._session_lock = asyncio.Lock()
        self._session_users = 0

    @asynccontextmanager
    async def session(self):
        # FastMCP invokes its lifespan per MCP session. One client closing must
        # not disconnect Telegram while another session is downloading.
        async with self._session_lock:
            self._session_users += 1
        try:
            yield
        finally:
            async with self._session_lock:
                self._session_users -= 1
                if self._session_users == 0:
                    await self.disconnect()

    def for_channel(self, settings: Settings):
        return ChannelProvider(self, settings)

    async def _connect(self, settings: Settings | None = None):
        settings = settings or self.settings
        async with self._connect_lock:
            if self._client is None:
                from telethon import TelegramClient

                api_id = os.environ.get("TELEGRAM_API_ID", "").strip()
                api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
                phone = os.environ.get("TELEGRAM_PHONE", "").strip() or None
                if not api_id or not api_hash:
                    raise RuntimeError("TELEGRAM_API_ID and TELEGRAM_API_HASH are required")
                self.settings.session_path.parent.mkdir(parents=True, exist_ok=True)
                client = TelegramClient(str(self.settings.session_path), int(api_id), api_hash)
                try:
                    await client.start(phone=phone)
                except BaseException:
                    await client.disconnect()
                    raise
                self._client = client
            if settings.channel_id not in self._entities:
                from telethon import utils

                entity = await self._client.get_entity(settings.channel_username)
                actual_id = utils.get_peer_id(entity)
                if actual_id != settings.channel_id:
                    raise RuntimeError(
                        f"Telegram channel ID mismatch: @{settings.channel_username} "
                        f"resolved to {actual_id}, expected {settings.channel_id}"
                    )
                self._entities[settings.channel_id] = entity
            return self._client, self._entities[settings.channel_id]

    async def iter_range(
        self, start: datetime, end: datetime, settings: Settings | None = None
    ) -> AsyncIterator[ChannelMessage]:
        settings = settings or self.settings
        client, entity = await self._connect(settings)
        # Telegram serializes dates with second precision. Move a full second
        # beyond the exclusive offset and filter below for an inclusive end.
        async for message in client.iter_messages(
            entity, offset_date=end.astimezone(timezone.utc) + timedelta(seconds=1)
        ):
            message_datetime = message.date.astimezone(timezone.utc)
            if message_datetime < start:
                break
            if message_datetime > end or not message.message:
                continue
            yield ChannelMessage(
                channel_id=settings.channel_id,
                message_id=int(message.id),
                message_datetime=message_datetime,
                text=str(message.message),
                views_count=int(message.views or 0),
                hashtags=extract_hashtags(message.message),
                urls=extract_urls(message),
            )

    async def disconnect(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None
            self._entities.clear()


class ChannelProvider:
    """Bind one channel to a shared Telegram connection."""

    def __init__(self, provider: TelegramHistoryProvider, settings: Settings):
        self.provider = provider
        self.settings = settings

    def iter_range(self, start: datetime, end: datetime):
        return self.provider.iter_range(start, end, self.settings)


def extract_urls(message) -> tuple[str, ...]:
    urls = re.findall(r"https?://[^\s<>]+", message.message or "")
    # TextUrl entities carry hidden destinations; offsets for URL entities are
    # Telegram UTF-16 offsets, so use Telethon's entity-aware extraction.
    for entity, text in message.get_entities_text():
        url = getattr(entity, "url", None)
        if url:
            urls.append(url)
        elif entity.__class__.__name__ == "MessageEntityUrl":
            urls.append(text)
    return tuple(dict.fromkeys(urls))
