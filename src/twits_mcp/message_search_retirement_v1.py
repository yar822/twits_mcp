"""Finite retirement of obsolete derived text; originals/frozen runs stay intact."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from . import message_search_store_v1 as store
from .search_normalization_v3 import manifest

VERSION = 'message-search-retirement-v1'
SOURCES = {-1001263412188: 'marketfeed', -1001203560567: 'markettwits'}


def _digest(rows):
    result = hashlib.sha256()
    count = 0
    for row in rows:
        result.update((json.dumps(list(row), ensure_ascii=False, separators=(',', ':'))+'\n').encode())
        count += 1
    return dict(count=count, sha256=result.hexdigest())


def retire(database, archive_path):
    database, archive_path = Path(database).resolve(), Path(archive_path).resolve()
    if database == archive_path:
        raise ValueError('Archive must be separate from the live database')
    identity = store.install(database)['normalizer_id']
    # A DB guard also rejects old code already imported in owner-managed workers.
    # This is intentionally a cutover: those workers must reload the v3 client.
    with closing(store.connect(database)) as c, c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS message_search_active_normalizer (id INTEGER PRIMARY KEY CHECK(id=1),normalizer_id TEXT NOT NULL)')
        c.execute('CREATE TABLE IF NOT EXISTS message_search_retirement (id INTEGER PRIMARY KEY CHECK(id=1),archive_path TEXT NOT NULL)')
        prior = c.execute('SELECT archive_path FROM message_search_retirement WHERE id=1').fetchone()
        if prior and Path(prior[0]).resolve() != archive_path:
            raise ValueError('Resume retirement using the original archive path')
        columns = {r[1] for r in c.execute('PRAGMA table_info(message_search_retirement)')}
        if 'archive_deleted_at_utc' in columns:
            deleted = c.execute('SELECT archive_deleted_at_utc FROM message_search_retirement WHERE id=1').fetchone()
            if deleted and deleted[0]:
                return dict(version=VERSION, status='archive_permanently_deleted',
                            active_normalizer_id=identity, archive=str(archive_path),
                            archive_deleted_at_utc=deleted[0], already_retired=True)
        c.execute('INSERT OR IGNORE INTO message_search_retirement VALUES(1,?)', (str(archive_path),))
        c.execute('INSERT INTO message_search_active_normalizer VALUES(1,?) ON CONFLICT(id) DO UPDATE SET normalizer_id=excluded.normalizer_id', (identity,))
        for table in ('message_search_text', 'message_search_normalizers'):
            for event in ('INSERT', 'UPDATE'):
                c.execute(f'''CREATE TRIGGER IF NOT EXISTS message_search_active_{table}_{event.lower()}
                    BEFORE {event} ON {table} WHEN NEW.normalizer_id<>(SELECT normalizer_id FROM message_search_active_normalizer WHERE id=1)
                    BEGIN SELECT RAISE(ABORT,'Retired normalizer: active store accepts conservative v3 only'); END''')
        unsupported = [r[0] for r in c.execute('SELECT DISTINCT normalizer_id FROM message_search_text WHERE normalizer_id<>?', (identity,))
                       if not r[0].startswith(('ru-en-search-normalization-v1:', 'ru-en-search-normalization-v2:'))]
        if unsupported:
            raise ValueError('Unexpected stored normalizers; audit required: '+str(unsupported))
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(archive_path)) as archive:
        tables = {r[0] for r in archive.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if tables and not {'retirement_meta', 'legacy_text', 'legacy_normalizers'} <= tables:
            raise ValueError('Refuse to overwrite an unrelated archive')
        archive.executescript('''
            CREATE TABLE IF NOT EXISTS retirement_meta(id INTEGER PRIMARY KEY CHECK(id=1),body_json TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS legacy_normalizers(normalizer_id TEXT PRIMARY KEY,manifest_json TEXT NOT NULL,created_at_utc TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS legacy_text(live_rowid INTEGER PRIMARY KEY,channel_id INTEGER NOT NULL,message_id INTEGER NOT NULL,
                source_text_sha256 TEXT NOT NULL,normalizer_id TEXT NOT NULL,normalized_text TEXT NOT NULL,
                normalized_text_sha256 TEXT NOT NULL,computed_at_utc TEXT NOT NULL);
        ''')
        with closing(store.connect(database, True)) as c:
            c.execute('BEGIN')
            existing = archive.execute('SELECT body_json FROM retirement_meta WHERE id=1').fetchone()
            previous = json.loads(existing[0]) if existing else None
            old_count = c.execute('SELECT COUNT(*) FROM message_search_text WHERE normalizer_id<>?', (identity,)).fetchone()[0]
            if old_count == 0 and previous and previous.get('status') == 'retired':
                if _digest(archive.execute('SELECT * FROM legacy_text ORDER BY live_rowid')) != previous['archived_text']:
                    raise ValueError('Retirement archive integrity changed')
                if _digest(archive.execute('SELECT * FROM legacy_normalizers ORDER BY normalizer_id')) != previous['archived_normalizers']:
                    raise ValueError('Retirement archive manifest integrity changed')
                return {**previous, 'already_retired': True}
            # Resume interrupted copying only; never replace the sealed old inventory
            # with a partial live subset after deletion has begun.
            if previous and previous.get('status') in ('verified', 'retired'):
                report = previous
                if _digest(archive.execute('SELECT * FROM legacy_text ORDER BY live_rowid')) != report['archived_text']:
                    raise ValueError('Retirement archive integrity changed')
                if _digest(archive.execute('SELECT * FROM legacy_normalizers ORDER BY normalizer_id')) != report['archived_normalizers']:
                    raise ValueError('Retirement archive manifest integrity changed')
                if c.execute('SELECT COUNT(*) FROM message_search_text WHERE normalizer_id<>?', (identity,)).fetchone()[0] > report['archived_text']['count']:
                    raise ValueError('Legacy inventory grew after archival')
                c.execute('ATTACH DATABASE ? AS retirement_archive', (archive_path.as_uri()+'?mode=ro',))
                mismatch = ' OR '.join(f'a.{name} IS NOT n.{name}' for name in (
                    'channel_id', 'message_id', 'source_text_sha256', 'normalizer_id',
                    'normalized_text', 'normalized_text_sha256', 'computed_at_utc'))
                if c.execute('''SELECT 1 FROM message_search_text n LEFT JOIN retirement_archive.legacy_text a
                    ON a.live_rowid=n.rowid WHERE n.normalizer_id<>? AND (a.live_rowid IS NULL OR '''+mismatch+') LIMIT 1', (identity,)).fetchone():
                    raise ValueError('Live legacy rows differ from verified archive; no deletion permitted')
            else:
                normalizers = [tuple(r) for r in c.execute('SELECT * FROM message_search_normalizers WHERE normalizer_id<>? ORDER BY normalizer_id', (identity,))]
                archive.executemany('INSERT OR IGNORE INTO legacy_normalizers VALUES(?,?,?)', normalizers)
                normalizer_digest = _digest(normalizers)
                if _digest(archive.execute('SELECT * FROM legacy_normalizers ORDER BY normalizer_id')) != normalizer_digest:
                    raise ValueError('Archived normalizer manifest mismatch')
                source_digest = hashlib.sha256(); copied = 0
                cursor = c.execute('SELECT rowid,* FROM message_search_text WHERE normalizer_id<>? ORDER BY rowid', (identity,))
                while True:
                    rows = cursor.fetchmany(2000)
                    if not rows:
                        break
                    for row in rows:
                        source_digest.update((json.dumps(list(row), ensure_ascii=False, separators=(',', ':'))+'\n').encode())
                    archive.executemany('INSERT OR IGNORE INTO legacy_text VALUES(?,?,?,?,?,?,?,?)', [tuple(r) for r in rows])
                    archive.commit(); copied += len(rows)
                    if copied % 100000 == 0:
                        print(json.dumps(dict(stage='archiving', rows=copied)), flush=True)
                expected = dict(count=copied, sha256=source_digest.hexdigest())
                if _digest(archive.execute('SELECT * FROM legacy_text ORDER BY live_rowid')) != expected:
                    raise ValueError('Archive verification failed; live text has not been deleted')
                if archive.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
                    raise ValueError('Archive SQLite integrity failed')
                report = dict(version=VERSION, at_utc=store.now(), active_normalizer_id=identity,
                              archive=str(archive_path), archived_text=expected, archived_normalizers=normalizer_digest, status='verified')
                archive.execute('INSERT OR REPLACE INTO retirement_meta VALUES(1,?)', (json.dumps(report, sort_keys=True),)); archive.commit()
        # Bound write locks; existing FTS delete/count triggers maintain the cache.
        deleted = 0
        while True:
            with closing(store.connect(database)) as c, c:
                c.execute('BEGIN IMMEDIATE')
                ids = [r[0] for r in c.execute('SELECT rowid FROM message_search_text WHERE normalizer_id<>? LIMIT 2000', (identity,))]
                if not ids:
                    break
                c.executemany('DELETE FROM message_search_text WHERE rowid=? AND normalizer_id<>?', [(rowid, identity) for rowid in ids])
                deleted += len(ids)
                if deleted % 100000 == 0:
                    print(json.dumps(dict(stage='removing_live_legacy_rows', rows=deleted)), flush=True)
        with closing(store.connect(database)) as c, c:
            c.execute('DELETE FROM message_search_normalizers WHERE normalizer_id<>?', (identity,))
        report.update(status='retired', finished_at_utc=store.now(), deleted_this_attempt=deleted)
        archive.execute('UPDATE retirement_meta SET body_json=? WHERE id=1', (json.dumps(report, sort_keys=True),)); archive.commit()
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True)
    parser.add_argument('--archive', required=True)
    args = parser.parse_args()
    print(json.dumps(retire(args.database, args.archive), ensure_ascii=False))
