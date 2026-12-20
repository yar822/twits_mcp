import copy
import pytest
from worldview_create.retrieval_normalization_v1 import normalize
from research.llm_benchmarks.worldview_retrieval_v2 import matches

def test_explicit_and_groups_preserve_lexical_logic_and_raw_input():
    raw=[{'rule_id':'x','description':'context','and_groups':[['Bitcoin','BTC'],['inflows','outflows']]}]
    before=copy.deepcopy(raw);rules,log=normalize(raw)
    assert raw==before and matches('BTC sees inflows',rules)
    assert not matches('Gold sees inflows',rules) and not matches('BTC is stable',rules)
    assert len(log['repairs'])==1

def test_explicit_or_and_alternatives_and_bare_or_list():
    rules,_=normalize([{'event_class':'x','or':[{'and':[['Fed'],['rate cut']]},{'and':[['FOMC'],['hold']]}]},['Bitcoin','BTC']])
    assert rules==[[['Fed'],['rate cut']],[['FOMC'],['hold']],[['Bitcoin','BTC']]]
    assert normalize(rules)[1]['repairs']==[]

@pytest.mark.parametrize('bad',[{'include':[['BTC']],'exclude':[[['other']]]},{'magic':[['BTC']]},[]])
def test_unknown_or_negative_semantics_never_silently_discarded(bad):
    with pytest.raises(ValueError):normalize([bad])
