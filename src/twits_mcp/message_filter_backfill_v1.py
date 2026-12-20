"""Explicit backfill reconciliation using the unchanged accepted filter engine.

Parent runtime and policy fingerprints remain message_filter_pipeline_v1.
This finite driver permits stale backfill state and restores readiness only
after installing a fully recomputed, prefix-verified candidate.
"""
import argparse
from datetime import datetime,timedelta
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import time

from . import overlap_dedup_v13 as engine
from . import marketfeed_digest_v2 as digest
from .duplicate_filter_store import canonical,text_hash,utc_now,rows_digest,execute_statements
from .duplicate_filter_incremental_v1 import connect,validate_policy as legacy_policy
from .filter_duplicate_settings import load_duplicate_settings
from .filter_digest_settings_v2 import load_rules

VERSION='message-filter-pipeline-v2-structure'
FIELDS=('channel_id,message_id,input_hash,input_datetime,duplicate_decision,duplicate_reason,'
        'duplicate_of_message_id,similarity,gap_seconds,policy_hash,build_id,computed_at_utc,'
        'digest_decision,digest_reason,digest_rule_version,digest_details')
SQL="""
CREATE TABLE message_filters_current (
 channel_id INTEGER NOT NULL,message_id INTEGER NOT NULL,input_hash TEXT NOT NULL,
 input_datetime TEXT NOT NULL,
 duplicate_decision TEXT NOT NULL CHECK(duplicate_decision IN ('keep','skip','not_evaluated_digest')),
 duplicate_reason TEXT NOT NULL,duplicate_of_message_id INTEGER,similarity REAL,gap_seconds REAL,
 policy_hash TEXT NOT NULL,build_id TEXT NOT NULL,computed_at_utc TEXT NOT NULL,
 digest_decision TEXT NOT NULL CHECK(digest_decision IN ('keep','skip','not_applied')),
 digest_reason TEXT NOT NULL,digest_rule_version TEXT NOT NULL,digest_details TEXT NOT NULL,
 skip_processing INTEGER GENERATED ALWAYS AS
 (CASE WHEN digest_decision='skip' OR duplicate_decision='skip' THEN 1 ELSE 0 END) STORED,
 PRIMARY KEY(channel_id,message_id),
 CHECK((duplicate_decision='skip' AND duplicate_reason='fuzzy_duplicate'
 AND duplicate_of_message_id IS NOT NULL AND duplicate_of_message_id!=message_id
 AND similarity>=0.8 AND similarity<=1 AND gap_seconds>=0 AND gap_seconds<=7200)
 OR (duplicate_decision='keep' AND duplicate_reason='no_earlier_fuzzy_duplicate'
 AND duplicate_of_message_id IS NULL AND similarity IS NULL AND gap_seconds IS NULL)
 OR (duplicate_decision='not_evaluated_digest' AND duplicate_reason='not_evaluated_digest'
 AND duplicate_of_message_id IS NULL AND similarity IS NULL AND gap_seconds IS NULL)),
 CHECK((digest_decision='skip')=(duplicate_decision='not_evaluated_digest')),
 CHECK((channel_id=-1001263412188 AND digest_decision IN ('keep','skip'))
 OR (channel_id!=-1001263412188 AND digest_decision='not_applied'))
);
CREATE INDEX message_filters_anchor ON message_filters_current
 (channel_id,skip_processing,input_datetime,message_id);
"""
VIEWS="""
CREATE VIEW message_filters_ready AS SELECT f.* FROM message_filters_current f
 JOIN message_duplicate_filter_state s USING(channel_id)
 WHERE s.status='current' AND s.policy_hash=f.policy_hash AND s.build_id=f.build_id;
CREATE VIEW message_duplicates_current AS SELECT
 channel_id,message_id,input_hash,input_datetime,duplicate_decision AS decision,
 duplicate_reason AS reason,duplicate_of_message_id,similarity,gap_seconds,
 policy_hash,build_id,computed_at_utc FROM message_filters_current
 WHERE digest_decision!='skip';
CREATE VIEW message_duplicates_ready AS SELECT d.* FROM message_duplicates_current d
 JOIN message_duplicate_filter_state s USING(channel_id)
 WHERE s.status='current' AND s.policy_hash=d.policy_hash AND s.build_id=d.build_id;
"""


