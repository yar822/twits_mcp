from __future__ import annotations

from datetime import timedelta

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

    async def asset_twits(self, instrument: str, datetime_at: str | None, days: int) -> dict:
        instrument_key = normalize_instrument(instrument)
        if isinstance(days, bool) or not isinstance(days, int) or not 1 <= days <= 3650:
            raise ValueError("days must be an integer between 1 and 3650")
        requested_at = parse_datetime(datetime_at)
        window_start = requested_at - timedelta(days=days)
        hashtags = self.mapping.hashtags_for(instrument_key)
        sync_result = await self.synchronizer.ensure_range(window_start, requested_at)
        rows, truncated = self.storage.relevant_messages(
            self.settings.channel_id,
            hashtags,
            window_start,
            requested_at,
            self.settings.max_results,
        )
        messages = [
            f"[{parse_utc(row['message_datetime']).strftime('%d-%b-%y %H:%M')} UTC] "
            f"{row['message']}"
            for row in rows
        ]
        return {
            "instrument": instrument_key,
            "requested_at": utc_iso(requested_at),
            "days": days,
            "hashtags": list(hashtags),
            "count": len(messages),
            "truncated": truncated,
            "messages": messages,
            "sync": sync_result,
        }
