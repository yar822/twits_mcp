from __future__ import annotations

import argparse
import csv
import os
import sqlite3
import tempfile
from pathlib import Path

from .config import load_settings
from .hashtags import normalize_hashtag
from .mapping import read_mapping_rows


OUTPUT_FIELDS = ("instrument", "hashtag", "frequency")


def export_hashtag_frequencies(
    database_path: Path,
    mapping_path: Path,
    output_path: Path,
) -> dict:
    frequencies = read_frequencies(database_path)
    assignments = read_assignments(output_path if output_path.exists() else mapping_path)

    mapped_rows: list[tuple[str, str, int]] = []
    assigned_tags: set[str] = set()
    seen_pairs: set[tuple[str, str]] = set()
    for instrument, hashtag in assignments:
        if hashtag not in frequencies:
            continue
        pair = (instrument, hashtag)
        if pair in seen_pairs or instrument == "UNMAPPED":
            continue
        seen_pairs.add(pair)
        assigned_tags.add(hashtag)
        mapped_rows.append((instrument, hashtag, frequencies[hashtag]))

    unmapped_rows = [
        ("UNMAPPED", hashtag, frequency)
        for hashtag, frequency in frequencies.items()
        if hashtag not in assigned_tags
    ]
    unmapped_rows.sort(key=lambda row: (-row[2], row[1]))
    rows = mapped_rows + unmapped_rows
    atomic_write_csv(output_path, rows)
    return {
        "distinct_hashtags": len(frequencies),
        "mapped_rows": len(mapped_rows),
        "unmapped_rows": len(unmapped_rows),
        "output_rows": len(rows),
        "output_path": str(output_path),
    }


def read_frequencies(database_path: Path) -> dict[str, int]:
    if not database_path.exists():
        raise FileNotFoundError(f"SQLite database does not exist: {database_path}")
    with sqlite3.connect(database_path) as connection:
        rows = connection.execute(
            """
            SELECT hashtag, COUNT(*) AS frequency
            FROM message_hashtags
            GROUP BY hashtag
            """
        ).fetchall()
    return {normalize_hashtag(hashtag): int(frequency) for hashtag, frequency in rows}


def read_assignments(path: Path) -> list[tuple[str, str]]:
    if not path.exists():
        return []
    result: list[tuple[str, str]] = []
    for row in read_mapping_rows(path):
        instrument = (row.get("instrument") or "UNMAPPED").strip().upper()
        hashtag = normalize_hashtag(row.get("hashtag") or "")
        result.append((instrument, hashtag))
    return result


def atomic_write_csv(path: Path, rows: list[tuple[str, str, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f"{path.stem}-", suffix=".tmp", dir=path.parent
    )
    os.close(fd)
    temporary_path = Path(temporary_name)
    try:
        with temporary_path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle)
            writer.writerow(OUTPUT_FIELDS)
            writer.writerows(rows)
        os.replace(temporary_path, path)
    finally:
        temporary_path.unlink(missing_ok=True)


def main() -> None:
    settings = load_settings()
    parser = argparse.ArgumentParser(
        description="Export all stored hashtags and their message frequencies"
    )
    parser.add_argument("--database", type=Path, default=settings.database_path)
    parser.add_argument(
        "--mapping",
        type=Path,
        default=settings.project_root / "instrument_hashtags.draft.csv",
        help="CSV whose instrument assignments should be preserved",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=settings.project_root / "tags" / "instrument_hashtags.draft.csv",
    )
    args = parser.parse_args()
    result = export_hashtag_frequencies(args.database, args.mapping, args.output)
    print(
        f"Exported {result['distinct_hashtags']} hashtags to {result['output_path']} "
        f"({result['mapped_rows']} mapped rows, {result['unmapped_rows']} unmapped rows)."
    )


if __name__ == "__main__":
    main()
