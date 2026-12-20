import pytest
from worldview_create.retrieval_normalization_v4 import normalize
from research.llm_benchmarks.worldview_retrieval_v2 import matches


def test_flat_boolean_operators_preserve_their_different_meanings():
    rules, log = normalize([{'or': ['FOMC', 'Federal Reserve']}, {'and': ['ETF', 'BTC']}])
    assert matches('FOMC holds policy', rules)
    assert matches('BTC ETF receives inflows', rules)
    assert not matches('Gold ETF receives inflows', rules)
    assert not matches('BTC is stable', rules)
    assert len(log['repairs']) == 2
    assert normalize(rules)[1]['repairs'] == []


def test_unsupported_negation_or_mixed_scope_is_not_discarded():
    for rule in ({'or': ['BTC'], 'not': ['other']}, {'and': ['BTC', {'or': ['ETF']}]}, {'or': []}):
        with pytest.raises(ValueError):
            normalize([rule])
