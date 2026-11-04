"""Apply source-bound NQ review annotations without Telegram or model access.

This produces a separate derived export. It never presents a reviewed judgment
as a new DeepSeek result or modifies the original inference ledger.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path

from .storage import parse_utc, utc_iso


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def review(source: Path, annotations: Path, output: Path) -> dict:
    source, annotations, output = map(Path, (source, annotations, output))
    spec = json.loads(annotations.read_text(encoding="utf8"))
    if sha256(source) != spec["source_sha256"]:
        raise ValueError("Review source hash mismatch")
    rows = [json.loads(line) for line in source.read_text(encoding="utf8").splitlines()]
    if any(row["instrument"] != "NQ1!" for row in rows):
        raise ValueError("Cached review supports NQ only; Oil must remain unchanged")
    indexed = {row["id"]: row for row in rows}
    if len(indexed) != len(rows):
        raise ValueError("Duplicate source headline IDs")
    reviewed_at = utc_iso(parse_utc(spec["review_available_at"]))
    seen = set()
    for item in spec["reviews"]:
        if item["id"] in seen or item["id"] not in indexed:
            raise ValueError("Duplicate/foreign review ID")
        seen.add(item["id"])
        row = indexed[item["id"]]
        if item["before"] != row["classification_status"] or not item["reason"].strip():
            raise ValueError("Review does not match saved judgment")
        if item["action"] not in ("keep", "hold"):
            raise ValueError("Review permits only keep or conservative hold")
    before = dict(Counter(row["classification_status"] for row in rows))
    changes = []
    for item in spec["reviews"]:
        if item["action"] == "keep":
            continue
        row = indexed[item["id"]]
        original = deepcopy(row)
        row.update(
            major=None, pending=True, classification_status="pending",
            consequence=None, consequence_assessment="unclear",
            decision_source="cached_policy_review", reason=item["reason"],
            pending_reason=item["reason"], pending_fields=["consequence"],
            review_previous_judgment=original,
            review_policy_version=spec["policy_version"],
            review_available_at=reviewed_at,
            judge_classification_available_at=original.get("classification_available_at"),
            classification_available_at=utc_iso(max(
                parse_utc(t) for t in (reviewed_at, original.get("classification_available_at")) if t
            )),
        )
        changes.append({"id": row["id"], "publication_time": row["publication_time"],
                        "before": original["classification_status"], "after": "pending",
                        "reason": item["reason"], "permalink": row["permalink"]})
    # Never overwrite an existing pilot, paid ledger, or prior reviewed export.
    output.mkdir(parents=True, exist_ok=False)
    for name, subset in (
        ("decisions", rows), ("major", [r for r in rows if r["major"] is True]),
        ("pending", [r for r in rows if r["major"] is None]),
        ("novelty_pending", [r for r in rows if r.get("novelty_unresolved")]),
    ):
        (output / f"{name}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in subset), encoding="utf8")
    summary = {
        "instrument": "NQ1!", "timezone": "UTC", "review_policy_version": spec["policy_version"],
        "review_available_at": reviewed_at, "source_sha256": spec["source_sha256"],
        "annotations_sha256": sha256(annotations), "candidate_messages": len(rows),
        "reviewed_candidates": len(seen), "before": before,
        "after": dict(Counter(r["classification_status"] for r in rows)), "changes": changes,
        "new_api_calls": 0, "telegram_requests": 0, "new_cost_usd": 0,
        "limitations": ["Cached qualitative review, not a new DeepSeek inference.",
                         "Original model/prompt provenance and context cutoff are preserved.",
                         "NQ remains an offline pilot; this export is not published to MCP."]}
    (output / "review_annotations.json").write_text(json.dumps(spec, indent=2), encoding="utf8")
    (output / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--annotations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(review(args.source, args.annotations, args.output), indent=2))
