import pytest
from worldview_create.background_rate_continuation_v1 import eligible_rejection


@pytest.mark.parametrize('change,expected',[
    ({},True),
    ({'code':1302},True),
    ({'http_status':400,'code':'1301'},False),
    ({'http_status':401},False),
    ({'http_status':200},False),
    ({'code':'other'},False),
    ({'delivery_status':'unknown'},False),
    ({'delivery_status':'not_sent'},False),
    ({'timed_out':True},False),
    ({'timed_out':None},False),
])
def test_replay_gate_requires_complete_explicit_rate_rejection(change,expected):
    api={'http_status':429,'code':'1302','delivery_status':'http_response_received','timed_out':False}
    assert eligible_rejection({**api,**change}) is expected
