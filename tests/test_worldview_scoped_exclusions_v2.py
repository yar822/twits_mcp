import copy
import json
from pathlib import Path
import pytest
from research.llm_benchmarks import worldview_retrieval_v2 as new, worldview_inflections_v1 as old

def test_local_exclusion_and_exception():
    r={'include':[['Treasury'],['auction']], 'exclude':[[['China'],['finance ministry']]], 'unless':[[['US Treasury']]]}
    assert not new.matches('China finance ministry Treasury auction', [r])
    assert new.matches('China finance ministry compares US Treasury auction', [r])
    assert not new.matches('US Treasury', [r])
    assert new.matches('China finance ministry Treasury auction and gold', [r, [['gold']]])
    assert new.hits('China finance ministry Treasury auction and gold',new.compiled([
        {'id':'a','keyword_rules':[r]}, {'id':'b','keyword_rules':[[['gold']]]}]))==['b']
    assert new.hits('China finance ministry Treasury auction',new.compiled([{'id':'a','keyword_rules':[r]}]),True)==['a']

def test_plural_boundary_and_empty_negatives():
    r={'include':[['missile'],['target']], 'exclude':[], 'unless':[]}
    assert new.matches('missiles target Kyiv', [r])
    assert not new.matches('antimissile retargeting', [r])

@pytest.mark.parametrize('r', [{}, {'include':[]}, {'include':[['']]}, {'include':[['x']],'exclude':[['y']]},
    {'include':[['x']],'unless':'x'}, {'include':[['x']],'blacklist':[]}])
def test_malformed_rejected(r):
    with pytest.raises(ValueError):new.rule(r)

def test_legacy_identical():
    path=Path('research/worldview_construction/gold/gold_light_worldview_v2_5_7_20251020_max_20261031_v3/outputs/reviewed_v2/worldview.json')
    world=json.loads(path.read_text(encoding='utf-8'))['result']
    assert [(i,[r['include']for r in rules])for i,rules in new.compiled(world['topics'])]==old.compiled(world['topics'])
    texts=['US Treasury auction','China finance ministry Treasury auction','Gold falls 4%', 'Russian missiles and drones target Kyiv', 'Fed unexpectedly cuts rates', 'US CPI below forecast']
    assert all(new.hits(t,new.compiled(world['topics']))==old.hits(t,old.compiled(world['topics'])) for t in texts)

def test_private_reference():
    from worldview_create.light_contract_v2 import reference_payload
    world=json.loads(Path('research/worldview_construction/gold/gold_light_worldview_v2_5_7_20251020_max_20261031_v3/outputs/reviewed_v2/worldview.json').read_text(encoding='utf-8'))['result']
    world['topics'][0]['keyword_rules']=[{'include':[['SECRET_INCLUDE']], 'exclude':[[['SECRET_EXCLUDE']]]}]
    reference=reference_payload(world)
    assert 'SECRET_' not in json.dumps(reference)
