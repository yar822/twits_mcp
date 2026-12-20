"""Source-scoped content-only policy, migration and incremental MarketTwits flags."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import shutil
import sqlite3

from . import markettwits_content_v1 as classifier
from .duplicate_filter_store import canonical, text_hash, utc_now, rows_digest, execute_statements
from .duplicate_filter_incremental_v1 import connect

CHANNEL = -1001203560567
VERSION = 'markettwits-content-pipeline-v1'
POLICY = 'markettwits-content-only-v1'
ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT/'config/filter_markettwits.json'
FIELDS = ('channel_id,message_id,input_hash,input_datetime,duplicate_decision,duplicate_reason,'
          'duplicate_of_message_id,similarity,gap_seconds,policy_hash,build_id,computed_at_utc,'
          'digest_decision,digest_reason,digest_rule_version,digest_details')
SOURCE_FILES = ('markettwits_filter_pipeline_v1.py', 'markettwits_content_v1.py')


def load_settings(path=None):
    raw=Path(path or CONFIG).read_bytes()
    doc=json.loads(raw)
    if set(doc)!={'schema_version','rules'} or type(doc['schema_version']) is not int or doc['schema_version']!=1:
        raise ValueError('Unsupported MarketTwits settings schema')
    r=doc['rules']
    string_keys={'version','promotion_subject','promotion_invitation','broker_invitation',
        'broker_access_invitation','advertising_disclosure','calendar_heading','reminder_heading',
        'time_pattern','dated_earnings_notice','actual_financial_figures','scheduled_speech',
        'speech_subject','digest_heading','routine_fx','entertainment_subject','live_status',
        'technical_commentary','news_context','note'}
    list_keys={'off_topic_tags','joke_patterns','price_market_tags','price_prose_vocabulary','boilerplate'}
    if not isinstance(r,dict) or set(r)!=string_keys|list_keys|{'deduplication_enabled','general_length_cutoff','excluded_tags','minimum_digest_sections'}:
        raise ValueError('Unknown or missing MarketTwits rule settings')
    if r['deduplication_enabled'] is not False or r['general_length_cutoff'] is not None:
        raise ValueError('MarketTwits requires deduplication disabled and no general length cutoff')
    if type(r['minimum_digest_sections']) is not int or r['minimum_digest_sections']<2:
        raise ValueError('Invalid minimum digest sections')
    for k in string_keys:
        if not isinstance(r[k],str) or not r[k]:raise ValueError('Invalid setting: '+k)
    for k in list_keys:
        if not isinstance(r[k],list) or not all(isinstance(s,str) and s for s in r[k]):raise ValueError('Invalid list: '+k)
    if not isinstance(r['excluded_tags'],dict) or not r['excluded_tags'] or not all(isinstance(k,str) and k and isinstance(v,str) and v for k,v in r['excluded_tags'].items()):
        raise ValueError('Invalid excluded tags')
    patterns=string_keys-{'version','note'}
    try:
        for k in patterns:re.compile(r[k],re.I)
        for k in ('joke_patterns','boilerplate'):
            for pattern in r[k]:re.compile(pattern,re.I)
    except re.error as exc:raise ValueError('Invalid MarketTwits regular expression') from exc
    return doc,hashlib.sha256(raw).hexdigest()


def fingerprints():
    return {name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in SOURCE_FILES}


def policy(settings=None):
    doc,sha=settings or load_settings()
    return dict(name=POLICY,schema_version=1,channel_id=CHANNEL,content_filter=classifier.VERSION,
        digest_filter=classifier.VERSION,deduplication_enabled=False,scorer=None,threshold=None,
        window_minutes=None,partition='channel_id',settings=doc,settings_sha256=sha,source_sha256=fingerprints())


def installed(c):
    row=c.execute('SELECT policy_json FROM message_duplicate_filter_state WHERE channel_id=?',(CHANNEL,)).fetchone()
    return bool(row and json.loads(row[0]).get('name')==POLICY)


def validate_policy(state, settings=None):
    p=json.loads(state['policy_json'])
    if state['channel_id']!=CHANNEL or text_hash(canonical(p))!=state['policy_hash'] or p!=policy(settings):
        raise ValueError('MarketTwits policy/settings/code changed; audited migration required')
    return p


def require_ready(c,start=None,end=None):
    state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(CHANNEL,)).fetchone()
    if state is None or state['status']!='current':raise ValueError('MarketTwits filtering absent/stale')
    validate_policy(state)
    for table in ('duplicate_filter_downloads','duplicate_filter_pending'):
        if c.execute(f'SELECT 1 FROM {table} WHERE channel_id=? LIMIT 1',(CHANNEL,)).fetchone():
            raise ValueError('MarketTwits download/filtering pending')
    where='m.channel_id=?';args=[CHANNEL]
    if start:where+=' AND m.message_datetime>=?';args.append(start)
    if end:where+=' AND m.message_datetime<=?';args.append(end)
    bad=c.execute('SELECT 1 FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id) WHERE '+where+
        ' AND (f.message_id IS NULL OR f.input_datetime!=m.message_datetime OR f.policy_hash!=? OR f.build_id!=?) LIMIT 1',
        args+[state['policy_hash'],state['build_id']]).fetchone()
    if bad:raise ValueError('MarketTwits filtering missing/stale')
    return dict(policy_hash=state['policy_hash'],build_id=state['build_id'])


def master_sql():
    # Preserve the frozen MarketFeed producer and its source hashes. Its old
    # CHECKs are retained for all other sources; only MarketTwits gains a branch.
    from .message_filter_pipeline_v1 import SQL
    old="duplicate_decision IN ('keep','skip','not_evaluated_digest')"
    assert SQL.count(old)==1
    sql=SQL.replace(old,"duplicate_decision IN ('keep','skip','not_evaluated_digest','not_applied')")
    old="AND duplicate_of_message_id IS NULL AND similarity IS NULL AND gap_seconds IS NULL)),\n CHECK((digest_decision='skip')=(duplicate_decision='not_evaluated_digest')),\n CHECK((channel_id=-1001263412188 AND digest_decision IN ('keep','skip'))\n OR (channel_id!=-1001263412188 AND digest_decision='not_applied'))"
    new="""AND duplicate_of_message_id IS NULL AND similarity IS NULL AND gap_seconds IS NULL)
 OR (channel_id=-1001203560567 AND duplicate_decision='not_applied'
 AND duplicate_reason='deduplication_disabled' AND duplicate_of_message_id IS NULL
 AND similarity IS NULL AND gap_seconds IS NULL)),
 CHECK((channel_id=-1001203560567 AND duplicate_decision='not_applied' AND digest_decision IN ('keep','skip'))
 OR (duplicate_decision!='not_applied' AND (digest_decision='skip')=(duplicate_decision='not_evaluated_digest')
 AND ((channel_id=-1001263412188 AND digest_decision IN ('keep','skip'))
 OR (channel_id!=-1001263412188 AND digest_decision='not_applied'))))"""
    assert sql.count(old)==1
    return sql.replace(old,new)


def views_sql():
    from .message_filter_pipeline_v1 import VIEWS
    # Disabled duplicate processing must not appear as a duplicate keep/skip in
    # compatibility views. The combined master/ready view still covers all rows.
    return VIEWS.replace("WHERE digest_decision!='skip';","WHERE digest_decision!='skip' AND duplicate_decision IN ('keep','skip');")


def result(row,p,build,computed,rules):
    decision=classifier.classify(row['message'],rules)
    skipped=decision['decision']=='skip'
    details=canonical(dict(all_skip_reasons=decision['all_skip_reasons'],rule_matches=decision['rule_matches'])) if skipped else ''
    return (CHANNEL,row['message_id'],text_hash(row['message']),row['message_datetime'],
        'not_applied','deduplication_disabled',None,None,None,p,build,computed,
        'skip' if skipped else 'keep',decision['skip_reason'] or 'no_content_exclusion',classifier.VERSION,details)


def insert(c,records,replace=False):
    verb='INSERT OR REPLACE' if replace else 'INSERT'
    c.executemany(f'{verb} INTO message_filters_current ({FIELDS}) VALUES ({",".join("?" for _ in range(16))})',records)


def others_identity(c):
    identities={}
    for table in ('message_filters_current','message_duplicate_filter_state','duplicate_filter_runtime','duplicate_filter_pending'):
        h=hashlib.sha256();n=0
        for row in c.execute(f'SELECT * FROM {table} WHERE channel_id!=? ORDER BY channel_id'+(',message_id' if table in ('message_filters_current','duplicate_filter_pending') else ''),(CHANNEL,)):
            h.update((canonical(tuple(row))+'\n').encode());n+=1
        identities[table]=dict(count=n,sha256=h.hexdigest())
    return identities


def prepare(database,output,export):
    output=Path(output).resolve();output.mkdir(parents=True,exist_ok=False)
    export=Path(export).resolve()
    settings=load_settings();p=policy(settings);ph=text_hash(canonical(p));now=utc_now()
    build_id=output.parent.name+'-'+output.name
    with closing(connect(database)) as c:
        c.execute('BEGIN')
        if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=?',(CHANNEL,)).fetchone():raise ValueError('MarketTwits download incomplete')
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(CHANNEL,)).fetchone()
        if state is None:raise ValueError('Existing MarketTwits baseline required')
        prior=json.loads(state['policy_json'])
        if text_hash(canonical(prior))!=state['policy_hash'] or prior.get('name') not in ('rapidfuzz80-2h-current-v1',POLICY):
            raise ValueError('Unknown or corrupt MarketTwits parent policy')
        raw=c.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? ORDER BY message_datetime,message_id',(CHANNEL,)).fetchall()
        parent=dict(state)
    if not raw:raise ValueError('Empty MarketTwits source')
    (output/'runtime').mkdir()
    for name in SOURCE_FILES:shutil.copyfile(Path(__file__).with_name(name),output/'runtime'/name)
    shutil.copyfile(CONFIG,output/'filter_markettwits.json')
    export_hash=hashlib.sha256(export.read_bytes()).hexdigest()
    with closing(sqlite3.connect(export.as_uri()+'?mode=ro',uri=True)) as ex:
        ex.row_factory=sqlite3.Row
        known={r['message_id']:r for r in ex.execute('SELECT * FROM message_filter_results')}
    records=[];export_matches=0
    with (output/'inputs.jsonl').open('w',encoding='utf-8') as f:
        for r in raw:
            f.write(canonical(dict(r))+'\n')
            record=result(r,ph,build_id,now,settings[0]['rules'])
            if r['message_id'] in known:
                e=known[r['message_id']]
                if e['source_text_sha256']!=record[2] or e['publication_time']!=record[3]:raise ValueError('Reviewed export original changed')
                if (e['decision'],e['skip_reason'])!=('skip' if record[12]=='skip' else 'keep',record[13] if record[12]=='skip' else None):
                    raise ValueError('Production classifier differs from reviewed export')
                reasons=json.loads(record[15])['all_skip_reasons'] if record[15] else []
                if json.loads(e['all_skip_reasons'])!=reasons:
                    raise ValueError('Production reasons differ from reviewed export')
                if 'rule_matches' in e.keys():
                    matches=json.loads(record[15])['rule_matches'] if record[15] else []
                    if json.loads(e['rule_matches'])!=matches:raise ValueError('Production rule matches differ from reviewed export')
                export_matches+=1
            records.append(record)
    if export_matches!=len(known):raise ValueError('Reviewed export contains absent original messages')
    with connect(output/'candidate.sqlite3') as c:
        c.executescript(master_sql());insert(c,records)
        counts=dict(c.execute('SELECT skip_processing,count(*) FROM message_filters_current GROUP BY skip_processing'))
    proposal=dict(version=VERSION,policy=p,policy_hash=ph,parent_state=parent,build_id=build_id,
        input_digest=rows_digest(raw),messages=len(raw),first=raw[0]['message_datetime'],last=[raw[-1]['message_datetime'],raw[-1]['message_id']],
        computed_at_utc=now,kept=counts.get(0,0),skipped=counts.get(1,0),export=str(export),export_sha256=export_hash,
        reviewed_export_matches=export_matches,additional_stored_messages=len(raw)-export_matches,
        candidate_sha256=hashlib.sha256((output/'candidate.sqlite3').read_bytes()).hexdigest(),
        schema_sha256=text_hash(master_sql()+views_sql()))
    (output/'proposal.json').write_text(json.dumps(proposal,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    return {k:v for k,v in proposal.items() if k not in ('policy','parent_state')}


def archive(c,output):
    target=output/'previous_markettwits_filters.sqlite3'
    if target.exists():raise FileExistsError(target)
    with sqlite3.connect(target) as dst:
        # Preserve original CHECKs, including generated-column definitions.
        for name in ('message_filters_current','message_duplicate_filter_state','duplicate_filter_runtime','duplicate_filter_pending','duplicate_filter_downloads'):
            ddl=c.execute('SELECT sql FROM sqlite_master WHERE type="table" AND name=?',(name,)).fetchone()[0]
            dst.execute(ddl)
            cols=[r[1] for r in c.execute(f'PRAGMA table_xinfo({name})') if r[6]==0]
            dst.executemany(f'INSERT INTO {name} ({",".join(cols)}) VALUES ({",".join("?" for _ in cols)})',
                c.execute(f'SELECT {",".join(cols)} FROM {name} WHERE channel_id=?',(CHANNEL,)))
        dst.execute('CREATE TABLE prior_schema(name TEXT PRIMARY KEY,sql TEXT)')
        dst.executemany('INSERT INTO prior_schema VALUES (?,?)',c.execute('SELECT name,sql FROM sqlite_master WHERE sql IS NOT NULL'))


def install(database,output):
    output=Path(output).resolve();p=json.loads((output/'proposal.json').read_text(encoding='utf-8'))
    if p['policy']!=policy() or p['schema_sha256']!=text_hash(master_sql()+views_sql()):raise ValueError('Staged code/settings/schema changed')
    if hashlib.sha256((output/'candidate.sqlite3').read_bytes()).hexdigest()!=p['candidate_sha256']:raise ValueError('Staged results changed')
    with connect(database) as c:
        c.execute('ATTACH DATABASE ? AS candidate',(str(output/'candidate.sqlite3'),))
        c.execute('BEGIN IMMEDIATE')
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(CHANNEL,)).fetchone()
        if state and state['build_id']==p['build_id'] and state['policy_hash']==p['policy_hash']:
            return dict(status='already_installed',build_id=p['build_id'])
        if state is None or dict(state)!=p['parent_state']:raise ValueError('Parent state changed; prepare a new audited candidate')
        if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=?',(CHANNEL,)).fetchone():raise ValueError('MarketTwits download incomplete')
        prefix=c.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? AND (message_datetime,message_id)<=(?,?) ORDER BY message_datetime,message_id',(CHANNEL,*p['last'])).fetchall()
        if len(prefix)!=p['messages'] or rows_digest(prefix)!=p['input_digest']:raise ValueError('Staged raw prefix changed')
        dependencies=c.execute("SELECT type,name,sql FROM sqlite_master WHERE sql LIKE '%message_filters_current%' AND type IN ('view','trigger')").fetchall()
        if any(r['name'] not in ('message_filters_ready','message_duplicates_current') for r in dependencies):
            raise ValueError('Unexpected master-table dependency; review migration before altering schema')
        extra_indexes=[r['sql'] for r in c.execute("SELECT name,sql FROM sqlite_master WHERE type='index' AND tbl_name='message_filters_current' AND sql IS NOT NULL AND name!='message_filters_anchor' ORDER BY name")]
        before=others_identity(c);archive(c,output)
        for name in ('message_filters_ready','message_duplicates_ready','message_duplicates_current'):c.execute(f'DROP VIEW {name}')
        c.execute('DROP INDEX message_filters_anchor')
        c.execute('ALTER TABLE message_filters_current RENAME TO message_filters_before_markettwits')
        execute_statements(c,master_sql())
        c.execute(f'INSERT INTO message_filters_current ({FIELDS}) SELECT {FIELDS} FROM message_filters_before_markettwits WHERE channel_id!=?',(CHANNEL,))
        c.execute(f'INSERT INTO message_filters_current ({FIELDS}) SELECT {FIELDS} FROM candidate.message_filters_current')
        c.execute('DROP TABLE message_filters_before_markettwits')
        for ddl in extra_indexes:c.execute(ddl)
        execute_statements(c,views_sql())
        c.execute('UPDATE message_duplicate_filter_state SET status="current",policy_hash=?,policy_json=?,build_id=?,input_digest=?,message_count=?,kept_count=?,skipped_count=?,min_datetime=?,max_datetime=?,computed_at_utc=?,artifact_path=? WHERE channel_id=?',
            (p['policy_hash'],canonical(p['policy']),p['build_id'],p['input_digest'],p['messages'],p['kept'],p['skipped'],p['first'],p['last'][0],p['computed_at_utc'],str(output),CHANNEL))
        runtime=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(CHANNEL,)).fetchone()
        chain=text_hash(runtime['chain_digest']+p['input_digest']+p['policy_hash'])
        c.execute('UPDATE duplicate_filter_runtime SET watermark_datetime=?,watermark_message_id=?,baseline_input_digest=?,chain_digest=?,last_processed_at_utc=?,last_error=NULL,processor_version=?,processor_sha256=? WHERE channel_id=?',
            (*p['last'],p['input_digest'],chain,p['computed_at_utc'],VERSION,text_hash(canonical(fingerprints())),CHANNEL))
        c.execute('DELETE FROM duplicate_filter_pending WHERE channel_id=? AND message_id IN (SELECT message_id FROM message_filters_current WHERE channel_id=?)',(CHANNEL,CHANNEL))
        # Preserve any append tail arriving during preparation; it is evaluated
        # only by this new source-specific producer after activation.
        c.execute('INSERT INTO duplicate_filter_pending SELECT channel_id,message_id,"append","content_policy_tail",? FROM messages WHERE channel_id=? AND (message_datetime,message_id)>(?,?) ON CONFLICT(channel_id,message_id) DO NOTHING',
            (utc_now(),CHANNEL,*p['last']))
        after=others_identity(c)
        if before!=after:raise ValueError('Migration altered another source')
    evidence=dict(status='installed',build_id=p['build_id'],policy_hash=p['policy_hash'],messages=p['messages'],kept=p['kept'],skipped=p['skipped'],other_sources_before=before,other_sources_after=after,other_sources_exactly_preserved=True,preserved_extra_indexes=extra_indexes)
    (output/'installation.json').write_text(json.dumps(evidence,indent=2)+'\n',encoding='utf-8')
    return evidence


def process_batch(database,limit=500):
    with connect(database) as c:
        c.execute('BEGIN IMMEDIATE')
        state=c.execute('SELECT * FROM message_duplicate_filter_state WHERE channel_id=?',(CHANNEL,)).fetchone()
        if not state or not installed(c):return dict(status='policy_not_installed',processed=0)
        settings=load_settings();validate_policy(state,settings)
        if c.execute('SELECT 1 FROM duplicate_filter_downloads WHERE channel_id=?',(CHANNEL,)).fetchone():return dict(status='download_incomplete',processed=0)
        rt=c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(CHANNEL,)).fetchone()
        if (rt['processor_version'],rt['processor_sha256'])!=(VERSION,text_hash(canonical(fingerprints()))):raise ValueError('MarketTwits processor changed')
        pending=c.execute('SELECT message_id FROM duplicate_filter_pending WHERE channel_id=? ORDER BY enqueued_at_utc,message_id LIMIT ?',(CHANNEL,limit)).fetchall()
        if not pending:return dict(status='idle' if state['status']=='current' else 'reconciliation_required',processed=0)
        records=[];deleted=[];old_count=old_keep=0;now=utc_now()
        for q in pending:
            mid=q['message_id']
            old=c.execute('SELECT skip_processing FROM message_filters_current WHERE channel_id=? AND message_id=?',(CHANNEL,mid)).fetchone()
            if old:old_count+=1;old_keep+=not old['skip_processing']
            raw=c.execute('SELECT message_id,message_datetime,message FROM messages WHERE channel_id=? AND message_id=?',(CHANNEL,mid)).fetchone()
            if raw:records.append(result(raw,state['policy_hash'],state['build_id'],now,settings[0]['rules']))
            else:deleted.append(mid)
        insert(c,records,replace=True)
        c.executemany('DELETE FROM message_filters_current WHERE channel_id=? AND message_id=?',[(CHANNEL,mid) for mid in deleted])
        c.executemany('DELETE FROM duplicate_filter_pending WHERE channel_id=? AND message_id=?',[(CHANNEL,q['message_id']) for q in pending])
        n=len(records);kept=sum(r[12]=='keep' for r in records);delta_n=n-old_count;delta_keep=kept-old_keep
        bounds=c.execute('SELECT min(message_datetime),max(message_datetime) FROM messages WHERE channel_id=?',(CHANNEL,)).fetchone()
        remaining=c.execute('SELECT 1 FROM duplicate_filter_pending WHERE channel_id=? LIMIT 1',(CHANNEL,)).fetchone()
        if not remaining and c.execute('SELECT 1 FROM messages m LEFT JOIN message_filters_current f USING(channel_id,message_id) WHERE m.channel_id=? AND (f.message_id IS NULL OR f.policy_hash!=? OR f.build_id!=? OR f.input_datetime!=m.message_datetime) LIMIT 1',(CHANNEL,state['policy_hash'],state['build_id'])).fetchone():
            raise ValueError('Unqueued MarketTwits missing/stale flags')
        c.execute('UPDATE message_duplicate_filter_state SET status=?,message_count=message_count+?,kept_count=kept_count+?,skipped_count=skipped_count+?,min_datetime=?,max_datetime=?,computed_at_utc=? WHERE channel_id=?',
            ('stale' if remaining else 'current',delta_n,delta_keep,delta_n-delta_keep,bounds[0] or '',bounds[1] or '',now,CHANNEL))
        last=max([(rt['watermark_datetime'],rt['watermark_message_id'])]+[(r[3],r[1]) for r in records])
        c.execute('UPDATE duplicate_filter_runtime SET watermark_datetime=?,watermark_message_id=?,chain_digest=?,batch_count=batch_count+1,last_processed_at_utc=?,last_error=NULL WHERE channel_id=?',
            (*last,text_hash(rt['chain_digest']+canonical(dict(records=records,deleted=deleted))),now,CHANNEL))
        return dict(status='processed',processed=len(pending),classified=n,deleted=len(deleted),skipped=n-kept)


def drain(database,max_batches=32):
    total=0
    try:
        for _ in range(max_batches):
            r=process_batch(database);total+=r['processed']
            if r['status']!='processed':break
        return dict(r,processed_total=total)
    except Exception as exc:
        with connect(database) as c:c.execute('UPDATE duplicate_filter_runtime SET last_error=? WHERE channel_id=?',(str(exc),CHANNEL))
        return dict(status='processing_error',processed_total=total,error=str(exc))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','install','drain'])
    parser.add_argument('--database',type=Path,required=True);parser.add_argument('--output',type=Path);parser.add_argument('--export',type=Path)
    args=parser.parse_args()
    if args.command=='prepare':
        if args.output is None or args.export is None:parser.error('prepare requires --output and --export')
        value=prepare(args.database,args.output,args.export)
    elif args.command=='install':
        if args.output is None:parser.error('install requires --output')
        value=install(args.database,args.output)
    else:value=drain(args.database)
    print(json.dumps(value,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
