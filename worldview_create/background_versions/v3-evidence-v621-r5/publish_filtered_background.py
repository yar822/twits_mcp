"""Freeze the accepted SQL overlay for Background; never modify original evidence."""
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

from twits_mcp.message_filter_pipeline_v1 import require_ready

ROOT=Path(__file__).resolve().parents[2]
revision='v3-evidence-v621-r5'
folder=ROOT/'worldview_create/background_versions'/revision
assert not folder.exists(), 'Preserve existing revision'
parent=ROOT/'worldview_create/background_versions/v3-evidence-v621-r4/version.json'
version=json.loads(parent.read_text())
manifest=ROOT/version['dataset_manifest']['path']
rows=[json.loads(line) for line in (manifest.parent/'decisions.jsonl').read_text(encoding='utf8').splitlines()]
selected=[r for r in rows if r['decision']=='include']
with sqlite3.connect((ROOT/'data/market_twits.sqlite3').as_uri()+'?mode=ro',uri=True) as c:
    c.row_factory=sqlite3.Row
    c.execute('BEGIN')
    identity=require_ready(c,-1001263412188)
    records={}
    for r in selected:
        mid=int(r['source_id'].split(':')[-1])
        f=c.execute('SELECT f.*,m.message FROM message_filters_current f JOIN messages m USING(channel_id,message_id) WHERE channel_id=? AND message_id=?',(-1001263412188,mid)).fetchone()
        assert f and f['message']==r['text']
        records[r['source_id']]={k:f[k] for k in ('digest_decision','digest_reason','duplicate_decision','duplicate_reason','duplicate_of_message_id','similarity','gap_seconds')}
        records[r['source_id']].update(source_text_sha256=r['source_text_sha256'],skip_processing=bool(f['skip_processing']))
    c.rollback()
retained={k for k,r in records.items() if not r['skip_processing']}
excel=json.loads((ROOT/'outputs/gold_background_20261104/current_filter_source.json').read_text(encoding='utf8'))
assert retained=={r['source_id'] for r in excel['messages']} and len(retained)==553
counts=dict(Counter('digest' if r['digest_decision']=='skip' else 'duplicate' if r['skip_processing'] else 'keep' for r in records.values()))
assert counts=={'keep':553,'digest':42,'duplicate':24}
folder.mkdir()
def write(path,data): path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()
policy={**identity,'digest_version':'marketfeed-digest-v2-structure','duplicate_algorithm':'RapidFuzz token_set_ratio','threshold_percent':80,'window_minutes':120,'scope':'full-channel retained originals; saved Background includes only','counts':counts,'snapshot':revision}
snapshot={'created_at_utc':datetime.now(timezone.utc).isoformat(),'parent_revision':version['revision'],'policy':policy,'messages':records}
snapshot_file=folder/'message_filters.json'
write(snapshot_file,snapshot)
version.update(revision=revision,parent=version['revision'],method='cached_llm_evidence_selection_with_frozen_message_filters',message_filter_snapshot={'path':snapshot_file.relative_to(ROOT).as_posix(),'sha256':sha(snapshot_file)})
version['files']={}
for name,source in [('reader.py','worldview_create/background_evidence.py'),('background_single_story_v2.py','worldview_create/background_single_story_v2.py'),('digest_filter.py','worldview_create/digest_filter.py'),('filter_digest.json','config/filter_digest.json'),('filter_duplicate.json','config/filter_duplicate.json'),('publish_filtered_background.py','outputs/gold_background_20261104/publish_filtered_background.py')]:
    target=folder/name
    target.write_bytes((ROOT/source).read_bytes())
    version['files'][name]=sha(target)
version['files']['message_filters.json']=sha(snapshot_file)
write(folder/'version.json',version)
index_path=ROOT/'worldview_create/background_versions/index.json'
index=json.loads(index_path.read_text())
index['v3'].update(active_revision=revision,method=version['method'],historical_revisions=['v3-evidence-v621-r1','v3-evidence-v621-r2','v3-evidence-v621-r3','v3-evidence-v621-r4'])
write(index_path,index)
print(json.dumps({'revision':revision,'counts':counts,'matches_excel':True}))
