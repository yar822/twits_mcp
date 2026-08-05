from __future__ import annotations

import os
from dataclasses import dataclass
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
    max_results: int
    host: str
    port: int


def load_settings(path: str | Path | None = None) -> Settings:
    project_root = Path(__file__).resolve().parents[2]
    load_dotenv(project_root / ".env", override=False)
    config_path = Path(path or os.environ.get("TWITS_MCP_CONFIG", project_root / "config.yaml"))
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    telegram = raw["telegram"]
    storage = raw["storage"]
    query = raw.get("query", {})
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
        max_results=int(query.get("max_results", 1000)),
        host=str(mcp.get("host", "127.0.0.1")),
        port=int(mcp.get("port", 8020)),
    )
