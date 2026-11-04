"""Asset-specific energy, gold and crypto event containers.

Do not infer equal claims from equal families. Each metric, correction and
opposing statement still passes through the protected fact comparator.
"""
from __future__ import annotations

import re

ASSETS = {"BRN1!", "GC1!", "BTCUSD"}
ENTITIES = {
    "bitcoin": r"\b(?:Bitcoin|BTC|BTCUSD)\b", "ethereum": r"\b(?:Ethereum|ETH|ETHUSD)\b",
    "tether": r"\b(?:Tether|USDT)\b", "circle": r"\b(?:Circle|USDC)\b",
    "binance": r"\bBinance\b", "coinbase": r"\bCoinbase\b", "bybit": r"\bBybit\b",
    "okx": r"\bOKX\b", "kraken": r"\bKraken\b", "ftx": r"\bFTX\b",
    "strategy": r"\b(?:MicroStrategy|Strategy|MSTR|Saylor)\b",
    "metaplanet": r"\bMetaplanet\b", "mara": r"\b(?:Marathon Digital|MARA)\b",
    "eia": r"\bEIA\b", "api_inventory": r"\bAPI\b(?=.{0,55}(?:crude|inventor|stock))",
    "iea": r"\bIEA\b", "opec": r"\bOPEC\b", "aramco": r"\bAramco\b",
    "gold": r"\b(?:gold|bullion|XAU(?:USD)?)\b",
    "spdr": r"\b(?:SPDR|GLD)\b", "ishares": r"\b(?:iShares|IBIT|IAU|ETHA)\b",
    "pboc": r"\b(?:PBOC|People['’]s Bank of China)\b",
    "goldman": r"\bGoldman(?: Sachs)?\b", "jpmorgan": r"\b(?:JPMorgan|JP Morgan)\b",
    "ubs": r"\bUBS\b", "citi": r"\b(?:Citi|Citigroup)\b",
}
ACTORS = {
    "trump": r"\bTrump\b", "araghchi": r"\bAraghchi\b",
    "netanyahu": r"\bNetanyahu\b", "pezeshkian": r"\bPezeshkian\b",
    "gulf-ministers": r"\bGulf (?:foreign )?ministers\b",
    "centcom": r"\b(?:CENTCOM|US military|U\.S\. military)\b",
    "israel": r"\b(?:IDF|Israeli military|Israel['’]s military)\b",
    "iran": r"\b(?:IRGC|Iranian military|Iran['’]s military)\b",
    "houthi": r"\bHouthi\w*\b",
}
MONTH = r"JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?|SEP(?:T(?:EMBER)?)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?"


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def period(text: str) -> str:
    """Only explicit reporting dates; do not invent dates for 'yesterday'."""
    dates = re.finditer(r"\b(?:20\d\d-\d\d-\d\d|\d{1,2}[-/](?:" + MONTH + r")(?:[-/]20\d\d)?|(?:" + MONTH + r")\.?\s+\d{1,2}(?:,?\s+20\d\d)?)\b", text, re.I)
    for date in dates:
        context = text[max(0, date.start() - 20):date.start()]
        if not has(r"\b(?:since|before|previous|prior to|compared with)\b", context):
            return date[0].lower().replace(" ", "")
    return "unspecified"


def flow_period(text: str) -> str:
    explicit = period(text)
    if explicit != "unspecified":
        return "date-" + explicit
    quarter = re.search(r"\bQ([1-4])\s*(20\d\d)?\b", text, re.I)
    if quarter:
        return "quarter-" + quarter[0].lower().replace(" ", "")
    month = re.search(r"\b(?:in|for|during)\s+(" + MONTH + r")\b", text, re.I)
    if month:
        return "month-" + month[1][:3].lower()
    day = re.search(r"\b(?:yesterday|today|Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", text, re.I)
    if day:
        return "day-" + day[0].lower()
    if has(r"weekly|past (?:\w+ )?(?:days|week)|seven trading days", text):
        return "weekly"
    return "monthly" if has(r"monthly", text) else "unspecified"


def named(text: str, choices: dict[str, str], default: str = "unspecified") -> str:
    return next((name for name, pattern in choices.items() if has(pattern, text)), default)


def geography(text: str) -> str:
    return named(text, {"us": r"\b(?:US|U\.S\.|United States|Trump|SEC|CFTC|OFAC)\b",
        "china": r"\b(?:China|Chinese|PBOC)\b", "uk": r"\b(?:UK|Britain|British|FCA)\b",
        "eu": r"\b(?:EU|European Union|MiCA)\b", "hong-kong": r"\b(?:Hong Kong|SFC)\b",
        "japan": r"\bJapan\b", "india": r"\bIndia\b", "turkey": r"\b(?:Turkey|Turkish)\b"})


