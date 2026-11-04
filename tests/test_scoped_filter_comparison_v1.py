from research.llm_benchmarks.worldview_scoped_filter_comparison_v1 import comparison

def test_exclusion_can_be_rescued_by_gold_lane():
    prior=[{'id':'fiscal','keyword_rules':[[['Treasury'],['auction']]]}]
    new=[{'id':'fiscal','keyword_rules':[{'include':[['Treasury'],['auction']], 'exclude':[[['China']]], 'unless':[]}]}]
    raw=[(800603,'2025-10-10T03:00:00Z','China Treasury auction'),(800604,'2025-10-10T04:00:00Z','Gold rises after China Treasury auction')]
    summary,artifacts=comparison(raw,prior,new)
    assert summary['candidate_include_only']['selected']==2
    assert summary['candidate_scoped']['selected']==1
    assert summary['ablation']['exclusion_caused_prededup_removals']==1
    assert artifacts['exclusion_removed'][0]['source_id']=='marketfeed:800603'
