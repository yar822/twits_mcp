import pytest
from worldview_create.retrieval_normalization_v3 import normalize
from research.llm_benchmarks.worldview_retrieval_v2 import matches


def test_list_of_explicit_alternatives_preserves_scope():
    raw = [[{'and': [{'or': ['BTC', 'Bitcoin']}, {'or': ['approval']}]},
            {'and': [{'or': ['SEC']}, {'or': ['fake', 'hacked']}]}]]
    rules, log = normalize(raw)
    assert matches('Bitcoin approval', rules)
    assert matches('SEC hacked', rules)
    assert not matches('Bitcoin stable', rules)
    assert not matches('Gold approval', rules)
    assert len(log['repairs']) == 1
    assert normalize(rules)[1]['repairs'] == []


def test_negation_or_ambiguous_mixture_is_rejected():
    for raw in [[{'and': [{'or': ['BTC'], 'not': ['other']}]}],
                [{'and': [{'or': ['BTC']}]}, ['Gold']]]:
        with pytest.raises(ValueError):
            normalize([raw])
