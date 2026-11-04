"""Conservative, query-scoped news events. Raw archive records are never changed.

Materiality is a rule-based priority estimate, not a measured price response.
Unknown cases remain medium; only explicit noise patterns are downgraded.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher
from functools import lru_cache

from .russia_events import ACTORS, COMPANIES, family as russian_family, priority_reason
from .market_events import (ACTORS as MARKET_ACTORS, ENTITIES as MARKET_ENTITIES,
                            family as market_family, priority as market_priority)

VERSION = "events-v3"
LEVELS = {"low": 0, "medium": 1, "high": 2}
ENTITIES = {
    "coreweave": r"\b(?:coreweave|crwv)\b",
    "nvidia": r"\b(?:nvidia|nvda|huang)\b",
    "meta": r"\b(?:meta|zuckerberg)\b",
    "microsoft": r"\b(?:microsoft|msft|azure|maia)\b",
    "amd": r"\b(?:amd|advanced micro devices)\b",
    "anthropic": r"\b(?:anthropic|claude)\b",
    "openai": r"\b(?:openai|altman|chatgpt)\b",
    "tesla": r"\b(?:tesla|tsla)\b",
    "apple": r"\b(?:apple|aapl)\b",
    "amazon": r"\b(?:amazon|amzn|aws)\b",
    "alphabet": r"\b(?:alphabet|google|googl)\b",
    "marvell": r"\b(?:marvell|mrvl)\b",
    "oracle": r"\b(?:oracle|orcl)\b",
    "blackrock": r"\b(?:blackrock|blk)\b",
}
ENTITIES.update(COMPANIES)
ENTITIES.update(MARKET_ENTITIES)
SPEAKER = re.compile(r"\b(?:FED['’]S|FED\s+(?:GOVERNOR|GOV\.?|CHAIR))\s+"
                     r"(Powell|Warsh|Waller|Hammack|Goolsbee|Williams|Collins|Daly|Barkin|"
                     r"Bostic|Bowman|Jefferson|Cook|Logan|Schmid|Musalem|Kashkari|Harker|Mir[aá]n)\b", re.I)


@lru_cache(maxsize=2048)
def normalized(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).upper().replace("’", "'")
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"\b(?:JUST IN|BREAKING)\s*:", " ", text)
    text = re.sub(r"\s*[-–]\s*(?:BBG|BLOOMBERG|REUTERS|RTRS|AXIOS|BARRON'S|FT|CNBC|WSJ)\s*\.*$", "", text)
    return " ".join(re.findall(r"\d[\d,]*(?:\.\d+)?|\.\d+|[A-Z]+|[%+\-]", text))


def priority(text: str) -> tuple[str, str]:
    """Explicit low-priority patterns precede broad financial vocabulary."""
    low = [
        (r"market news digest|market wrap|week in review|weekly roundup|weekend markets update", "recap rather than a fresh event"),
        (r"subscribe|\bpodcast\b|join.{0,30}(?:live|market talk)", "promotion or programme invitation"),
        (r"(?:praises?|very happy for).{0,100}(?:tesla|roadster)|looks amazing|good job.{0,30}(?:elon|musk)", "praise without a financial development"),
        (r"nasdaq (?:ceo|chief executive).{0,100}tokenization", "Nasdaq company commentary, not an index development"),
        (r"haven.t been in touch|usage.{0,30}(?:bug|counting)|(?:bug|counting).{0,30}usage", "routine contact or product administration"),
    ]
    for pattern, reason in low:
        if re.search(pattern, text, re.I | re.S):
            return "low", reason
    if re.search(r"\b(?:MOC|MOO)\b|(?:nasdaq|stock futures|shares).{0,35}\b(?:rose|fell|falls|rises|tumbles|up|down)\b", text, re.I) and not re.search(
        r"\b(?:after|amid|as|following|because|due to)\b", text, re.I
    ):
        return "low", "market reaction/order flow; retain in raw view for confirmation"
    high = [
        (r"\b(?:CPI|PPI|nonfarm|payrolls|PCE)\b.{0,100}\b(?:actual|forecast|exp\b|expected|m/m|y/y)|\b(?:actual|forecast)\b.{0,100}\b(?:CPI|PPI|PCE)\b", "economic release with reported values or expectations"),
        (r"\b(?:default|bankrupt|credit default swaps|CDS|backstop|cost of capital|debt|credit rating|financing)\b", "financing or credit conditions"),
        (r"\b(?:earnings|EPS|guidance|revenue|capex|capital expenditure|buyback|export restrictions|export controls)\b", "earnings, spending or trading restrictions"),
        (r"\b(?:interest rates?|policy rate|rate hikes?|rate cuts?|tightening|restrictive|neutral rate)\b", "monetary policy expectations"),
        (r"\b(?:sanctions|ceasefire|hormuz|strategic petroleum|reserve release|production cut)\b", "policy or supply transmission to assets"),
    ]
    for pattern, reason in high:
        if re.search(pattern, text, re.I | re.S):
            return "high", reason
    return "medium", "asset-related information; financial significance uncertain"


def identity(text: str, instrument: str | None = None) -> tuple[str, int, bool]:
    """Key, fixed window seconds, and whether the key defines a known event family."""
    # Long mixed-story digests must not attach to the first company mentioned.
    if len(text) > 1600 or re.search(r"market news digest|market wrap|weekly roundup", text, re.I):
        return "mixed", 10800, False
    specific = market_family(text, instrument)
    if specific is not None:
        return specific
    regional = russian_family(text)
    if regional is not None:
        return regional
    speaker = SPEAKER.search(text)
    if speaker:
        return "fed:" + speaker[1].lower(), 7200, True
    release = re.search(r"\b(CPI|PPI|PCE|NONFARM PAYROLLS)\b", text, re.I)
    if release:
        country = re.search(r"\b(CHINA|CHINESE|UK|BRITISH|EUROZONE|GERMAN|JAPAN|CANADA)\b", text, re.I)
        country_key = country[0].lower() if country else "us-unspecified"
        # Reporting periods are protected in facts; groups may hold historical
        # comparisons alongside current data, rather than silently deduping them.
        return f"release:{country_key}:{release[1].lower()}", 3600, True
    entities = [name for name, pattern in ENTITIES.items() if re.search(pattern, text, re.I)]
    if "coreweave" in entities and re.search(r"credit|debt|capital|backstop|strength|bonds|financing", text, re.I):
        speaker_key = "huang" if re.search(r"huang", text, re.I) else "other"
        return "coreweave:credit:" + speaker_key, 10800, True
    if "meta" in entities and re.search(r"muse|wonder", text, re.I):
        return "meta:muse", 10800, True
    return "entities:" + ",".join(sorted(entities)), 10800, False


def facts(text: str) -> list[str]:
    lines = re.split(r"\n+|\s+[•]\s+", text)
    result = []
    section = ""
    for line in lines:
        line = re.sub(r"https?://\S+", "", line).strip(" *•\t")
        line = re.sub(r"^-\s+", "", line)  # bullet, never a negative number
        # A ticker-only trailing line is attribution, not an additional claim.
        if not re.sub(r"[$#][\w!]+|[.\s]", "", line):
            continue
        if re.fullmatch(r"(?:CORE|HEADLINE)\s*:?", line, re.I):
            section = line.rstrip(":")
            continue
        if section and re.match(r"[MY]/[MY]\s*:", line, re.I):
            line = section + " " + line
        if len(normalized(line).split()) >= 3:
            result.append(line)
    return result or [text.strip()]


@lru_cache(maxsize=2048)
def signature(text: str) -> tuple:
    norm = normalized(text)
    # Numeric values, units, reporting periods, actors, and direction cannot
    # disappear during fuzzy deduplication (actual vs forecast stays distinct).
    nums = tuple(re.findall(r"[+\-]?\d[\d,.]*(?:\s*%|\s*(?:BILLION|MILLION|BPS|BASIS POINTS))?", norm))
    protected = tuple(sorted(set(re.findall(
        r"\b(?:NO|NOT|NEVER|NEEDS?|DOESN|CAN|COULD|MAY|WILL|CONFIRMED|RUMOU?R|DENIES|"
        r"HIGHER|LOWER|UP|DOWN|INCREAS\w*|DECREAS\w*|ACTUAL|FORECAST|EXPECTED|PREVIOUS|"
        r"FINAL|PRELIMINARY|REVISED|REVISION|CORRECTION|CORRECTED|UNCONFIRMED|"
        r"AGREE\w*|REJECT\w*|DENY|DENIED|PROPOS\w*|CONSIDER\w*|APPROV\w*|IMPOS\w*|LIFT\w*|"
        r"WAIV\w*|EXEMPT\w*|HOLD\w*|KEEPS?|KEPT|CUTS?|RAIS\w*|SEES|EXPECTS|"
        r"IF|UNLESS|CONDITIONAL|PENDING|ALLEGED|REPORTED|CLAIMS?|AWAIT\w*|SIGNED?|CANCEL\w*|DELAY\w*|"
        r"CRUDE|GASOLINE|DISTILLATE|CUSHING|INFLOWS?|OUTFLOWS?|BUILDS?|DRAWS?|"
        r"LONGS?|SHORTS?|WITHDRAWALS?|DEPOSITS?|SPOT|FUTURES|OPTIONS|STAKING|"
        r"OPEN\w*|CLOS\w*|REOPEN\w*|BLOCKAD\w*|HALT\w*|SUSPEND\w*|RESUM\w*|"
        r"ATTACK\w*|INTERCEPT\w*|DAMAG\w*|EXPLOSION\w*|"
        r"JAN\w*|FEB\w*|MAR\w*|APR\w*|MAY|JUN\w*|JUL\w*|AUG\w*|SEP\w*|OCT\w*|NOV\w*|DEC\w*|"
        r"MOM|YOY|CORE|HEADLINE)\b", norm))))
    entities = tuple(name for name, pattern in ENTITIES.items() if re.search(pattern, text, re.I))
    units = tuple(re.findall(r"[$€£¥](?=\s*\d)|%|\b(?:USD|EUR|GBP|JPY|BPS|BILLION|MILLION)\b|\b[MY]/[MY]\b|[+\-]\s*(?=\d)", text.upper()))
    actors = tuple(name for name, pattern in (ACTORS | MARKET_ACTORS).items() if re.search(pattern, text, re.I))
    jurisdictions = tuple(sorted(set(re.findall(r"\b(?:EU|US|UK|CHINA|INDIA|JAPAN|RUSSIA|UKRAINE|"
        r"SINGAPORE|POLAND|KAZAKHSTAN|UZBEKISTAN|SAUDI|UAE|SWITZERLAND|GERMANY|FRANCE|ITALY|"
        r"CANADA|AUSTRALIA|TURKEY|BRAZIL|MEXICO|SOUTH KOREA|HONG KONG)\b", norm))))
    quantities = tuple(re.findall(r"\d[\d,.]*\s*(MBBL|MMBBL|MLN|BLN|BPD|MM|K|M|B|T|BTC|ETH|TONNES|TONS|OUNCES|OZ|KG)\b", text.upper()))
    roles = tuple(re.findall(r"\b(?:ACTUAL|FORECAST|EXPECTED|PREVIOUS|PREV|EST|ESTIMATE|PRIOR)\b", norm))
    return nums, protected, entities, units, actors, jurisdictions, quantities, roles


def claim_key(text: str) -> str | None:
    """Narrow equivalences; a bundle of multiple claims must be split first."""
    t = normalized(text)
    if re.search(r"COREWEAVE|CRWV", t):
        if re.search(r"COST OF CAPITAL.*DECREAS", t) and not re.search(r"BACKSTOP|STRENGTH|\d", t):
            return "coreweave:cost-decreasing"
        if re.search(r"STRENGTH.*IMPROV", t) and not re.search(r"BACKSTOP|CAPITAL|\d", t):
            return "coreweave:strength-improving"
        if re.search(r"(?:DOESN T|DOES NOT).*NEED.*BACKSTOP", t) and not re.search(r"STRENGTH|COST|\d", t):
            return "coreweave:no-backstop"
    return None


def same_fact(a: str, b: str) -> bool:
    na, nb = normalized(a), normalized(b)
    if signature(a) != signature(b):
        return False
    if na == nb:
        return True
    # Semantic aliases are restricted to the same speaker and protected values.
    ka, kb = claim_key(a), claim_key(b)
    sa, sb = SPEAKER.search(a), SPEAKER.search(b)
    if (sa[1].lower() if sa else None) != (sb[1].lower() if sb else None):
        return False
    if ka and ka == kb:
        return True
    if not signature(a)[2] and not sa:
        return False  # unknown actors/indicators: exact normalization only
    ta, tb = set(na.split()), set(nb.split())
    return len(ta & tb) / max(1, len(ta | tb)) >= .87 and SequenceMatcher(None, na, nb).ratio() >= .90


def build_events(messages: list[dict], min_materiality: str = "all",
                 instrument: str | None = None) -> dict:
    """Input structured archive messages; return newest-first event objects.

    Groups use fixed windows from their first message, never a sliding chain.
    IDs and first_seen are scoped to the selected channel/asset/date window.
    Every message belongs to one group; every novel fact remains available.
    """
    if min_materiality not in ("all", "medium", "high"):
        raise ValueError("min_materiality must be all, medium, or high")
    groups: list[dict] = []
    buckets: dict[tuple, list[dict]] = {}
    repeats = 0
    for message in sorted(messages, key=lambda m: (m["ts"], str(m["id"]))):
        text = message.get("raw_text", message["text"])
        at = datetime.fromisoformat(message["ts"].replace("Z", "+00:00"))
        key, seconds, known = identity(text, instrument)
        channel = message.get("channel_id", message.get("channel", ""))
        candidates = buckets.setdefault((channel, key), [])
        event = None
        for candidate in reversed(candidates):
            if (at - candidate["_at"]).total_seconds() > seconds:
                break
            if known or same_fact(text, candidate["_text"]):
                event = candidate
                break
            # Generic entities alone do not establish a shared event.
            a, b = set(normalized(text).split()), set(normalized(candidate["_text"]).split())
            if key != "entities:" and key != "mixed" and len(a & b) / max(1, len(a | b)) >= .60:
                event = candidate
                break
        if event is None:
            event_id = hashlib.sha256(f"{VERSION}:{channel}:{message['id']}".encode()).hexdigest()[:20]
            event = {"event_id": event_id, "event_family": key, "first_seen": message["ts"],
                     "last_updated": message["ts"], "last_seen": message["ts"],
                     "source_ids": [], "source_links": [], "facts": [], "updates": [],
                     "_at": at, "_text": text}
            groups.append(event)
            candidates.append(event)
        event["source_ids"].append(message["id"])
        if message.get("permalink"):
            event["source_links"].append(message["permalink"])
        event["last_seen"] = message["ts"]
        added = []
        for fact_text in facts(text):
            existing = next((f for f in event["facts"] if same_fact(fact_text, f["text"])), None)
            if existing:
                if message["id"] not in existing["source_ids"]:
                    existing["source_ids"].append(message["id"])
            else:
                level, reason = priority(fact_text)
                message_level, message_reason = priority(text)
                # Recaps/promotions can contain financial keywords in their body;
                # those keywords do not make the programme invitation fresh news.
                if message_level == "low" and message_reason in (
                    "recap rather than a fresh event", "promotion or programme invitation"
                ):
                    level, reason = message_level, message_reason
                elif key.startswith("release:") and re.search(r"\d", fact_text) and re.search(
                    r"actual|forecast|exp\b|expected|est\b|prev\b|m/m|y/y|year.over.year|month.over.month", fact_text, re.I
                ):
                    level, reason = "high", "economic release values; indicator supplied by message context"
                elif level != "low" and (regional_reason := priority_reason(fact_text, key)):
                    level, reason = "high", regional_reason
                elif level != "low" and (specific_priority := market_priority(fact_text, key)):
                    level, reason = specific_priority
                number = len(event["facts"])
                event["facts"].append({"text": fact_text, "first_seen": message["ts"],
                    "source_ids": [message["id"]], "materiality": level, "importance_reason": reason})
                added.append(number)
        repeats += not bool(added)
        if added:
            event["last_updated"] = message["ts"]
        event["updates"].append({"source_id": message["id"], "ts": message["ts"],
                                 "new_fact_indices": added, "repeat_only": not bool(added)})
    for event in groups:
        event.pop("_at")
        event.pop("_text")
        event["message_count"] = len(event["source_ids"])
        event["materiality"] = max((f["materiality"] for f in event["facts"]), key=LEVELS.get)
        event["importance_reasons"] = sorted({f["importance_reason"] for f in event["facts"]
                                            if f["materiality"] == event["materiality"]})
    threshold = -1 if min_materiality == "all" else LEVELS[min_materiality]
    selected = [g for g in groups if LEVELS[g["materiality"]] >= threshold]
    return {"event_rules_version": VERSION, "scope": "selected channel, asset and date window",
            "materiality_basis": "rule-based potential importance; price impact not measured",
            "novelty_basis": "conservative local matching; unrecognized paraphrases remain as separate facts",
            "raw_message_count": len(messages), "grouped_event_count": len(groups),
            "returned_event_count": len(selected), "repeat_only_message_count": repeats,
            "novel_fact_count": sum(len(g["facts"]) for g in groups),
            "events_by_materiality": {level: sum(g["materiality"] == level for g in groups) for level in LEVELS},
            "events": sorted(selected, key=lambda g: (g["last_seen"], g["event_id"]), reverse=True)}
