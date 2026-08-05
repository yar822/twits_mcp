from __future__ import annotations

import json
from datetime import timedelta

from .cleaning import clean_message_text
from .config import Settings
from .mapping import InstrumentMapping, normalize_instrument
from .storage import MessageStorage, parse_utc, utc_iso
from .sync import HistorySynchronizer, parse_datetime


class TwitsService:
    def __init__(
        self,
        settings: Settings,
        storage: MessageStorage,
        synchronizer: HistorySynchronizer,
        mapping: InstrumentMapping,
    ):
        self.settings = settings
        self.storage = storage
        self.synchronizer = synchronizer
        self.mapping = mapping

    async def asset_twits(
        self,
        instrument: str,
        start: str | None = None,
        end: str | None = None,
        days: int | None = 5,
        format: str = "text",
    ) -> dict:
        instrument_key = normalize_instrument(instrument)
        if days is not None and (
            isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650
        ):
            raise ValueError("days must be an integer between 1 and 3650")
        if format not in ("text", "structured"):
            raise ValueError('format must be "text" or "structured"')
        window_end = parse_datetime(end)
        if start is None:
            window_start = window_end - timedelta(days=days or 5)
        else:
            window_start = parse_datetime(start)
        if window_start > window_end:
            raise ValueError("start must not be later than end")
        hashtags = self.mapping.hashtags_for(instrument_key)
        sync_result = await self.synchronizer.ensure_range(window_start, window_end)
        rows, truncated = self.storage.relevant_messages(
            self.settings.channel_id,
            hashtags,
            window_start,
            window_end,
            limit=None,
        )
        if format == "structured":
            messages = [
                {
                    "id": f"{self.settings.channel_id}:{row['message_id']}",
                    "ts": utc_iso(parse_utc(row["message_datetime"])),
                    "text": clean_message_text(row["message"], remove_hashtags=True),
                    "hashtags": list(json.loads(row["hashtags_json"])),
                }
                for row in rows
            ]
        else:
            messages = [
                f"[{parse_utc(row['message_datetime']).strftime('%d-%b-%y %H:%M')} UTC] "
                f"{clean_message_text(row['message'])}"
                for row in rows
            ]
        return {
            "instrument": instrument_key,
            "start": utc_iso(window_start),
            "end": utc_iso(window_end),
            "days": days if start is None else None,
            "format": format,
            "hashtags": list(hashtags),
            "count": len(messages),
            "truncated": truncated,
            "messages": messages,
            "sync": sync_result,
        }
