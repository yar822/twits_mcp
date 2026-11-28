"""Gold background display policy: original standalone headlines only.

Separate from inference digest gates: a single-topic report can be valid
evidence while still being unsuitable for a headline-only public view.
"""
import re

VERSION = 'background-standalone-headlines-v1'
MAX_CHARACTERS = 800
MAX_WORDS = 120
COMPILATION = re.compile(
    r'^\W*(?:TOP\s+OVERNIGHT\s+NEWS\b|(?:US|EU|EUROPEAN|ASIA|APAC)\s+MARKET\s+OPEN\s*:'
    r'|(?:GOOD\s+)?MORNING\s+(?:ALL|TO\b)|\[?PODCAST\]?)'
    r'|\b(?:MARKET\s+NEWS\s+DIGEST|DIGESTED\s+BY|(?:DAILY|WEEKLY|MONTHLY)\s+MARKET\s+WRAP)\b',
    re.I)
METADATA = re.compile(
    r'^(?:(?:[#\$][\w!./-]+\s*)+(?:[-–—]\s*[\w ]+)?(?:\s*\.{3})?|'
    r'[-–—]\s*[\w .&/]+|First Squawk|tweet|\.{3}|…)$', re.I)


def headline_exclusion_reason(text):
    if COMPILATION.search(text):
        return 'compilation_or_podcast'
    if len(text.strip()) > MAX_CHARACTERS or len(text.split()) > MAX_WORDS:
        return 'long_report_not_headline'
    # Metadata-only lines do not turn a standalone headline into a report.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    content = [line for line in lines if not METADATA.fullmatch(line)]
    if len(content) > 1:
        return 'multiple_content_lines_not_standalone_headline'
    return None
