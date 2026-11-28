"""Finite, staged installation of the accepted RapidFuzz80/2h SQL flags.

This command never launches services, changes raw messages or invokes models.
Research alternatives belong outside this operational store.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time

from . import overlap_dedup_v13 as engine
from .filter_duplicate_settings import load_duplicate_settings


RESULT_TABLE = 'message_duplicates_current'
STATE_TABLE = 'message_duplicate_filter_state'
READY_VIEW = 'message_duplicates_ready'
SCHEMA = """
CREATE TABLE IF NOT EXISTS message_duplicates_current (
    channel_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    input_hash TEXT NOT NULL,
    input_datetime TEXT NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN ('keep','skip')),
    reason TEXT NOT NULL CHECK(reason IN ('no_earlier_fuzzy_duplicate','fuzzy_duplicate')),
    duplicate_of_message_id INTEGER,
    similarity REAL,
    gap_seconds REAL,
    policy_hash TEXT NOT NULL,
    build_id TEXT NOT NULL,
    computed_at_utc TEXT NOT NULL,
    PRIMARY KEY(channel_id,message_id),
    CHECK((decision='keep' AND reason='no_earlier_fuzzy_duplicate'
           AND duplicate_of_message_id IS NULL AND similarity IS NULL AND gap_seconds IS NULL)
       OR (decision='skip' AND reason='fuzzy_duplicate'
           AND duplicate_of_message_id IS NOT NULL AND similarity >= 0.8 AND similarity <= 1.0
           AND gap_seconds >= 0 AND gap_seconds <= 7200)),
    CHECK(duplicate_of_message_id IS NULL OR duplicate_of_message_id != message_id)
);
CREATE INDEX IF NOT EXISTS message_duplicates_decision
    ON message_duplicates_current(channel_id,decision,input_datetime,message_id);
CREATE TABLE IF NOT EXISTS message_duplicate_filter_state (
    channel_id INTEGER PRIMARY KEY,
    status TEXT NOT NULL CHECK(status IN ('current','stale')),
    policy_hash TEXT NOT NULL,
    policy_json TEXT NOT NULL,
    build_id TEXT NOT NULL,
    input_digest TEXT NOT NULL,
    message_count INTEGER NOT NULL,
    kept_count INTEGER NOT NULL,
    skipped_count INTEGER NOT NULL,
    min_datetime TEXT NOT NULL,
    max_datetime TEXT NOT NULL,
    computed_at_utc TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    CHECK(message_count = kept_count + skipped_count)
);
"""
INTEGRATION_SQL = """
CREATE VIEW IF NOT EXISTS message_duplicates_ready AS
SELECT d.* FROM message_duplicates_current d
JOIN message_duplicate_filter_state s USING(channel_id)
WHERE s.status='current' AND s.policy_hash=d.policy_hash AND s.build_id=d.build_id;

CREATE TRIGGER IF NOT EXISTS message_duplicates_invalidate_insert
AFTER INSERT ON messages BEGIN
    UPDATE message_duplicate_filter_state SET status='stale'
    WHERE channel_id=NEW.channel_id AND status='current';
END;
CREATE TRIGGER IF NOT EXISTS message_duplicates_invalidate_delete
AFTER DELETE ON messages BEGIN
    UPDATE message_duplicate_filter_state SET status='stale'
    WHERE channel_id=OLD.channel_id AND status='current';
END;
CREATE TRIGGER IF NOT EXISTS message_duplicates_invalidate_edit
AFTER UPDATE OF message,message_datetime,channel_id,message_id ON messages
WHEN OLD.message IS NOT NEW.message OR OLD.message_datetime IS NOT NEW.message_datetime
  OR OLD.channel_id IS NOT NEW.channel_id OR OLD.message_id IS NOT NEW.message_id
BEGIN
    UPDATE message_duplicate_filter_state SET status='stale'
    WHERE channel_id IN (OLD.channel_id,NEW.channel_id) AND status='current';
