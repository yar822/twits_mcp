import pytest
from worldview_judge import light_continue_untouched as c

def test_validation_failure_is_retained_without_another_call(tmp_path,monkeypatch):
    calls=[]
    def one(root,i,p):
        calls.append(i)
        c.save(root/'validated'/f'{i:04d}.json',{'valid':[],'errors':{'marketfeed:1':'bad quote'},'extras':[]})
        raise ValueError('Model output validation failure')
    monkeypatch.setattr(c,'ROOT',tmp_path)
    monkeypatch.setattr(c.base,'one',one)
    assert c.work(8,{})['errors']
    assert calls==[8]

def test_failure_before_validation_stops_instead_of_continuing(tmp_path,monkeypatch):
    monkeypatch.setattr(c,'ROOT',tmp_path)
    def fail(*args):raise ValueError('Unknown delivery')
    monkeypatch.setattr(c.base,'one',fail)
    with pytest.raises(ValueError,match='Unknown delivery'):c.work(8,{})
