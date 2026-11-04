"""Shared digest policy v3: preserve v2, add explicit multi-company mover lists."""
import re
from .digest_filter import digest_exclusion_reason as previous_reason,MIN_WORDS,MIN_CHARACTERS

VERSION='news-digest-exclusion-v3'
MOVER_HEADER=re.compile(
    r'^\W*(?:(?:US|U\.S\.|EUROPEAN|ASIAN|EUROPE|ASIA)\W+)?'
    r'(?:PRE[ -]?MARKET|POST[ -]?MARKET|AFTER[ -]?HOURS)\s+(?:STOCK\s+)?MOVERS\b',re.I)
TICKER_SECTION=re.compile(r'^\s*(?:[-*•▪]\s*)?\$([A-Z]{1,6})\b',re.I)
COMPANY_UPDATE=re.compile(
    r'\b(?:EPS|EARNINGS|REVENUE|REVS?|PROFIT|QUARTER|Q[1-4]|FY|DIVIDENDS?|'
    r'BUYBACKS?|MERGERS?|ACQUIR\w*|ACQUISITION|CEO|WORKFORCE|LAYOFFS?|APPOINT\w*)\b',re.I)


def digest_exclusion_reason(text):
    previous=previous_reason(text)
    if previous:return previous
    if len(text.strip())<MIN_CHARACTERS or len(text.split())<MIN_WORDS:return None
    if not MOVER_HEADER.search(text):return None
    paragraphs=[p for p in re.split(r'\n\s*\n',text)if p.strip()]
    if len(paragraphs)<4:return None
    # Tickers together in a quotation grid do not establish separate stories.
    companies=set();independent_updates=set()
    for paragraph in paragraphs:
        match=TICKER_SECTION.search(paragraph)
        if not match:continue
        ticker=match.group(1).upper();companies.add(ticker)
        if COMPANY_UPDATE.search(paragraph):independent_updates.add(ticker)
    if len(companies)>=3 and len(independent_updates)>=2:
        return 'multi_company_market_mover_compilation'
    return None
