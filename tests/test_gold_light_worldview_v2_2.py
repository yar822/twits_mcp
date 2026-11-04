import copy
import pytest
from research.llm_benchmarks.gold_light_worldview_v2_2_20251020 import validate,BASE,load

def sample():
    w=copy.deepcopy(load(BASE/'accepted.json'));w['topics']=w['topics'][:1]
    t=w['topics'][0];t.update(subtopics=['Event family'],potentially_strong_when='Material surprise.',
        usually_weak_when='Routine update.',strength_evidence={'summary':'Reported association with attribution limits.',
        'strong_basis':'observed','weak_basis':'inferred','evidence_ids':[t['evidence_ids'][0]]})
    return w,set(t['evidence_ids'])

def test_added_fields_validate():
    w,ids=sample();assert validate(w,ids) is w

def test_unknown_strength_source_rejected():
    w,ids=sample();w['topics'][0]['strength_evidence']['evidence_ids']=[99999999]
    with pytest.raises(ValueError):validate(w,ids)

def test_strength_support_without_sources_rejected():
    w,ids=sample();w['topics'][0]['strength_evidence']['evidence_ids']=[]
    with pytest.raises(ValueError):validate(w,ids)

def test_explicit_insufficient_strength_allowed():
    w,ids=sample();e=w['topics'][0]['strength_evidence'];e.update(evidence_ids=[],strong_basis='insufficient',weak_basis='insufficient')
    assert validate(w,ids)

def test_subtopics_are_not_duplicate_full_cards():
    w,ids=sample();w['topics'][0]['subtopics']=[{'name':'nested full card'}]
    with pytest.raises(ValueError):validate(w,ids)
