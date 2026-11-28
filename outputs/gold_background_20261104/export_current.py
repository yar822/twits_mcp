import json
import sqlite3
from pathlib import Path
from collections import Counter
from worldview_create.background_evidence import load_dataset
from twits_mcp.message_filter_pipeline_v1 import require_ready

OUT = Path('outputs/gold_background_20261104')
channel = -1001263412188
version, dataset = load_dataset()
selected = [r for r in dataset['decisions.jsonl'] if r['decision'] == 'include']
selected_ids = {int(r['source_id'].split(':')[-1]) for r in selected}
c = sqlite3.connect('file:data/market_twits.sqlite3?mode=ro', uri=True)
c.row_factory = sqlite3.Row
c.execute('BEGIN')
policy = require_ready(c, channel)
kept, skipped = [], []
for r in selected:
    mid = int(r['source_id'].split(':')[-1])
    f = c.execute('SELECT f.*,m.message FROM message_filters_current f JOIN messages m USING(channel_id,message_id) WHERE channel_id=? AND message_id=?', (channel,mid)).fetchone()
    assert f is not None and f['message'] == r['text'], mid
    m = dict(r, ts=r['publication_time'])
    if not f['skip_processing']:
        kept.append(m)
        continue
    m.update(skip_type='Digest / aggregate' if f['digest_decision']=='skip' else 'Duplicate',
             skip_reason=f['digest_reason'] if f['digest_decision']=='skip' else f['duplicate_reason'],
             duplicate_of=None,earlier_text=None,similarity=f['similarity'],gap_seconds=f['gap_seconds'],anchor_in_background=None)
    if f['duplicate_of_message_id'] is not None:
        anchor=f['duplicate_of_message_id']
        a=c.execute('SELECT message FROM messages WHERE channel_id=? AND message_id=?',(channel,anchor)).fetchone()
        assert a
        m.update(duplicate_of=f'marketfeed:{anchor}',earlier_text=a['message'],anchor_in_background=anchor in selected_ids)
    skipped.append(m)
c.rollback()
changes=[json.loads(line) for line in Path('research/filters/marketfeed_structure_v2_20261104_v2/material_changes.jsonl').read_text(encoding='utf8').splitlines()]
new=[r for r in changes if r['old_digest']!='skip' and r['digest_decision']=='skip']
assert len(new)==336
examples=[r for r in new if r['message_id'] in (718917,629145,728673)]
assert len(examples)==3
for seq in (kept, skipped): seq.sort(key=lambda r:(r['ts'],r['source_id']),reverse=True)
data={'background_version':'v3','rule_version':version['revision'],'policy':policy,
      'count':len(kept),'messages':kept,'skipped':skipped,'selected_count':len(selected),
      'skip_counts':dict(Counter(r['skip_type'] for r in skipped)),
      'coverage':dataset['coverage.json'],'new_aggregate_examples':examples}
(OUT/'current_filter_source.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({k:data[k] for k in ('count','selected_count','skip_counts','policy')},indent=2))
for r in examples: print(json.dumps(r,ensure_ascii=False))
