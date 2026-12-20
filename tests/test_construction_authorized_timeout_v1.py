from pathlib import Path
import pytest
from worldview_create.construction_authorized_timeout_v1 import require_authorization
from research.llm_benchmarks.worldview_budget_execution_v4 import ExecutionConfig as Original
from research.llm_benchmarks.worldview_budget_execution_v5_long_timeout import ExecutionConfig as Extended,build_body

def pair(tmp_path):
    return ({'decision':'user_authorized_new_attempt_after_timeout',
      'user_instruction':'please construct for cutoff with status "Held after timeout"',
      'model':'GLM-5.3','reasoning':'max','new_timeout_seconds':3600,
      'parents':[{'run':str(tmp_path),'request_id':'held-id'}]},
      {'request_id':'held-id','status':'failed','attempt':{'http_status':200,
       'timed_out':True,'delivery_status':'unknown','raw':None}})

def test_explicit_new_attempt_binding(tmp_path):
    a,b=pair(tmp_path)
    assert require_authorization(a,tmp_path,b)['request_id']=='held-id'

@pytest.mark.parametrize('field,value',[('decision','automatic_retry'),('user_instruction','please proceed'),
    ('model','other'),('reasoning','low'),('new_timeout_seconds',7200)])
def test_no_implicit_or_different_authorization(tmp_path,field,value):
    a,b=pair(tmp_path);a[field]=value
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)

def test_wrong_parent_and_completed_output_rejected(tmp_path):
    a,b=pair(tmp_path);b['request_id']='different'
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)
    a,b=pair(tmp_path);b['attempt']['raw']={'worldview':'already returned'}
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)

def test_isolated_timeout_keeps_original_ceiling_and_request_body():
    kw=dict(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',
       provider_response_name='Z.ai via ZCode CLI',reasoning_effort='max',max_output_tokens=128000)
    with pytest.raises(ValueError):Original(**kw,timeout_seconds=3600)
    old=Original(**kw,timeout_seconds=1200);new=Extended(**kw,timeout_seconds=3600)
    messages=[{'role':'system','content':'fixed'},{'role':'user','content':'original evidence'}]
    assert build_body(old,messages)==build_body(new,messages)
    with pytest.raises(ValueError):Extended(**kw,timeout_seconds=3601)

def test_frozen_executor_bundle_dependency_preflight(tmp_path):
    import importlib.util,sys,shutil
    root=Path(__file__).resolve().parents[1]/'research/llm_benchmarks'
    names=['worldview_budget_execution_v5_long_timeout.py','worldview_budget_execution_v4.py','worldview_budget_zcode_v1.py']
    for name in names:shutil.copyfile(root/name,tmp_path/name)
    spec=importlib.util.spec_from_file_location('_timeout_bundle_preflight',tmp_path/names[0])
    module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
    result=module.dependency_hashes('zcode_cli')
    assert 'isolated/worldview_budget_execution_v4.py' in result
    assert 'isolated/worldview_budget_zcode_v1.py' in result
