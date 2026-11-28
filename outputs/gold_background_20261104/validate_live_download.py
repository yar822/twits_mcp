import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

from twits_mcp.message_filter_pipeline_v1 import require_ready, audit, make_results, source_rows
from twits_mcp.filter_digest_settings_v2 import load_rules

OUT=Path('research/filters/incremental_live_check_20261105_v1')
DB=Path('data/market_twits.sqlite3')
CHANNEL=-1001263412188
def dump(name,data): (OUT/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def digest_rows(c,channel,maximum):
    h=hashlib.sha256(); count=0
    for r in c.execute('SELECT * FROM message_filters_current WHERE channel_id=? AND message_id<=? ORDER BY message_id',(channel,maximum)):
        h.update((json.dumps(list(r),ensure_ascii=False,separators=(',',':'))+'\n').encode());count+=1
    return {'count':count,'sha256':h.hexdigest()}

OUT.mkdir(parents=True,exist_ok=True)
c=sqlite3.connect(DB.resolve().as_uri()+'?mode=ro',uri=True)
c.row_factory=sqlite3.Row;c.execute('BEGIN')
if sys.argv[1]=='before':
    assert not (OUT/'before.json').exists()
    baseline={'captured_at_utc':datetime.now(timezone.utc).isoformat(),'channels':{}}
    for r in c.execute('SELECT channel_id,max(message_id) maximum,max(message_datetime) latest FROM messages GROUP BY channel_id').fetchall():
        baseline['channels'][str(r['channel_id'])]={**dict(r),**digest_rows(c,r['channel_id'],r['maximum'])}
    baseline['policy']=require_ready(c,CHANNEL)
    baseline['download_start']=baseline['channels'][str(CHANNEL)]['latest']
    baseline['download_end']=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
    dump('before.json',baseline);print(json.dumps(baseline,indent=2))
else:
    baseline=json.loads((OUT/'before.json').read_text())
    checks={};changes=[]
    for channel,b in baseline['channels'].items():
        current=digest_rows(c,int(channel),b['maximum'])
        checks[channel]={'unchanged':current=={k:b[k] for k in ('count','sha256')},**current}
    ready=require_ready(c,CHANNEL)
    new=c.execute('SELECT f.*,m.message FROM message_filters_current f JOIN messages m USING(channel_id,message_id) WHERE channel_id=? AND message_id>? ORDER BY input_datetime,message_id',(CHANNEL,baseline['channels'][str(CHANNEL)]['maximum'])).fetchall()
    assert new,'Download returned no genuinely new messages'
    from collections import Counter
    for r in new:
        assert hashlib.sha256(r['message'].encode()).hexdigest()==r['input_hash']
    # Replay only the new batch with its preceding eligible retained originals.
    from datetime import timedelta
    floor=(datetime.fromisoformat(new[0]['input_datetime'].replace('Z','+00:00'))-timedelta(minutes=120)).isoformat().replace('+00:00','Z')
    anchors=[{'source_id':f"{CHANNEL}:{r['message_id']}",'text':r['message'],'publication_time':r['input_datetime']} for r in c.execute('SELECT f.*,m.message FROM message_filters_current f JOIN messages m USING(channel_id,message_id) WHERE channel_id=? AND message_id<=? AND skip_processing=0 AND input_datetime>=? ORDER BY input_datetime,message_id',(CHANNEL,baseline['channels'][str(CHANNEL)]['maximum'],floor))]
    rows=[{'source_id':f"{CHANNEL}:{r['message_id']}",'text':r['message'],'publication_time':r['input_datetime']} for r in new]
    expected=make_results(rows,CHANNEL,ready['policy_hash'],ready['build_id'],'offline-verification',anchors,load_rules())
    from twits_mcp.message_filter_pipeline_v1 import FIELDS
    fields=FIELDS.split(',')
    for actual,values in zip(new,expected):
        for name,value in zip(fields,values):
            if name!='computed_at_utc' and actual[name]!=value: changes.append({'message_id':actual['message_id'],'field':name,'actual':actual[name],'expected':value})
    runtime=dict(c.execute('SELECT * FROM duplicate_filter_runtime WHERE channel_id=?',(CHANNEL,)).fetchone())
    summary={'captured_at_utc':datetime.now(timezone.utc).isoformat(),'new_messages':len(new),'counts':dict(Counter('digest' if r['digest_decision']=='skip' else 'duplicate' if r['duplicate_decision']=='skip' else 'keep' for r in new)),'historic_flags':checks,'offline_replay_mismatches':changes,'runtime':runtime,'ready':ready,'pending':c.execute('SELECT count(*) FROM duplicate_filter_pending WHERE channel_id=?',(CHANNEL,)).fetchone()[0],'download_fences':c.execute('SELECT count(*) FROM duplicate_filter_downloads WHERE channel_id=?',(CHANNEL,)).fetchone()[0]}
    dump('new_messages_with_flags.json',[dict(r)for r in new]);dump('after.json',summary)
    c.rollback();summary['full_audit']=audit(DB);dump('after.json',summary)
    print(json.dumps(summary,indent=2))
    assert all(r['unchanged']for r in checks.values()) and not changes
    assert summary['pending']==summary['download_fences']==0 and not runtime['last_error']
