from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import pytest
from worldview_judge.seed_validation_v1 import binding,inspect,restore

ROOT=Path(__file__).resolve().parents[1]
PARENT=ROOT/'worldview_judge/results/gold/gold_judge28_world254_flash_low_same600_20261101_v3_fast/main'

class MemoryState:
    def __init__(self,requests):self.meta={};self.db=sqlite3.connect(':memory:');self._requests=requests
    def get(self,key,default=None):return self.meta.get(key,default)
    def set(self,key,value):self.meta[key]=value
    def requests(self):return self._requests

@pytest.fixture
def evidence():
    p=json.loads((PARENT/'protocol.json').read_bytes())
    with sqlite3.connect((PARENT/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as db:
        db.row_factory=sqlite3.Row
        candidates=[dict(r)for r in db.execute("select *from requests where status='done'")]
    request=next(r for r in candidates if inspect(PARENT,p,r))
    return p,request

def test_valid_native_seed_survives_new_engine_invocation(evidence):
    p,r=evidence;s=MemoryState([r])
    receipt=restore(PARENT,p,s)
    assert receipt and len(receipt['source_ids'])==20
    s._requests=[] # no new request or revalidation call is needed after recovery
    assert restore(PARENT,p,s)==receipt

@pytest.mark.parametrize('field,value',[
    ('model','GLM-5.3'),('reasoning','max'),('input_layout','different'),
    ('output_layout','different'),('provider_slug','different')])
def test_model_and_contract_changes_require_new_seed(evidence,field,value):
    p,r=evidence;s=MemoryState([r]);assert restore(PARENT,p,s)
    changed=deepcopy(p);changed['effective_settings'][field]=value
    assert restore(PARENT,changed,s)is None

@pytest.mark.parametrize('field',['worldview_sha256','validator'])
def test_worldview_and_validator_changes_require_new_seed(evidence,field):
    p,r=evidence;s=MemoryState([r]);assert restore(PARENT,p,s)
    changed=deepcopy(p)
    if field=='validator':changed['resource_hashes']['judge_validator']='different'
    else:changed[field]='different'
    assert restore(PARENT,changed,s)is None

@pytest.mark.parametrize('field',['system_prefix','reference'])
def test_prompt_or_reference_bytes_change_invalidates_receipt(evidence,tmp_path,field):
    p,r=evidence;s=MemoryState([r]);assert restore(PARENT,p,s)
    changed=deepcopy(p);replacement=tmp_path/'changed.txt';replacement.write_text('changed')
    changed[field]=str(replacement)
    assert restore(PARENT,changed,s)is None

def test_incomplete_or_non_native_batch_cannot_establish_seed(evidence):
    p,r=evidence
    for change in [dict(native_completion=False),dict(errors={'1':'invalid'}),dict(held={'1':{}}),dict(valid=[])]:
        request=deepcopy(r);outcome=json.loads(request['outcome']);outcome.update(change);request['outcome']=json.dumps(outcome)
        assert inspect(PARENT,p,request)is None

def test_corrupt_receipt_evidence_fails_closed(evidence):
    p,r=evidence;s=MemoryState([r]);assert restore(PARENT,p,s)
    s.meta['validated_seed']['record_sha256']='bad'
    assert restore(PARENT,p,s)is None

def test_continuation_dispatches_followers_immediately_without_new_serial_seed(tmp_path,monkeypatch):
    import importlib.util
    import shutil
    from llm_backend import rate_limit
    from worldview_judge import unattended_flash_fast_v2 as job
    source=ROOT/'worldview_judge/results/gold/gold_judge28_world254_flash_low_same600_20261101_v4_seed/main'
    run=tmp_path/'run';shutil.copytree(source,run)
    spec=importlib.util.spec_from_file_location('durable_seed_fake',Path(__file__).with_name('test_unattended_judge_v3.py'))
    h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    from threading import Barrier
    barrier=Barrier(3)
    def response(sources,phase,index):
        if phase=='initial'and index<=3:barrier.wait(timeout=10)
        return {}
    fake=h.FakeTransport(response)
    import llm_backend.adapters.zcode_fast_v1 as adapter
    monkeypatch.setattr(adapter,'ZCodeCLI',lambda **kw:fake)
    monkeypatch.setattr(rate_limit,'api_key_rate_directory',lambda *a:tmp_path/'gate')
    key=tmp_path/'dummy.txt';key.write_text('offline_dummy_key_0123456789')
    result=job.run_engine(run,key_file=key)
    assert result['accepted']==537 and all(result['audit'].values())
    assert fake.maximum>=3 # three remaining initial batches start together
    calls=len(fake.calls)
    assert job.run_engine(run,key_file=key)['accepted']==537
    assert len(fake.calls)==calls # completed accepted sources are never replayed
