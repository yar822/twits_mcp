from __future__ import annotations

import re

from .hashtags import HASHTAG_PATTERN


COUNTRY_FLAG_PATTERN = re.compile(r"[\U0001F1E6-\U0001F1FF]{2}")
LEGAL_FOOTER_PATTERN = re.compile(
    r"\s*(?:\(\*|\*)\s*(?:Meta\s+)?признана\b.*$", re.IGNORECASE | re.DOTALL
)
PROMOTIONAL_FOOTER_PATTERN = re.compile(
    r"\s+(?:mt\s+в\s+max|подробнее|смотреть)\s*$", re.IGNORECASE
)


def clean_message_text(value: str, *, remove_hashtags: bool = False) -> str:
    text = COUNTRY_FLAG_PATTERN.sub("", value or "")
    text = LEGAL_FOOTER_PATTERN.sub("", text)
    text = PROMOTIONAL_FOOTER_PATTERN.sub("", text)
    if remove_hashtags:
        text = HASHTAG_PATTERN.sub("", text)
    return " ".join(text.split())
