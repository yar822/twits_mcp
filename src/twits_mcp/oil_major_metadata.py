"""Pure, causal metadata enrichment of frozen oil judgments; no network access."""
from __future__ import annotations

import re
from datetime import timedelta

from .oil_major import digest
from .storage import parse_utc

METADATA_VERSION = "oil-major-metadata-v1"
EVENT_VERSION = "oil-event-links-v1"


def enrich(rows):
    """Link only earlier cached headlines, before any query filtering/pagination.

    Event IDs are provisional local groupings, not semantic ground truth. A topic
    family alone never joins events. Uncertain links remain separate singletons.
    """
    ordered = sorted(rows, key=lambda r: (parse_utc(r["ts"]),
        int(str(r["id"]).split(":")[-1])))
    known = {}
    features = {}
    for row in ordered:
        at = parse_utc(row["ts"])
        text = re.sub(r"\s+", " ", row.get("raw_text") or row.get("text") or "").strip().casefold()
        words = set(re.findall(r"\w+", text))
        issuer = words & {"eia", "api", "iea", "opec"}
        family = row.get("context_family")
        novelty = row.get("novelty")
        candidates = []
        explicit = row.get("repeat_of")
        # A supplied repeat link is authoritative only if it exists in this
        # snapshot and is strictly earlier in the causal ordering.
        if explicit in known and at - parse_utc(known[explicit]["ts"]) <= timedelta(hours=72):
            candidates = [(known[explicit], "cached_repeat_link")]
        else:
            for prior_id in row.get("prior_source_ids") or []:
                old = known.get(prior_id)
                if not old or at - parse_utc(old["ts"]) > timedelta(hours=72):
                    continue
                old_text, old_words, old_issuer = features[prior_id]
                if text and text == old_text:
                    candidates.append((old, "exact_text"))
                elif (novelty in ("meaningful_update", "repeat") and family
                      and family not in ("mixed", "entities:") and family == old.get("context_family")
                      and issuer == old_issuer and len(words & old_words) >= 10
                      and len(words & old_words) / max(1, len(words | old_words)) >= .85):
                    candidates.append((old, "conservative_prior_text_match"))
        # Do not chain indefinitely into an old event or choose between events.
        candidates = [(old, method) for old, method in candidates
                      if at - parse_utc(old["event_first_publication_time"]) <= timedelta(hours=72)]
        roots = {old["event_id"] for old, _ in candidates}
        linked = len(roots) == 1
        parent, method = candidates[-1] if linked else (None, "ambiguous_candidates" if roots else "no_confident_prior_link")
        row.update(
            metadata_version=METADATA_VERSION,
            classification_status="pending" if row["major"] is None else "major" if row["major"] else "minor",
            pending=row["major"] is None,
            pending_reason=row.get("reason") if row["major"] is None else None,
            direction="not_assessed",
            actionable=None,
            publication_time=row["ts"],
            classification_context_cutoff=row["evaluation_available_at"],
            classification_available_at=None,
            classification_availability_status="historical_completion_time_unknown",
            classification_model=row.get("judge_model"),
            classification_prompt_version=row.get("prompt_version"),
            classification_prompt_hash=row.get("prompt_hash"),
            novelty_status={"new":"new", "meaningful_update":"update", "repeat":"repeat", "none":"none"}.get(novelty, "unknown"),
            event_id=parent["event_id"] if linked else "oil-event:" + digest({"version":EVENT_VERSION,"headline_id":row["id"]})[:24],
            event_first_headline_id=parent["event_first_headline_id"] if linked else row["id"],
            event_first_publication_time=parent["event_first_publication_time"] if linked else row["ts"],
            event_linked_to=parent["id"] if linked else None,
            event_link_status="linked" if linked else "unresolved",
            event_link_method=method,
            event_link_version=EVENT_VERSION,
            event_id_provisional=True,
        )
        known[str(row["id"])] = row
        features[str(row["id"])] = (text, words, issuer)
    return rows
