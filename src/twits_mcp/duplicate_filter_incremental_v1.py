"""Durable append-only processing for the accepted RapidFuzz80/2h master."""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3
import time

from . import overlap_dedup_v13 as engine
from .duplicate_filter_store import canonical, execute_statements, text_hash, utc_now
from .filter_duplicate_settings import load_duplicate_settings

VERSION = 'duplicate-filter-incremental-v1.1-config'
SQL = """
CREATE TABLE IF NOT EXISTS duplicate_filter_pending (
 channel_id INTEGER NOT NULL,message_id INTEGER NOT NULL,
 kind TEXT NOT NULL CHECK(kind IN ('append','reconcile')),
 reason TEXT NOT NULL,enqueued_at_utc TEXT NOT NULL,
 PRIMARY KEY(channel_id,message_id)
);
CREATE INDEX IF NOT EXISTS duplicate_filter_pending_kind
 ON duplicate_filter_pending(channel_id,kind,message_id);
CREATE TABLE IF NOT EXISTS duplicate_filter_runtime (
 channel_id INTEGER PRIMARY KEY,watermark_datetime TEXT NOT NULL,
 watermark_message_id INTEGER NOT NULL,baseline_input_digest TEXT NOT NULL,
 chain_digest TEXT NOT NULL,batch_count INTEGER NOT NULL DEFAULT 0,
 last_processed_at_utc TEXT,last_error TEXT,
 processor_version TEXT NOT NULL,processor_sha256 TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS duplicate_filter_downloads (
 channel_id INTEGER NOT NULL,range_start TEXT NOT NULL,range_end TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','interrupted')),
 PRIMARY KEY(channel_id,range_start,range_end)
);
DROP TRIGGER IF EXISTS message_duplicates_invalidate_insert;
DROP TRIGGER IF EXISTS message_duplicates_invalidate_edit;
DROP TRIGGER IF EXISTS message_duplicates_invalidate_delete;
DROP VIEW IF EXISTS message_duplicates_ready;
CREATE VIEW message_duplicates_ready AS
 SELECT d.* FROM message_duplicates_current d
 JOIN message_duplicate_filter_state s USING(channel_id)
 WHERE s.status='current' AND s.policy_hash=d.policy_hash AND s.build_id=d.build_id;

CREATE TRIGGER message_duplicates_invalidate_insert AFTER INSERT ON messages BEGIN
 INSERT INTO duplicate_filter_pending VALUES(NEW.channel_id,NEW.message_id,
 CASE WHEN EXISTS(SELECT 1 FROM duplicate_filter_runtime r WHERE r.channel_id=NEW.channel_id
 AND (NEW.message_datetime,NEW.message_id)>(r.watermark_datetime,r.watermark_message_id))
 THEN 'append' ELSE 'reconcile' END,'raw_insert',strftime('%Y-%m-%dT%H:%M:%fZ','now'))
 ON CONFLICT(channel_id,message_id) DO UPDATE SET
 kind=CASE WHEN duplicate_filter_pending.kind='reconcile' THEN 'reconcile' ELSE excluded.kind END,
 reason=excluded.reason,enqueued_at_utc=excluded.enqueued_at_utc;
 UPDATE message_duplicate_filter_state SET status='stale'
 WHERE channel_id=NEW.channel_id AND EXISTS(SELECT 1 FROM duplicate_filter_pending p
 WHERE p.channel_id=NEW.channel_id AND p.message_id=NEW.message_id AND p.kind='reconcile');
END;
CREATE TRIGGER message_duplicates_invalidate_edit
AFTER UPDATE OF message,message_datetime,channel_id,message_id ON messages
WHEN OLD.message IS NOT NEW.message OR OLD.message_datetime IS NOT NEW.message_datetime
 OR OLD.channel_id IS NOT NEW.channel_id OR OLD.message_id IS NOT NEW.message_id BEGIN
 INSERT INTO duplicate_filter_pending VALUES(OLD.channel_id,OLD.message_id,'reconcile','raw_edit',
 strftime('%Y-%m-%dT%H:%M:%fZ','now')) ON CONFLICT(channel_id,message_id)
 DO UPDATE SET kind='reconcile',reason='raw_edit',enqueued_at_utc=excluded.enqueued_at_utc;
 INSERT INTO duplicate_filter_pending VALUES(NEW.channel_id,NEW.message_id,'reconcile','raw_edit',
 strftime('%Y-%m-%dT%H:%M:%fZ','now')) ON CONFLICT(channel_id,message_id)
 DO UPDATE SET kind='reconcile',reason='raw_edit',enqueued_at_utc=excluded.enqueued_at_utc;
 UPDATE message_duplicate_filter_state SET status='stale'
 WHERE channel_id IN (OLD.channel_id,NEW.channel_id);
END;
CREATE TRIGGER message_duplicates_invalidate_delete AFTER DELETE ON messages BEGIN
 INSERT INTO duplicate_filter_pending VALUES(OLD.channel_id,OLD.message_id,'reconcile','raw_delete',
 strftime('%Y-%m-%dT%H:%M:%fZ','now')) ON CONFLICT(channel_id,message_id)
 DO UPDATE SET kind='reconcile',reason='raw_delete',enqueued_at_utc=excluded.enqueued_at_utc;
 UPDATE message_duplicate_filter_state SET status='stale' WHERE channel_id=OLD.channel_id;
END;
"""


