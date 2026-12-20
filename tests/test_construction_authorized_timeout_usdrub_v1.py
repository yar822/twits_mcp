from pathlib import Path
import pytest
from worldview_create.construction_authorized_timeout_usdrub_v1 import require_authorization

def pair(tmp_path):
    return ({'decision':'user_authorized_new_attempt_after_timeout',
       'user_instruction':'Please fix the 1 Nov 2023 world view',
       'asset':'si','cutoff_exclusive_utc':'2023-11-01T00:00:00Z',
       'model':'GLM-5.3','reasoning':'max','new_timeout_seconds':3600,
       'parents':[{'run':str(tmp_path),'request_id':'held'}]},
       {'request_id':'held','status':'failed','attempt':{'http_status':200,
        'timed_out':True,'delivery_status':'unknown','raw':None}})

def test_exact_scoped_authorization(tmp_path):
    a,b=pair(tmp_path)
    assert require_authorization(a,tmp_path,b)['request_id']=='held'

@pytest.mark.parametrize('field,value',[
    ('asset','btc'),('cutoff_exclusive_utc','2024-03-01T00:00:00Z'),
    ('decision','automatic_retry'),('user_instruction','please proceed'),
    ('reasoning','low'),('model','other'),('new_timeout_seconds',7200)])
def test_reject_other_scope_or_implicit_retry(tmp_path,field,value):
    a,b=pair(tmp_path);a[field]=value
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)

def test_reject_completed_or_wrong_parent(tmp_path):
    a,b=pair(tmp_path);b['attempt']['raw']={'worldview':'complete'}
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)
    a,b=pair(tmp_path);b['request_id']='different'
    with pytest.raises(ValueError):require_authorization(a,tmp_path,b)
