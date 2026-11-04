import copy
from research.llm_benchmarks.worldview_partial_preview_v1 import usable


def test_bad_rule_skipped_without_guessing_or_mutating():
    w={'topics':[{'id':'x','keyword_rules':[[['Fed'],['cuts']], [['guidance'],[['Fed']]]]}]}
    before=copy.deepcopy(w)
    out,skipped=usable(w)
    assert w==before
    assert out['topics'][0]['keyword_rules']==[[['Fed'],['cuts']]]
    assert skipped[0]['rule_index']==1


def test_well_formed_rules_preserved_exactly():
    w={'topics':[{'id':'x','keyword_rules':[[['Fed','FOMC'],['cut','cuts']], [['policy']]]}]}
    out,skipped=usable(w)
    assert out==w and not skipped


def test_no_usable_rules_stays_empty_not_match_all():
    out,skipped=usable({'topics':[{'id':'x','keyword_rules':[[[]]]}]})
    assert out['topics'][0]['keyword_rules']==[] and len(skipped)==1
