"""Read-only access to a published DeepSeek-20 classification snapshot."""
from __future__ import annotations

import base64
import copy
import json
import threading
from collections import Counter
from datetime import timedelta
from pathlib import Path

from .oil_major import MODEL, digest
from .oil_major_metadata import EVENT_VERSION, METADATA_VERSION, enrich
from .storage import parse_utc, utc_iso
from .sync import parse_datetime

STEP = timedelta(microseconds=1)


def coverage_gaps(start, end, windows):
    cursor = start
    gaps = []
    for left, right in sorted(windows):
        if right < cursor or left > end:
            continue
        if left > cursor:
            gaps.append({"from":utc_iso(cursor),"to":utc_iso(min(end,left-STEP))})
        cursor = max(cursor,right+STEP)
        if cursor > end:
            break
    if cursor <= end:
        gaps.append({"from":utc_iso(cursor),"to":utc_iso(end)})
    return gaps


class OilMajorArchive:
    def __init__(self, root: Path):
        self.root = root
        self.lock = threading.Lock()
        self.signature = None
        self.snapshot = None

    def _signature(self):
        try:
            return tuple((p.stat().st_mtime_ns,p.stat().st_size) for p in (
                self.root/"summary.json",self.root/"decisions.jsonl"))
        except FileNotFoundError:
            raise ValueError("Collected batch20 major dataset is unavailable; publish/finalize the backfill first. No LLM calls were made.") from None

    def load(self):
        with self.lock:
            signature = self._signature()
            if signature == self.signature:
                return self.snapshot
            encoded = (self.root/"summary.json").read_bytes()
            summary = json.loads(encoded)
            if not (summary.get("exports_written") and summary.get("all_windows_attempted")) or summary.get("dry_run"):
                raise ValueError("Batch20 dataset publication is incomplete; retry after finalization")
            if (summary.get("instrument"),summary.get("channel"),summary.get("model"),summary.get("batch_size")) != ("BRN1!","marketfeed",MODEL,20):
                raise ValueError("Unexpected oil batch20 dataset identity")
            with (self.root/"decisions.jsonl").open(encoding="utf8") as source:
                rows = [json.loads(line) for line in source if line.strip()]
            counts = Counter("major" if d["major"] is True else "minor" if d["major"] is False else "pending" for d in rows)
            if (len(rows) != summary.get("total_messages") or len({d["id"] for d in rows}) != len(rows)
                    or any(counts[key] != summary.get("counts",{}).get(key,0) for key in ("major","minor","pending"))):
                raise ValueError("Batch20 export does not match its published summary; retry after finalization")
            if self._signature() != signature:
                raise ValueError("Batch20 dataset changed during reading; retry")
            for row in rows:
                if row.get("channel_id") != -1001263412188 or row.get("relevance",{}).get("tier") not in ("direct","macro"):
                    raise ValueError("Unexpected channel or relevance scope in batch20 export")
                if row["major"] is not True and row["major"] is not False and row["major"] is not None:
                    raise ValueError("Invalid major state in batch20 export")
                if parse_utc(row["evaluation_available_at"]) < parse_utc(row["ts"]):
                    raise ValueError("Invalid batch availability timestamp")
            enrich(rows)
            rows.sort(key=lambda d:(parse_utc(d["ts"]),str(d["id"])),reverse=True)
            self.snapshot = (summary,rows,digest({"summary":encoded.hex(),"signature":signature,
                "metadata_version":METADATA_VERSION}))
            self.signature = signature
            return self.snapshot

    def query(self, *, start=None, end=None, days=5, min_relevance="macro", limit=100,
              cursor=None, format="structured"):
        if min_relevance not in ("direct","macro"):
            raise ValueError("Collected batch20 data covers direct+macro relevance only; weak messages were not classified")
        if isinstance(limit,bool) or not isinstance(limit,int) or not 1 <= limit <= 500:
            raise ValueError("major_limit must be an integer between 1 and 500")
        summary,rows,version = self.load()
        # Default to latest collected classification, rather than implying live coverage.
        end_at = parse_datetime(end) if end is not None else parse_utc(summary["end"])
        start_at = parse_datetime(start) if start is not None else end_at-timedelta(days=days or 5)
        if start_at > end_at:
            if end is None:
                raise ValueError(f"Requested start is after the latest classified cutoff {summary['end']}; backfill newer classifications or specify end to inspect coverage gaps")
            raise ValueError("start must not be later than end")
        fingerprint = digest({"snapshot":version,"start":utc_iso(start_at),"end":utc_iso(end_at),
            "relevance":min_relevance,"format":format,"limit":limit})
        offset = 0
        if cursor:
            try:
                token = json.loads(base64.urlsafe_b64decode(cursor.encode()))
                if (set(token) != {"query","offset"} or token["query"] != fingerprint
                        or type(token["offset"]) is not int or token["offset"] < 0):
                    raise ValueError()
                offset = token["offset"]
            except Exception:
                raise ValueError("Invalid/stale major_cursor; keep the same query or restart pagination") from None
        selected = [d for d in rows if start_at <= parse_utc(d["ts"]) <= end_at
            and (min_relevance == "macro" or d["relevance"]["tier"] == "direct")]
        majors = [d for d in selected if d["major"] is True]
        pending = [d for d in selected if d["major"] is None]
        if offset > len(majors):
            raise ValueError("Invalid major_cursor offset")
        gaps = coverage_gaps(start_at,end_at,[(parse_utc(w["start"]),parse_utc(w["end"])) for w in summary["weekly"]])
        complete = not gaps and not pending
        next_offset = offset+limit
        next_cursor = base64.urlsafe_b64encode(json.dumps({"query":fingerprint,"offset":next_offset}).encode()).decode() if next_offset < len(majors) else None
        def public(row):
            result = copy.deepcopy(row)
            result.update(impact_channel=row.get("channel"),channel="marketfeed",
                instrument="BRN1!",cache_hit=True,classification_source="batch20")
            return result
        messages = [public(d) for d in majors[offset:offset+limit]]
        if format == "text":
            messages = [f"[{d['ts']}] MAJOR: {d['new_information']} | {d['reason']} "
                f"({d['credibility']}; {d['claim_status']}) "
                f"legacy_evaluation_available_at={d['evaluation_available_at']} "
                f"context_cutoff={d['classification_context_cutoff']} classification_available_at=unknown "
                f"direction={d['direction']} novelty={d['novelty_status']} event_id={d['event_id']} "
                f"event_link={d['event_link_status']} model={d['classification_model']} "
                f"prompt_version={d['classification_prompt_version']} prompt_hash={d['classification_prompt_hash']} "
                f"id={d['id']} {d['permalink']}" for d in messages]
        return {"instrument":"BRN1!","channel":"marketfeed","channel_id":-1001263412188,
            "matching":"text","min_relevance":min_relevance,"rule_version":None,
            "start":utc_iso(start_at),"end":utc_iso(end_at),"days":days if start is None else None,
            "format":format,"view":"major","major_source":"batch20","min_materiality":"all",
            "event_summary":None,"hashtags":[],"count":len(messages),"total_count":len(majors),
            "has_more":next_cursor is not None,"next_cursor":next_cursor,
            "truncated":bool(next_cursor) or not complete,"messages":messages,
            "review_pending":[public(d) for d in pending],
            "major_summary":{"source":"batch20","model":MODEL,"batch_size":20,
                "metadata_version":METADATA_VERSION,"event_link_version":EVENT_VERSION,
                "materiality_is_direction":False,"direction_assessed":False,
                "event_link_policy":"Provisional; prior-only cached repeat links or very close text within 72h. Uncertain matches stay separate. No semantic event completeness guarantee; do not count headlines as independent events.",
                "classification_available_at_known":False,
                "raw_updates":len(selected),"major_updates":len(majors),
                "minor_updates":sum(d["major"] is False for d in selected),"pending_updates":len(pending),
                "complete":complete,"coverage_complete":not gaps,"coverage_gaps":gaps,
                "classified_from":summary["start"],"classified_through":summary["end"],
                "snapshot_id":version,"snapshot_counts":dict(summary["counts"]),
                "new_api_calls":0,"new_api_cost_usd":0,"cache_hits":len(selected),
                "strict_historical_isolation":False,"default_end_is_classified_cutoff":end is None,
                "time_basis":"Window/order use publication ts. classification_context_cutoff (legacy evaluation_available_at) is latest input headline time, not actual classification completion. classification_available_at is unknown; cutoff gating alone cannot establish historical real-time availability.",
                "classification_basis":"Frozen collected relevance and judgments; current topic rules are not reapplied.",
                "ordering":"publication_time_desc"},
            "sync":{"fetched":0,"ranges":[],"mode":"classified_snapshot_only",
                "requested_range_covered":not gaps}}
