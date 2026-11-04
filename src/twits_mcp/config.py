from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml
from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    project_root: Path
    channel_id: int
    channel_title: str
    channel_username: str
    history_start: str
    database_path: Path
    audit_path: Path
    mapping_path: Path
    session_path: Path
    host: str
    port: int
    channels: dict[str, dict] = field(default_factory=dict)
    default_channel: str = "markettwits"
    matching: str = "hashtags"

    def for_channel(self, channel: str | None = None) -> Settings:
        key = channel or self.default_channel
        if not self.channels:
            if key != self.default_channel:
                raise ValueError(f"unknown channel: {key}")
            return self
        if key not in self.channels:
            raise ValueError(f"unknown channel: {key}; choose from {', '.join(self.channels)}")
        item = self.channels[key]
        return replace(self, channel_id=int(item["channel_id"]),
                       channel_title=str(item["channel_title"]),
                       channel_username=str(item["channel_username"]).lstrip("@"),
                       history_start=str(item["history_start"]),
                       matching=str(item.get("matching", "hashtags")), default_channel=key)


def load_settings(path: str | Path | None = None) -> Settings:
    project_root = Path(__file__).resolve().parents[2]
    load_dotenv(project_root / ".env", override=False)
    config_path = Path(path or os.environ.get("TWITS_MCP_CONFIG", project_root / "config.yaml"))
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    telegram = raw["telegram"]
    channels = telegram.get("channels", {})
    default_channel = str(telegram.get("default_channel", "markettwits"))
    if channels:
        if default_channel not in channels:
            raise ValueError("default_channel must name a configured channel")
        ids = [int(item["channel_id"]) for item in channels.values()]
        if len(ids) != len(set(ids)):
            raise ValueError("channel IDs must be unique")
        for item in channels.values():
            if item.get("matching", "hashtags") not in ("hashtags", "text"):
                raise ValueError("channel matching must be hashtags or text")
        telegram = channels[default_channel]
    storage = raw["storage"]
    mcp = raw.get("mcp", {})

    def resolve(value: str) -> Path:
        result = Path(value)
        return result if result.is_absolute() else project_root / result

    return Settings(
        project_root=project_root,
        channel_id=int(telegram["channel_id"]),
        channel_title=str(telegram["channel_title"]),
        channel_username=str(telegram["channel_username"]).lstrip("@"),
        history_start=str(telegram["history_start"]),
        database_path=resolve(storage["database"]),
        audit_path=resolve(storage["audit_csv"]),
        mapping_path=resolve(storage["mapping_csv"]),
        session_path=resolve(storage["session"]),
        host=str(mcp.get("host", "127.0.0.1")),
        port=int(mcp.get("port", 8020)),
        channels=channels,
        default_channel=default_channel,
        matching=str(telegram.get("matching", "hashtags")),
    )
