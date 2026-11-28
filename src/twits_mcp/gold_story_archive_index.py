"""Build and read an FTS5 index over the shared loader's eligible archive."""
import argparse
from contextlib import closing, contextmanager
from datetime import timedelta
from inspect import getsource
import json
from pathlib import Path
import sqlite3

from . import gold_story_relevance as relevance
from .gold_story_review import normalized_text
from .judged_messages import PROJECT, digest, instant, local
from .message_loader import _ready, load_messages

VERSION = 'gold-story-fts-v1'
INDEX_PATH = 'data/gold_story_archive_fts_v1.sqlite3'
PROFILE_PATH = 'config/message_sources/gold_marketfeed_v1.json'
STATE_FIELDS = ('policy_hash', 'build_id', 'input_digest', 'computed_at_utc', 'message_count',
                'kept_count', 'min_datetime', 'max_datetime')
TOKENIZER_SHA = digest(''.join(map(getsource, (normalized_text, relevance.words, relevance.normalized))).encode())


def connect(path, mode):
    return sqlite3.connect(path.resolve().as_uri() + '?mode=' + mode, uri=True, timeout=15)


def source_state(database, channel):
    """Read the producer's commit identity. Eligibility itself comes from the loader."""
    with closing(connect(database, 'ro')) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        _ready(conn, channel, None, None)
        pending = conn.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1',
                               (channel,)).fetchone()
        if pending:
            raise ValueError('Message filtering pending')
        row = conn.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',
                           (channel,)).fetchone()
        return {key: row[key] for key in STATE_FIELDS}


def encode_time(stamp):
    return stamp.isoformat(timespec='microseconds')


def metadata(conn):
    row = conn.execute('SELECT value FROM index_metadata WHERE id=1').fetchone()
    return json.loads(row[0]) if row else None


def refresh(project=PROJECT, profile=None):
    project = Path(project).resolve()
    profile = profile or json.loads((project/PROFILE_PATH).read_bytes())
    path = local(project, INDEX_PATH)
    source = local(project, profile['archive_path'])
    identity = dict(version=VERSION, tokenizer_sha256=TOKENIZER_SHA, profile=profile)
    with closing(connect(path, 'rwc')) as conn, conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('CREATE TABLE IF NOT EXISTS index_metadata (id INTEGER PRIMARY KEY, value TEXT NOT NULL)')
        conn.execute('CREATE TABLE IF NOT EXISTS documents (id INTEGER PRIMARY KEY, published TEXT NOT NULL, '
                     'original_time TEXT NOT NULL, text TEXT NOT NULL, permalink TEXT NOT NULL, text_hash TEXT NOT NULL)')
        conn.execute('CREATE INDEX IF NOT EXISTS document_time ON documents(published)')
        conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS archive_fts USING fts5(tokens, tokenize='unicode61')")
        state = source_state(source, profile['channel_id'])
        old = metadata(conn) or {}
        old_state = old.get('state', {})
        compatible = old.get('identity') == identity
        if compatible and old_state == state:
            return dict(old, refresh_mode='unchanged')
        start = instant(state['min_datetime'])
        end = instant(state['max_datetime']) + timedelta(microseconds=1)
        append = (compatible and all(state[key] == old_state.get(key) for key in
                  ('policy_hash', 'build_id', 'input_digest', 'min_datetime'))
                  and state['message_count'] > old_state['message_count']
                  and instant(old_state['max_datetime']) <= instant(state['max_datetime']))
        if append:
            cursor = instant(old_state['max_datetime'])
            conn.execute('DELETE FROM archive_fts WHERE rowid IN (SELECT id FROM documents WHERE published>=?)',
                         (encode_time(cursor),))
            conn.execute('DELETE FROM documents WHERE published>=?', (encode_time(cursor),))
        else:
            cursor = start
            conn.execute('DELETE FROM archive_fts')
            conn.execute('DELETE FROM documents')
        while cursor < end:
            until = min(cursor + timedelta(days=30), end)
            loaded = load_messages(source, channel_id=profile['channel_id'], source_name=profile['source'],
                                   start=cursor.isoformat(), end_exclusive=until.isoformat())
            provenance = loaded['provenance']
            if any(provenance[key] != state[key] for key in ('policy_hash', 'build_id')):
                raise ValueError('Archive filter snapshot changed during indexing')
            rows = [(int(r['source_id'].rsplit(':', 1)[-1]), encode_time(instant(r['publication_time'])),
                     r['publication_time'], r['text'], r['permalink'], r['source_text_sha256'])
                    for r in loaded['messages']]
            conn.executemany('INSERT INTO documents VALUES (?,?,?,?,?,?)', rows)
            conn.executemany('INSERT INTO archive_fts(rowid,tokens) VALUES (?,?)',
                             ((row[0], relevance.normalized(row[3])) for row in rows))
            cursor = until
        count = conn.execute('SELECT count(*) FROM documents').fetchone()[0]
        if count != state['kept_count'] or source_state(source, profile['channel_id']) != state:
            raise ValueError('Accepted archive changed during indexing or index coverage was incomplete')
        document = dict(identity=identity, state=state, start=encode_time(start),
                        end_exclusive=encode_time(end), count=count)
        document['revision'] = digest(json.dumps(document, sort_keys=True).encode())
        conn.execute('INSERT OR REPLACE INTO index_metadata VALUES (1,?)', (json.dumps(document),))
        return dict(document, refresh_mode='append' if append else 'rebuild')


