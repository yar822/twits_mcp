from __future__ import annotations

import asyncio
import sqlite3
from datetime import datetime, timezone

from .config import Settings
from .models import ChannelMessage
from .relevance import TopicClassifier
from .storage import DownloadAuditLog, MessageStorage, utc_iso


class HistorySynchronizer:
    def __init__(self, settings: Settings, provider, storage: MessageStorage):
        self.settings = settings
        self.provider = provider
        self.storage = storage
        self.audit = DownloadAuditLog(settings.audit_path)
        self._sync_lock = asyncio.Lock()

    async def ensure_range(self, start: datetime, end: datetime) -> dict:
        # Recheck coverage inside the lock so concurrent MCP calls do not fetch
        # the same missing interval twice.
        async with self._sync_lock:
            return await self._ensure_range(start, end)

    async def _ensure_range(self, start: datetime, end: datetime) -> dict:
        requested_start, requested_end = start, end
        now = datetime.now(timezone.utc)
        end = min(end, now)
        history_start = parse_datetime(self.settings.history_start)
        start = max(start, history_start)
        bounds = {
            "effective_start": utc_iso(start) if start <= end else None,
            "effective_end": utc_iso(end) if start <= end else None,
            "requested_range_covered": start <= end and start == requested_start and end == requested_end,
        }
        if start > end:
            return {"fetched": 0, "ranges": [], **bounds}

        ranges = self.storage.missing_ranges(self.settings.channel_id, start, end)

        total = 0
        for range_start, range_end in ranges:
            total += await self._fetch_range(range_start, range_end)
        # Process only after complete ranges: Telegram streams newest-first and
        # commits raw batches before older originals from that range arrive.
        duplicate_filter = await asyncio.to_thread(
            self.storage.process_duplicate_pending, self.settings.channel_id)
        result = {
            **bounds,
            "fetched": total,
            "ranges": [
                {"from": utc_iso(value[0]), "to": utc_iso(value[1])}
                for value in ranges
            ],
        }
        if duplicate_filter['status'] != 'not_enabled':
            result['duplicate_filter'] = duplicate_filter
        # Optional materialization is installed by the finite historical backfill.
        # A normalization failure never rolls back acquired originals/filter flags.
        # It remains pending and normalized reads fail until a successful drain.
        if ranges:
            from .message_search_store_v1 import drain as drain_normalization, enabled as normalization_enabled
            try:
                if await asyncio.to_thread(normalization_enabled, self.storage.database_path):
                    normalization = await asyncio.to_thread(drain_normalization, self.storage.database_path,
                                                           self.settings.channel_id, self.settings.default_channel)
                    result['normalization'] = normalization
            except (ValueError, OSError, RuntimeError, ImportError, sqlite3.Error) as error:
                result['normalization'] = {'status': 'deferred', 'detail': str(error)}
        project = getattr(self.settings, 'project_root', None)
        if project is not None and duplicate_filter['status'] == 'idle' and duplicate_filter.get('processed_total', 0):
            from .gold_story_archive_index import refresh_if_present
            index_refresh = await asyncio.to_thread(refresh_if_present, project,
                                                    self.storage.database_path, self.settings.channel_id)
            if index_refresh is not None:
                result['story_archive_index'] = index_refresh
        return result

    async def sync_all(self) -> dict:
        return await self.ensure_range(
            parse_datetime(self.settings.history_start), datetime.now(timezone.utc)
        )

    async def _fetch_range(self, start: datetime, end: datetime) -> int:
        stored_count = 0
        batch: list[ChannelMessage] = []
        self.storage.duplicate_download_fence(self.settings.channel_id, start, end, 'active')
        try:
            async for message in self.provider.iter_range(start, end):
                batch.append(message)
                if len(batch) >= 500:
                    self.storage.upsert_messages(batch)
                    stored_count += len(batch)
                    batch.clear()
            self.storage.upsert_messages(batch)
            stored_count += len(batch)
            batch.clear()
            if self.settings.matching == "text":
                self.storage.ensure_topics(self.settings.channel_id, start, end,
                                           TopicClassifier(self.settings.project_root))
            self.storage.extend_coverage(self.settings.channel_id, start, end)
            self.storage.duplicate_download_fence(self.settings.channel_id, start, end, 'finished')
        except BaseException:
            # Telegram backfills can be interrupted after many batches. Preserve
            # the final partial batch and log what was actually committed. A
            # failed range is deliberately not marked covered, so rerunning is
            # safe and resumes through idempotent upserts.
            if batch:
                try:
                    self.storage.upsert_messages(batch)
                    stored_count += len(batch)
                    batch.clear()
                except Exception:
                    pass
            self.storage.duplicate_download_fence(self.settings.channel_id, start, end, 'interrupted')
            self._record(stored_count, "failure")
            raise
        self._record(stored_count, "success")
        return stored_count

    def _record(self, count: int, status: str) -> None:
        message_id, message_datetime = self.storage.newest_message(self.settings.channel_id)
        self.audit.record(
            self.settings.channel_id,
            message_id,
            message_datetime,
            count,
            status,
        )


def parse_datetime(value: str | None) -> datetime:
    """Return a UTC-aware datetime; naive inputs are interpreted as UTC."""
    if not value:
        return datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("timestamp must be an ISO-8601 value") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)