def connect(database):
    c = sqlite3.connect(database, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def enabled(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='duplicate_filter_runtime'").fetchone())


def validate_policy(state):
    policy = json.loads(state['policy_json'])
    if text_hash(canonical(policy)) != state['policy_hash']:
        raise ValueError('Stored policy hash mismatch')
    parameters = load_duplicate_settings()
    expected = {'name':'rapidfuzz80-2h-current-v1',**parameters,
                'engine_version':engine.VERSION,'guards':'refined','plural_normalization':True,
                'scorer':'rapidfuzz.token_set_ratio','partition':'channel_id','anchors':'retained_only',
                'digest_filter':'not_applied','rapidfuzz_version':engine.rapidfuzz_module()[0].__version__}
    if any(policy.get(k) != v for k,v in expected.items()):
        raise ValueError('Unaccepted filtering policy')
    for name in ('overlap_dedup_v13.py','noun_plurals_v1.py','dedup_plural_lexicon_v1.json'):
        if hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()!=policy['source_sha256'][name]:
            raise ValueError('Filtering engine/resource changed; explicit policy migration required')
    return parameters


def processor_hash():
    # Include the settings loader, without pinning editable file bytes. Its
    # semantic values are checked against the immutable SQL policy each batch.
    return text_hash(hashlib.sha256(Path(__file__).read_bytes()).hexdigest() +
                     hashlib.sha256(Path(__file__).with_name('filter_duplicate_settings.py').read_bytes()).hexdigest())


def adopt_settings(database):
    """Audited same-policy metadata handoff; never rewrite flags or checkpoints."""
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE')
        if not enabled(c):
            raise ValueError('Incremental baseline required')
        if c.execute("SELECT 1 FROM duplicate_filter_downloads WHERE status='active' LIMIT 1").fetchone():
            raise ValueError('Wait for the active download to finish before settings handoff')
        history=[]
        for state in c.execute('SELECT * FROM message_duplicate_filter_state').fetchall():
            validate_policy(state)
            r=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(state['channel_id'],)).fetchone()
            old=(r['processor_version'],r['processor_sha256'])
            new=(VERSION,processor_hash())
            if old!=new and old!=('duplicate-filter-incremental-v1',
                                  '23547d8e3fff922b4dea09abad3a4bc443c987f7ef09ce6c27b3842b3a2604bb'):
                raise ValueError('Unknown processor identity; refusing automatic adoption')
            c.execute('UPDATE duplicate_filter_runtime SET processor_version=?,processor_sha256=? WHERE channel_id=?',
                      (*new,state['channel_id']))
            history.append({'channel_id':state['channel_id'],'previous':old,'current':new})
        return {'status':'settings_adopted','settings':load_duplicate_settings(),'handoffs':history}


def migrate(database):
    """One-time upgrade; preserves all completed historical decisions and policy."""
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE')
        if enabled(c):
            return {'status':'already_enabled'}
        states = c.execute('SELECT * FROM message_duplicate_filter_state').fetchall()
        for s in states:
            validate_policy(s)
            if s['status']!='current':
                raise ValueError('Baseline stale; reconcile before incremental migration')
            missing=c.execute('SELECT 1 FROM messages m LEFT JOIN message_duplicates_current d '
                              'USING(channel_id,message_id) WHERE m.channel_id=? AND '
                              '(d.message_id IS NULL OR d.input_datetime!=m.message_datetime) LIMIT 1',
                              (s['channel_id'],)).fetchone()
            if missing:
                raise ValueError('Baseline has unprocessed messages')
        if not states:
            raise ValueError('A verified full baseline is required')
        execute_statements(c,SQL)
        for s in states:
            last=c.execute('SELECT input_datetime,message_id FROM message_duplicates_current '
                           'WHERE channel_id=? ORDER BY input_datetime DESC,message_id DESC LIMIT 1',
                           (s['channel_id'],)).fetchone()
            c.execute('INSERT INTO duplicate_filter_runtime VALUES(?,?,?,?,?,0,NULL,NULL,?,?)',
                      (s['channel_id'],last[0],last[1],s['input_digest'],s['input_digest'],VERSION,
                       processor_hash()))
        return {'status':'enabled','channels':[s['channel_id'] for s in states]}


def download_fence(database,channel,start,end,status):
    with connect(database) as c:
        if not enabled(c):
            return
        if status=='finished':
            c.execute('DELETE FROM duplicate_filter_downloads WHERE channel_id=? AND range_start=? '
                      'AND range_end=?',(channel,start,end))
        else:
            c.execute('INSERT INTO duplicate_filter_downloads VALUES(?,?,?,?) '
                      'ON CONFLICT(channel_id,range_start,range_end) DO UPDATE SET status=excluded.status',
                      (channel,start,end,status))


def release_covered_fences(database,channel,missing_ranges):
    with connect(database) as c:
        if not enabled(c):
            return
        fences=c.execute('SELECT * FROM duplicate_filter_downloads WHERE channel_id=?',(channel,)).fetchall()
    for r in fences:
        if not missing_ranges(channel,datetime.fromisoformat(r['range_start'].replace('Z','+00:00')),
                              datetime.fromisoformat(r['range_end'].replace('Z','+00:00'))):
            download_fence(database,channel,r['range_start'],r['range_end'],'finished')


def process_batch(database,channel,limit=500):
    start=time.perf_counter()
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE')  # Single writer; queue/flags/checkpoint commit together.
        if not enabled(c):
            return {'status':'not_enabled','processed':0}
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(channel,)).fetchone()
        runtime=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(channel,)).fetchone()
        if not state or not runtime or state['status']!='current':
            return {'status':'reconciliation_required','processed':0}
        if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=? LIMIT 1',(channel,)).fetchone():
            return {'status':'download_incomplete','processed':0}
        if c.execute("SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? AND kind='reconcile' LIMIT 1",(channel,)).fetchone():
            return {'status':'reconciliation_required','processed':0}
        pending=c.execute('SELECT m.message_id,m.message_datetime,m.message FROM duplicate_filter_pending p '
                          'JOIN messages m USING(channel_id,message_id) WHERE p.channel_id=? '
                          "AND p.kind='append' ORDER BY m.message_datetime,m.message_id LIMIT ?",(channel,limit)).fetchall()
        if not pending:
            return {'status':'idle','processed':0}
        if (runtime['processor_version']!=VERSION or
                runtime['processor_sha256']!=processor_hash()):
            raise ValueError('Incremental processor changed; audited migration required')
        parameters = validate_policy(state)
        watermark=(runtime['watermark_datetime'],runtime['watermark_message_id'])
        if any((r['message_datetime'],r['message_id'])<=watermark for r in pending):
            raise ValueError('Out-of-order append; reconciliation required')
        floor=(datetime.fromisoformat(pending[0]['message_datetime'].replace('Z','+00:00'))-
               timedelta(minutes=parameters['window_minutes'])).isoformat().replace('+00:00','Z')
        # Lexical SQL bounds require canonical UTC timestamps, as stored by raw ingestion.
        anchors=c.execute('SELECT d.message_id,m.message_datetime,m.message,d.input_hash '
                          'FROM message_duplicates_current d JOIN messages m USING(channel_id,message_id) '
                          "WHERE d.channel_id=? AND d.decision='keep' AND d.input_datetime>=? "
                          'AND d.input_datetime<=? ORDER BY d.input_datetime,d.message_id',
                          (channel,floor,runtime['watermark_datetime'])).fetchall()
        if any(text_hash(r['message'])!=r['input_hash'] for r in anchors):
            raise ValueError('Stale retained anchor')
        def row(r):
            return {'source_id':f"{channel}:{r['message_id']}",'publication_time':r['message_datetime'],'text':r['message']}
        new_ids={r['message_id'] for r in pending}
        kept,skipped,_=engine.filter_sources([row(r) for r in anchors]+[row(r) for r in pending],
                                            **parameters,policy='refined',scorer='rapidfuzz')
        if any(int(r['source_id'].rsplit(':',1)[1]) not in new_ids for r in skipped):
            raise ValueError('Existing retained anchors changed unexpectedly')
        now=utc_now();result=[]
        for rows,decision in ((kept,'keep'),(skipped,'skip')):
            for r in rows:
                mid=int(r['source_id'].rsplit(':',1)[1])
                if mid not in new_ids:
                    continue
                anchor=r.get('duplicate_of')
                result.append((channel,mid,text_hash(r['text']),r['publication_time'],decision,
                               'fuzzy_duplicate' if anchor else 'no_earlier_fuzzy_duplicate',
                               int(anchor.rsplit(':',1)[1]) if anchor else None,r.get('similarity'),
                               r.get('gap_seconds'),state['policy_hash'],state['build_id'],now))
        c.executemany('INSERT INTO message_duplicates_current VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',result)
        c.executemany('DELETE FROM duplicate_filter_pending WHERE channel_id=? AND message_id=?',
                      [(channel,r['message_id']) for r in pending])
        nskip=sum(r[4]=='skip' for r in result);last=pending[-1]
        c.execute('UPDATE message_duplicate_filter_state SET message_count=message_count+?, '
                  'kept_count=kept_count+?,skipped_count=skipped_count+?,max_datetime=?,computed_at_utc=? '
                  'WHERE channel_id=?',(len(result),len(result)-nskip,nskip,last['message_datetime'],now,channel))
        chain=text_hash(runtime['chain_digest']+canonical(sorted(result)))
        c.execute('UPDATE duplicate_filter_runtime SET watermark_datetime=?,watermark_message_id=?, '
                  'chain_digest=?,batch_count=batch_count+1,last_processed_at_utc=?,last_error=NULL WHERE channel_id=?',
                  (last['message_datetime'],last['message_id'],chain,now,channel))
        return {'status':'processed','processed':len(result),'skipped':nskip,
                'elapsed_seconds':round(time.perf_counter()-start,6)}


