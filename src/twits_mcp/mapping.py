from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from .hashtags import normalize_hashtag


INSTRUMENT_ALIASES_PATH = Path(__file__).resolve().parents[2] / "instrument_aliases.json"


class InstrumentMapping:
    def __init__(self, path: Path):
        self.path = path

    def hashtags_for(self, instrument: str) -> tuple[str, ...]:
        key = normalize_instrument(instrument)
        if not self.path.exists():
            raise ValueError(f"mapping file does not exist: {self.path}")
        matches: list[str] = []
        for row in read_mapping_rows(self.path):
            if normalize_instrument(row["instrument"]) == key:
                tag = normalize_hashtag(row["hashtag"])
                if tag not in matches:
                    matches.append(tag)
        if not matches:
            raise ValueError(f"no hashtag mapping found for instrument: {instrument}")
        return tuple(matches)


def read_mapping_rows(path: Path) -> list[dict[str, str]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("mapping CSV must be encoded as UTF-8") from exc
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fields = [str(field or "").strip().lower() for field in (reader.fieldnames or [])]
    allowed = (["instrument", "hashtag"], ["instrument", "hashtag", "frequency"])
    if fields not in allowed:
        raise ValueError(
            "mapping CSV columns must be instrument,hashtag "
            "with optional frequency as the third column"
        )
    reader.fieldnames = fields
    return [row for row in reader if any((value or "").strip() for value in row.values())]


def normalize_instrument(value: str) -> str:
    result = (value or "").strip().upper()
    if not result:
        raise ValueError("instrument cannot be empty")
    parts = result.split(":")
    if len(parts) > 2 or any(not part for part in parts):
        raise ValueError("instrument must use SYMBOL or EXCHANGE:SYMBOL format")
    symbol = parts[-1]
    return read_instrument_aliases(INSTRUMENT_ALIASES_PATH).get(symbol, symbol)


def read_instrument_aliases(path: Path) -> dict[str, str]:
    if not path.exists():
        raise ValueError(f"instrument aliases file does not exist: {path}")
    try:
        aliases = json.loads(path.read_text(encoding="utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"instrument aliases file is not valid UTF-8 JSON: {path}") from exc
    if not isinstance(aliases, dict) or not all(
        isinstance(key, str) and isinstance(target, str)
        for key, target in aliases.items()
    ):
        raise ValueError("instrument aliases JSON must contain string-to-string mappings")
    return {
        key.strip().upper(): target.strip().upper()
        for key, target in aliases.items()
        if key.strip() and target.strip()
    }
