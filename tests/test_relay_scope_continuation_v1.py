import json
from pathlib import Path
import pytest
from worldview_judge.relay_scope_continuation_v1 import validate_extension

def fixture(tmp_path,tail):
    parent=tmp_path/'parent';run=tmp_path/'new';original=dict(source_id=1,text='Original',metadata={'publication_time':'2026-10-31T20:00:00Z'})
    for path,rows in [(parent,[original]),(run,[original,*tail])]:
        (path/'inputs').mkdir(parents=True);(path/'inputs/sources.jsonl').write_text(''.join(json.dumps(r)+'\n'for r in rows))
    return parent,run,dict(end_exclusive_utc='2026-11-01T00:00:00Z'),dict(end_exclusive_utc='2026-11-02T00:00:00Z',total_sources=1+len(tail))

def test_only_new_tail_can_extend_scope(tmp_path):
    args=fixture(tmp_path,[dict(source_id=2,text='New',metadata={'publication_time':'2026-11-01T12:00:00Z'})]);validate_extension(*args)

def test_old_source_text_cannot_change(tmp_path):
    args=fixture(tmp_path,[]);file=args[1]/'inputs/sources.jsonl';row=json.loads(file.read_text());row['text']='Changed';file.write_text(json.dumps(row)+'\n')
    with pytest.raises(ValueError,match='changed'):validate_extension(*args)

def test_backdated_tail_is_rejected(tmp_path):
    args=fixture(tmp_path,[dict(source_id=2,text='New',metadata={'publication_time':'2026-10-31T12:00:00Z'})])
    with pytest.raises(ValueError,match='outside'):validate_extension(*args)
