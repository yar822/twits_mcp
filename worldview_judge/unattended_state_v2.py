"""Durable single-writer checkpoints and an OS-owned, crash-safe run lock."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import uuid
from llm_backend.files import now

VERSION = 'light-unattended-state-v1.1'
MAX_CORRECTIONS = 3


@contextmanager
def run_lock(run):
    path = Path(run) / '.runner.lock'
    handle = path.open('a+b')
    try:
        handle.seek(0, 2)
        if not handle.tell():
            handle.write(b'0'); handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError('This job already has a running owner') from exc
        yield
    finally:
        # Closing releases the OS lock even after a crashed owner; never unlink it.
        handle.close()


class State:
    def __init__(self, run, readonly=False):
        self.maximum=json.loads((Path(run)/'protocol.json').read_bytes())['effective_settings']['max_correction_rounds']
        if type(self.maximum)is not int or not 1<=self.maximum<=MAX_CORRECTIONS:
            raise ValueError('Unsupported frozen correction budget')
        path = Path(run) / 'checkpoint.sqlite3'
        self.db = sqlite3.connect(path.as_uri()+'?mode=ro', uri=True) if readonly else sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        if not readonly:
            self.db.execute('PRAGMA journal_mode=WAL')
            self.db.execute('PRAGMA synchronous=FULL')
            self.db.executescript('''
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sources(
                    id INTEGER PRIMARY KEY,ordinal INTEGER UNIQUE NOT NULL,text TEXT NOT NULL,
                    metadata TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'untouched',
                    initial_done INTEGER NOT NULL DEFAULT 0,corrections INTEGER NOT NULL DEFAULT 0,
                    last_pass INTEGER NOT NULL DEFAULT 0,error TEXT,scope TEXT,
                    judgment TEXT,provenance TEXT);
                CREATE TABLE IF NOT EXISTS requests(
                    token TEXT PRIMARY KEY,phase TEXT NOT NULL,pass INTEGER NOT NULL,
                    sources TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'running',created TEXT NOT NULL,
                    request_id TEXT,outcome TEXT);
                CREATE TRIGGER IF NOT EXISTS immutable_accepted BEFORE UPDATE ON sources
                    WHEN OLD.status='accepted' AND (NEW.status!='accepted' OR NEW.judgment IS NOT OLD.judgment)
                    BEGIN SELECT RAISE(ABORT,'Accepted judgments are immutable'); END;
            ''')

    def close(self):
        self.db.close()

    def get(self, key, default=None):
        row = self.db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, key, value):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (key, json.dumps(value)))

    def initialize(self, sources):
        if self.db.execute('SELECT COUNT(*) FROM sources').fetchone()[0]:
            raise ValueError('Checkpoint already initialized')
        with self.db:
            for i, source in enumerate(sources):
                self.db.execute('INSERT INTO sources(id,ordinal,text,metadata) VALUES(?,?,?,?)',
                    (source['source_id'], i, source['text'], json.dumps(source.get('metadata', {}), ensure_ascii=False)))
            self.set('correction_pass', 1)

    def all_sources(self):
        return [dict(row) for row in self.db.execute('SELECT * FROM sources ORDER BY ordinal')]

    def counts(self):
        return dict(self.db.execute('SELECT status,COUNT(*) FROM sources GROUP BY status').fetchall())

    def validate_inputs(self, sources):
        expected = [(s['source_id'], i, s['text'], s.get('metadata', {})) for i,s in enumerate(sources)]
        actual = [(r['id'], r['ordinal'], r['text'], json.loads(r['metadata'])) for r in self.all_sources()]
        if actual != expected:
            raise ValueError('Checkpoint sources differ from frozen input')

    def pending_ids(self, phase, number, limit):
        if phase == 'initial':
            query = "SELECT id FROM sources WHERE status='untouched' ORDER BY ordinal"
            args = ()
        else:
            query = "SELECT id FROM sources WHERE status='technical' AND corrections<? AND last_pass<? ORDER BY ordinal"
            args = (limit, number)
        return [r[0] for r in self.db.execute(query, args)]

    def claim(self, ids, phase, number):
        token = uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO requests(token,phase,pass,sources,created) VALUES(?,?,?,?,?)',
                (token, phase, number, json.dumps(ids), now()))
            for sid in ids:
                row = self.db.execute('SELECT * FROM sources WHERE id=?', (sid,)).fetchone()
                required = 'untouched' if phase == 'initial' else 'technical'
                if row is None or row['status'] != required:
                    raise ValueError('Source cannot be claimed twice')
                if phase == 'correction':
                    if row['corrections'] >= self.maximum or row['last_pass'] >= number:
                        raise ValueError('Correction budget/pass already consumed')
                    self.db.execute("UPDATE sources SET status='running',corrections=corrections+1,last_pass=? WHERE id=?", (number, sid))
                else:
                    self.db.execute("UPDATE sources SET status='running' WHERE id=?", (sid,))
        return token

    def requests(self, status=None):
        query = 'SELECT * FROM requests' + (' WHERE status=?' if status else '') + ' ORDER BY created'
        return [dict(row) for row in self.db.execute(query, (status,) if status else ())]

    def release_unsubmitted(self, request):
        with self.db:
            for sid in json.loads(request['sources']):
                if request['phase'] == 'initial':
                    self.db.execute("UPDATE sources SET status='untouched' WHERE id=? AND status='running'", (sid,))
                else:
                    self.db.execute("UPDATE sources SET status='technical',corrections=corrections-1,last_pass=? WHERE id=? AND status='running'",
                                    (request['pass']-1, sid))
            self.db.execute("UPDATE requests SET status='not_submitted' WHERE token=?", (request['token'],))

    def commit_outcome(self, request, outcome):
        ids = json.loads(request['sources'])
        good = {r['judgment']['source_id']: r for r in outcome['valid']}
        errors = {int(k): v for k, v in outcome['errors'].items()}
        held = {int(k): v for k, v in outcome['held'].items()}
        if set(ids) != set(good) | set(errors) | set(held) or (set(good)&set(errors) or set(good)&set(held) or set(errors)&set(held)):
            raise ValueError('Incomplete or overlapping batch outcome')
        with self.db:
            for sid in ids:
                if sid in good:
                    row = good[sid]
                    judgment = row['judgment']
                    source = self.db.execute('SELECT text,status FROM sources WHERE id=?', (sid,)).fetchone()
                    if source['status'] == 'accepted' or judgment['text'] != source['text']:
                        raise ValueError('Accepted replay or noncanonical text')
                    provenance = dict(request_token=request['token'], request_id=outcome.get('request_id'),
                        available_at_utc=outcome.get('available_at_utc'), phase=request['phase'],
                        text_echo_recovery=row.get('text_echo_recovery'))
                    self.db.execute("UPDATE sources SET status='accepted',initial_done=1,error=NULL,scope=NULL,judgment=?,provenance=? WHERE id=?",
                        (json.dumps(judgment, ensure_ascii=False), json.dumps(provenance, ensure_ascii=False), sid))
                elif sid in held:
                    self.db.execute("UPDATE sources SET status='held',initial_done=1,error=?,scope=? WHERE id=?",
                                    (held[sid]['reason'], held[sid]['scope'], sid))
                else:
                    self.db.execute("UPDATE sources SET status='technical',initial_done=1,error=?,scope=NULL WHERE id=?", (errors[sid], sid))
            self.db.execute("UPDATE requests SET status='done',request_id=?,outcome=? WHERE token=?",
                (outcome.get('request_id'), json.dumps(outcome, ensure_ascii=False), request['token']))

    def exclude(self, sid, judgment, policy):
        with self.db:
            self.db.execute("UPDATE sources SET status='accepted',initial_done=1,judgment=?,provenance=? WHERE id=? AND status='untouched'",
                (json.dumps(judgment, ensure_ascii=False), json.dumps(dict(phase='policy_exclusion', policy=policy, available_at_utc=now())), sid))

    def finish_budget(self, maximum):
        if maximum!=self.maximum:raise ValueError('Correction budget differs from frozen checkpoint policy')
        with self.db:
            self.db.execute("UPDATE sources SET status='exhausted' WHERE status='technical' AND corrections>=?", (maximum,))
