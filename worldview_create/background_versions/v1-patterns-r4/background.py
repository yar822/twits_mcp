"""Read cached price explanations using bounded lexical patterns only."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import re
import sqlite3


RULE_VERSION = "asset-background-patterns-v1.2"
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
    r"rall\w*|surge\w*|jump\w*|higher|rebound\w*|recover\w*|stead\w*|unchanged|"
    r"climb\w*|advance\w*|slump\w*|weaken\w*|strengthen\w*|bounce\w*|"
    r"holds?|holding|held|trades?|traded|muted|pressure|capped|cap gains|tops?|topp\w*|hits?|fluctuat\w*|"
    r"dump\w*|ripp\w*|stands? firm|stays?|pinned|changed|"
    r"finds? support|no reaction|did not react)\b|"
    r"пада\w*|упал\w*|сни[жз]\w*|обвал\w*|раст[её]\w*|вырос\w*|рост\w*|"
    r"подорож\w*|подешев\w*|укреп\w*|ослаб\w*", re.I)
STRONG_CAUSE = re.compile(
    r"\b(?:driven by|because(?: of)?|due to|owing to|weighed (?:on|down by)|"
    r"weighing on|fuel(?:ed|led) by|lifted by|supported by|pressured by|pinned by|aided by|helped by|under pressure from|"
    r"attributed to|triggered by|sparked by|on (?:hopes|concerns|fears) (?:of|over)|"
    r"(?:pushed|sent|drove|lifted|boosted|dragged|weighed|pressured))\b|"
    r"из-за|благодаря|на фоне|под давлением", re.I)
WEAK_CAUSE = re.compile(r"\b(?:as|after|amid|following|despite|though|on)\b|после|несмотря на", re.I)
CATALYST = re.compile(
    r"\b(?:hawkish|dovish|Fed|FOMC|rates?|yields?|dollar|DXY|inflation|CPI|PCE|"
    r"payrolls?|jobs|policy|tariffs?|sanctions?|war|conflict|ceasefire|demand|supply|"
    r"inflows?|outflows?|ETF\w*|central banks?|profit[- ]taking|liquidations?|"
    r"earnings|debt|funding|liquidity|purchases?|selling|buying|cuts?|hikes?|"
    r"oil|crude|Treasur\w*|USD|PPI|wholesale prices?|safe.haven|hedg\w*|momentum|"
    r"Middle East|Mideast|Hormuz|Iran|geopolitical|volatility|fiscal|debasement|labor|labour)\b|"
    r"став\w*|инфляц\w*|санкц\w*|спрос\w*|предложен\w*|доходност\w*|"
    r"доллар\w*|политик\w*|войн\w*|пошлин\w*", re.I)
FORECAST = re.compile(r"\b(?:may|might|could|can|will|would|expected to|forecast to|set to|poised to)\s+(?:\w+\s+){0,3}$", re.I)
NON_PRICE_SUBJECT = re.compile(r"\b(?:reserves?|holdings?|ETFs?|funds?|flows?|AUM|"
    r"speculators?|positions?|miners?|producers?|shipments?|imports?|exports?|"
    r"earnings|shares?|income|target|trade|buyers?|medals?|cards?)\b", re.I)
OTHER_SUBJECT = re.compile(r"\b(?:dollar|USD|yields?|bonds?|oil|crude|stocks?|shares?|"
    r"yen|Nasdaq|Brent|WTI|S&P|Fed|rates?|demand|inflation|jobs|payrolls?)\b", re.I)
CLAUSE_JOIN = re.compile(r"\b(?:as|after|while|with|amid|following|on|despite|though|and|but|because|if)\b|[;|]", re.I)
ATTRIBUTION_VERB = r"\b(?:push\w*|sent|send\w*|drove|driv\w*|lift\w*|boost\w*|drag\w*|weigh\w*(?:\s+on)?|pressur\w*|support\w*|cap\w*|hit\w*|help\w*)\b"


def passages(text):
    """Yield exact sentence/line spans without breaking U.S./U.K. abbreviations."""
    for line in re.finditer(r"[^\n]+", text):
        body, start = line.group(), 0
        for boundary in re.finditer(r"[.!?]\s+(?=[A-ZА-Я])|\s*\|\|\s*", body):
            prefix = body[:boundary.start() + 1]
            if re.search(r"\b(?:U\.S|U\.K|Mr|Mrs|Ms|Dr|vs|Jan|Feb|Sep|Sept|Oct|Nov|Dec)\.$", prefix, re.I):
                continue
            end = boundary.start() if '||' in boundary.group() else boundary.start() + 1
            yield line.start() + start, body[start:end]
            start = boundary.end()
        if start < len(body):
            yield line.start() + start, body[start:]


def instant(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("start, end and as_of must be ISO-8601 timestamps")
    stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return stamp.replace(tzinfo=timezone.utc) if stamp.tzinfo is None else stamp.astimezone(timezone.utc)


def utc(stamp):
    return stamp.isoformat().replace("+00:00", "Z")


def explanation_spans(text, instrument):
    """Return verbatim passages, never inferred reasons or regenerated quotations.

    Sentence/line boundaries preserve digest structure and U.S. abbreviations.
    Bind movement to the asset before considering a nearby causal connection.
    These lexical links are candidates, not validated causal relationships.
    """
    if instrument not in ASSETS:
        raise ValueError("unsupported background instrument: " + instrument)
    asset = re.compile(ASSETS[instrument], re.I)
    spans = []
    seen = set()
    asset_object = r"(?:" + ASSETS[instrument] + (r"|bullion|the metal|prices|gains" if instrument == 'GC1!' else r"|prices|gains") + r")"
    reverse = re.compile(ATTRIBUTION_VERB + r"\s+(?:spot\s+)?(?:[\w-]+(?:,\s*|\s+)){0,4}?(?:equities/)?" + asset_object, re.I)
    for offset, passage in passages(text):
        for mention in asset.finditer(passage):
            around = passage[max(0, mention.start() - 24):mention.end() + 50]
            if instrument == 'GC1!' and re.search(r"Gold Fields|Harmony Gold|Laopu Gold|Star Gold Coast|gold bars and cash", around, re.I):
                continue
            # A reserve/ETF/company quantity is a different subject from price.
            tail = passage[mention.end():mention.end() + 40]
            if re.match(r"(?:[- ]backed)?\s+(?:reserves?|holdings?|ETFs?|funds?|speculators?|miners?|producers?|shipments?)\b", tail, re.I):
                continue
            if re.match(r"[’']s\b.{0,25}\b(?:trade|target|holdings?|reserves?)\b", tail, re.I):
                continue
            moves = []
            for move in MOVEMENT.finditer(passage, mention.end()):
                if move.start() - mention.end() > 90:
                    break
                between = passage[mention.end():move.start()]
                between = re.sub(r"\bon track for\b", '', between, flags=re.I)
                between = re.sub(r"^\s+and\s+(?:silver|platinum|palladium)\s+(?:prices?\s+)?", '', between, flags=re.I) if instrument == 'GC1!' else between
                if CLAUSE_JOIN.search(between) or NON_PRICE_SUBJECT.search(between) or OTHER_SUBJECT.search(between):
                    continue
                if FORECAST.search(passage[max(0, move.start() - 55):move.start()]):
                    continue
                moves.append(move)
            coordinated = None
            if moves:
                move = moves[0]
            else:
                # Explicit reverse syntax: 'yields pressure non-yielding Gold',
                # or 'jobs pushed yields lower, Gold to $4,153'.
                reverse_moves = [m for m in reverse.finditer(passage)
                                 if m.start() < mention.start() and m.end() >= mention.end()
                                 and not re.match(r'(?:support\w*|help\w*)\b', m.group(), re.I)
                                 and not re.search(r'\b(?:may|might|could|can|will|would)\b', passage[max(0, m.start() - 120):m.start()], re.I)]
                coordinated = re.search(ATTRIBUTION_VERB + r"[^.;]{0,120},\s*" + re.escape(mention.group()) + r"\s+to\s+[$\d]", passage, re.I)
                if not reverse_moves and not coordinated:
                    continue
                move = reverse_moves[-1] if reverse_moves else coordinated
            left, right = max(0, mention.start() - 260), min(len(passage), move.end() + 500)
            excerpt = passage[left:right]
            cause, rule = None, None
            if coordinated and CATALYST.search(excerpt):
                cause, rule = coordinated, 'reported_transmission_chain'
            # An explicit verb must point at this asset, not a neighbouring one.
            for match in reverse.finditer(excerpt):
                if CATALYST.search(excerpt):
                    cause, rule = match, 'asset_linked_attribution'
                    break
            if cause is None:
                before = passage[left:mention.start()]
                chain = re.search(ATTRIBUTION_VERB + r"[^;]{0,160}\b(?:repric\w*|yields?|dollar|USD|rates?)\b[^;]{0,80}(?:,\s*while|,?\s*and|,\s*with)\s*$", before, re.I)
                if chain and CATALYST.search(before):
                    cause, rule = chain, 'reported_transmission_chain'
            if cause is None:
                after = passage[move.end():right]
                # End causal search when a separate asset/list clause begins.
                cut = re.search(r";(?!\s*(?:(?:the\s+)?(?:pullback|decline|rally|move|gain)|Fed\b))|\|\||,\s+(?:while|whereas)\b", after, re.I)
                if cut:
                    after = after[:cut.start()]
                strong = STRONG_CAUSE.search(after)
                # Bare verbs (sent/pushed/etc.) are handled by the asset-object rule.
                if strong and re.search(r"\b(?:by|because|due|owing|from|on)\b|из-за|благодаря|на фоне", strong.group(), re.I):
                    cause, rule = strong, 'explicit_causal_phrase'
                if cause is None:
                    for match in WEAK_CAUSE.finditer(after):
                        reason = after[match.end():match.end() + 260]
                        prefix = after[:match.start()]
                        if re.search(r'longer.term|portfolio hedge', prefix, re.I):
                            continue
                        if re.search(r"\b(?:await\w*|watch\w*|Bitcoin|Ether|euro|yen|Nasdaq|Brent|WTI)\b", prefix, re.I):
                            continue
                        if re.search(r"^\s+(?:(?:markets?|traders?|investors?)\s+)?(?:also\s+)?(?:await\w*|watch\w*|eye\w*|evaluat\w*|brace\w*)\b", reason, re.I):
                            continue
                        if match.group().lower() == 'though' and re.search(r'longer.term|appeal|portfolio hedge', reason, re.I):
                            continue
                        reason = re.split(r"\b(?:though|while|but|since|before)\b|;", reason, maxsplit=1, flags=re.I)[0]
                        if CATALYST.search(reason):
                            cause, rule = match, 'connector_with_market_catalyst'
                            break
                if cause is None:
                    support = re.search(r"\bwith\b(.{0,200}?)\b(?:support\w*|help\w*|weigh\w*|pressur\w*)", after, re.I)
                    dash = re.search(r"[—–]\s*(.{1,200})", after)
                    match = support or dash
                    if match and CATALYST.search(match.group()):
                        cause, rule = match, 'linked_supporting_context'
            if cause is None:
                continue
            start, end = offset + left, offset + right
            if (start, end) not in seen:
                spans.append({'start': start, 'end': end, 'text': excerpt, 'rule': rule,
                              'asset_match': mention.group(), 'movement_match': move.group(),
                              'cause_match': cause.group()})
                seen.add((start, end))
    return spans


def get_asset_background(database, instrument, channel, channel_id, username, start, end, as_of, version=None):
    """Return all local matches; no downloads, classification writes or inference."""
    if version is None:
        version = 'v3' if instrument == 'GC1!' and channel == 'marketfeed' else 'v1'
    if version == 'v3':
        from .background_evidence import get_asset_background as evidence_background
        return evidence_background(instrument, channel, channel_id, start, end, as_of)
    if version == 'v2':
        from .background_judge import get_asset_background as cached_background
        return cached_background(instrument, channel, channel_id, start, end, as_of)
    if version != 'v1':
        raise ValueError('background version must be v1 (patterns), v2 (cached updated judge), or v3 (cached v6.2.1 evidence)')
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
            "background_version": "v1", "rule_version": RULE_VERSION, "selection_method": "heuristic_patterns",
            "as_of_policy": "publication_time_exclusive; historical text revisions are not available",
            "new_model_calls": 0, "telegram_fetches": 0}