def enabled(c):
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='message_filters_current'").fetchone())


def fingerprints():
    return {n:hashlib.sha256(Path(__file__).with_name(n).read_bytes()).hexdigest() for n in (
        'message_filter_pipeline_v1.py','marketfeed_digest_v1.py','marketfeed_digest_v2.py','digest_reviews_v1.json','digest_reviews_v2_additions.json',
        'filter_duplicate_settings.py','filter_digest_settings.py','filter_digest_settings_v2.py','duplicate_filter_store.py','duplicate_filter_incremental_v1.py',
        'overlap_dedup_v13.py','noun_plurals_v1.py','dedup_plural_lexicon_v1.json')}


def processor_hash():
    return text_hash(canonical(fingerprints()))


def validate_policy(state,digest_rules=None):
    if state['channel_id']!=digest.CHANNEL:
        return legacy_policy(state)
    p=json.loads(state['policy_json']);params=load_duplicate_settings();rules=digest_rules or load_rules()
    if text_hash(canonical(p))!=state['policy_hash']:
        raise ValueError('Combined policy hash mismatch')
    expected={'name':'marketfeed-digest-duplicate-v2-structure','digest_filter':digest.VERSION,
              'threshold':params['threshold'],'window_minutes':params['window_minutes'],
              'scorer':'rapidfuzz.token_set_ratio','engine_version':engine.VERSION,'guards':'refined',
              'plural_normalization':True,'partition':'channel_id','anchors':'retained_digest_eligible_only',
              'rapidfuzz_version':engine.rapidfuzz_module()[0].__version__}
    if (any(p.get(k)!=v for k,v in expected.items()) or p['source_sha256']!=fingerprints()
        or p.get('digest_settings_sha256')!=rules.sha256 or p.get('digest_settings')!=rules.document):
        raise ValueError('Combined settings/code changed; audited migration required')
    return params


def source_rows(c,channel,through=None):
    sql='SELECT message_id,message_datetime,message FROM messages WHERE channel_id=?'
    args=[channel]
    if through:sql+=' AND (message_datetime,message_id)<=(?,?)';args.extend(through)
    return c.execute(sql+' ORDER BY message_datetime,message_id',args)


def make_results(rows,channel,policy_hash,build_id,computed,anchors=(),digest_rules=None):
    rules=(digest_rules or load_rules()) if channel==digest.CHANNEL else None
    decisions={r['source_id']:digest.classify(r['text'],channel,rules) for r in rows}
    eligible=[r for r in rows if decisions[r['source_id']]['decision']!='skip']
    kept,skipped,review=engine.filter_sources(list(anchors)+eligible,**load_duplicate_settings(),policy='refined',scorer='rapidfuzz')
    del review
    own={r['source_id'] for r in rows}
    if any(r['source_id'] not in own for r in skipped):raise ValueError('Retained context changed')
    matched={r['source_id']:r for r in skipped}
    result=[]
    for r in rows:
        d=decisions[r['source_id']];m=matched.get(r['source_id']);excluded=d['decision']=='skip'
        decision='not_evaluated_digest' if excluded else 'skip' if m else 'keep'
        reason='not_evaluated_digest' if excluded else 'fuzzy_duplicate' if m else 'no_earlier_fuzzy_duplicate'
        result.append((channel,int(r['source_id'].rsplit(':',1)[1]),text_hash(r['text']),r['publication_time'],
                       decision,reason,int(m['duplicate_of'].rsplit(':',1)[1]) if m else None,
                       m['similarity'] if m else None,m['gap_seconds'] if m else None,
                       policy_hash,build_id,computed,d['decision'],d['reason'],d['version'],
                       '' if d['reason']=='no_compilation_evidence' else d['details']))
    return result


def insert_results(c,results):
    c.executemany(f'INSERT INTO message_filters_current ({FIELDS}) VALUES ({",".join("?" for _ in range(16))})',results)


