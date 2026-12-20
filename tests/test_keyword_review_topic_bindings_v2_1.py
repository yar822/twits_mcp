import pytest
from worldview_create.keyword_review_v2_1 import bind_policy


def test_model_identifiers_are_preserved_while_controls_bind_roles():
    policy={'cases':[{'id':'case','required_topics':['policy'],'forbidden_topics':['petroleum']}]}
    view={'topics':[{'id':'model_a'},{'id':'model_b'}]}
    mapped=bind_policy(policy,{'policy':'model_a','petroleum':'model_b'},view)
    assert mapped['cases'][0]['required_topics']==['model_a']
    assert mapped['cases'][0]['forbidden_topics']==['model_b']
    assert policy['cases'][0]['required_topics']==['policy']
    assert view['topics'][0]['id']=='model_a'


@pytest.mark.parametrize('bindings',[{}, {'policy':None}, {'policy':'missing'}, {'policy':'a','extra':'a'}])
def test_binding_cannot_drop_or_invent_a_required_role(bindings):
    with pytest.raises(ValueError):
        bind_policy({'cases':[{'required_topics':['policy']}]},bindings,{'topics':[{'id':'a'}]})