def speaker(text: str) -> str:
    head = re.split(r":|\n|\bSAYS\b", text[:120], maxsplit=1, flags=re.I)[0]
    return named(head, ACTORS)


def gulf_family(text: str) -> tuple[str, int, bool] | None:
    iran = has(r"\b(?:Iran|Iranian|Tehran|IRGC|Araghchi|Pezeshkian)\b", text)
    gulf = has(r"\b(?:Hormuz|Saudi|Aramco|Houthi\w*|Yemen|Gulf|Israel|Israeli|UAE|Qatar|Bahrain|Kuwait)\b", text)
    if not (iran or gulf):
        return None
    if iran and has(r"\b(?:sanction\w*|embargo\w*)\b", text):
        target = "oil" if has(r"\b(?:oil|petroleum|tankers?|refiner\w*)\b", text) else "general"
        return f"oil:iran-sanctions:{geography(text)}:{target}", 7200, True
    if has(r"\bHormuz\b", text) and has(r"\b(?:open\w*|clos\w*|blockad\w*|transit|passage|access|reopen\w*)\b", text):
        return "oil:hormuz:access", 7200, True
    if iran and has(r"\b(?:talks|negotiat\w*|ceasefire|truce|peace|deal|agreement|propos\w*)\b", text):
        track = "nuclear" if has(r"nuclear", text) else "ceasefire" if has(r"ceasefire|truce", text) else "general"
        actor = "shared" if track != "general" else speaker(text)
        return f"oil:iran-diplomacy:{track}:{actor}", 7200, actor != "unspecified"
    if has(r"attack\w*|strikes?|missiles?|drones?|explosion\w*|fire\b|outage\w*|intercept\w*", text):
        facility = re.search(r"\b(Ras Tanura|Abqaiq|Kharg|Ruwais|Jebel Ali|Fujairah|Riyadh|Najran|Yanbu|Jubail)\b", text, re.I)
        if facility:
            return "oil:incident:" + facility[1].lower().replace(" ", "-"), 3600, True
        # Vessel notices need a reference; generic ship attacks remain separate
        # unless their wording provides enough evidence for ordinary matching.
        notice = re.search(r"\b(?:UKMTO|IMO)\s*(?:INCIDENT|REFERENCE|REF|NO\.?|#|:)??\s*([0-9][0-9/-]{3,})\b", text, re.I)
        if notice:
            return "oil:shipping:" + notice[1], 3600, True
        actor = speaker(text)
        area = "iran" if iran else "yemen" if has(r"Houthi|Yemen", text) else "gulf"
        return f"oil:military:{area}:{actor}", 3600, actor != "unspecified"
    return None


def oil_family(text: str) -> tuple[str, int, bool] | None:
    petroleum = has(r"\b(?:crude|oil|gasoline|distillate|Cushing|petroleum)\b", text)
    publisher = named(text, {"eia": r"\b(?:EIA|Energy Information Administration)\b", "api": r"\b(?:API|American Petroleum Institute)\b"})
    if publisher != "unspecified" and petroleum and has(r"inventor\w*|stocks?|build|draw", text):
        return f"oil:inventory:{publisher}:{period(text)}", 3600, True
    if has(r"\b(?:SPR|SPOR|strategic (?:petroleum |oil )?reserves?|IEA)\b", text) and has(r"releas\w*|drawdown|emergency stocks|solicit\w*|offers?.{0,25}barrels", text):
        agency = "iea" if has(r"\bIEA\b", text) else "us-spr" if has(r"\b(?:SPR|SPOR|US|U\.S\.|DOE|Trump)\b", text) else geography(text)
        return "oil:reserve-release:" + agency, 10800, True
    if has(r"\bOPEC\b", text):
        if has(r"outlook|demand|forecast|monthly report", text):
            return "oil:outlook:opec:" + period(text), 7200, True
        if has(r"production|output|supply|cuts?|quotas?|meeting", text):
            member = named(text, {"saudi": r"\bSaudi\b", "russia": r"\bRussia\b", "iraq": r"\bIraq\b", "uae": r"\bUAE\b"}, "collective")
            return "oil:opec-output:" + member, 7200, True
    if has(r"\b(?:IEA|EIA)\b", text) and petroleum and has(r"outlook|demand|forecast|monthly report|STEO", text):
        agency = "iea" if has(r"\bIEA\b", text) else "eia"
        return f"oil:outlook:{agency}:{period(text)}", 7200, True
    if has(r"Baker Hughes", text) and has(r"rig counts?", text):
        return "oil:rig-count:" + geography(text), 3600, True
    return gulf_family(text)


