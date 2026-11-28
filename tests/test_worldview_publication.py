import copy
import json

import pytest

from twits_mcp import worldview_store as s


@pytest.mark.parametrize("detail", ["topics", "compact", "evidence", "full"])
def test_every_registered_asset_is_keyword_free_and_immutable(detail):
    manifests = s.list_worldviews()
    assert {m["asset"] for m in manifests} >= {"gold", "btc", "nq", "oil", "mx", "si"}
    for m in manifests:
        original, _ = s.get_worldview(m["worldview_id"])
        before = copy.deepcopy(original)
        result = s.public_worldview(m["worldview_id"], detail)
        serialized = json.dumps(result).lower()
        for private in ('"keywords"', '"keyword_rules"', '"retrieval"', '"pattern_aliases"', '"causal_word_match"'):
            assert private not in serialized
        assert s.get_worldview(m["worldview_id"])[0] == before
        assert result["new_model_calls"] == result["telegram_fetches"] == 0
        if detail == "topics":
            assert result["worldview"]["topics"]
            assert all(t["expected_effects"] for t in result["worldview"]["topics"])


def test_current_gold_exact_binding_and_effect_fidelity():
    result = s.public_worldview("gold/gold-light-worldview-v2.5.4-observed-reviewed-v1_cutoff_2025-10-20_b99045ca1da8")
    assert result["manifest"]["worldview_sha256"] == "b99045ca1da87a6abc7640b1765becda805cf7d0a982a7038dccd49b3ca22f59"
    assert result["manifest"]["evidence_end_exclusive_utc"] == "2025-10-20T00:00:00Z"
    assert result["manifest"]["available_at_utc"] == "2026-10-27T23:16:21.295723Z"
    topics = result["worldview"]["topics"]
    original, _ = s.get_worldview(result["manifest"]["worldview_id"])
    assert len(topics) == 9
    for public, saved in zip(topics, original["result"]["topics"]):
        assert public["topic"] == saved["name"]
        assert public["expected_effects"]["positive"] == saved["positive_change"]
        assert public["expected_effects"]["negative"] == saved["negative_change"]
        assert public["expected_effects"]["unchanged"] == saved["business_as_usual"]
        assert "observed_strength" not in public


def test_asset_requires_date_and_exact_access_remains():
    with pytest.raises(ValueError, match='as_of is required'):
        s.public_worldview(asset='gold')
    with pytest.raises(ValueError, match='Provide asset with as_of'):
        s.public_worldview(project=__import__('pathlib').Path('.'))


def test_nested_private_fields_do_not_mutate_input():
    value = {"topics": [{"keywords": ["SECRET"], "expected_effects": {"keyword_rules": ["SECRET"], "effect": "Supports the asset"}}], "retrieval_rules": ["SECRET"]}
    before = copy.deepcopy(value)
    assert s.without_keywords(value) == {"topics": [{"expected_effects": {"effect": "Supports the asset"}}]}
    assert value == before
