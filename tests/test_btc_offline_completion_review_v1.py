"""Offline guard may qualify unused installer drift, never incomplete delivery."""
import copy,hashlib,importlib.util,json
from pathlib import Path
import pytest
P=Path(__file__).resolve().parents[1]/'research/worldview_construction/btc/btc_v71_gold_aligned_series_20261206_v1/offline_completion_review_v2.py'
s=importlib.util.spec_from_file_location('btc_offline_review_test',P);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
def put(p,x):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(x),encoding='utf-8')
def fixture(tmp_path):
    run=tmp_path/'run';run.mkdir();(run/'outputs').mkdir();(run/'runtime/worldview_create').mkdir(parents=True)
    (run/'runtime/worldview_create/construction_v29.py').write_text('frozen verifier')
    deps={}
    for k in ('cli','builtin','python','node'):
        p=tmp_path/k;p.write_text('current');deps[k]={'path':str(p),'sha256':hashlib.sha256(b'old' if k in ('cli','builtin') else b'current').hexdigest()}
    put(run/'protocol.json',{'external_dependencies':deps});put(run/'preparation_manifest.json',{'files':{}})
    result={'status':'completed','request_id':'test','attempt':{'http_status':200,'timed_out':False,'actual_transport':'python-api-relay/v1','backend':'python_api','raw':{'answer':True}}}
    for stage in ('construct','refine'):put(run/'continuations/authorized_timeout_02'/stage/'execution/requests/test/result.json',result)
    return run,result
def drift(_):raise ValueError('External runtime changed; prepare an audited continuation')
def test_qualifies_only_unused_installer_drift(tmp_path):
    r,_=fixture(tmp_path);assert m.qualification(r,drift)['new_model_calls']==0
    x=json.loads((r/'outputs/offline_completion_review_v2.json').read_text());assert {z['dependency'] for z in x['qualified_unused_installer_changes']}=={'cli','builtin'}
@pytest.mark.parametrize('field,value',[('timed_out',True),('actual_transport','zcode-node'),('raw',None),('http_status',429)])
def test_rejects_uncertain_or_other_transport(tmp_path,field,value):
    r,x=fixture(tmp_path);x['attempt'][field]=value;put(r/'continuations/authorized_timeout_02/refine/execution/requests/test/result.json',x)
    with pytest.raises(ValueError):m.qualification(r,drift)
def test_rejects_used_python_drift(tmp_path):
    r,_=fixture(tmp_path);(tmp_path/'python').write_text('changed')
    with pytest.raises(ValueError,match='Used runtime'):m.qualification(r,drift)
def test_does_not_swallow_frozen_input_failure(tmp_path):
    r,_=fixture(tmp_path)
    def broken(_):raise ValueError('Frozen preparation changed: inputs/evidence_payload.json')
    with pytest.raises(ValueError,match='Frozen preparation'):m.qualification(r,broken)
def test_rejects_missing_second_stage(tmp_path):
    r,_=fixture(tmp_path);(r/'continuations/authorized_timeout_02/refine/execution/requests/test/result.json').unlink()
    with pytest.raises(ValueError,match='exactly one'):m.qualification(r,drift)