def gold_family(text: str) -> tuple[str, int, bool] | None:
    if not has(r"\b(?:gold|bullion|XAU(?:/?USD)?|GLD|IAU)\b", text):
        return None
    reporter = named(text, {k: ENTITIES[k] for k in ("goldman", "jpmorgan", "ubs", "citi")})
    if (has(r"central banks?|PBOC|People['’]s Bank|reserves?", text) or (
        reporter != "unspecified" and has(r"tonnes|tons", text)
    )) and has(r"buy\w*|bought|purchas\w*|holdings|added|tonnes|tons", text):
        # A research estimate of total purchases and country contributions can
        # share a report; an official country's release has its own issuer key.
        source = reporter if reporter != "unspecified" else geography(text)
        month = re.search(r"\b(JAN(?:UARY)?|FEB(?:RUARY)?|MAR(?:CH)?|APR(?:IL)?|MAY|JUN(?:E)?|JUL(?:Y)?|AUG(?:UST)?|SEP(?:T(?:EMBER)?)?|OCT(?:OBER)?|NOV(?:EMBER)?|DEC(?:EMBER)?)\b(?:\s+(20\d\d))?", text, re.I)
        month_key = month[1][:3].lower() + ("-" + month[2] if month[2] else "") if month else period(text)
        return f"gold:central-bank-flows:{source}:{month_key}", 7200, source != "unspecified"
    if has(r"ETF|SPDR|\bGLD\b|\bIAU\b", text) and has(r"inflows?|outflows?|holdings|tonnes|tons", text):
        issuer = named(text, {"spdr": r"\b(?:SPDR|GLD)\b", "ishares": r"\b(?:iShares|IAU)\b"}, "aggregate")
        return f"gold:etf-flows:{issuer}:{flow_period(text)}", 7200, True
    if reporter != "unspecified" and has(r"target|forecast|sees|expects|outlook", text):
        horizon = re.search(r"\b20\d\d\b", text)
        return f"gold:forecast:{reporter}:{horizon[0] if horizon else 'unspecified'}", 7200, True
    if has(r"\d", text) and has(r"trades?|trading|hits?|record|rises?|falls?|above|below|higher|lower|surges?", text):
        market = "futures" if has(r"futures|COMEX", text) else "spot"
        return "gold:price:" + market, 3600, True
    return None


