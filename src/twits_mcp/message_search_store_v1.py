"""Versioned materialization after shared eligibility; no model calls or services."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import time

from .message_loader_v2 import load_messages, _ready as source_ready
from .message_loader import _instant
from .search_normalization import manifest, normalize_text, sha

SCHEMA = '''
CREATE TABLE IF NOT EXISTS message_search_normalizers (
 normalizer_id TEXT PRIMARY KEY, manifest_json TEXT NOT NULL, created_at_utc TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS message_search_text (
 channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
 source_text_sha256 TEXT NOT NULL, normalizer_id TEXT NOT NULL,
 normalized_text TEXT NOT NULL, normalized_text_sha256 TEXT NOT NULL, computed_at_utc TEXT NOT NULL,
 PRIMARY KEY(channel_id,message_id,source_text_sha256,normalizer_id)
);
CREATE TABLE IF NOT EXISTS message_search_pending (
 channel_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
 revision TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))),
 PRIMARY KEY(channel_id,message_id)
);
'''


def now():
    return datetime.now(timezone.utc).isoformat()


def _ready(c, channel, start=None, end=None):
    identity = source_ready(c, channel, start, end)
    if c.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1', (channel,)).fetchone():
        raise ValueError('Message filtering pending; normalization must wait')
    return identity


def connect(database, readonly=False):
    c = sqlite3.connect(Path(database).resolve().as_uri() + ('?mode=ro' if readonly else '?mode=rw'),
                        uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def enabled(database):
    with closing(connect(database, True)) as c:
        return bool(c.execute("SELECT 1 FROM sqlite_master WHERE name='message_search_normalizers' AND type='table'").fetchone())


def install(database, *, normalizer_id=None):
    """Idempotent additive schema; no raw/filter table rebuild or historical rewrites."""
    identity = manifest(normalizer_id)
    with closing(connect(database)) as c, c:
        c.executescript(SCHEMA)
        for table, events in (('messages', ('INSERT', 'UPDATE', 'DELETE')),
                              ('message_filters_current', ('INSERT', 'UPDATE'))):
            for event in events:
                name = f'message_search_{table}_{event.lower()}'
                if event == 'UPDATE' and table == 'messages':
                    when = 'WHEN OLD.message IS NOT NEW.message OR OLD.channel_id IS NOT NEW.channel_id OR OLD.message_id IS NOT NEW.message_id'
                elif event == 'UPDATE':
                    when = 'WHEN OLD.skip_processing IS NOT NEW.skip_processing OR OLD.input_hash IS NOT NEW.input_hash'
                else:
                    when = ''
                refs = ('OLD', 'NEW') if event == 'UPDATE' else ('OLD',) if event == 'DELETE' else ('NEW',)
                statements = ''.join(f'''INSERT INTO message_search_pending(channel_id,message_id)
                    VALUES({ref}.channel_id,{ref}.message_id) ON CONFLICT(channel_id,message_id)
                    DO UPDATE SET revision=lower(hex(randomblob(16)));''' for ref in refs)
                c.execute(f'CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON {table} {when} BEGIN {statements} END')
        c.execute('INSERT OR IGNORE INTO message_search_normalizers VALUES(?,?,?)',
                  (identity['normalizer_id'], json.dumps(identity, sort_keys=True, ensure_ascii=False), now()))
    return identity


def stored(c, channel, record, identity):
    return c.execute('''SELECT * FROM message_search_text WHERE channel_id=? AND message_id=?
        AND source_text_sha256=? AND normalizer_id=?''',
        (channel, record['message_id'], record['source_text_sha256'], identity)).fetchone()


def write_records(database, channel, records, provenance, *, normalizer_id=None):
    identity = manifest(normalizer_id)['normalizer_id']
    with closing(connect(database, True)) as c:
        missing = [r for r in records if not stored(c, channel, r, identity)]
    values = [(r, normalize_text(r['text'], normalizer_id=identity)) for r in missing]
    if not values:
        return 0
    # Compute outside the write transaction, then reject edits/policy changes
    # before committing the batch. A failed/interrupted backfill can be rerun.
    with closing(connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        current = _ready(c, channel, None, None)
        if any(current[k] != provenance[k] for k in ('policy_hash', 'build_id')):
            raise ValueError('Eligibility changed during normalization; resume after reconciliation')
        for r, text in values:
            raw = c.execute('SELECT message FROM messages WHERE channel_id=? AND message_id=?',
                            (channel, r['message_id'])).fetchone()
            if raw is None or sha(raw['message']) != r['source_text_sha256']:
                raise ValueError('Original changed during normalization; resume after reconciliation')
            flag = c.execute('SELECT input_hash,skip_processing,policy_hash,build_id FROM message_filters_current WHERE channel_id=? AND message_id=?',
                             (channel, r['message_id'])).fetchone()
            if not flag or flag['skip_processing'] or flag['input_hash'] != r['source_text_sha256'] or any(flag[k] != current[k] for k in ('policy_hash', 'build_id')):
                raise ValueError('Eligibility changed during normalization; resume after reconciliation')
            c.execute('INSERT OR IGNORE INTO message_search_text VALUES(?,?,?,?,?,?,?)',
                      (channel, r['message_id'], r['source_text_sha256'], identity, text, sha(text), now()))
    return len(values)


def loaded(database, channel, source, start, end):
    result = load_messages(database, channel_id=channel, source_name=source,
                           start=start, end_exclusive=end)
    for r in result['messages']:
        r['message_id'] = int(r['source_id'].rsplit(':', 1)[-1])
    return result


def after_readiness(function, *args):
    """Finite backfill may wait for an owner-managed download; never run it."""
    for attempt in range(16):
        try:
            return function(*args)
        except ValueError as error:
            transient = ('download incomplete', 'filtering pending', 'filtering absent/stale',
                         'Filtering absent/stale', 'normalization must wait')
            if attempt == 15 or not any(reason in str(error) for reason in transient):
                raise
            print(json.dumps(dict(status='waiting_for_source_readiness', attempt=attempt+1,
                                  detail=str(error), at_utc=now())), flush=True)
            time.sleep(2)


def backfill(database, channel, source, *, normalizer_id=None):
    identity = install(database, normalizer_id=normalizer_id)['normalizer_id']
    with closing(connect(database, True)) as c:
        _ready(c, channel, None, None)
        c.create_function('utc_key', 1, lambda value: _instant(value).isoformat())
        bounds = c.execute('SELECT MIN(utc_key(message_datetime)),MAX(utc_key(message_datetime)) FROM messages WHERE channel_id=?', (channel,)).fetchone()
    if bounds[0] is None:
        return {'processed': 0, 'eligible': 0}
    start = datetime.fromisoformat(bounds[0].replace('Z', '+00:00')).astimezone(timezone.utc)
    finish = datetime.fromisoformat(bounds[1].replace('Z', '+00:00')).astimezone(timezone.utc) + timedelta(microseconds=1)
    total = eligible = 0
    while start < finish:
        end = min(start + timedelta(days=30), finish)
        result = after_readiness(loaded, database, channel, source, start.isoformat(), end.isoformat())
        records = result['messages']
        for offset in range(0, len(records), 1000):
            total += after_readiness(lambda: write_records(database, channel, records[offset:offset+1000], result['provenance'], normalizer_id=identity))
        eligible += len(records)
        print(json.dumps({'source': source, 'through': end.isoformat(), 'written': total, 'eligible': eligible}), flush=True)
        start = end
    drained = after_readiness(lambda: drain(database, channel, source, normalizer_id=identity))
    return dict(processed=total, eligible=eligible, pending_drain=drained, normalizer_id=identity)


def drain(database, channel, source, *, normalizer_id=None):
    if not enabled(database):
        return {'status': 'not_enabled', 'processed': 0}
    total = 0
    while True:
        with closing(connect(database, True)) as c:
            _ready(c, channel, None, None)
            queued = c.execute('''SELECT p.*,m.message_datetime FROM message_search_pending p
                LEFT JOIN messages m USING(channel_id,message_id) WHERE p.channel_id=? ORDER BY p.message_id LIMIT 2000''', (channel,)).fetchall()
        if not queued:
            return {'status': 'idle', 'processed': total}
        # Loading each affected month through the dispatcher keeps all eligibility
        # logic in the accepted reader, including exclusions and missing flags.
        months = {_instant(r['message_datetime']).strftime('%Y-%m') for r in queued if r['message_datetime']}
        ids = {r['message_id'] for r in queued}
        for month in sorted(months):
            start = datetime.fromisoformat(month+'-01T00:00:00+00:00')
            end = (start.replace(day=28)+timedelta(days=4)).replace(day=1)
            result = loaded(database, channel, source, start.isoformat(), end.isoformat())
            records = [r for r in result['messages'] if r['message_id'] in ids]
            total += write_records(database, channel, records, result['provenance'], normalizer_id=normalizer_id)
        with closing(connect(database)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            _ready(c, channel, None, None)
            c.executemany('DELETE FROM message_search_pending WHERE channel_id=? AND message_id=? AND revision=?',
                          [(channel, r['message_id'], r['revision']) for r in queued])


def read_records(database, channel, rows):
    """Backward-compatible alias; all normalized reads use the shared reader."""
    from .message_reader import read_normalized
    return read_normalized(database, channel, rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('backfill', 'drain'))
    parser.add_argument('--database', type=Path, required=True)
    parser.add_argument('--source', required=True)
    parser.add_argument('--normalizer-id', help='Exact version identity; default is shared conservative v3')
    parser.add_argument('--channel-id', type=int, required=True)
    args = parser.parse_args()
    result = (backfill if args.action == 'backfill' else drain)(args.database, args.channel_id, args.source, normalizer_id=args.normalizer_id)
    print(json.dumps(result, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main()
