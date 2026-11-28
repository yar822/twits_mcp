"""Background display v2: exclude compilations, preserve single-story analysis.

No length, line-count, paragraph-count or multi-asset exclusion by itself.
Unlabelled reviewed compilations are matched by full original text SHA256.
"""
import hashlib
import re

VERSION = 'background-single-story-v2'
ROUNDUP = re.compile(
    r'^\W*(?:TOP\s+OVERNIGHT\s+NEWS\b|(?:US|EU|EUROPEAN|ASIA|APAC)\s+MARKET\s+OPEN\s*:'
    r'|(?:GOOD\s+)?MORNING\s+(?:ALL|TO\b)|\[?PODCAST\]?)'
    r'|\b(?:MARKET\s+NEWS\s+DIGEST|DIGESTED\s+BY|(?:DAILY|WEEKLY|MONTHLY)\s+MARKET\s+WRAP'
    r'|WEEKEND\s+MARKETS?\s+UPDATE)\b', re.I)
BULLET = re.compile(r'^\s*[-*•▪]\s+\S', re.M)
REVIEWED_COMPILATIONS = {'9f2b85d17cfdf687902cca675d45ce8998043a134d1c5bbaec9361517ad6983b': {'source_id': 'marketfeed:989017', 'reason': 'Separate Warsh/Fed, ADP jobs and BoE policy updates, plus chipmaker and oil market sections.'}, '1664193ce9c4866ca8dd5a68df80bee7fed670ca8bd2357e6f5fdcb5d9690629': {'source_id': 'marketfeed:988258', 'reason': 'Independent technology-stock, US macro, yen intervention and Iran/oil updates.'}, 'b70615eb8629e460690aa76d7ecc5a3098acade00d3fb92459afb69abd9d4159': {'source_id': 'marketfeed:819176', 'reason': 'Independent technology rally, China gold-tax change, OPEC decision, rare-earth policy and Berkshire cash updates.'}}


def headline_exclusion_reason(text):
    # A brief headline containing "market open"/"podcast" is not a compilation.
    blocks = [p for p in re.split(r'\n\s*\n', text) if p.strip()]
    if ROUNDUP.search(text) and (len(blocks) >= 3 or len(BULLET.findall(text)) >= 3):
        return 'labelled_roundup_with_multiple_blocks'
    if hashlib.sha256(text.encode('utf8')).hexdigest() in REVIEWED_COMPILATIONS:
        return 'reviewed_independent_story_compilation'
    return None
