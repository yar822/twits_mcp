"""Rule-based full-wording copies; no fuzzy matching or source rewriting."""
from datetime import datetime, timedelta
import re
import unicodedata


def text_key(text):
    text = unicodedata.normalize("NFKC", text).casefold().replace("−", "-")
    tokens = re.findall(r"[+-]?\s*\d+(?:[.,]\d+)*|[^\W\d_]+|[^\w\s]", text)
    return tuple(re.sub(r"\s+", "", token) for token in tokens
                 if token.strip()[0].isalnum() or token in "%<>≤≥="
                 or unicodedata.category(token[0]) == "Sc"
                 or re.match(r"[+-]\s*\d", token))


def deduplicate_sources(sources, window_hours=48):
    """Keep first per channel/wording within48h of it; skips do not extend the window."""
    if window_hours <= 0:
        raise ValueError("window_hours must be positive")
    retained, skipped, seen = [], [], {}
    def at(source):
        stamp = datetime.fromisoformat(source["publication_time"].replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            raise ValueError("publication_time must include timezone")
        return stamp
    for source in sorted(sources, key=lambda s: (at(s), int(s["source_id"].rsplit(":", 1)[-1]))):
        key = (source["source_id"].rsplit(":", 1)[0], text_key(source["text"]))
        first = seen.get(key) if key[1] else None
        if first is not None and at(source) - at(first) <= timedelta(hours=window_hours):
            skipped.append({**source, "duplicate_of": first["source_id"]})
        else:
            retained.append(source)
            seen[key] = source
    return retained, skipped