def crypto_family(text: str) -> tuple[str, int, bool] | None:
    coins = [name for name, pattern in {"btc": r"\b(?:Bitcoin|BTC|BTCUSD|IBIT|FBTC|GBTC)\b", "eth": r"\b(?:Ethereum|Ether|ETH|ETHA|ETHE)\b", "usdt": r"\b(?:Tether|USDT)\b", "usdc": r"\b(?:Circle|USDC)\b"}.items() if has(pattern, text)]
    coin = "+".join(coins) or "sector"
    crypto = coins or has(r"crypto|digital assets?|stablecoins?|Coinbase|Binance|Bybit|Kraken|FTX|OKX", text)
    if not crypto:
        return None
    if has(r"price target|bitcoin target|predict\w*|12.month.{0,20}target", text):
        researcher = named(text, {**{k: ENTITIES[k] for k in ("goldman", "jpmorgan", "ubs", "citi")},
                                 "saylor": r"\bSaylor\b", "cantor": r"\bCantor\b", "bernstein": r"\bBernstein\b"})
        return f"crypto:forecast:{coin}:{researcher}", 7200, researcher != "unspecified"
    platform = named(text, {k: ENTITIES[k] for k in ("binance", "coinbase", "bybit", "kraken", "ftx", "okx", "tether", "circle")})
    if has(r"hack\w*|exploit\w*|stolen|withdrawal\w*.{0,20}(?:halt|suspend)|insolven\w*|bankrupt\w*|depeg", text):
        kind = "solvency" if has(r"insolven|bankrupt|depeg", text) else "security"
        return f"crypto:incident:{platform}:{kind}:{coin}", 7200, platform != "unspecified"
    if has(r"\bETF\w*\b|\b(?:IBIT|FBTC|GBTC|ETHA|ETHE)\b", text):
        if has(r"inflows?|outflows?|net flows?|holdings", text):
            return f"crypto:etf-flows:{coin}:{flow_period(text)}", 7200, True
        if has(r"approv\w*|reject\w*|denie\w*|delay\w*|fil\w*|applica\w*|launch", text):
            issuer = named(text, {"blackrock": r"BlackRock|IBIT|ETHA", "fidelity": r"Fidelity|FBTC", "grayscale": r"Grayscale|GBTC|ETHE"}, "unspecified")
            product = "options" if has(r"options", text) else "staking" if has(r"staking", text) else "spot"
            return f"crypto:etf-regulation:{coin}:{geography(text)}:{issuer}:{product}", 10800, issuer != "unspecified"
    treasury = named(text, {k: ENTITIES[k] for k in ("strategy", "metaplanet", "mara")})
    if treasury != "unspecified" and has(r"buy\w*|bought|acquir\w*|purchas\w*|holdings|holds|treasury", text):
        return f"crypto:treasury:{treasury}:{coin}", 7200, True
    if has(r"strategic.{0,25}(?:reserve|stockpile)|bitcoin reserve|crypto reserve", text):
        state = re.search(r"\b(Texas|Arizona|Florida|Wyoming|New Hampshire)\b", text, re.I)
        return f"crypto:reserve:{state[1].lower() if state else geography(text)}:{coin}", 7200, True
    if has(r"\b(?:SEC|CFTC|MiCA|FCA|SFC|Congress|Senate)\b|regulat\w*|stablecoin bill|crypto bill", text):
        issue = "stablecoin" if has(r"stablecoin", text) else "tax" if has(r"tax", text) else "market-structure"
        return f"crypto:regulation:{geography(text)}:{platform}:{issue}:{coin}", 7200, True
    if has(r"liquidat\w*", text):
        side = "longs" if has(r"longs?|bullish", text) else "shorts" if has(r"shorts?|bearish", text) else "both"
        return f"crypto:liquidations:{coin}:{side}:{period(text)}", 3600, True
    if coins and has(r"\d", text) and has(r"trades?|trading|hits?|record|rises?|falls?|above|below|higher|lower|surges?|under", text):
        return "crypto:price:" + coin, 3600, True
    return None


def macro_family(text: str) -> tuple[str, int, bool] | None:
    if has(r"US (?:interest )?rate futures|Fed.?funds futures|FedWatch|SOFR|traders.{0,35}(?:Fed|rate hikes?|rate cuts?)", text):
        return "macro:us-rate-expectations", 3600, True
    if has(r"\b(?:DXY|dollar index)\b", text) and has(r"\d|higher|lower|rise|fall", text):
        return "macro:dollar-index", 3600, True
    tenor = re.search(r"\b(2|3|5|7|10|20|30)[ -]?(?:year|yr|y)\b", text, re.I)
    if tenor and has(r"Treasury|Treasuries|\bUSTs?\b|(?:US|U\.S\.).{0,25}(?:yields?|bonds?|notes?|auction)", text):
        kind = "auction" if has(r"auction|bid.to.cover|high yield", text) else "yield"
        return f"macro:us-treasury:{tenor[1]}:{kind}", 3600, True
    if has(r"\b(?:FOMC|Federal Reserve|Fed)\b", text) and has(r"minutes|rate decision|raises rates|cuts rates|leaves rates|target range", text):
        return "macro:fed:" + ("minutes" if has(r"minutes", text) else "decision"), 3600, True
    return None


def family(text: str, instrument: str | None) -> tuple[str, int, bool] | None:
    if instrument not in ASSETS:
        return None
    if instrument == "BRN1!":
        return oil_family(text)
    if instrument == "GC1!":
        return gold_family(text) or macro_family(text) or gulf_family(text)
    return crypto_family(text) or macro_family(text)


def priority(text: str, key: str) -> tuple[str, str] | None:
    if key.startswith(("oil:inventory:", "oil:reserve-release:", "oil:opec-output:", "oil:incident:", "oil:hormuz:", "oil:iran-", "oil:shipping:")):
        return "high", "Oil inventories, supply policy or a geopolitical supply/access development"
    if key.startswith(("gold:central-bank-flows:", "gold:etf-flows:")):
        return "high", "Gold purchases, holdings or investment flows; estimates remain attributed"
    if key.startswith(("crypto:etf-", "crypto:treasury:", "crypto:reserve:", "crypto:regulation:", "crypto:incident:")):
        return "high", "Crypto flows, treasury purchases, regulation or platform risk"
    if key.startswith(("gold:price:", "crypto:price:", "crypto:liquidations:")) and not has(r"after|amid|because|due to|following|as\b", text):
        return "low", "Market price/leverage observation; values retained for confirmation"
    return None
