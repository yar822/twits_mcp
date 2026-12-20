import pytest
from worldview_create.simple_projection_v1 import project
from test_simple_constructor_v1 import sample
def test_projection_keeps_compact_reaction_in_real_wind_text():
    v=sample();p={'topics':[{'id':'role','keyword_rules':[[['Bank of Russia']]]}]}
    result=project(v,p,{'role':['one']},{1})
    assert result['topics'][0]['id']=='one'
    assert 'Reaction strength: Unmeasured; no isolated return.'in result['topics'][0]['mechanism']
    assert result['topics'][0]['observed_strength'][0]['reported_response']==v['topics'][0]['reaction_strength']
def test_projection_rejects_unknown_role_binding():
    with pytest.raises(ValueError):project(sample(),{'topics':[{'id':'role','keyword_rules':[[['rate']]]}]},{'role':['invented']},{1})