def verify(c):
    bad=c.execute("""SELECT COUNT(*) FROM message_filters_current d LEFT JOIN message_filters_current a
      ON a.channel_id=d.channel_id AND a.message_id=d.duplicate_of_message_id
      WHERE d.duplicate_decision='skip' AND (a.message_id IS NULL OR a.skip_processing!=0
      OR a.policy_hash!=d.policy_hash OR a.build_id!=d.build_id)""").fetchone()[0]
    if bad:raise ValueError(f'Invalid eligible anchor references: {bad}')


def prepare(database,output):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    start=time.perf_counter()
    with connect(database) as src:
        src.execute('BEGIN')
        combined=enabled(src)
        if src.execute('SELECT 1 FROM duplicate_filter_downloads LIMIT 1').fetchone():raise ValueError('Download incomplete; finish it before migration')
        state=src.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(digest.CHANNEL,)).fetchone()
        if not state or state['status'] not in ('current','stale'):raise ValueError('Accepted MarketFeed baseline required')
        if combined:
            previous=json.loads(state['policy_json'])
            if (text_hash(canonical(previous))!=state['policy_hash'] or
                previous['name'] not in ('marketfeed-digest-duplicate-v1','marketfeed-digest-duplicate-v2-structure')):
                raise ValueError('Unknown or corrupt parent policy')
        else:legacy_policy(state)
        raw=[tuple(r) for r in source_rows(src,digest.CHANNEL)]
        parent_policy=state['policy_hash'];p=json.loads(state['policy_json'])
    params=load_duplicate_settings()
    if params!={'threshold':.8,'window_minutes':120}:raise ValueError('This migration requires accepted80%/120minute settings')
    rules=load_rules()
    p.pop('configuration_profile',None)
    p.update(name='marketfeed-digest-duplicate-v2-structure',digest_filter=digest.VERSION,
             anchors='retained_digest_eligible_only',source_sha256=fingerprints(),
             digest_settings=rules.document,digest_settings_sha256=rules.sha256)
    ph=text_hash(canonical(p))
    if ph!=parent_policy:raise ValueError('Backfill reconciliation cannot change accepted filter policy')
    rows=[{'source_id':f'{digest.CHANNEL}:{mid}','publication_time':at,'text':text}for mid,at,text in raw]
    (output/'config').mkdir();shutil.copyfile(Path(__file__).resolve().parents[2]/'config/filter_duplicate.json',output/'config/filter_duplicate.json')
    (output/'config/filter_digest.json').write_text(json.dumps(rules.document,indent=2)+'\n',encoding='utf8')
    rt=output/'runtime/twits_mcp';rt.mkdir(parents=True)
    for name,expected in p['source_sha256'].items():
        shutil.copyfile(Path(__file__).with_name(name),rt/name)
        if hashlib.sha256((rt/name).read_bytes()).hexdigest()!=expected:raise ValueError('Runtime changed during freeze')
    (rt/'__init__.py').write_text('',encoding='utf8')
    shutil.copyfile(Path(__file__).with_name('WORDNET_LICENSE'),rt/'WORDNET_LICENSE')
    (output/'settings_policy.json').write_text(json.dumps(p,indent=2)+'\n',encoding='utf8')
    with (output/'input_marketfeed.jsonl').open('w',encoding='utf8') as f:
        for r in rows:f.write(canonical(r)+'\n')
    print(canonical({'status':'digest_and_duplicate_processing','messages':len(rows)}),flush=True)
    results=make_results(rows,digest.CHANNEL,ph,output.name,utc_now(),digest_rules=rules)
    with connect(output/'candidate.sqlite3') as target:
        target.executescript(SQL);insert_results(target,results);verify(target)
        counts=dict(target.execute('SELECT duplicate_decision,count(*) FROM message_filters_current GROUP BY duplicate_decision').fetchall())
    proposal={'version':VERSION,'parent_policy_hash':parent_policy,'policy':p,'policy_hash':ph,
              'build_id':output.name,'input_digest':rows_digest(raw),'last':[raw[-1][1],raw[-1][0]],
              'min_datetime':raw[0][1],'messages':len(raw),'counts':counts,
              'elapsed_seconds':round(time.perf_counter()-start,3),'computed_at_utc':utc_now()}
    (output/'proposal.json').write_text(json.dumps(proposal,indent=2)+'\n',encoding='utf8')
    print(canonical(proposal),flush=True)
    return proposal


