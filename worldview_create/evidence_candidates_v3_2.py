"""Finite direct-call candidate preparation; no inference, MCP or service actions."""
import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3
from twits_mcp.text_dedup import deduplicate_sources
from .digest_filter_v3 import digest_exclusion_reason
from .digest_filter import digest_exclusion_reason as v2_digest_exclusion_reason
from .digest_filter_v1 import digest_exclusion_reason as legacy_digest_exclusion_reason


VERSION = "asset-evidence-preparation-v3.2"
DEDUP_POLICY = {"version": "full-wording-copy-v1", "window_hours": 48, "keep": "first"}
PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_PROFILE = PROJECT / "config/worldview_construction/gold_evidence_candidates_v2_8.json"


def sha(content):
    return hashlib.sha256(content).hexdigest()


def encoded(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf8")


def instant(value):
    """Date-only/naive ISO and DD.MM.YYYY inputs mean UTC, never host time."""
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        stamp = datetime.strptime(value, "%d.%m.%Y")
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def utc(stamp):
    return stamp.isoformat().replace("+00:00", "Z")


def candidate_reason(text, profile):
    """Deliberately high-recall: determine candidates, not explained-price eligibility."""
    if not re.search(profile["asset_pattern"], text, re.I):
        return "no_asset_mention"
    policy = profile.get('digest_policy')
    digest_reason = (legacy_digest_exclusion_reason(text) if policy == 'news-digest-exclusion-v1'
                     else v2_digest_exclusion_reason(text) if policy == 'news-digest-exclusion-v2'
                     else digest_exclusion_reason(text) if policy == 'news-digest-exclusion-v3' else None)
    if digest_reason:
        return 'news_digest'
    # Do not drop a digest just because another paragraph names a Gold company.
    if "\n" not in text.strip() and re.search(profile["non_price_subject_pattern"], text.strip(), re.I):
        return "non_price_subject"
    if not re.search(profile["movement_pattern"], text, re.I):
        return "no_movement_or_price_state_cue"
    return "candidate"


def prepare_candidates(database, start, end_exclusive, output, profile_path=DEFAULT_PROFILE, batch_size=20):
    """Freeze all candidates for [start, end_exclusive); keep original full texts."""
    begin, finish = instant(start), instant(end_exclusive)
    if begin >= finish:
        raise ValueError("start must precede end_exclusive")
    if type(batch_size) is not int or batch_size < 1:
        raise ValueError("batch_size must be a positive integer")
    output, database = Path(output).resolve(), Path(database).resolve()
    if output.exists():
        raise ValueError("Use a new output directory; saved preparations are not overwritten")
    profile_bytes = Path(profile_path).read_bytes()
    profile = json.loads(profile_bytes)
    for name in ("asset_pattern", "movement_pattern", "non_price_subject_pattern"):
        re.compile(profile[name], re.I)
    candidates, audit, exclusions, source_inventory = [], [], [], []
    counts = Counter()
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
        rows = connection.execute(
            "SELECT message_id,message_datetime,message FROM messages "
            "WHERE channel_id=? AND message_datetime>=? AND message_datetime<? "
            "ORDER BY message_datetime,message_id",
            (profile["channel_id"], begin.date().isoformat(),
             (finish.date() + timedelta(days=1)).isoformat()))
        for ident, at, text in rows:
            stamp = instant(at)
            if not begin <= stamp < finish:
                continue
            source = {"source_id": f'{profile["channel"]}:{ident}', "publication_time": utc(stamp),
                      "source_text_sha256": sha(text.encode("utf8"))}
            source_inventory.append(source)
            reason = candidate_reason(text, profile)
            counts[reason] += 1
            if reason == "no_asset_mention":
                continue
            audit.append({**source, "decision": reason})
            full = {**source, "text": text,
                    "permalink": f'https://t.me/{profile["channel"]}/{ident}'}
            if reason == "candidate":
                candidates.append(full)
            else:
                exclusions.append({**full, "reason": reason})
    candidates.sort(key=lambda r: (instant(r["publication_time"]), int(r["source_id"].split(":")[-1])))
    before_dedup = len(candidates)
    candidates, duplicates = deduplicate_sources(candidates, window_hours=DEDUP_POLICY["window_hours"])
    duplicate_ids = {row["source_id"] for row in duplicates}
    for row in audit:
        if row["source_id"] in duplicate_ids:
            row["decision"] = "duplicate_within_48h"
    counts["candidate"] -= len(duplicates)
    counts["duplicate_within_48h"] = len(duplicates)
    by_day = Counter(row["publication_time"][:10] for row in candidates)
    batches = [[r["source_id"] for r in candidates[i:i + batch_size]]
               for i in range(0, len(candidates), batch_size)]
    result = {
        "pipeline_version": VERSION, "asset_profile_version": profile["version"],
        "asset": profile["asset"], "instrument": profile["instrument"], "channel": profile["channel"],
        "start_utc": utc(begin), "end_exclusive_utc": utc(finish),
        "archive_rows_in_window": len(source_inventory), "asset_mention_sources": len(audit),
        "candidate_count": len(candidates), "excluded_asset_sources": len(exclusions),
        "candidate_count_before_dedup": before_dedup, "duplicate_count": len(duplicates),
        "deduplication": DEDUP_POLICY,
        "decision_counts": dict(counts), "candidate_counts_by_day": dict(sorted(by_day.items())),
        "batch_size": batch_size, "batch_count": len(batches), "batch_sizes": list(map(len, batches)),
        "new_model_calls": 0, "status": "prepared_not_judged",
        "coverage_note": "Inventory of locally archived sources, not proof of complete Telegram coverage or semantic recall.",
    }
    report = ["# Gold evidence candidates — script filter only", "",
              f'UTC interval: [{utc(begin)}, {utc(finish)}).', "",
              f'{len(source_inventory)} archived sources; {len(audit)} Gold mentions; '
              f'{before_dedup} broad candidates; {len(duplicates)} copies skipped; '
              f'{len(candidates)} retained candidates; {len(exclusions)} other excluded Gold-mention sources.', "",
              f'Prepared batches: {result["batch_sizes"]}. No LLM requests.', "",
              "These are broad candidates, not selected concrete causes. Price-only reports, speculation, "
              "general sentiment and unrelated movements can remain. Explicit digest exclusions follow the profile's digest policy. Original sources are "
              "retained verbatim. Rule-based full-wording copies within48hours are skipped after the first; "
              "no fuzzy/semantic matching or event identity is inferred.", "",
              "## Candidates (complete original text)", ""]
    for n, row in enumerate(candidates, 1):
        report += [f'### {n}. {row["publication_time"]} — [{row["source_id"]}]({row["permalink"]})', "",
                   "```text", row["text"], "```", ""]
    report += ["## Skipped copies (first message retained)", ""]
    for row in duplicates:
        report += [f'- {row["source_id"]} → {row["duplicate_of"]} ({row["publication_time"]})']
    report += ["", "## Excluded Gold mentions (complete original text)", ""]
    for row in exclusions:
        report += [f'### [{row["source_id"]}]({row["permalink"]}) — {row["reason"]}', "",
                   row["publication_time"], "", "```text", row["text"], "```", ""]
    files = {
        "asset_profile.json": profile_bytes,
        "candidates.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in candidates).encode("utf8"),
        "asset_audit.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in audit).encode("utf8"),
        "duplicates.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in duplicates).encode("utf8"),
        "batches.json": encoded(batches), "summary.json": encoded(result),
        "REPORT.md": "\n".join(report).encode("utf8"),
    }
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        (output / name).write_bytes(content)
    manifest = {"created_at_utc": utc(datetime.now(timezone.utc)), "database": str(database),
                "digest_policy": profile.get('digest_policy'),
                "digest_filter_sha256": sha(Path(__file__).with_name('digest_filter_v3.py').read_bytes()),
                "pipeline_version": VERSION, "asset_profile_sha256": sha(profile_bytes),
                "implementation_sha256": sha(Path(__file__).read_bytes()),
                "deduplication": {**DEDUP_POLICY,
                    "implementation_sha256": sha((PROJECT / "src/twits_mcp/text_dedup.py").read_bytes())},
                "source_inventory_sha256": sha(encoded(source_inventory)),
                "files": {name: sha(content) for name, content in files.items()},
                "start_utc": utc(begin), "end_exclusive_utc": utc(finish),
                "new_model_calls": 0, "published": False}
    (output / "manifest.json").write_bytes(encoded(manifest))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=PROJECT / "data/market_twits.sqlite3")
    parser.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    parser.add_argument("--start", required=True, help="Inclusive UTC date/time")
    parser.add_argument("--end-exclusive", required=True, help="Exclusive UTC date/time")
    parser.add_argument("--batch-size", type=int, default=20)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare_candidates(args.database, args.start, args.end_exclusive,
                                       args.output, args.profile, args.batch_size), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
