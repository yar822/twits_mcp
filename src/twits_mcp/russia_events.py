"""Bounded Russian market event families, shared by MX and USD/RUB retrieval.

Families are containers for distinct claims, not a declaration of equivalence.
Explicit actors/tracks/targets prevent a whole news cycle becoming one event.
"""
from __future__ import annotations

import re

COMPANIES = {
    "sberbank": r"\bSber(?:bank)?\b", "vtb": r"\bVTB\b",
    "gazprom": r"\bGazprom\b", "rosneft": r"\bRosneft\b",
    "lukoil": r"\bLukoil\b", "novatek": r"\bNovatek\b",
    "nornickel": r"\b(?:Norilsk|Nornickel)\b", "yandex": r"\bYandex\b",
    "severstal": r"\bSeverstal\b", "alrosa": r"\bAlrosa\b",
    "tatneft": r"\bTatneft\b", "surgutneftegas": r"\bSurgutneftegas\b",
}
ACTORS = {
    "trump": r"\bTrump\b", "putin": r"\bPutin\b",
    "zelensky": r"\bZelensk\w*\b", "kremlin": r"\b(?:Kremlin|Peskov)\b",
    "lavrov": r"\bLavrov\b", "ushakov": r"\bUshakov\b",
    "dmitriev": r"\bDmitriev\b", "novak": r"\bNovak\b",
    "nabiullina": r"\bNabiullina\b", "zabotkin": r"\bZabotkin\b",
    "kallas": r"\bKallas\b", "leyen": r"\bvon der Leyen\b",
    "costa": r"\bCosta\b", "merz": r"\bMerz\b", "macron": r"\bMacron\b",
    "witkoff": r"\bWitkoff\b", "kushner": r"\bKushner\b",
}
RUSSIA = r"\b(?:Russia\w*|Kremlin|Moscow|Putin|Peskov|Lavrov|Ushakov|Dmitriev|Nabiullina|Zabotkin|CBR)\b"
UKRAINE = r"\b(?:Ukraine|Ukrainian|Kyiv|Kiev|Zelensk\w*)\b"
CBR = r"\b(?:Bank of Russia|Central Bank of (?:the )?Russia(?:n Federation)?|Russia(?:n|['’]s)? central bank|CBR)\b"
POLICY = r"\b(?:rates?|inflation|monetary|liquidity|capital controls?|currency|FX|rubles?|roubles?|payments?|settlements?|repatriat\w*)\b"
OFFICIAL_POLICY = r"\b(?:Nabiullina|Zabotkin)\b[\s\S]{0,140}" + POLICY + "|" + POLICY + r"[\s\S]{0,140}\b(?:Nabiullina|Zabotkin)\b"
FORECAST = '\\b(?:Sber(?:bank)?|VTB)\\b[^\\n.!?]{0,65}\\b(?:sees|expects?|forecasts?|predicts?)\\s+(?:the\\s+)?(?:domestic\\s+)?central bank\\b(?!\\s+of\\b)'


def has(pattern: str, text: str) -> bool:
    return re.search(pattern, text, re.I) is not None


def actor(text: str) -> str:
    # Prefer an attributed speaker at the start over other people being discussed.
    head = re.split(r":|\n|\bSAYS\b", text[:130], maxsplit=1, flags=re.I)[0]
    return next((name for name, pattern in ACTORS.items() if has(pattern, head)), "unspecified")


