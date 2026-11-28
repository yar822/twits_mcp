"""Freeze linked reprints and queue completed Medium judgments for review."""
from collections import defaultdict
from contextlib import closing
from pathlib import Path
import hashlib
import json
import sqlite3

from llm_backend.files import save

VERSION = 'medium-reprint-review-v1'


def freeze(database, channel_id, filter_provenance, source_ids, end):
    from twits_mcp.message_loader import _instant

    identity = {key: filter_provenance[key] for key in ('build_id', 'policy_hash')}
    linked = defaultdict(list)
    cutoff = _instant(end)
    published = {row['message_id']: _instant(row['publication_time'])
                 for row in filter_provenance['messages'] if not row['skip_processing']}
    uri = Path(database).resolve().as_uri() + '?mode=ro'
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.execute('BEGIN')
        state = db.execute(
            'SELECT build_id, policy_hash, status FROM message_duplicate_filter_state WHERE channel_id=?',
            (channel_id,),
        ).fetchone()
        if state != (identity['build_id'], identity['policy_hash'], 'current'):
            raise ValueError('Reprint evidence differs from the accepted eligibility build')
        for offset in range(0, len(source_ids), 500):
            batch = source_ids[offset:offset + 500]
            placeholders = ','.join('?' for _ in batch)
            for anchor, sid, at, text, text_hash, raw_at in db.execute(f"""
                SELECT f.duplicate_of_message_id, f.message_id, f.input_datetime,
                       m.message, f.input_hash, m.message_datetime
                FROM message_filters_current f
                JOIN messages m USING(channel_id, message_id)
                WHERE f.channel_id=? AND f.build_id=? AND f.policy_hash=?
                  AND f.duplicate_decision='skip' AND f.duplicate_of_message_id IN ({placeholders})
                """, (channel_id, identity['build_id'], identity['policy_hash'], *batch)):
                stamp = _instant(at)
                if published[anchor] <= stamp < cutoff:
                    if _instant(raw_at) != stamp or hashlib.sha256(text.encode('utf8')).hexdigest() != text_hash:
                        raise ValueError('Stale original text or timestamp in linked reprint')
                    linked[str(anchor)].append(dict(source_id=sid, publication_time=stamp.isoformat(),
                                                    text=text, source_text_sha256=text_hash))
    for evidence in linked.values():
        evidence.sort(key=lambda row: (row['publication_time'], row['source_id']))
    return dict(version=VERSION, channel_id=channel_id, **identity,
                cutoff_exclusive_utc=cutoff.isoformat(), links=linked)


def write_queue(run, summary, policy):
    run = Path(run)
    pool = run / 'processed_pool' / 'judgments.jsonl'
    raw = pool.read_bytes()
    if hashlib.sha256(raw).hexdigest() != summary['files']['judgments.jsonl']:
        raise ValueError('Processed judgments changed before reprint review')
    evidence = json.loads((run / policy['evidence_path']).read_bytes())
    minimum = policy['minimum_reprints']
    cases = []
    for line in raw.splitlines():
        judgment = json.loads(line)
        links = evidence['links'].get(str(judgment['source_id']), [])
        if judgment['strength'] == 'medium' and len(links) >= minimum:
            cases.append(dict(source_id=judgment['source_id'], original_judgment=judgment,
                              duplicate_count=len(links),
                              threshold_reached_publication_utc=links[minimum - 1]['publication_time'],
                              linked_reports=links, review_status='pending_review'))
    cases.sort(key=lambda case: (-case['duplicate_count'], case['threshold_reached_publication_utc'], case['source_id']))
    save(run / 'reprint_review_queue.json', dict(
        version=VERSION, minimum_reprints=minimum, cutoff_exclusive_utc=evidence['cutoff_exclusive_utc'],
        build_id=evidence['build_id'], policy_hash=evidence['policy_hash'],
        judgments_sha256=summary['files']['judgments.jsonl'], count=len(cases), cases=cases))
    return len(cases)