def archive(c,output):
    path=output/'previous_filters.sqlite3'
    if path.exists():raise FileExistsError(path)
    with sqlite3.connect(path) as dst:
        result_table='message_filters_current' if enabled(c) else 'message_duplicates_current'
        for name in (result_table,'message_duplicate_filter_state','duplicate_filter_runtime',
                     'duplicate_filter_pending','duplicate_filter_downloads'):
            ddl=c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone()[0]
            dst.execute(ddl)
            columns=[r[1]for r in c.execute(f'PRAGMA table_xinfo({name})') if r[6]==0]
            cursor=c.execute(f'SELECT {",".join(columns)} FROM {name}')
            dst.executemany(f'INSERT INTO {name} ({",".join(columns)}) VALUES({",".join("?" for _ in columns)})',cursor)


def install(database,output):
    output=Path(output).resolve();p=json.loads((output/'proposal.json').read_text())
    if p['policy']['source_sha256']!=fingerprints():raise ValueError('Staged runtime changed')
    if any(p['policy'][k]!=v for k,v in load_duplicate_settings().items()):raise ValueError('Staged settings changed')
    if p['policy'].get('digest_settings_sha256')!=load_rules().sha256:raise ValueError('Staged digest settings changed')
    with connect(database) as c:
        c.execute('ATTACH DATABASE ? AS candidate',(str(output/'candidate.sqlite3'),));c.execute('BEGIN IMMEDIATE')
        combined=enabled(c)
        if c.execute('SELECT 1 FROM duplicate_filter_downloads LIMIT 1').fetchone():raise ValueError('Download incomplete; retry installation after completion')
        s=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(digest.CHANNEL,)).fetchone()
        if s['status'] not in ('current','stale') or s['policy_hash']!=p['parent_policy_hash']:raise ValueError('Parent policy/state changed')
        if p['policy_hash']!=p['parent_policy_hash']:raise ValueError('Backfill cannot change accepted policy')
        if rows_digest(source_rows(c,digest.CHANNEL,p['last']))!=p['input_digest']:raise ValueError('Historical raw snapshot changed')
        archive(c,output)
        if combined:
            c.execute('DROP VIEW message_filters_ready');c.execute('DROP VIEW message_duplicates_ready')
            c.execute('DROP VIEW message_duplicates_current')
            c.execute('ALTER TABLE message_filters_current RENAME TO message_filters_previous')
            c.execute('DROP INDEX message_filters_anchor')
        execute_statements(c,SQL)
        # Copy all other channels at activation, preserving their exact flags/policy.
        if combined:
            c.execute(f'INSERT INTO message_filters_current ({FIELDS}) SELECT {FIELDS} FROM message_filters_previous WHERE channel_id!=?',(digest.CHANNEL,))
        else:c.execute(f'INSERT INTO message_filters_current ({FIELDS}) SELECT channel_id,message_id,input_hash,input_datetime,'
                  "decision,reason,duplicate_of_message_id,similarity,gap_seconds,policy_hash,build_id,computed_at_utc,"
                  "'not_applied','channel_not_enabled','not_applied','' "
                  'FROM message_duplicates_current WHERE channel_id!=?',(digest.CHANNEL,))
        c.execute(f'INSERT INTO message_filters_current ({FIELDS}) SELECT {FIELDS} FROM candidate.message_filters_current')
        verify(c)
        if combined:c.execute('DROP TABLE message_filters_previous')
        else:
            c.execute('DROP VIEW message_duplicates_ready');c.execute('DROP TABLE message_duplicates_current')
        execute_statements(c,VIEWS)
        kept=p['counts'].get('keep',0);n=p['messages']
        c.execute('UPDATE message_duplicate_filter_state SET status=?,policy_hash=?,policy_json=?,build_id=?,input_digest=?, '
                  'message_count=?,kept_count=?,skipped_count=?,min_datetime=?,max_datetime=?,computed_at_utc=?,artifact_path=? WHERE channel_id=?',
                  ('current',p['policy_hash'],canonical(p['policy']),p['build_id'],p['input_digest'],n,kept,n-kept,
                   p['min_datetime'],p['last'][0],p['computed_at_utc'],str(output),digest.CHANNEL))
        old=c.execute('SELECT chain_digest FROM duplicate_filter_runtime WHERE channel_id=?',(digest.CHANNEL,)).fetchone()[0]
        c.execute('UPDATE duplicate_filter_runtime SET watermark_datetime=?,watermark_message_id=?,baseline_input_digest=?, '
                  'chain_digest=?,last_processed_at_utc=? WHERE channel_id=?',
                  (*p['last'],p['input_digest'],text_hash(old+p['input_digest']+p['policy_hash']),p['computed_at_utc'],digest.CHANNEL))
        c.execute('UPDATE duplicate_filter_runtime SET processor_version=?,processor_sha256=?,last_error=NULL WHERE channel_id=?',(VERSION,processor_hash(),digest.CHANNEL))
        c.execute('DELETE FROM duplicate_filter_pending WHERE channel_id=? AND message_id IN '
                  '(SELECT message_id FROM message_filters_current WHERE channel_id=?)',(digest.CHANNEL,digest.CHANNEL))
        # Appends arriving during staging stay queued for the new policy; no live delivery is replayed.
        c.execute("INSERT INTO duplicate_filter_pending SELECT channel_id,message_id,'append','policy_migration_tail',? "
                  'FROM messages WHERE channel_id=? AND (message_datetime,message_id)>(?,?) '
                  'ON CONFLICT(channel_id,message_id) DO NOTHING',(utc_now(),digest.CHANNEL,*p['last']))
    return {'status':'installed','build_id':p['build_id'],'counts':p['counts']}


