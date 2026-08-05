from __future__ import annotations

import re


HASHTAG_PATTERN = re.compile(r"(?<!\w)#([^\W_]+(?:_[^\W_]+)*)", re.UNICODE)


def extract_hashtags(text: str) -> tuple[str, ...]:
    seen: set[str] = set()
    result: list[str] = []
    for match in HASHTAG_PATTERN.finditer(text or ""):
        tag = f"#{match.group(1)}"
        key = normalize_hashtag(tag)
        if key not in seen:
            seen.add(key)
            result.append(tag)
    return tuple(result)


def normalize_hashtag(value: str) -> str:
    tag = value.strip()
    if not tag:
        raise ValueError("hashtag cannot be empty")
    if not tag.startswith("#"):
        tag = f"#{tag}"
    return tag.casefold()