END;
"""


def utc_now():
    return datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')


def text_hash(text):
    return hashlib.sha256(text.encode('utf8')).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def accepted_policy():
    parameters = load_duplicate_settings()
    if parameters != {'threshold': .8, 'window_minutes': 120}:
        raise ValueError('Changed duplicate settings require an explicit policy/schema migration')
    files = ['overlap_dedup_v13.py', 'noun_plurals_v1.py',
             'dedup_plural_lexicon_v1.json', 'duplicate_filter_store.py',
             'filter_duplicate_settings.py']
    return {
        'name': 'rapidfuzz80-2h-current-v1', 'schema_version': 1,
        'engine_version': engine.VERSION, 'scorer': 'rapidfuzz.token_set_ratio',
        'rapidfuzz_version': engine.rapidfuzz_module()[0].__version__,
        **parameters, 'guards': 'refined',
        'plural_normalization': True, 'partition': 'channel_id',
        'anchors': 'retained_only', 'digest_filter': 'not_applied',
        'source_sha256': {n: hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest()
                          for n in files},
    }


def raw_rows(connection, channel_id):
    return connection.execute(
        'SELECT message_id,message_datetime,message FROM messages '
        'WHERE channel_id=? ORDER BY message_datetime,message_id', (channel_id,))


def rows_digest(rows):
    digest = hashlib.sha256()
    for row in rows:
        digest.update((canonical(list(row))+'\n').encode('utf8'))
    return digest.hexdigest()


def execute_statements(connection, sql):
    """Execute complete SQL statements without executescript's implicit COMMIT."""
    pending = ''
    for line in sql.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            connection.execute(pending)
            pending = ''
    if pending.strip():
        raise ValueError('Incomplete SQL')


def verify_stage(connection):
    errors = connection.execute("""
        SELECT COUNT(*) FROM message_duplicates_current d
        LEFT JOIN message_duplicates_current a
        ON a.channel_id=d.channel_id AND a.message_id=d.duplicate_of_message_id
        WHERE d.decision='skip' AND
        (a.message_id IS NULL OR a.decision!='keep' OR a.build_id!=d.build_id
         OR a.policy_hash!=d.policy_hash)
    """).fetchone()[0]
    if errors:
        raise ValueError(f'Invalid duplicate anchors: {errors}')
    for channel, expected in connection.execute(
            'SELECT channel_id,message_count FROM message_duplicate_filter_state'):
        count = connection.execute('SELECT COUNT(*) FROM message_duplicates_current '
                                   'WHERE channel_id=?', (channel,)).fetchone()[0]
        if count != expected:
            raise ValueError('Incomplete channel results')
    if connection.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
        raise ValueError('Staging SQLite integrity failure')


def master_identity(connection):
    exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                                (STATE_TABLE,)).fetchone()
    if not exists:
        return None
    return rows_digest(connection.execute(f'SELECT * FROM {STATE_TABLE} ORDER BY channel_id'))


def install(database, stage, output, expected_master):
    """Compare raw snapshot under write lock, archive old flags, swap atomically."""
    connection = sqlite3.connect(database, timeout=30)
    try:
        connection.execute('ATTACH DATABASE ? AS candidate', (str(stage),))
        connection.execute('BEGIN IMMEDIATE')
        if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' "
                              "AND name='duplicate_filter_runtime'").fetchone():
            raise ValueError('Incremental filtering enabled; legacy full replacement is blocked. '
                             'Use an audited reconciliation/policy migration.')
        if master_identity(connection) != expected_master:
            raise ValueError('Current filtering state changed during build; master not replaced')
        states = connection.execute('SELECT channel_id,input_digest FROM '
                                    'candidate.message_duplicate_filter_state').fetchall()
        actual_channels = {r[0] for r in connection.execute('SELECT DISTINCT channel_id FROM messages')}
        if actual_channels != {r[0] for r in states}:
            raise ValueError('Raw channel scope changed; rebuild required')
        for channel, expected in states:
            if rows_digest(raw_rows(connection, channel)) != expected:
                raise ValueError('Raw messages changed during build; master not replaced')
        exists = connection.execute('SELECT 1 FROM sqlite_master WHERE type=\'table\' '
                                    'AND name=?', (RESULT_TABLE,)).fetchone()
        if exists:
            archive = sqlite3.connect(output/'previous_current.sqlite3')
            try:
                archive.executescript(SCHEMA)
                for table in (RESULT_TABLE, STATE_TABLE):
                    cursor = connection.execute(f'SELECT * FROM {table}')
                    placeholders = ','.join('?' for _ in cursor.description)
                    archive.executemany(f'INSERT INTO {table} VALUES ({placeholders})', cursor)
                archive.commit()
            finally:
                archive.close()
        execute_statements(connection, SCHEMA)
        execute_statements(connection, INTEGRATION_SQL)
        for table in (RESULT_TABLE, STATE_TABLE):
            connection.execute(f'DELETE FROM {table}')
            connection.execute(f'INSERT INTO {table} SELECT * FROM candidate.{table}')
        verify_stage(connection)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise
    finally:
        connection.close()


