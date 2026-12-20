"""Bounded keyword-family regexes, compiled unchanged for original text.

This deliberately supports a small Python regex subset rather than arbitrary
generated programs. No capturing/back references, arbitrary assertions,
unbounded/nested repeats, inline flags, wildcard dots or large expansions.
"""
from functools import lru_cache
import re
from re import _parser as parser, _constants as c

VERSION = 'bounded-keyword-regex-v1'
MAX_LENGTH = 512
MAX_REPEAT = 32
MAX_PATHS = 256


def _walk(nodes, *, depth=0, repeated=False):
    if depth > 8:
        raise ValueError('Regex nesting exceeds keyword-family limit')
    paths = 1
    for op, value in nodes:
        factor = 1
        if op in (c.LITERAL, c.NOT_LITERAL, c.AT, c.CATEGORY):
            if op == c.LITERAL and value in (10,13):
                raise ValueError('Keyword regexes are line-bound')
        elif op == c.IN:
            if any(k not in (c.LITERAL, c.RANGE, c.CATEGORY, c.NEGATE) for k, _ in value):
                raise ValueError('Unsupported regex character class')
        elif op == c.SUBPATTERN:
            group, add, remove, child = value
            if group is not None or add or remove:
                raise ValueError('Captures and inline flags are not keyword-family syntax')
            factor = _walk(child, depth=depth+1, repeated=repeated)
        elif op == c.BRANCH:
            factor = sum(_walk(x, depth=depth+1, repeated=repeated) for x in value[1])
        elif op in (c.MAX_REPEAT, c.MIN_REPEAT):
            lo, hi, child = value
            if repeated or hi == c.MAXREPEAT or hi > MAX_REPEAT:
                raise ValueError('Unbounded, nested or large regex repetition is not allowed')
            child_paths = _walk(child, depth=depth+1, repeated=True)
            if child_paths != 1 and hi > 1:
                raise ValueError('Repeated alternations are not bounded keyword families')
            factor = sum(child_paths**n for n in range(lo,hi+1))
        elif op == c.ASSERT_NOT:
            direction, child = value
            if direction not in (-1, 1) or list(child) != [(c.IN, [(c.CATEGORY, c.CATEGORY_WORD)])]:
                raise ValueError('Only single-word boundary lookarounds are supported')
        else:
            raise ValueError('Unsupported keyword regex operation: '+str(op))
        paths *= factor
        if paths > MAX_PATHS:
            raise ValueError('Regex expansion exceeds keyword-family limit')
    return paths


@lru_cache(maxsize=4096)
def compile_pattern(pattern):
    if not isinstance(pattern, str) or not pattern.strip() or len(pattern) > MAX_LENGTH:
        raise ValueError('Regex requires a nonempty pattern of at most512characters')
    if '\n' in pattern or '\r' in pattern:
        raise ValueError('Keyword regexes are line-bound')
    try:
        parsed = parser.parse(pattern, 0)
        if parsed.state.flags != re.UNICODE:
            raise ValueError('Regex flags are fixed; inline flags are not supported')
        if parsed.getwidth()[0] < 1:
            raise ValueError('Keyword regex must always consume text')
        _walk(parsed)
        compiled = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ValueError('Invalid keyword regex: '+str(exc)) from exc
    if compiled.search('') is not None:
        raise ValueError('Keyword regex must not match empty text')
    return compiled
