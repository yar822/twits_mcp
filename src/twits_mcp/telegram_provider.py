from __future__ import annotations

import os
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone

from .config import Settings
from .hashtags import extract_hashtags
from .models import ChannelMessage


class TelegramHistoryProvider:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._client = None
        self._entity = None

    async def _connect(self):
        if self._client is None:
            from telethon import TelegramClient, utils

            api_id = os.environ.get("TELEGRAM_API_ID", "").strip()
            api_hash = os.environ.get("TELEGRAM_API_HASH", "").strip()
            phone = os.environ.get("TELEGRAM_PHONE", "").strip() or None
            if not api_id or not api_hash:
                raise RuntimeError(
                    "TELEGRAM_API_ID and TELEGRAM_API_HASH are required; copy .env.example to .env"
                )
            self.settings.session_path.parent.mkdir(parents=True, exist_ok=True)
            self._client = TelegramClient(
                str(self.settings.session_path), int(api_id), api_hash
            )
            await self._client.start(phone=phone)
            self._entity = await self._client.get_entity(self.settings.channel_username)
            actual_id = utils.get_peer_id(self._entity)
            if actual_id != self.settings.channel_id:
                await self._client.disconnect()
                self._client = None
                raise RuntimeError(
                    f"Telegram channel ID mismatch: @{self.settings.channel_username} "
                    f"resolved to {actual_id}, expected {self.settings.channel_id}"
                )
        return self._client, self._entity

    async def iter_range(
        self, start: datetime, end: datetime
    ) -> AsyncIterator[ChannelMessage]:
        client, entity = await self._connect()
        # iter_messages is newest-first and offset_date is exclusive. A small
        # positive offset includes messages exactly at the requested end.
        offset = end.astimezone(timezone.utc) + timedelta(microseconds=1)
        async for message in client.iter_messages(entity, offset_date=offset):
            message_datetime = message.date.astimezone(timezone.utc)
            if message_datetime < start:
                break
            if message_datetime > end or not message.message:
                continue
            yield ChannelMessage(
                channel_id=self.settings.channel_id,
                message_id=int(message.id),
                message_datetime=message_datetime,
                text=str(message.message),
                views_count=int(message.views or 0),
                hashtags=extract_hashtags(message.message),
            )

    async def disconnect(self) -> None:
        if self._client is not None:
            await self._client.disconnect()
            self._client = None
            self._entity = None
