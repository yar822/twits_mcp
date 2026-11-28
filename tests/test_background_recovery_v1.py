from collections import Counter
from worldview_create.background_recovery_v1 import process_rounds, recover_completed

def src(i): return {'source_id': f'marketfeed:{i}', 'text': f'original {i}'}
def out(valid=(), pending=(), held=(), **kwargs):
 return {'valid':[{'source_id':s['source_id'],'decision':'uncertain','reason':'r'} for s in valid],
         'pending':[{'source_id':s['source_id']} for s in pending],
         'held':[{'source_id':s['source_id']} for s in held], **kwargs}
def test_local_recovery_uses_exact_ids_and_keeps_valid_rows():
 recovered = recover_completed('''```json
[{"id":1,"reason":"reported fact","decision":"include"},{"id":2,"reason":"uncertain status","decision":"bad"}]
```''', [src(1),src(2)])
 assert [x['source_id'] for x in recovered['valid']]==['marketfeed:1']
 assert [x['source_id'] for x in recovered['pending']]==['marketfeed:2']
 assert len(recovered['json_recovery']['edits'])==2
 assert recover_completed('{"results":[{"id":1","reason":"valid","decision":"include"}]}',[src(1)])['valid']
 assert not recover_completed('{"results":[{"id":2","reason":"valid","decision":"include"}]}',[src(1)])['valid']
 assert not recover_completed('{"results":[{"id":1,"id":1,"reason":"valid","decision":"include"}]}',[src(1)])['valid']

def test_seed_gate_and_post_plan_budget_keep_valid_and_held_separate():
 calls=[]
 def attempt(phase,number,index,batch):
  ids=[s['source_id'] for s in batch]
  calls.append((phase,number,ids))
  if phase=='seed': return out(valid=batch[:1], pending=batch[1:])
  if phase=='seed_correction': return out(valid=batch, correction_submitted=True)
  if phase=='initial':
   return out(pending=batch[:1], held=batch[1:]) if index==0 else out(valid=batch)
  return out(pending=batch, correction_submitted=True)
 accepted,pending,held,counts=process_rounds([src(i) for i in range(1,7)],2,3,2,attempt)
 assert [c[0] for c in calls]==['seed','seed_correction','initial','initial','correction','correction','correction']
 assert set(accepted)=={f'marketfeed:{i}' for i in (1,2,5,6)}
 assert set(pending)=={'marketfeed:3'} and set(held)=={'marketfeed:4'}
 assert counts=={'marketfeed:2':1,'marketfeed:3':3}

def test_unsubmitted_correction_preserves_pending_and_budget():
 def attempt(phase,number,index,batch):
  if phase=='seed': return out(pending=batch)
  assert phase=='seed_correction'
  return out(untouched=True)
 accepted,pending,held,counts=process_rounds([src(1),src(2)],1,3,2,attempt)
 assert not accepted and not held and not counts
 assert set(pending)=={'marketfeed:1'}
