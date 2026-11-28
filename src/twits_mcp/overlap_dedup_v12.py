"""Asset-independent, oldest-first word-containment deduplication. No model calls.

Run with python -m twits_mcp.overlap_dedup_v12 --help. Never modifies its inputs.
The legacy exact-copy helper and published readers do not import this module.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from pathlib import Path
import re
import time
import unicodedata

from .noun_plurals_v1 import singularize, resource_identity

VERSION = 'word-containment-dedup-v1.2.1-plurals'
PUBLISHER = re.compile(r'\s+[-–—]\s*(?:zerohedge|wsj|rtrs|reuters|bbg|bloomberg|ft|fx|fxs|cn wire|cnbc|ap|afp|cnn)\s*$', re.I)
TOKEN = re.compile(r'[+\-−]?(?:[$€£¥₹]\s*)?\d+(?:[,.]\d+)*(?:\s*%)?|[^\W\d_]+', re.UNICODE)
NUMBER = re.compile(r'^[+\-]?[$€£¥₹]?\d')
NEGATIONS = frozenset(('no', 'not', 'never', 'without', 'не', 'нет'))
CORRECTIONS = frozenset(('correction', 'corrected', 'исправление'))


def normalize(text: str, *, plural_normalization=True) -> Counter:
    protected = {w.casefold() for w in re.findall(r"[$#]([A-Za-z][A-Za-z0-9_.]*)", text)}
    text = unicodedata.normalize('NFKC', text).casefold().replace('−', '-').replace('’', "'")
    text = text.strip().rstrip('.… ').strip('"“”')
    text = PUBLISHER.sub('', text)
    text = re.sub(r'\b(?:[a-z]\.){2,}', lambda m: m[0].replace('.', ''), text)
    text = re.sub(r"\bcan't\b", 'can not', text)
    text = re.sub(r"\bwon't\b", 'will not', text)
    text = re.sub(r"n't\b", ' not', text)
    text = re.sub(r'\bper\s+ounce\b', 'oz', text)
    text = re.sub(r'\bpercent\b', '%', text)
    tokens = []
    for match in TOKEN.finditer(text):
        token = re.sub(r'\s+', '', match[0])
        if NUMBER.match(token):
            # English feed convention: commas group thousands, dots are decimals.
            value = re.search(r'\d+(?:[,.]\d+)*', token)[0]
            try:
                number = format(Decimal(value.replace(',', '')).normalize(), 'f')
            except InvalidOperation:
                # Dates/version-like strings (e.g. 1.2.3) are not decimals.
                number = value
            prefix = token[:token.index(value)]
            token = prefix + number + ('%' if token.endswith('%') else '')
        elif plural_normalization and token not in protected:
            token = singularize(token)
        tokens.append(token)
    return Counter(tokens)


def similarity(left: Counter, right: Counter) -> float:
    size = min(left.total(), right.total())
    return (left & right).total() / size if size else 0.0


def timestamp(value):
    at = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if at.tzinfo is None:
        raise ValueError('publication_time must include timezone')
    return at.astimezone(timezone.utc)


def identity(row):
    source, ident = row['source_id'].rsplit(':', 1)
    return timestamp(row['publication_time']), source, int(ident)


def veto(left, right, policy):
    if policy == 'baseline':
        return None
    if min(left.total(), right.total()) < 4 and left != right:
        return 'very_short_fragment_requires_identical_tokens'
    if (set(left) & CORRECTIONS) != (set(right) & CORRECTIONS):
        return 'changed_correction_marker'
    # Missing numbers are extra detail; contradictory numbers on BOTH sides
    # are preserved. This is text-only, with no asset or event dictionaries.
    a, b = {t for t in left if NUMBER.match(t)}, {t for t in right if NUMBER.match(t)}
    if a - b and b - a:
        return 'conflicting_numbers'
    if (set(left) & NEGATIONS) != (set(right) & NEGATIONS):
        return 'changed_negation'
    if min(left.total(), right.total()) < 12 and similarity(left, right) < 1:
        return 'short_text_requires_full_containment'
    return None


@dataclass
class Entry:
    row: dict
    at: datetime
    tokens: Counter
    serial: int


def filter_sources(rows, *, window_minutes=120, threshold=.8, policy='refined', review_floor=.75, plural_normalization=True):
    """Return kept, skipped, review. Only retained originals anchor the window.

    Rows must have source_id, publication_time and text. Optional asset partitions
    comparisons when already supplied; no asset is inferred from the text.
    """
    if not math.isfinite(window_minutes) or window_minutes <= 0:
        raise ValueError('window_minutes must be finite and positive')
    if not math.isfinite(threshold) or not 0 < threshold <= 1:
        raise ValueError('threshold must be in (0,1]')
    if not 0 <= review_floor <= threshold:
        raise ValueError('review_floor must be between zero and threshold')
    if policy not in ('baseline', 'refined'):
        raise ValueError('unknown policy')
    kept, skipped, review = [], [], []
    active, queues, postings = {}, defaultdict(deque), defaultdict(lambda: defaultdict(set))
    seen_ids = set()
    for serial, row in enumerate(sorted(rows, key=identity)):
        if row['source_id'] in seen_ids:
            raise ValueError('duplicate source_id: ' + row['source_id'])
        seen_ids.add(row['source_id'])
        at, source, _ = identity(row)
        partition = (source, row.get('asset'))
        queue, index = queues[partition], postings[partition]
        while queue and (at - queue[0].at).total_seconds() > window_minutes * 60:
            expired = queue.popleft()
            del active[expired.serial]
            for token in expired.tokens:
                index[token].discard(expired.serial)
                if not index[token]:
                    del index[token]
        tokens = normalize(row['text'], plural_normalization=plural_normalization)
        candidates = set()
        for token in tokens:
            candidates.update(index.get(token, ()))
        best_match, best_score, near = None, -1, None
        for key in candidates:
            earlier = active[key]
            score = similarity(tokens, earlier.tokens)
            if score + 1e-12 < review_floor:
                continue
            blocked = veto(tokens, earlier.tokens, policy)
            detail = {'source_id':row['source_id'], 'earlier_id':earlier.row['source_id'],
                'score':score, 'gap_seconds':(at-earlier.at).total_seconds(),
                'shorter_tokens':min(tokens.total(),earlier.tokens.total()),
                'veto':blocked, 'text':row['text'], 'earlier_text':earlier.row['text']}
            if near is None or (score, -key) > (near['score'], -near['_key']):
                near = {**detail, '_key':key}
            if blocked or score + 1e-12 < threshold:
                continue
            if (score, -key) > (best_score, -(best_match.serial if best_match else serial+1)):
                best_match, best_score = earlier, score
        if best_match is not None:
            audit = {**row, 'duplicate_of':best_match.row['source_id'],
                'similarity':best_score, 'gap_seconds':(at-best_match.at).total_seconds(),
                'earlier_text':best_match.row['text']}
            skipped.append(audit)
        else:
            kept.append(row)
            entry = Entry(row, at, tokens, serial)
            queue.append(entry)
            active[serial] = entry
            for token in tokens:
                index[token].add(serial)
        if near is not None:
            near.pop('_key')
            review.append({**near, 'decision':'skip' if best_match else 'keep'})
    return kept, skipped, review


def read_jsonl(path):
    with Path(path).open(encoding='utf8') as stream:
        return [json.loads(line) for line in stream if line.strip()]


def write_jsonl(path, rows):
    with Path(path).open('w', encoding='utf8', newline='\n') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False)+'\n')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True, help='JSONL: source_id, publication_time (UTC), text; optional asset')
    parser.add_argument('--output', type=Path, required=True, help='New directory; existing results are never overwritten')
    parser.add_argument('--window-minutes', type=float, default=120)
    parser.add_argument('--threshold', type=float, default=.8, help='Fraction in (0,1], default 0.8')
    parser.add_argument('--policy', choices=('baseline', 'refined'), default='refined')
    parser.add_argument('--review-floor', type=float, default=.75)
    parser.add_argument('--no-plurals', action='store_true', help='Ablation: disable noun singularization')
    args = parser.parse_args(argv)
    if args.output.exists():
        raise FileExistsError(args.output)
    start = time.perf_counter()
    rows = read_jsonl(args.input)
    kept, skipped, review = filter_sources(rows, window_minutes=args.window_minutes,
        threshold=args.threshold, policy=args.policy, review_floor=args.review_floor,
        plural_normalization=not args.no_plurals)
    args.output.mkdir(parents=True, exist_ok=False)
    for name, data in [('kept',kept),('skipped',skipped),('review',review)]:
        write_jsonl(args.output/(name+'.jsonl'), data)
    summary = {'version':VERSION,'policy':args.policy,'window_minutes':args.window_minutes,
        'threshold':args.threshold,'plural_normalization':not args.no_plurals,
        'plural_resource':resource_identity(),'input':str(args.input.resolve()),
        'input_sha256':hashlib.sha256(args.input.read_bytes()).hexdigest(),
        'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        'sources':len(rows),'kept':len(kept),'skipped':len(skipped),'review_pairs':len(review),
        'elapsed_seconds':round(time.perf_counter()-start,3),
        'inference_calls':0,'source_writes':0,'service_operations':0}
    (args.output/'summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf8')
    (args.output/'frozen_script.py').write_bytes(Path(__file__).read_bytes())
    runtime = args.output/'runtime'/'twits_mcp'
    runtime.mkdir(parents=True)
    (runtime/'__init__.py').write_text('')
    for name in ['overlap_dedup_v12.py','noun_plurals_v1.py','dedup_plural_lexicon_v1.json','WORDNET_LICENSE']:
        (runtime/name).write_bytes(Path(__file__).with_name(name).read_bytes())
    print(json.dumps(summary),flush=True)


if __name__ == '__main__':
    main()
