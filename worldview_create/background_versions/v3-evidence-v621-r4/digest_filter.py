"""Conservative digest gate: labels alone never exclude short real news."""
import re

VERSION = 'news-digest-exclusion-v2'
MIN_WORDS = 120
MIN_CHARACTERS = 800
MARKER = re.compile(
    r'\b(?:news\s+digest|digest(?:ed)?\s+by|markets?\s+(?:wrap|recap|round[- ]?up)|'
    r'(?:morning|evening|daily|weekly)\s+(?:news\s+)?(?:digest|round[- ]?up)|'
    r'morning\s+all|(?:morning|evening)\s+news\s+call)\b', re.I)
DOMAINS = [re.compile(pattern, re.I) for pattern in (
    r'\b(?:stocks?|equities|equity|wall street|nasdaq|euro stoxx)\b',
    r'\b(?:earnings|netflix|nvidia|google|microsoft|corporate|technology)\b',
    r'\b(?:war|missiles?|iran|gaza|ukraine|geopolitics|tariffs?|trade deal)\b',
    r'\b(?:fed|ecb|boe|boj|rbnz|central bank|cpi|inflation|payrolls)\b',
    r'\b(?:gold|bullion|oil|crude|commodities|opec)\b',
    r'\b(?:bitcoin|crypto\w*|ethereum|binance|ripple)\b',
)]
BULLET = re.compile(r'^\s*[-*•▪]\s+\S', re.M)
SEPARATOR = re.compile(r'^[\s━─═_—–-]{8,}$', re.M)


def digest_exclusion_reason(text):
    if len(text.strip()) < MIN_CHARACTERS or len(text.split()) < MIN_WORDS:
        return None
    paragraphs = [p for p in re.split(r'\n\s*\n', text) if p.strip()]
    if len(paragraphs) < 4:
        return None
    structured = len(SEPARATOR.findall(text)) >= 3
    labelled = bool(MARKER.search(text)) and len(BULLET.findall(text)) >= 4
    if not (structured or labelled):
        return None
    # Require distinct story blocks, not three keywords scattered through one event.
    distinct_blocks = set()
    for paragraph in paragraphs:
        matches = [i for i, domain in enumerate(DOMAINS) if domain.search(paragraph)]
        if len(matches) == 1:
            distinct_blocks.add(matches[0])
    if len(distinct_blocks) < 3:
        return None
    return 'multi_story_digest_structure'