def process_batch(database,channel,limit=500):
    start=time.perf_counter()
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE')
        s=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(channel,)).fetchone()
        rt=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(channel,)).fetchone()
        if not s or not rt or s['status']!='current':return {'status':'reconciliation_required','processed':0}
        if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=? LIMIT 1',(channel,)).fetchone():return {'status':'download_incomplete','processed':0}
        if c.execute("SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? AND kind='reconcile' LIMIT 1",(channel,)).fetchone():return {'status':'reconciliation_required','processed':0}
        pending=c.execute('SELECT m.* FROM duplicate_filter_pending p JOIN messages m USING(channel_id,message_id) '
                          "WHERE p.channel_id=? AND p.kind='append' ORDER BY m.message_datetime,m.message_id LIMIT ?",(channel,limit)).fetchall()
        if not pending:return {'status':'idle','processed':0}
        if (rt['processor_version'],rt['processor_sha256'])!=(VERSION,processor_hash()):raise ValueError('Combined runtime changed')
        rules=load_rules() if channel==digest.CHANNEL else None
        params=validate_policy(s,rules)
        if any((r['message_datetime'],r['message_id'])<=(rt['watermark_datetime'],rt['watermark_message_id']) for r in pending):raise ValueError('Out of order append')
        floor=(datetime.fromisoformat(pending[0]['message_datetime'].replace('Z','+00:00'))-timedelta(minutes=params['window_minutes'])).isoformat().replace('+00:00','Z')
        anchors=c.execute('SELECT d.*,m.message FROM message_filters_current d JOIN messages m USING(channel_id,message_id) '
                          'WHERE d.channel_id=? AND d.skip_processing=0 AND d.input_datetime>=? AND d.input_datetime<=?',
                          (channel,floor,rt['watermark_datetime'])).fetchall()
        if any(text_hash(r['message'])!=r['input_hash'] for r in anchors):raise ValueError('Stale eligible anchor')
        context=[{'source_id':f"{channel}:{r['message_id']}",'text':r['message'],'publication_time':r['input_datetime']}for r in anchors]
        rows=[{'source_id':f"{channel}:{r['message_id']}",'text':r['message'],'publication_time':r['message_datetime']}for r in pending]
        now=utc_now();results=make_results(rows,channel,s['policy_hash'],s['build_id'],now,context,rules);insert_results(c,results)
        c.executemany('DELETE FROM duplicate_filter_pending WHERE channel_id=? AND message_id=?',[(channel,r['message_id'])for r in pending])
        n=len(results);nskip=sum(r[4]!='keep' for r in results);last=pending[-1]
        c.execute('UPDATE message_duplicate_filter_state SET message_count=message_count+?,kept_count=kept_count+?, '
                  'skipped_count=skipped_count+?,max_datetime=?,computed_at_utc=? WHERE channel_id=?',
                  (n,n-nskip,nskip,last['message_datetime'],now,channel))
        c.execute('UPDATE duplicate_filter_runtime SET watermark_datetime=?,watermark_message_id=?,chain_digest=?, '
                  'batch_count=batch_count+1,last_processed_at_utc=?,last_error=NULL WHERE channel_id=?',
                  (last['message_datetime'],last['message_id'],text_hash(rt['chain_digest']+canonical(results)),now,channel))
        return {'status':'processed','processed':n,'skipped':nskip,'elapsed_seconds':round(time.perf_counter()-start,6)}


