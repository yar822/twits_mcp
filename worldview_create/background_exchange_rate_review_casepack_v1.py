"""Merge frozen exchange-rate retrieval scans into a ranked review casepack."""
import argparse
from collections import Counter
import json
from pathlib import Path

from twits_mcp.message_matching_v2 import compile_rules, hits
from twits_mcp.workflow_settings import digest, encoded, read

from .background_exchange_rate_typed_probe_v1 import stable_read


ORIGINAL_FIELDS = ("source_id", "publication_time", "text", "source_text_sha256", "permalink")


def load_reference(project, ref):
    path = project / ref["path"]
    raw = path.read_bytes()
    if digest(raw) != ref["sha256"]:
        raise ValueError(f"Frozen review input changed: {path}")
    return json.loads(raw)


def merge(project, profile):
    originals = {}
    labels = {}
    for provenance in profile["inputs"]:
        for row in load_reference(project, provenance):
            source_id = row["source_id"]
            original = {key: row.get(key) for key in ORIGINAL_FIELDS}
            if not original["permalink"]:
                source, message_id = source_id.split(":", 1)
                original["permalink"] = f"https://t.me/{source}/{message_id}"
            if source_id in originals and original != originals[source_id]:
                raise ValueError(f"Conflicting original: {source_id}")
            originals[source_id] = original
            labels.setdefault(source_id, set()).update(row.get("retrieval_routes", []))
            if provenance.get("label"):
                labels[source_id].add(provenance["label"])
    return originals, labels


def lane(source_id, routes, signals, reviewed):
    if "baseline_queue" in routes:
        return "baseline_queue"
    if source_id in reviewed or "prior_recall_review" in routes:
        return "previous_recall_review"
    if "direct_pair_review" in routes and ("explicit_pair_quote" in signals
            or {"named_dollar_rate", "local_fx_scope"}.issubset(signals)):
        return "direct_pair_screen"
    if routes & {"ruble_move_review", "explicit_ruble_comment"}:
        return "ruble_move_screen"
    return "local_fx_context_screen"


def prepare(project, profile, output):
    originals, labels = merge(project, profile)
    reviewed = set(profile["reviewed_recovery_ids"])
    if not reviewed.issubset(originals):
        raise ValueError("A source-reviewed miss is absent from the review inventory")
    total = profile["target_count"]
    priority = {name: index for index, name in enumerate(profile["lane_priority"])}
    compiled = compile_rules(profile["rank_topics"], normalizer_id=profile["normalizer_id"])
    rows = []
    provenance = {}
    outside_instrument = []
    for source, binding in profile["sources"].items():
        records = [row for source_id, row in originals.items() if source_id.startswith(source + ":")]
        data = stable_read(project / binding["archive_path"], channel_id=binding["channel_id"], source_name=source,
                           start=profile["start_utc"], end_exclusive=binding["end_exclusive_utc"],
                           selected=records, normalized=True, normalizer_id=profile["normalizer_id"])
        if data["excluded"] or len(records) != len(data["messages"]):
            raise ValueError(f"Historical candidate eligibility changed for {source}")
        provenance[source] = {key: value for key, value in data["provenance"].items() if key != "messages"}
        for row in data["messages"]:
            source_id = row["source_id"]
            signals = set(hits(row, compiled))
            routes = labels[source_id]
            if ("global_dollar_only" in signals
                    and not signals.intersection({"explicit_pair_quote", "local_fx_scope"})
                    and "baseline_queue" not in routes and source_id not in reviewed):
                outside_instrument.append(source_id)
                continue
            row.update(review_lane=lane(source_id, routes, signals, reviewed), review_signals=sorted(signals),
                       retrieval_routes=sorted(routes))
            rows.append(row)
    if len(rows) + len(outside_instrument) != len(originals) or len(rows) < total:
        raise ValueError(f"Insufficient source-bound review records: {len(rows)} for target {total}")
    weights = profile["signal_weights"]
    rows.sort(key=lambda row: (priority[row["review_lane"]],
              -sum(weights[name] for name in row["review_signals"]),
              -len(row["retrieval_routes"]), row["publication_time"], row["source_id"]))
    selected, reserve = rows[:total], rows[total:]
    selected_ids = {row["source_id"] for row in selected}
    mandatory = reviewed | {sid for sid, routes in labels.items() if "baseline_queue" in routes}
    if not mandatory.issubset(selected_ids):
        raise ValueError("Review selection lost a baseline or source-reviewed original")
    output.mkdir(parents=True, exist_ok=False)
    files = {}
    for name, items in [("ranked_review.json", selected), ("reserve.json", reserve),
                       *((f"{source}_candidates.json", [row for row in selected
                         if row["source_id"].startswith(source + ":")])
                         for source in profile["sources"])]:
        content = encoded(items)
        path = output / name
        path.write_bytes(content)
        files[name] = digest(content)
    summary = {"version": profile["version"], "candidate_count": len(selected), "reserve_count": len(reserve),
               "baseline_count": sum(row["review_lane"] == "baseline_queue" for row in selected),
               "lane_counts": dict(Counter(row["review_lane"] for row in selected)),
               "source_counts": dict(Counter(row["source_id"].split(":")[0] for row in selected)),
               "out_of_scope_global_dollar_ids": sorted(outside_instrument),
               "verified_recovery_ids": sorted(reviewed), "inputs": profile["inputs"],
               "ranking": compiled, "provenance": provenance, "files": files, "new_model_calls": 0}
    (output / "summary.json").write_bytes(encoded(summary))
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    summary = prepare(Path.cwd(), read(args.config), args.output)
    print(summary["candidate_count"], summary["source_counts"], summary["lane_counts"])


if __name__ == "__main__":
    main()