def drain(database,channel,max_batches=32):
    total=0
    try:
        for _ in range(max_batches):
            result=process_batch(database,channel)
            total+=result['processed']
            if result['status']!='processed':
                break
        return {**result,'processed_total':total}
    except Exception as exc:
        with connect(database) as c:
            if enabled(c):
                c.execute('UPDATE duplicate_filter_runtime SET last_error=? WHERE channel_id=?',
                          (f'{type(exc).__name__}: {exc}',channel))
        return {'status':'processing_error','processed_total':total,'error':f'{type(exc).__name__}: {exc}'}


def audit(database,repair_missing=False):
    """Explicit reconciliation scan; never runs on the every-minute hot path."""
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE' if repair_missing else 'BEGIN')
        if not enabled(c):
            return {'status':'not_enabled'}
        missing=[];changed=[]
        for r in c.execute('SELECT m.channel_id,m.message_id,m.message,m.message_datetime,d.input_hash,d.input_datetime '
                           'FROM messages m LEFT JOIN message_duplicates_current d USING(channel_id,message_id)'):
            if r['input_hash'] is None:
                missing.append((r['channel_id'],r['message_id']))
            elif text_hash(r['message'])!=r['input_hash'] or r['message_datetime']!=r['input_datetime']:
                changed.append((r['channel_id'],r['message_id']))
        orphans=[(r[0],r[1]) for r in c.execute('SELECT d.channel_id,d.message_id FROM message_duplicates_current d '
                                              'LEFT JOIN messages m USING(channel_id,message_id) WHERE m.message_id IS NULL')]
        if repair_missing:
            for channel,mid in missing:
                r=c.execute('SELECT message_datetime FROM messages WHERE channel_id=? AND message_id=?',(channel,mid)).fetchone()
                w=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(channel,)).fetchone()
                kind='append' if w and (r[0],mid)>(w['watermark_datetime'],w['watermark_message_id']) else 'reconcile'
                c.execute('INSERT OR IGNORE INTO duplicate_filter_pending VALUES(?,?,?,?,?)',(channel,mid,kind,'audit_missing',utc_now()))
            for channel,mid in changed+orphans:
                c.execute("INSERT INTO duplicate_filter_pending VALUES(?,?,'reconcile','audit_changed',?) "
                          "ON CONFLICT(channel_id,message_id) DO UPDATE SET kind='reconcile',reason='audit_changed'",(channel,mid,utc_now()))
            c.execute("UPDATE message_duplicate_filter_state SET status='stale' WHERE channel_id IN "
                      "(SELECT channel_id FROM duplicate_filter_pending WHERE kind='reconcile')")
        return {'status':'audited','missing_flags':len(missing),'changed_inputs':len(changed),'orphan_flags':len(orphans),
                'queue':[dict(r) for r in c.execute('SELECT channel_id,kind,count(*) AS count FROM duplicate_filter_pending GROUP BY channel_id,kind')]}