def family(text: str) -> tuple[str, int, bool] | None:
    russian = has(RUSSIA, text)
    ukrainian = has(UKRAINE, text)
    companies = [name for name, pattern in COMPANIES.items() if has(pattern, text)]
    cbr = has(CBR, text) or has(FORECAST, text) or has(OFFICIAL_POLICY, text)
    if cbr:
        if has(r"\b(?:rates?|monetary|inflation|easing|tighten\w*)\b", text):
            return "ru:cbr:rates", 7200, True
        if has(r"capital controls?|currency controls?|mandatory.{0,25}(?:sales?|conversion)|repatriat\w*", text):
            return "ru:fx:controls", 7200, True
        if has(r"foreign exchange|foreign currency|\bFX\b|intervention", text):
            return "ru:fx:intervention", 7200, True
        return "ru:cbr:remarks:" + actor(text), 7200, True
    if (russian or ukrainian) and has(r"(?:unfreez\w*|frozen|freez\w*)\s+(?:\w+\s+){0,3}assets?|assets?.{0,25}(?:unfreez\w*|frozen|freez\w*)", text):
        return "ru:assets:freeze-release", 10800, True
    if russian and has(r"sanction\w*|embargo\w*|blacklist\w*", text):
        issuer = "us" if has(r"\b(?:US|U\.S\.|Trump|OFAC|Treasury|Graham)\b", text) else (
            "eu" if has(r"\b(?:EU|European Union|European|Kallas|von der Leyen|Costa)\b", text) else (
                "uk" if has(r"\b(?:UK|British|Britain)\b", text) else "unspecified"))
        package = re.search(r"\b(\d+)(?:st|nd|rd|th)?\s+(?:sanctions?\s+)?package\b", text, re.I)
        # Scope a package separately from other new measures by the same issuer.
        target = "package-" + package[1] if package else (
            "graham-law" if has(r"Graham|sanctioning Russia and Iran act", text) else (
                "diesel" if has(r"diesel", text) else (
                    "+".join(companies) if companies else "general")))
        return f"ru:sanctions:{issuer}:{target}", 10800, True
    if russian and has(r"diesel|oil|crude|gas|LNG|fuel", text) and has(r"exports?|imports?|suppl\w*|shipments?|payments?|contracts?|deal", text):
        product = "diesel" if has(r"diesel", text) else "gas" if has(r"\bgas\b|LNG", text) else "oil"
        partner = next((name for name, pattern in [
            ("india", r"\bIndia\b"), ("china", r"\bChina\b"),
            ("us", r"\b(?:US|U\.S\.|Trump)\b"),
            ("eu", r"\b(?:EU|European Union)\b"),
        ] if has(pattern, text)), "unspecified")
        return f"ru:energy-trade:{product}:{partner}", 7200, True
    if russian or ukrainian:
        if has(r"EU.{0,30}(?:membership|accession)|(?:membership|accession).{0,30}(?:EU|European)", text):
            return "ru:ukraine:eu-accession", 7200, True
        if has(r"peace|ceasefire|truce|talks|negotiat\w*|settlement|summit", text):
            tracks = [
                ("energy-ceasefire", r"energy.{0,20}(?:ceasefire|truce)|(?:ceasefire|truce).{0,20}energy"),
                ("territory", r"territor\w*|Donbas|Donbass|Crimea|land swap"),
                ("security-guarantees", r"security guarantees?|NATO membership"),
                ("prisoners", r"prisoner\w*|POWs?"),
            ]
            track = next((name for name, pattern in tracks if has(pattern, text)), None)
            if track is None:
                place = re.search(r"\b(Norway|Oslo|Istanbul|Alaska|Geneva|Budapest|Abu Dhabi)\b", text, re.I)
                track = place[1].lower().replace("oslo", "norway") if place else "general:" + actor(text)
            known = not track.endswith("unspecified")
            return "ru:peace:" + track, 10800, known
        if has(r"currency controls?|capital controls?|mandatory.{0,25}(?:conversion|sales?)|repatriat\w*|cross.border payments?|trade settlements?", text):
            return "ru:fx:controls", 7200, True
        if has(r"foreign (?:exchange|currency)|currency intervention|\bFX (?:sales?|purchases?)\b", text):
            return "ru:fx:intervention", 7200, True
        if has(r"budget|fiscal|deficit|surplus", text):
            return "ru:fiscal:budget", 7200, True
        if has(r"\bCPI\b|inflation|\bGDP\b|economic growth", text):
            metric = "inflation" if has(r"CPI|inflation", text) else "gdp"
            return "ru:macro:" + metric, 3600, True
    if has(r"\b(?:USD/?RUB|RUB/?USD|roubles?|rubles?)\b", text) and has(r"per dollar|exchange rate|trades?|trading|strengthen|weaken|rall\w*|fall\w*", text):
        return "ru:fx:spot", 3600, True
    if companies:
        subject = "+".join(companies)
        category = next((name for name, pattern in [
            ("earnings", r"earnings|profits?|revenue|dividends?|buybacks?"),
            ("disruption", r"attack\w*|drones?|outage|explosion|fire\b"),
            ("regulation", r"approv\w*|regulat\w*|licen[cs]\w*|crypto"),
        ] if has(pattern, text)), "general")
        return f"ru:company:{subject}:{category}", 7200, category != "general"
    if has(r"\bOPEC\b", text) and has(r"production|output|supply|cuts?|quotas?", text):
        return "ru:energy:opec-output", 7200, True
    return None


def priority_reason(text: str, key: str) -> str | None:
    if key.startswith(("ru:cbr:rates", "ru:fx:controls", "ru:fx:intervention")):
        return "Russian monetary policy, currency restrictions or FX intervention"
    if key.startswith(("ru:sanctions:", "ru:assets:")):
        return "Russian sanctions or access to frozen assets"
    if key.startswith("ru:peace:") and has(r"agree\w*|reject\w*|propos\w*|ceasefire|truce|negotiat\w*|talks|guarantee", text):
        return "Russian/Ukraine negotiation development; distinct positions retained"
    if key.startswith(("ru:fiscal:", "ru:macro:")) and has(r"\d|actual|forecast|revise", text):
        return "Russian fiscal or economic values and revisions"
    return None
