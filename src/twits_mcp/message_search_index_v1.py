"""Disposable FTS5 projection of message_search_text; never a lemma source."""
import argparse
from contextlib import closing, nullcontext
import json
import re
import sqlite3

from . import message_search_store_v1 as store

VERSION = 'shared-message-search-fts-v1'
TABLE = 'message_search_fts'
# FTS MATCH must drive the join. Without the explicit order, stale/missing
# statistics can make SQLite run MATCH once per message in the entire channel.
MATCH_SQL = '''SELECT n.message_id FROM message_search_fts
    CROSS JOIN message_search_text n ON n.rowid=message_search_fts.rowid
    CROSS JOIN message_filters_current f ON f.channel_id=n.channel_id AND f.message_id=n.message_id
    WHERE message_search_fts MATCH ? AND n.channel_id=? AND n.normalizer_id=?
    AND n.source_text_sha256=f.input_hash AND f.skip_processing=0'''


def install_metrics(database):
    """Finite metadata migration; existing FTS content/normalizations stay intact."""
    with closing(store.connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='message_search_fts' AND type='table'").fetchone():
            return dict(status='not_enabled')
        c.execute('''CREATE TABLE IF NOT EXISTS message_search_fts_metrics (
            id INTEGER PRIMARY KEY CHECK(id=1), source_count INTEGER NOT NULL CHECK(source_count>=0))''')
        c.execute('''INSERT INTO message_search_fts_metrics VALUES(1,(SELECT COUNT(*) FROM message_search_text))
            ON CONFLICT(id) DO UPDATE SET source_count=excluded.source_count''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS message_search_fts_count_insert AFTER INSERT ON message_search_text BEGIN
            UPDATE message_search_fts_metrics SET source_count=source_count+1 WHERE id=1; END''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS message_search_fts_count_delete AFTER DELETE ON message_search_text BEGIN
            UPDATE message_search_fts_metrics SET source_count=source_count-1 WHERE id=1; END''')
        return dict(status='ready', source_count=c.execute('SELECT source_count FROM message_search_fts_metrics WHERE id=1').fetchone()[0])


def build(database, *, rebuild=False):
    """Finite resumable build in bounded transactions; never lock ingestion for history."""
    if not store.enabled(database):
        raise ValueError('Build the normalized store before its search index')
    with closing(store.connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('''CREATE VIRTUAL TABLE IF NOT EXISTS message_search_fts USING fts5(
            normalized_text,content='message_search_text',content_rowid='rowid',
            tokenize='unicode61 remove_diacritics 0')''')
        c.execute('CREATE TABLE IF NOT EXISTS message_search_fts_state (id INTEGER PRIMARY KEY CHECK(id=1),version TEXT NOT NULL,status TEXT NOT NULL)')
        c.execute("INSERT INTO message_search_fts_state VALUES(1,?,'building') ON CONFLICT(id) DO UPDATE SET version=excluded.version,status='building'", (VERSION,))
        if rebuild:
            c.execute("INSERT INTO message_search_fts(message_search_fts) VALUES('delete-all')")
        c.execute('''CREATE TRIGGER IF NOT EXISTS message_search_fts_insert AFTER INSERT ON message_search_text BEGIN
            INSERT INTO message_search_fts(rowid,normalized_text) VALUES(NEW.rowid,NEW.normalized_text); END''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS message_search_fts_delete AFTER DELETE ON message_search_text BEGIN
            INSERT INTO message_search_fts(message_search_fts,rowid,normalized_text) VALUES('delete',OLD.rowid,OLD.normalized_text); END''')
        c.execute('''CREATE TRIGGER IF NOT EXISTS message_search_fts_update AFTER UPDATE ON message_search_text BEGIN
            INSERT INTO message_search_fts(message_search_fts,rowid,normalized_text) VALUES('delete',OLD.rowid,OLD.normalized_text);
            INSERT INTO message_search_fts(rowid,normalized_text) VALUES(NEW.rowid,NEW.normalized_text); END''')
    cursor = 0
    while True:
        with closing(store.connect(database)) as c, c:
            c.execute('BEGIN IMMEDIATE')
            rows = c.execute('''SELECT rowid,normalized_text FROM message_search_text n
                WHERE rowid>? ORDER BY rowid LIMIT 2000''', (cursor,)).fetchall()
            if not rows:
                break
            ids = {r[0] for r in c.execute('SELECT id FROM message_search_fts_docsize WHERE id>? AND id<=?', (cursor, rows[-1][0]))}
            c.executemany('INSERT INTO message_search_fts(rowid,normalized_text) VALUES(?,?)',
                          [(r[0],r[1]) for r in rows if r[0] not in ids])
            cursor = rows[-1][0]
    with closing(store.connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute("INSERT INTO message_search_fts(message_search_fts,rank) VALUES('integrity-check',1)")
        count = c.execute('SELECT COUNT(*) FROM message_search_text').fetchone()[0]
        c.execute("UPDATE message_search_fts_state SET status='ready' WHERE id=1")
    # Also help existing clients whose frozen source still uses ordinary JOIN.
    # These update SQLite optimizer metadata, never originals/filter decisions.
    with closing(store.connect(database)) as c, c:
        c.execute('ANALYZE message_search_text')
        c.execute('ANALYZE message_filters_current')
    install_metrics(database)
    return dict(version=VERSION, documents=count, source='message_search_text', status='ready')


def candidates(database, channel_id, normalizer_id, phrase, scope=None):
    """Optional preselection. None means scan the SAME normalized representation.

    Final literal matching remains authoritative for punctuation, signs and
    phrase boundaries, which FTS tokenization intentionally does not enforce.
    """
    if not re.search(r'[^\W_]', phrase):
        return None
    supplied = isinstance(database, sqlite3.Connection)
    with (nullcontext(database) if supplied else closing(store.connect(database, True))) as c:
        if not supplied:
            c.execute('BEGIN')
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name=? AND type='table'", (TABLE,)).fetchone():
            return None
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='message_search_fts_state' AND type='table'").fetchone():
            return None
        if not c.execute("SELECT 1 FROM message_search_fts_state WHERE id=1 AND version=? AND status='ready'", (VERSION,)).fetchone():
            return None
        metrics = c.execute("SELECT 1 FROM sqlite_master WHERE name='message_search_fts_metrics' AND type='table'").fetchone()
        if metrics:
            triggers = c.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' AND name IN ('message_search_fts_count_insert','message_search_fts_count_delete')").fetchone()[0]
            if triggers != 2:
                raise ValueError('Normalized search index counters are not maintained; rebuild the derived index')
            counts = c.execute('SELECT source_count,(SELECT COUNT(*) FROM message_search_fts_docsize) FROM message_search_fts_metrics WHERE id=1').fetchone()
            if counts is None:
                raise ValueError('Normalized search index counter missing; rebuild the derived index')
        else:
            # Compatibility with an index created before the finite migration.
            counts = c.execute('SELECT (SELECT COUNT(*) FROM message_search_text),(SELECT COUNT(*) FROM message_search_fts_docsize)').fetchone()
        if counts[0] != counts[1]:
            raise ValueError('Normalized search index coverage mismatch; rebuild the derived index with --rebuild')
        query = '"'+phrase.replace('"', '""')+'"'
        sql, args = MATCH_SQL, [query, channel_id, normalizer_id]
        if scope is not None:
            low, high, begin, finish = scope
            if not supplied:
                from .message_loader import _instant
                c.create_function('utc_key',1,lambda value:_instant(value).strftime('%Y-%m-%dT%H:%M:%S.%fZ'),deterministic=True)
            sql += ' AND f.input_datetime>=? AND f.input_datetime<? AND utc_key(f.input_datetime)>=? AND utc_key(f.input_datetime)<=?'
            args.extend((low, high, begin, finish))
        return {r[0] for r in c.execute(sql, args)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--rebuild', action='store_true', help='Reset only the disposable FTS cache, then repopulate from stored normalization')
    parser.add_argument('--install-metrics', action='store_true', help='Initialize maintained source-count metadata without rebuilding FTS')
    args = parser.parse_args()
    if args.rebuild and args.install_metrics:
        parser.error('Choose rebuild or install-metrics')
    print(json.dumps(install_metrics(args.database) if args.install_metrics else build(args.database, rebuild=args.rebuild)))
