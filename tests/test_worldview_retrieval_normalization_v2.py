import pytest
from worldview_create.retrieval_normalization_v2 import normalize
from research.llm_benchmarks.worldview_retrieval_v2 import matches

def test_nested_boolean_objects_preserve_explicit_scope():
    raw=[{'or':[{'and':[{'or':['BTC','Bitcoin']},{'or':['inflow','outflow']}]},{'and':[{'or':['FOMC']},{'or':['rate cut']}]}]}]
    rules,log=normalize(raw)
    assert matches('Bitcoin sees outflow',rules) and matches('FOMC rate cut',rules)
    assert not matches('Gold sees outflow',rules) and not matches('BTC is stable',rules)
    assert len(log['repairs'])==1 and normalize(rules)[1]['repairs']==[]

def test_negation_is_never_discarded():
    with pytest.raises(ValueError):normalize([{'or':[{'and':[{'or':['BTC'],'not':['other']}]}]}])
