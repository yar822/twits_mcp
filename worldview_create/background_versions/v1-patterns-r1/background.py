"""Read cached price explanations using bounded lexical patterns only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import sqlite3


RULE_VERSION = "asset-background-patterns-v1"
ASSETS = {
    "GC1!": r"\b(?:gold|bullion|XAU(?:USD)?)\b|XAU/USD|GC1!|золот\w*",
    "BTCUSD": r"\b(?:bitcoin|BTC(?:USD)?)\b|битко\w*|биткой\w*",
    "BRN1!": r"\b(?:brent|WTI|crude|oil prices?)\b|BRN1!|нефт\w*",
    "NQ1!": r"\b(?:Nasdaq(?:[- ]100)?|NDX)\b|NQ1!|насдак\w*",
    "MX1!": r"\b(?:IMOEX|MOEX index)\b|MX1!|индекс\w*\s+мосбирж\w*",
    "USDRUB": r"\b(?:USD/?RUB|rouble|ruble)\b|SI1!|рубл\w*",
}
MOVEMENT = re.compile(
    r"\b(?:falls?|fell|falling|drops?|dropped|dropping|declin\w*|slid\w*|slip\w*|"
    r"loss(?:es)?|sell[- ]?off|retreat\w*|lower|down|up|rises?|risen|rose|rising|gains?|gained|"
    r"rall\w*|surge\w*|jump\w*|higher|rebound\w*|recover\w*|steady|unchanged|"
    r"finds? support|no reaction|did not react)\b|"
    r"пада\w*|упал\w*|сни[жз]\w*|обвал\w*|раст[её]\w*|вырос\w*|рост\w*|"
    r"подорож\w*|подешев\w*|укреп\w*|ослаб\w*", re.I)
STRONG_CAUSE = re.compile(
    r"\b(?:driven by|because(?: of)?|due to|owing to|weighed (?:on|down by)|"
    r"weighing on|fuel(?:ed|led) by|lifted by|supported by|pressured by|"
    r"attributed to|triggered by|sparked by|on (?:hopes|concerns|fears) (?:of|over)|"
    r"(?:pushed|sent|drove|lifted|boosted|dragged|weighed|pressured))\b|"
    r"из-за|благодаря|на фоне|под давлением", re.I)
WEAK_CAUSE = re.compile(r"\b(?:as|after|amid|following|despite)\b|после|несмотря на", re.I)
CATALYST = re.compile(
    r"\b(?:hawkish|dovish|Fed|FOMC|rates?|yields?|dollar|DXY|inflation|CPI|PCE|"
    r"payrolls?|jobs|policy|tariffs?|sanctions?|war|conflict|ceasefire|demand|supply|"
    r"inflows?|outflows?|ETF\w*|central banks?|profit[- ]taking|liquidations?|"
    r"earnings|debt|funding|liquidity|purchases?|selling|buying|cuts?|hikes?)\b|"
    r"став\w*|инфляц\w*|санкц\w*|спрос\w*|предложен\w*|доходност\w*|"
    r"доллар\w*|политик\w*|войн\w*|пошлин\w*", re.I)
FORECAST = re.compile(r"\b(?:may|might|could|will|would|expected to|forecast to|set to|poised to)\s+(?:\w+\s+){0,2}$", re.I)


def instant(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("start, end and as_of must be ISO-8601 timestamps")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def utc(stamp):
    return stamp.isoformat().replace("+00:00", "Z")


def explanation_spans(text, instrument):
    """Return verbatim passages, never inferred reasons or regenerated quotations.

    Sentences/newlines bound matching in digests. A 320-character neighborhood
    bounds each asset mention; its price movement must be within 100 characters.
    These lexical links are candidates, not validated causal relationships.
    """
    if instrument not in ASSETS:
        raise ValueError("unsupported background instrument: " + instrument)
    asset = re.compile(ASSETS[instrument], re.I)
    spans = []
    seen = set()
    for sentence in re.finditer(r"[^\n]+", text):
        # Do not split decimal prices or the apostrophes used in news prose.
        for part in re.finditer(r".+?(?:[.!?](?=\s+[A-ZА-Я])|$)", sentence.group()):
            passage = part.group()
            for mention in asset.finditer(passage):
                left, right = max(0, mention.start() - 320), min(len(passage), mention.end() + 320)
                excerpt = passage[left:right]
                def distance(move):
                    return max(0, move.start() - (mention.end() - left),
                               mention.start() - left - move.end())

                moves = sorted((m for m in MOVEMENT.finditer(excerpt) if distance(m) <= 100), key=distance)
                if not moves:
                    continue
                # Do not replace a forecasted asset move with another asset's
                # observed move (e.g. "Gold could fall because of higher yields").
                if FORECAST.search(excerpt[max(0, moves[0].start() - 45):moves[0].start()]):
                    continue
                cause = STRONG_CAUSE.search(excerpt)
                rule = "explicit_causal_phrase"
                if cause is None:
                    cause = WEAK_CAUSE.search(excerpt)
                    if cause is None or not CATALYST.search(excerpt):
                        continue
                    rule = "connector_with_market_catalyst"
                start = sentence.start() + part.start() + left
                end = start + len(excerpt)
                if (start, end) not in seen:
                    spans.append({"start": start, "end": end, "text": excerpt, "rule": rule,
                                  "asset_match": mention.group(), "movement_match": moves[0].group(),
                                  "cause_match": cause.group()})
                    seen.add((start, end))
    return spans


def get_asset_background(database, instrument, channel, channel_id, username, start, end, as_of):
    """Return all local matches; no downloads, classification writes or inference."""
    if instrument not in ASSETS:
        raise ValueError("unsupported background instrument: " + instrument)
    begin, finish, cutoff = map(instant, (start, end, as_of))
    if begin > finish:
        raise ValueError("start must not be later than end")
    messages = []
    with sqlite3.connect(Path(database).resolve().as_uri() + "?mode=ro", uri=True) as connection:
        connection.row_factory = sqlite3.Row
        # Day bounds tolerate both historical second and microsecond encodings.
        # Exact inclusive/exclusive comparisons below use parsed UTC datetimes.
        rows = connection.execute(
            "SELECT message_id,message_datetime,message,hashtags_json,urls_json FROM messages "
            "WHERE channel_id=? AND message_datetime>=? AND message_datetime<?",
            (channel_id, begin.date().isoformat(), (finish.date() + timedelta(days=1)).isoformat()))
        for row in rows:
            published = instant(row["message_datetime"])
            if not (begin <= published <= finish and published < cutoff):
                continue
            spans = explanation_spans(row["message"], instrument)
            if spans:
                messages.append({"id": f"{channel_id}:{row['message_id']}", "ts": utc(published),
                                 "channel": channel, "channel_id": channel_id,
                                 "permalink": f"https://t.me/{username}/{row['message_id']}",
                                 "text": row["message"], "raw_text": row["message"],
                                 "hashtags": json.loads(row["hashtags_json"]),
                                 "urls": json.loads(row["urls_json"]), "explanation_spans": spans})
        coverage = [(instant(r[0]), instant(r[1])) for r in connection.execute(
            "SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=? ORDER BY covered_from",
            (channel_id,))]
    # UTC microsecond timestamps make an exclusive as_of representable here.
    effective_end = min(finish, cutoff - timedelta(microseconds=1))
    gaps, position = [], begin
    for low, high in sorted(coverage):
        if high < position or low > effective_end:
            continue
        if low > position:
            gaps.append({"start": utc(position), "end": utc(low - timedelta(microseconds=1))})
        position = max(position, high + timedelta(microseconds=1))
    if position <= effective_end:
        gaps.append({"start": utc(position), "end": utc(effective_end)})
    messages.sort(key=lambda r: (instant(r["ts"]), int(r["id"].split(":")[-1])), reverse=True)
    return {"instrument": instrument, "channel": channel, "start": utc(begin), "end": utc(finish),
            "as_of": utc(cutoff), "timezone": "UTC", "count": len(messages), "messages": messages,
            "coverage": {"complete": not gaps, "gaps": gaps,
                         "effective_end": utc(effective_end) if effective_end >= begin else None},
            "rule_version": RULE_VERSION, "selection_method": "heuristic_patterns",
            "as_of_policy": "publication_time_exclusive; historical text revisions are not available",
            "new_model_calls": 0, "telegram_fetches": 0}