def build(database: Path, output: Path):
    database = database.resolve()
    output = output.resolve()
    if not database.is_file():
        raise FileNotFoundError(database)
    output.mkdir(parents=True, exist_ok=False)
    start = time.perf_counter()
    policy = accepted_policy()
    policy_json = canonical(policy)
    policy_hash = text_hash(policy_json)
    build_id = output.name
    (output/'policy.json').write_text(json.dumps(policy, indent=2)+'\n', encoding='utf8')
    (output/'config').mkdir()
    (output/'config'/'filter_duplicate.json').write_text(json.dumps({
        'threshold_percent': policy['threshold'] * 100,
        'window_minutes': policy['window_minutes']}, indent=2)+'\n', encoding='utf8')
    runtime = output/'runtime'/'twits_mcp'
    runtime.mkdir(parents=True)
    (runtime/'__init__.py').write_text('', encoding='utf8')
    for name in (*policy['source_sha256'], 'WORDNET_LICENSE'):
        shutil.copyfile(Path(__file__).with_name(name), runtime/name)
    stage = output/'candidate.sqlite3'
    target = sqlite3.connect(stage)
    source = sqlite3.connect(database.as_uri()+'?mode=ro', uri=True)
    summary = {'database': str(database), 'build_id': build_id, 'policy_hash': policy_hash,
               'channels': [], 'status': 'preparing', 'inference_calls': 0, 'service_operations': 0}
    try:
        target.executescript(SCHEMA)
        source.execute('BEGIN')
        expected_master = master_identity(source)
        channels = [r[0] for r in source.execute('SELECT DISTINCT channel_id FROM messages ORDER BY channel_id')]
        for channel in channels:
            channel_start = time.perf_counter()
            raw = list(raw_rows(source, channel))
            digest = rows_digest(raw)
            rows = [{'source_id': f'{channel}:{mid}', 'publication_time': at, 'text': text}
                    for mid, at, text in raw]
            with (output/f'input_{channel}.jsonl').open('w', encoding='utf8') as stream:
                for row in rows:
                    stream.write(canonical(row)+'\n')
            print(canonical({'channel_id': channel, 'messages': len(rows), 'status': 'filtering'}), flush=True)
            kept, skipped, review = engine.filter_sources(rows, threshold=policy['threshold'],
                                                         window_minutes=policy['window_minutes'],
                                                         policy='refined', scorer='rapidfuzz')
            del review
            now = utc_now()
            def result_rows():
                for group, decision in ((kept,'keep'), (skipped,'skip')):
                    for row in group:
                        anchor = row.get('duplicate_of')
                        yield (channel, int(row['source_id'].rsplit(':',1)[1]), text_hash(row['text']),
                               row['publication_time'], decision,
                               'fuzzy_duplicate' if anchor else 'no_earlier_fuzzy_duplicate',
                               int(anchor.rsplit(':',1)[1]) if anchor else None,
                               row.get('similarity'), row.get('gap_seconds'), policy_hash, build_id, now)
            target.executemany('INSERT INTO message_duplicates_current VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                               result_rows())
            dates = [r[1] for r in raw]
            target.execute('INSERT INTO message_duplicate_filter_state VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)',
                           (channel,'current',policy_hash,policy_json,build_id,digest,len(rows),len(kept),
                            len(skipped),min(dates),max(dates),now,str(output)))
            target.commit()
            item = {'channel_id':channel,'messages':len(rows),'kept':len(kept),'skipped':len(skipped),
                    'input_digest':digest,'elapsed_seconds':round(time.perf_counter()-channel_start,3)}
            summary['channels'].append(item)
            print(canonical(item), flush=True)
            del raw, rows, kept, skipped
        source.rollback()
        verify_stage(target)
        target.close()
        install(database, stage, output, expected_master)
        summary.update(status='installed', elapsed_seconds=round(time.perf_counter()-start,3),
                       completed_at_utc=utc_now())
    except BaseException as exc:
        summary.update(status='failed', error=f'{type(exc).__name__}: {exc}')
        raise
    finally:
        source.close()
        target.close()
        (output/'summary.json').write_text(json.dumps(summary, indent=2)+'\n', encoding='utf8')
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path, help='New immutable audit directory')
    args = parser.parse_args()
    print(json.dumps(build(args.database, args.output), indent=2))


if __name__ == '__main__':
    main()
