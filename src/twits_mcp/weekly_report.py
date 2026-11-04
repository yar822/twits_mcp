"""Compare weekly raw-message and event counts from a fully classified cache.

Finite, read-only analysis: no Telegram calls, database writes or server startup.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter, defaultdict
from datetime import timedelta
from pathlib import Path

from .config import load_settings
from .events import VERSION, build_events
from .mapping import normalize_instrument
from .relevance import TopicClassifier, text_hash
from .storage import parse_utc


def compare_weekly(channel: str, instruments: list[str]) -> tuple[dict, dict, dict]:
    settings = load_settings().for_channel(channel)
    if settings.matching != "text":
        raise ValueError("weekly comparison requires a text-matching channel")
    assets = list(dict.fromkeys(normalize_instrument(a) for a in instruments))
    classifier = TopicClassifier(settings.project_root)
    for asset in assets:
        classifier.links_for(asset)
    weekly = defaultdict(lambda: {asset: [] for asset in assets})
    matches = {asset: {} for asset in assets}
    topics = {asset: Counter() for asset in assets}
    total = 0
    first = last = None
    with sqlite3.connect(settings.database_path.resolve().as_uri() + "?mode=ro", uri=True) as db:
        db.row_factory = sqlite3.Row
        coverage = [dict(row) for row in db.execute(
            "SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=? ORDER BY covered_from",
            (settings.channel_id,))]
        for row in db.execute("""SELECT m.message_id,m.message_datetime,m.message,
                c.fingerprint,c.input_hash,c.classification_json
                FROM messages m LEFT JOIN message_classifications c USING(channel_id,message_id)
                WHERE m.channel_id=? ORDER BY m.message_datetime,m.message_id""", (settings.channel_id,)):
            if row["fingerprint"] != classifier.fingerprint or row["input_hash"] != text_hash(row["message"]):
                raise ValueError("cache classification is stale; run the local topic classifier before reporting")
            total += 1
            first = first or row["message_datetime"]
            last = row["message_datetime"]
            classification = json.loads(row["classification_json"])
            day = parse_utc(row["message_datetime"])
            week = (day - timedelta(days=day.weekday())).date().isoformat()
            for asset in assets:
                rel = classifier.relevance(classification, asset)
                if rel is None:
                    continue
                message = {"id": row["message_id"], "ts": row["message_datetime"],
                    "text": row["message"], "channel_id": settings.channel_id,
                    "permalink": f"https://t.me/{settings.channel_username}/{row['message_id']}",
                    "relevance": rel}
                weekly[week][asset].append(message)
                matches[asset][message["id"]] = message
                topics[asset].update(t["tag"] for t in rel["matched_topics"])
    counts = []
    totals = {asset: Counter() for asset in assets}
    groups = {asset: [] for asset in assets}
    for week, data in sorted(weekly.items()):
        row = {"week_start": week}
        for asset in assets:
            result = build_events(data[asset], instrument=asset)
            dist = result["events_by_materiality"]
            summary = {"messages": len(data[asset]), "groups": result["grouped_event_count"],
                "direct_messages": sum(m["relevance"]["tier"] == "direct" for m in data[asset]),
                "macro_only_messages": sum(m["relevance"]["tier"] == "macro" for m in data[asset]),
                "medium_high_groups": dist["medium"] + dist["high"], "high_groups": dist["high"],
                "repeat_only_messages": result["repeat_only_message_count"]}
            assert sorted(i for e in result["events"] for i in e["source_ids"]) == sorted(m["id"] for m in data[asset])
            row[asset] = summary
            totals[asset].update(summary)
            groups[asset].extend(result["events"])
        if len(assets) == 2:
            left, right = ({m["id"] for m in data[a]} for a in assets)
            row["shared_messages"] = len(left & right)
        counts.append(row)
    report = {"channel": channel, "instruments": assets, "archive_message_count": total,
        "first_message": first, "last_message": last, "coverage": coverage,
        "week_basis": "Monday-Sunday UTC; grouping restarts at each week boundary; edge weeks may be partial",
        "min_relevance": "macro (direct plus macro; weak excluded)",
        "event_rules_version": VERSION, "topic_rule_version": classifier.version,
        "topic_fingerprint": classifier.fingerprint, "read_only": True,
        "totals": {a: dict(totals[a]) for a in assets},
        "topic_message_counts": {a: dict(topics[a].most_common()) for a in assets},
        "validation": "Every matched message belongs to exactly one event per asset and week",
        "aggregation_scope": "Bounded topic/actor/target event bundles; distinct statements remain facts, not independent event counts",
        "weeks": counts}
    if len(assets) == 2:
        left, right = (set(matches[a]) for a in assets)
        report["overlap"] = {"shared": len(left & right), assets[0] + "_only": len(left - right),
                             assets[1] + "_only": len(right - left)}
    return report, groups, matches


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--channel", default="marketfeed")
    parser.add_argument("--instruments", nargs="+", default=["MX1!", "SI1!"])
    parser.add_argument("--output", type=Path, default=Path("research/major/newsflow_review/mx_si_weekly_v2.json"))
    parser.add_argument("--baseline", type=Path, help="Earlier weekly report for before/after counts")
    args = parser.parse_args()
    report, groups, matches = compare_weekly(args.channel, args.instruments)
    if args.baseline:
        previous = json.loads(args.baseline.read_text(encoding="utf-8"))
        if previous.get("source", previous.get("channel")) != args.channel:
            parser.error("baseline channel differs")
        report["baseline_totals"] = previous["totals"]
        before = {r["week_start"]: r for r in previous["weeks"]}
        for row in report["weeks"]:
            row["before"] = {a: before.get(row["week_start"], {}).get(a, {}) for a in report["instruments"]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    stem = args.output.with_suffix("")
    Path(str(stem) + "_events.json").write_text(json.dumps(groups, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(str(stem) + "_messages.json").write_text(json.dumps(matches, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("weeks", "topic_message_counts")}, indent=2))
    for row in report["weeks"]:
        print(row["week_start"], " | ".join(f"{a}: {row[a]['messages']} -> {row[a]['groups']}" for a in report["instruments"]))


if __name__ == "__main__":
    main()