def drain(database,channel,max_batches=32):
    total=0
    try:
        for _ in range(max_batches):
            r=process_batch(database,channel);total+=r['processed']
            if r['status']!='processed':break
        return {**r,'processed_total':total}
    except Exception as exc:
        with connect(database) as c:c.execute('UPDATE duplicate_filter_runtime SET last_error=? WHERE channel_id=?',(str(exc),channel))
        return {'status':'processing_error','processed_total':total,'error':str(exc)}


def require_ready(c,channel,start=None,end=None):
    s=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(channel,)).fetchone()
    if not s or s['status']!='current':raise ValueError('Filtering absent/stale')
    validate_policy(s)
    if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=? LIMIT 1',(channel,)).fetchone():raise ValueError('Download incomplete')
    where='m.channel_id=?';args=[channel]
    if start:where+=' AND m.message_datetime>=?';args.append(start)
    if end:where+=' AND m.message_datetime<=?';args.append(end)
    if c.execute('SELECT 1 FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id) WHERE '+where+
                 ' AND (f.message_id IS NULL OR f.input_datetime!=m.message_datetime OR f.policy_hash!=? OR f.build_id!=?) LIMIT 1',
                 args+[s['policy_hash'],s['build_id']]).fetchone():raise ValueError('Filtering pending')
    return {'policy_hash':s['policy_hash'],'build_id':s['build_id']}


def audit(database):
    with connect(database) as c:
        c.execute('BEGIN');verify(c);missing=changed=orphan=0
        for r in c.execute('SELECT m.message,m.message_datetime,f.input_hash,f.input_datetime FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id)'):
            if r['input_hash'] is None:missing+=1
            elif r['input_hash']!=text_hash(r['message']) or r['input_datetime']!=r['message_datetime']:changed+=1
        orphan=c.execute('SELECT count(*) FROM message_filters_current f LEFT JOIN messages m USING(channel_id,message_id) WHERE m.message_id IS NULL').fetchone()[0]
        return {'missing':missing,'changed':changed,'orphan':orphan,'counts':[dict(r)for r in c.execute(
            'SELECT channel_id,digest_decision,duplicate_decision,skip_processing,count(*) n FROM message_filters_current GROUP BY channel_id,digest_decision,duplicate_decision,skip_processing')]}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['prepare','install','drain','audit'])
    p.add_argument('--database',type=Path,required=True);p.add_argument('--output',type=Path);p.add_argument('--channel-id',type=int)
    a=p.parse_args()
    if not a.database.is_file():p.error('Existing database required')
    if a.command in ('prepare','install'):
        if a.output is None:p.error('--output required')
        r=prepare(a.database,a.output) if a.command=='prepare' else install(a.database,a.output)
    elif a.command=='drain':
        if a.channel_id is None:p.error('--channel-id required')
        r=drain(a.database,a.channel_id)
    else:r=audit(a.database)
    print(json.dumps(r,indent=2))


if __name__=='__main__':main()
