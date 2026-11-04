from __future__ import annotations

import json
import re
import csv
import hashlib
import io
from collections import Counter
from pathlib import Path


TIERS = {"weak": 1, "macro": 2, "direct": 3}


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class TopicClassifier:
    """Local topic tagging followed by an independent topic-to-asset mapping."""

    def __init__(self, root: Path):
        raw_rules = (root / "topic_rules.json").read_text(encoding="utf-8-sig")
        raw_mapping = (root / "instrument_topics.csv").read_text(encoding="utf-8-sig")
        rules = json.loads(raw_rules)
        self.version = rules["version"]
        self.fingerprint = text_hash(raw_rules + "\n" + raw_mapping)
        self.signals = {name: re.compile(pattern, re.IGNORECASE)
                        for name, pattern in rules["signals"].items()}
        self.topics = rules["topics"]
        tags = set()
        for topic in self.topics:
            tag = topic["tag"]
            if not tag.startswith("#") or tag in tags:
                raise ValueError(f"duplicate or invalid topic tag: {tag}")
            tags.add(tag)
            required = topic["requires"]
            if not required or len(required) != len(set(required)):
                raise ValueError(f"topic requires unique, nonempty signals: {tag}")
            if any(name not in self.signals for name in required):
                raise ValueError(f"unknown signal in topic: {tag}")
        self.mapping: dict[str, dict[str, str]] = {}
        reader = csv.DictReader(io.StringIO(raw_mapping))
        if reader.fieldnames != ["instrument", "topic", "tier"]:
            raise ValueError("topic mapping columns must be instrument,topic,tier")
        for row in reader:
            instrument, tag, tier = (row[key].strip() for key in reader.fieldnames)
            if tag not in tags or tier not in TIERS:
                raise ValueError(f"invalid topic mapping: {row}")
            links = self.mapping.setdefault(instrument, {})
            if tag in links:
                raise ValueError(f"duplicate topic mapping: {instrument}, {tag}")
            links[tag] = tier

    def links_for(self, instrument: str, min_relevance: str = "macro") -> dict[str, str]:
        if min_relevance not in TIERS:
            raise ValueError("min_relevance must be direct, macro, or weak")
        if instrument not in self.mapping:
            raise ValueError(f"no topic mapping found for instrument: {instrument}")
        return {tag: tier for tag, tier in self.mapping[instrument].items()
                if TIERS[tier] >= TIERS[min_relevance]}

    def classify(self, text: str) -> dict:
        matches = {name: list(pattern.finditer(text)) for name, pattern in self.signals.items()}
        topics = []
        for topic in self.topics:
            required = topic["requires"]
            if any(not matches[name] for name in required):
                continue
            # A small sliding window keeps unrelated parts of long digests from
            # combining a country in one story with an event in another.
            events = sorted((match.start(), match.end(), name, match.group())
                            for name in required for match in matches[name])
            counts = Counter()
            left = 0
            evidence = None
            for right, event in enumerate(events):
                counts[event[2]] += 1
                while len(counts) == len(required):
                    window = events[left:right + 1]
                    if max(value[1] for value in window) - window[0][0] <= topic.get("max_span", 220):
                        evidence = {value[2]: value[3] for value in window}
                        break
                    counts[events[left][2]] -= 1
                    if not counts[events[left][2]]:
                        del counts[events[left][2]]
                    left += 1
                if evidence:
                    break
            if evidence:
                topics.append({"tag": topic["tag"], "reason": topic["reason"],
                               "evidence": evidence})
        return {"topic_tags": [topic["tag"] for topic in topics], "topic_matches": topics,
                "rule_version": self.version, "classification_id": self.fingerprint,
                "message_kind": "commentary" if re.search(
                    r"\b(?:market wrap|market news digest|weekly roundup|week in review)\b", text, re.I
                ) else "headline"}

    def relevance(self, classification: dict, instrument: str,
                  min_relevance: str = "macro") -> dict | None:
        links = self.links_for(instrument, min_relevance)
        topics = [{**topic, "tier": links[topic["tag"]]}
                  for topic in classification["topic_matches"] if topic["tag"] in links]
        if not topics:
            return None
        return {"instrument": instrument, "tier": max((t["tier"] for t in topics), key=TIERS.get),
                "matched_topics": topics}

    def describe(self, instrument: str | None = None) -> dict:
        if instrument is not None:
            self.links_for(instrument, "weak")
        return {"rule_version": self.version, "classification_id": self.fingerprint,
                "topics": self.topics,
                "instruments": {key: links for key, links in self.mapping.items()
                                if instrument is None or key == instrument}}
