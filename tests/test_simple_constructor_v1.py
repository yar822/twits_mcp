import copy
import pytest
from worldview_create.simple_constructor_v1 import validate_simple
def sample():
    return {'summary':'Russian equity mechanisms.','coverage_gaps':[], 'topics':[{'id':'one','name':'Policy','subtopics':[], 'mechanism':'Policy changes discount rates.','supporting_path':'Easing can support valuations.','opposing_path':'Weak growth can offset support.','reversal':'Tighter policy reverses easing expectations.','reaction_strength':'Unmeasured; no isolated return.','evidence_ids':[1]}]}
def test_compact_contract_accepts_conditional_card():
    assert validate_simple(sample(),{1})['topics'][0]['evidence_ids']==[1]
@pytest.mark.parametrize('bad',['unknown_id','duplicate_topic','keywords','missing_reaction','empty_topics'])
def test_compact_contract_rejects_invalid_or_expanded_payload(bad):
    value=sample()
    if bad=='unknown_id':value['topics'][0]['evidence_ids']=[2]
    if bad=='duplicate_topic':value['topics'].append(copy.deepcopy(value['topics'][0]))
    if bad=='keywords':value['topics'][0]['keyword_rules']=[[['rate']]]
    if bad=='missing_reaction':del value['topics'][0]['reaction_strength']
    if bad=='empty_topics':value['topics']=[]
    with pytest.raises(ValueError):validate_simple(value,{1})
