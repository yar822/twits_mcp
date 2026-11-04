import copy
import pytest
from worldview_judge.light_pipeline import minimal, compile_rules, matched, partition, START, END, instant

def source():
    return {'source_id':'marketfeed:7','text':'Fed announced a major policy change.',
            'publication_time':'2025-10-20T00:00:00Z','secret':'do not send'}

def result():
    return {'source_id':7,'relevance':'relevant','strength':'high','direction':'unclear',
            'topics':['fed'],'role':'driver_change','claim_status':'reported','increment':'explicit_change',
            'worldview_fit':'covered','scenario':'ambiguous','evidence':'major policy change',
            'reason':'Concrete new policy; direction unclear.','worldview_feedback':'none'}

def test_minimal_full_text_and_numeric_identity():
    s=source();s['text']+='\n'*5+'Digest complete.'
    assert minimal([s])=={'sources':[{'source_id':7,'text':s['text']}]}
    with pytest.raises(ValueError):minimal([s,s])

def test_exact_and_or_boundaries():
    rules=compile_rules([{'id':'fed','keyword_rules':[[['Fed','FOMC'],['rate hike']]]}])
    assert matched('FOMC RATE HIKE',rules)==['fed']
    assert not matched('Federation rate hikes',rules)

def test_valid_high_and_unknown_novelty_are_separate():
    r=result();r['increment']='not_established'
    good,err,extra=partition({'results':[r]},[source()],{'fed'})
    assert len(good)==1 and not err and not extra

@pytest.mark.parametrize('field,value',[('evidence','invented'),('topics',['unknown']),('source_id','7'),('role','context'),('increment','explicit_repeat'),('relevance','unrelated')])
def test_invalid_high_not_silently_low(field,value):
    r=result();r[field]=value
    good,err,_=partition({'results':[r]},[source()],{'fed'})
    assert not good and err

def test_duplicate_and_missing_response():
    assert partition({'results':[result(),copy.deepcopy(result())]},[source()],{'fed'})[1]
    assert partition({'results':[]},[source()],{'fed'})[1]

def test_date_window_excludes_january_and_includes_december():
    assert instant(START)==instant('2025-10-20T03:00:00+03:00')
    assert instant('2025-12-31T23:59:59.999999Z')<instant(END)
