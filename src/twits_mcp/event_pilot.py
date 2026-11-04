"""Read-only, offline event pilot against the local archive; never calls Telegram."""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from pathlib import Path

from .config import load_settings
from .events import build_events
from .mapping import normalize_instrument
from .relevance import TopicClassifier
from .storage import utc_iso
from .sync import parse_datetime


def run_pilot(channel: str, instrument: str, start: str, end: str) -> dict:
    settings = load_settings().for_channel(channel)
    if settings.matching != "text":
        raise ValueError("offline pilot currently supports text-matching channels")
    instrument = normalize_instrument(instrument)
    classifier = TopicClassifier(settings.project_root)
    classifier.links_for(instrument)
    start_dt, end_dt = parse_datetime(start), parse_datetime(end)
    if start_dt >= end_dt:
        raise ValueError("start must precede exclusive end")
    start, end = utc_iso(start_dt), utc_iso(end_dt)
    with sqlite3.connect(settings.database_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        coverage = db.execute("SELECT covered_from, covered_to FROM sync_coverage_ranges WHERE channel_id=? ORDER BY covered_from",
                              (settings.channel_id,)).fetchall()
        covered = start_dt
        for row in coverage:
            left, right = parse_datetime(row[0]), parse_datetime(row[1])
            if left <= covered:
                covered = max(covered, right)
        if covered < end_dt:
            raise ValueError("cache does not fully cover the requested window; pilot does not fetch history")
        rows = db.execute("SELECT * FROM messages WHERE channel_id=? AND message_datetime>=? AND message_datetime<? ORDER BY message_datetime,message_id",
                          (settings.channel_id, start, end)).fetchall()
    messages = []
    tiers = Counter()
    for row in rows:
        classification = classifier.classify(row["message"])
        match = classifier.relevance(classification, instrument)
        if not match:
            continue
        tiers[match["tier"]] += 1
        messages.append({"id": f"{settings.channel_id}:{row['message_id']}",
                         "channel_id": settings.channel_id, "ts": row["message_datetime"],
                         "text": row["message"], "raw_text": row["message"],
                         "permalink": f"https://t.me/{settings.channel_username}/{row['message_id']}",
                         "relevance": match})
    result = build_events(messages, instrument=instrument)
    result.update({"channel": channel, "instrument": instrument, "start": start,
                   "end_exclusive": end, "archive_message_count": len(rows),
                   "relevance_tiers": dict(tiers), "topic_classification_id": classifier.fingerprint,
                   "read_only": True})
    result["counts_by_view"] = {"raw": len(messages), "events_all": result["grouped_event_count"],
        "events_medium_or_high": sum(v for k, v in result["events_by_materiality"].items() if k != "low"),
        "events_high": result["events_by_materiality"]["high"]}
    raw_days = Counter(m["ts"][:10] for m in messages)
    event_days = Counter(e["first_seen"][:10] for e in result["events"])
    medium_days = Counter(e["first_seen"][:10] for e in result["events"] if e["materiality"] != "low")
    high_days = Counter(e["first_seen"][:10] for e in result["events"] if e["materiality"] == "high")
    result["daily"] = [{"date": day, "raw": count, "events_all": event_days[day],
                         "events_medium_or_high": medium_days[day], "events_high": high_days[day]}
                        for day, count in sorted(raw_days.items())]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="marketfeed")
    parser.add_argument("--instrument", default="NQ1!")
    parser.add_argument("--start", default="2026-10-12T00:00:00Z")
    parser.add_argument("--end", default="2026-10-19T00:00:00Z", help="Exclusive UTC end")
    parser.add_argument("--output", type=Path, default=Path("research/major/newsflow_review/pilot_events.json"))
    args = parser.parse_args()
    result = run_pilot(args.channel, args.instrument, args.start, args.end)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "events"}, indent=2))


if __name__ == "__main__":
    main()
