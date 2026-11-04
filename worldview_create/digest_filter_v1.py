"""Explicit multi-story digest markers; never guess from message length or assets."""
import re

VERSION = 'news-digest-exclusion-v1'
NAMED = re.compile(r'\bmarket\s+news\s+digest\b|\bdigested\s+by\b',re.I)
HEADING = re.compile(
    r'^(?:subscribe\s*)?(?:(?:investinglive|bloomberg)\s+)?'
    r'(?:(?:global|us|u\.s\.|european|asian|morning|evening|daily|weekly)\s+)?'
    r'markets?\s+(?:wrap|recap|round[- ]?up)\b|'
    r'^(?:morning|evening|daily|weekly)\s+(?:news\s+)?(?:digest|round[- ]?up)\b|'
    r'^news\s+digest(?:\s*[:—–-].*)?\s*$',re.I)
TRAILER = re.compile(r'[-—–:]\s*(?:(?:global|us|u\.s\.|european|asian)\s+)?'
                     r'markets?\s+wrap\s*(?:\.{3})?\s*$',re.I)


def digest_exclusion_reason(text):
    if NAMED.search(text):
        return 'named_market_news_digest'
    lines=[line.strip(' \t*#•🌅🌆📰') for line in text.splitlines() if line.strip()][:3]
    if any(HEADING.search(line) or TRAILER.search(line) for line in lines):
        return 'broad_market_roundup_heading'
    return None
