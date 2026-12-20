"""Freeze a high-recall exchange-rate candidate review inventory without inference."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
import time

from twits_mcp.message_matching_v2 import compile_rules, hits
from twits_mcp.message_reader import load_messages
from twits_mcp.workflow_settings import digest, encoded, read

from .background_exchange_rate_candidates_v1 import monthly_bounds


def stable_read(database, **options):
    transient = ("Message filtering pending", "Source eligibility changed during shared reading",
                 "Source download incomplete")
    for attempt in range(6):
        try:
            return load_messages(database, **options)
        except ValueError as exc:
            if attempt == 5 or not str(exc).startswith(transient):
                raise
            time.sleep(2 * (attempt + 1))


def summarize_rows(rows, principal_routes):
    counts = Counter()
    for row in rows:
        routes = set(row["retrieval_routes"])
        counts.update(routes)
        if routes.intersection(principal_routes):
            counts["principal_union"] += 1
    return dict(counts)


def scan_source(profile, source, database):
    contract = profile["sources"][source]
    pin = profile["normalizer_id"]
    compiled = compile_rules(contract["topics"], normalizer_id=pin)
    candidates, windows = [], []
    for start, end in monthly_bounds(profile["start_utc"], contract["end_exclusive_utc"]):
        result = stable_read(database, source_name=source, channel_id=contract["channel_id"],
                             start=start, end_exclusive=end, normalized=True, normalizer_id=pin)
        provenance = result["provenance"]
        windows.append({key: provenance[key] for key in ("start_utc", "end_exclusive_utc", "counts",
                        "loader_version", "loader_sha256", "reader_version", "reader_sha256",
                        "policy_hash", "build_id", "inventory_sha256", "normalization")})
        for row in result["messages"]:
            routes = hits(row, compiled)
            if routes:
                candidates.append({**row, "retrieval_routes": routes})
    if len({r["source_id"] for r in candidates}) != len(candidates):
        raise ValueError(f"{source} review windows overlap")
    return candidates, {"routes": summarize_rows(candidates, profile["principal_routes"]),
                        "windows": windows, "compiled": compiled}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--source", required=True, choices=["markettwits", "marketfeed"])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    profile = read(args.profile)
    rows, evidence = scan_source(profile, args.source, args.database)
    args.output.mkdir(parents=True, exist_ok=True)
    content = encoded(rows)
    path = args.output / f"{args.source}_typed_matches.json"
    with path.open("xb") as file:
        file.write(content)
    out = {"source": args.source, "candidate_count": len(rows),
           "created_at_utc": datetime.now(timezone.utc).isoformat(),
           "profile_sha256": digest(args.profile.read_bytes()), "candidates_sha256": digest(content),
           "new_model_calls": 0, **evidence}
    with (args.output / f"{args.source}_scan.json").open("xb") as file:
        file.write(encoded(out))
    print(args.source, len(rows), out["routes"])


if __name__ == "__main__":
    main()
