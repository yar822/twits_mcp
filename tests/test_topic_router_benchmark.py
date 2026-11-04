from twits_mcp.topic_router_benchmark import validate


def test_multitopic_credit_and_macro_are_kept():
    targets=[{'id':0},{'id':1}]
    valid,errors=validate({'r':[[0,'AF','J'],[1,'R','U']]},targets)
    assert not errors
    assert valid[0]=={'topics':'AF','route':'J'}


def test_missing_duplicate_and_alias_ids_remain_validation_failures():
    assert validate({'r':[]},[{'id':0}])[1]
    assert validate({'r':[[0,'F','J'],[0,'F','D']]},[{'id':0}])[1]
    assert validate({'r':[['0','F','J']]},[{'id':0}])[1]


def test_invalid_topics_and_routes_cannot_silently_discard_news():
    for row in [[0,'FN','J'],[0,'FF','J'],[0,'X','D'],[0,'F','discard']]:
        valid,errors=validate({'r':[row]},[{'id':0}])
        assert not valid and errors
