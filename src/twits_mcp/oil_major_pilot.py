"""Finite oil major-view replay against cached history. No server or collector."""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
from datetime import timedelta
from pathlib import Path

from .config import load_settings
from .oil_major import OilMajorJudge, PROMPT_VERSION, major_view
from .relevance import TopicClassifier, text_hash
from .storage import parse_utc, utc_iso
from .sync import parse_datetime


def cached_messages(start, end, context_hours=72, *, instrument="BRN1!"):
    settings = load_settings().for_channel("marketfeed")
    classifier = TopicClassifier(settings.project_root)
    context_start = start - timedelta(hours=context_hours)
    messages = []
    with sqlite3.connect(settings.database_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        coverage = db.execute("SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=? ORDER BY covered_from", (settings.channel_id,)).fetchall()
        covered = context_start
        for left, right in coverage:
            if parse_utc(left) <= covered:
                covered = max(covered, parse_utc(right))
        if covered < end:
            raise ValueError("Cache lacks requested history/context; pilot never fetches Telegram")
        for row in db.execute("""SELECT m.*,c.fingerprint,c.input_hash,c.classification_json FROM messages m
            LEFT JOIN message_classifications c USING(channel_id,message_id)
            WHERE m.channel_id=? AND message_datetime>=? AND message_datetime<=? ORDER BY message_datetime,message_id""",
            (settings.channel_id, utc_iso(context_start), utc_iso(end))):
            if row["fingerprint"] != classifier.fingerprint or row["input_hash"] != text_hash(row["message"]):
                raise ValueError("Topic cache is stale; refresh locally before judging")
            classification = json.loads(row["classification_json"])
            relevance = classifier.relevance(classification, instrument)
            if relevance:
                messages.append({"id": f"{settings.channel_id}:{row['message_id']}", "ts": row["message_datetime"],
                    "text": row["message"], "raw_text": row["message"], "relevance": relevance,
                    "channel": "marketfeed", "channel_id": settings.channel_id,
                    "permalink": f"https://t.me/{settings.channel_username}/{row['message_id']}"})
    return settings, messages


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Explicitly allow paid calls on cache misses")
    parser.add_argument("--start", default="2026-10-12T00:00:00Z")
    parser.add_argument("--end", default="2026-10-19T00:00:00Z", help="Exclusive end")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if not args.live:
        parser.error("--live is required; use OIL_MAJOR_MAX_CALLS=0 for a cache-only replay")
    start, exclusive_end = parse_datetime(args.start), parse_datetime(args.end)
    if not timedelta(0) < exclusive_end - start <= timedelta(days=7):
        parser.error("pilot range must be positive and at most seven days")
    end = exclusive_end - timedelta(microseconds=1)
    settings = load_settings().for_channel("marketfeed")
    judge = OilMajorJudge(settings.database_path.with_name("oil_major.sqlite3"))
    _, messages = cached_messages(start, end, judge.config.context_hours)
    def progress(done, total, cost):
        print(f"judged {done}/{total}; new metered cost USD {cost:.6f}", flush=True)
    result = asyncio.run(major_view(messages, start, end, judge, progress))
    daily = {}
    for decision in result["decisions"]:
        day = decision["ts"][:10]
        row = daily.setdefault(day, {"raw": 0, "major": 0, "minor": 0, "pending": 0})
        row["raw"] += 1
        row["major" if decision["major"] is True else "minor" if decision["major"] is False else "pending"] += 1
    result.update({"instrument": "BRN1!", "channel": "marketfeed", "start": utc_iso(start),
                   "end_exclusive": utc_iso(exclusive_end), "daily": daily,
                   "news_database_read_only": True, "judge_cache": str(judge.cache.path)})
    output = args.output or settings.project_root / f"research/major/newsflow_review/oil_major_pilot_{PROMPT_VERSION}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"major_summary": result["major_summary"], "daily": daily}, indent=2))


if __name__ == "__main__":
    main()