def require_ready(c,channel,start=None,end=None):
    """Call inside the consumer's read transaction before freezing job inputs."""
    state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(channel,)).fetchone()
    if not state or state['status']!='current':
        raise ValueError('Duplicate filtering absent/stale; reconciliation required')
    validate_policy(state)
    if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=? LIMIT 1',(channel,)).fetchone():
        raise ValueError('Download incomplete; filtering is pending')
    where='m.channel_id=?';args=[channel]
    if start is not None:where+=' AND m.message_datetime>=?';args.append(start)
    if end is not None:where+=' AND m.message_datetime<=?';args.append(end)
    missing=c.execute('SELECT 1 FROM messages m LEFT JOIN message_duplicates_current d '
                      'USING(channel_id,message_id) WHERE '+where+' AND (d.message_id IS NULL '
                      'OR d.input_datetime!=m.message_datetime OR d.policy_hash!=? OR d.build_id!=?) LIMIT 1',
                      args+[state['policy_hash'],state['build_id']]).fetchone()
    if missing:
        raise ValueError('Unprocessed raw messages; filtering is pending')
    return {'policy_hash':state['policy_hash'],'build_id':state['build_id']}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('command',choices=['migrate','drain','audit','adopt-settings'])
    p.add_argument('--database',required=True,type=Path)
    p.add_argument('--channel-id',type=int)
    p.add_argument('--repair-missing',action='store_true')
    a=p.parse_args()
    if not a.database.is_file():
        p.error('Existing database required')
    if a.command=='migrate': result=migrate(a.database)
    elif a.command=='adopt-settings':result=adopt_settings(a.database)
    elif a.command=='audit':result=audit(a.database,a.repair_missing)
    else:
        if a.channel_id is None:p.error('--channel-id required for drain')
        result=drain(a.database,a.channel_id)
    print(json.dumps(result,indent=2))


if __name__=='__main__':
    main()
