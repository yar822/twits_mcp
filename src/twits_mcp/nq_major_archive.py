"""Read-only MCP access to finalized NQ batch20 exports; no inference or sync."""
from __future__ import annotations

import base64
import copy
import json
import threading
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .oil_major import MODEL, digest
from .oil_major_archive import coverage_gaps, STEP
from .storage import parse_utc, utc_iso
from .sync import parse_datetime


class NqMajorArchive:
    FILES = ("summary.json", "decisions.jsonl", "export_manifest.json", "recipe.json")

    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.signature = self.snapshot = None

    def _signature(self):
        try:
            return tuple((p.stat().st_mtime_ns, p.stat().st_size)
                         for p in (self.root / name for name in self.FILES))
        except FileNotFoundError:
            raise ValueError("Finalized NQ batch20 dataset is unavailable. No Telegram or LLM calls were made.") from None

    def load(self):
        with self.lock:
            signature = self._signature()
            if signature == self.signature:
                return self.snapshot
            encoded = {name: (self.root / name).read_bytes() for name in self.FILES}
            summary = json.loads(encoded["summary.json"])
            manifest = json.loads(encoded["export_manifest.json"])
            recipe = json.loads(encoded["recipe.json"])
            for name in ("summary.json", "decisions.jsonl"):
                if digest(encoded[name].hex()) != manifest.get("output_hashes", {}).get(name):
                    raise ValueError("NQ export hash mismatch; dataset publication is incomplete or changed")
            if (digest(recipe) != manifest.get("recipe_hash")
                    or summary.get("source_hash") != manifest.get("source_hash")):
                raise ValueError("NQ export recipe/source identity mismatch")
            if ((summary.get("instrument"), summary.get("model"), summary.get("batch_size"))
                    != ("NQ1!", MODEL, 20)
                    or any(recipe.get(k) != summary.get(k) for k in ("instrument", "model", "batch_size"))
                    or recipe.get("profile_version") != summary.get("profile_version")
                    or recipe.get("start") != summary.get("start")
                    or recipe.get("end_exclusive") != summary.get("end_exclusive")):
                raise ValueError("Unexpected NQ batch20 dataset identity")
            start, end = parse_utc(summary["start"]), parse_utc(summary["end_exclusive"]) - STEP
            if start > end:
                raise ValueError("Invalid NQ classification coverage")
            rows = [json.loads(line) for line in encoded["decisions.jsonl"].splitlines() if line.strip()]
            counts = Counter()
            for row in rows:
                major = row.get("major")
                if major is not True and major is not False and major is not None:
                    raise ValueError("Invalid NQ major state")
                status = "pending" if major is None else "major" if major else "minor"
                if (row.get("instrument") != "NQ1!" or row.get("channel") != "marketfeed"
                        or "major" not in row
                        or row.get("channel_id") != -1001263412188
                        or row.get("relevance", {}).get("tier") not in ("direct", "macro")
                        or row.get("classification_status") != status or row.get("pending") != (major is None)
                        or row.get("prompt_version") != summary["profile_version"]
                        or row.get("prompt_hash") != summary["prompt_hash"]
                        or row.get("model") != (None if row.get("decision_source") == "local_exact_repeat" else MODEL)
                        or row.get("direction") != "not_assessed" or row.get("actionable") is not None):
                    raise ValueError("Invalid NQ row identity, provenance or pending status")
                at = parse_utc(row["publication_time"])
                if (at != parse_utc(row["ts"]) or not start <= at <= end
                        or parse_utc(row["classification_context_cutoff"]) < at
                        or (row.get("classification_available_at") and parse_utc(row["classification_available_at"]) < at)):
                    raise ValueError("Invalid NQ publication or classification timestamp")
                if major is None and not row.get("pending_reason"):
                    raise ValueError("NQ pending row lacks a reason")
                counts[status] += 1
            if (len(rows) != summary.get("candidate_messages") or len({r["id"] for r in rows}) != len(rows)
                    or any(counts[k] != summary.get("counts", {}).get(k, 0) for k in ("major", "minor", "pending"))):
                raise ValueError("NQ export counts do not match finalized summary")
            if self._signature() != signature:
                raise ValueError("NQ dataset changed during reading; retry")
            rows.sort(key=lambda r: (parse_utc(r["ts"]), r["id"]), reverse=True)
            version = digest({"instrument": "NQ1!", "manifest": manifest, "signature": signature})
            self.snapshot = (summary, rows, version, start, end)
            self.signature = signature
            return self.snapshot

    def query(self, *, start=None, end=None, days=5, min_relevance="macro", limit=100,
              cursor=None, format="structured"):
        if min_relevance not in ("direct", "macro"):
            raise ValueError("NQ batch20 covers direct+macro only; weak messages were not classified")
        if type(limit) is not int or not 1 <= limit <= 500:
            raise ValueError("major_limit must be an integer between 1 and 500")
        if format not in ("text", "structured"):
            raise ValueError("format must be text or structured")
        if days is not None and (type(days) is not int or not 1 <= days <= 3650):
            raise ValueError("days must be an integer between 1 and 3650")
        summary, rows, version, first, last = self.load()
        right = parse_datetime(end) if end is not None else last
        left = parse_datetime(start) if start is not None else right - timedelta(days=days or 5)
        if left > right:
            raise ValueError(f"start must not be later than end; latest NQ classified cutoff is {utc_iso(last)}")
        fingerprint = digest({"instrument": "NQ1!", "snapshot": version, "start": utc_iso(left),
                              "end": utc_iso(right), "relevance": min_relevance, "format": format, "limit": limit})
        offset = 0
        if cursor:
            try:
                token = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if (set(token) != {"query", "offset"} or token["query"] != fingerprint
                        or type(token["offset"]) is not int or token["offset"] < 0):
                    raise ValueError()
                offset = token["offset"]
            except Exception:
                raise ValueError("Invalid/stale major_cursor; keep the same query or restart pagination") from None
        selected = [r for r in rows if left <= parse_utc(r["ts"]) <= right
                    and (min_relevance == "macro" or r["relevance"]["tier"] == "direct")]
        majors = [r for r in selected if r["major"] is True]
        pending = [r for r in selected if r["major"] is None]
        if offset > len(majors):
            raise ValueError("Invalid major_cursor offset")
        next_offset = offset + limit
        next_cursor = (base64.urlsafe_b64encode(json.dumps({"query": fingerprint, "offset": next_offset}).encode()).decode()
                       if next_offset < len(majors) else None)
        gaps = coverage_gaps(left, right, [(first, last)])
        complete = not gaps and not pending
        def public(row):
            result = copy.deepcopy(row)
            # Normalize presentation only; never rewrite frozen judgments or IDs.
            def normalize(obj):
                if isinstance(obj, dict):
                    for key, value in obj.items():
                        if value and key in {"ts", "publication_time", "classification_available_at",
                                "classification_context_cutoff", "judge_classification_available_at",
                                "review_available_at", "event_first_publication_time"}:
                            obj[key] = utc_iso(parse_utc(value))
                        elif isinstance(value, (dict, list)):
                            normalize(value)
                elif isinstance(obj, list):
                    for value in obj:
                        normalize(value)
            normalize(result)
            result.update(cache_hit=True, classification_source="batch20")
            return result
        messages = [public(r) for r in majors[offset:offset + limit]]
        if format == "text":
            messages = [f"[{r['publication_time']}] MAJOR: {r['new_information']} | {r['reason']} "
                        f"({r['credibility']}; {r['claim_status']}) id={r['id']} "
                        f"direction={r['direction']} novelty={r['novelty_status']} event_id={r['event_id']} "
                        f"context_cutoff={r['classification_context_cutoff']} "
                        f"classification_available_at={r.get('classification_available_at') or 'unknown'} "
                        f"model={r.get('classification_model')} prompt_version={r['classification_prompt_version']} "
                        f"prompt_hash={r['classification_prompt_hash']} {r['permalink']}" for r in messages]
        return {"instrument": "NQ1!", "channel": "marketfeed", "channel_id": -1001263412188,
                "timezone": "UTC", "matching": "text", "min_relevance": min_relevance, "rule_version": None,
                "start": utc_iso(left), "end": utc_iso(right), "days": days if start is None else None,
                "format": format, "view": "major", "major_source": "batch20", "min_materiality": "all",
                "event_summary": None, "hashtags": [], "count": len(messages), "total_count": len(majors),
                "has_more": next_cursor is not None, "next_cursor": next_cursor,
                "truncated": bool(next_cursor) or not complete, "messages": messages,
                "review_pending": [public(r) for r in pending],
                "major_summary": {"source": "batch20", "model": MODEL, "batch_size": 20,
                    "profile_version": summary["profile_version"], "metadata_version": "asset-major-metadata-v3",
                    "event_link_version": "asset-event-prior-v2", "materiality_is_direction": False,
                    "direction_assessed": False, "raw_updates": len(selected), "major_updates": len(majors),
                    "minor_updates": sum(r["major"] is False for r in selected), "pending_updates": len(pending),
                    "pending_by_source": dict(Counter(r["decision_source"] for r in pending)),
                    "minor_with_unresolved_novelty": sum(r["major"] is False and bool(r.get("novelty_unresolved")) for r in selected),
                    "complete": complete, "coverage_complete": not gaps, "coverage_gaps": gaps,
                    "classified_from": utc_iso(first), "classified_through": utc_iso(last),
                    "snapshot_id": version, "snapshot_counts": dict(summary["counts"]),
                    "new_api_calls": 0, "new_api_cost_usd": 0, "cache_hits": len(selected),
                    "strict_historical_isolation": False, "default_end_is_classified_cutoff": end is None,
                    "classification_available_at_known": bool(majors) and all(r.get("classification_available_at") for r in majors),
                    "time_basis": "UTC publication-time windows. Availability is recorded retrospective processing time where present, not historical real-time availability; batch context cutoffs include later headlines.",
                    "classification_basis": "Frozen reviewed NQ judgments; topic rules and event links are not recomputed.",
                    "event_link_policy": "Provisional earlier-reference links; headlines are not independent event evidence.",
                    "ordering": "publication_time_desc"},
                "sync": {"fetched": 0, "ranges": [], "mode": "classified_snapshot_only", "requested_range_covered": not gaps}}
