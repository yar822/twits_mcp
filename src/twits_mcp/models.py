from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class ChannelMessage:
    channel_id: int
    message_id: int
    message_datetime: datetime
    text: str
    views_count: int
    hashtags: tuple[str, ...]
    urls: tuple[str, ...] = ()