def refresh_if_present(project, database, channel):
    """Update a built index after normal archive ingestion has drained its flags."""
    project = Path(project).resolve()
    if not (project/INDEX_PATH).is_file():
        return None
    try:
        profile = json.loads((project/PROFILE_PATH).read_bytes())
        if channel != profile['channel_id'] or Path(database).resolve() != local(project, profile['archive_path']):
            return None
        result = refresh(project, profile)
        return {key: result[key] for key in ('refresh_mode', 'revision', 'count')}
    except (ValueError, OSError, sqlite3.Error) as error:
        return dict(refresh_mode='deferred', detail=str(error))


def match_query(groups):
    """An AND of phrase groups, with OR inside each group."""
    terms = [tuple(filter(None, map(relevance.normalized, group))) for group in groups]
    if not terms or any(not group for group in terms):
        return None
    return ' AND '.join('(' + ' OR '.join('"' + term.replace('"', '""') + '"' for term in group) + ')'
                        for group in terms)


@contextmanager
def reader(project, profile, start, end):
    path = local(project, INDEX_PATH)
    source = local(project, profile['archive_path'])
    with closing(connect(path, 'ro')) as conn:
        conn.execute('BEGIN')
        info = metadata(conn)
        if not info or info['identity'] != dict(version=VERSION, tokenizer_sha256=TOKENIZER_SHA, profile=profile):
            raise ValueError('Archive search index identity mismatch')
        if info['state'] != source_state(source, profile['channel_id']):
            raise ValueError('Archive search index needs refresh')
        # The snapshot covers every accepted stored row, including an empty
        # result for windows outside its first and last stored timestamps.
        if start >= end:
            raise ValueError('Empty archive search interval')
        yield conn, info
        if info['state'] != source_state(source, profile['channel_id']):
            raise ValueError('Accepted archive changed during indexed search')


def search(conn, source, start, stop, groups):
    query = match_query(groups)
    date_range = (encode_time(start), encode_time(stop))
    fields = 'd.id,d.original_time,d.text,d.permalink,archive_fts.tokens'
    window = 'd.published>=? AND d.published<?'
    if query is None:
        rows = conn.execute(f'SELECT {fields} FROM documents d JOIN archive_fts ON archive_fts.rowid=d.id '
                            f'WHERE {window}', date_range)
    else:
        rows = conn.execute(f'SELECT {fields} FROM archive_fts JOIN documents d ON d.id=archive_fts.rowid '
                            f'WHERE archive_fts MATCH ? AND {window}', (query, *date_range))
    return ((dict(source_id=f'{source}:{sid}', publication_time=published, text=text, permalink=permalink), normalized)
            for sid, published, text, permalink, normalized in rows)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project', type=Path, default=PROJECT)
    args = parser.parse_args()
    print(json.dumps(refresh(args.project), indent=2))
