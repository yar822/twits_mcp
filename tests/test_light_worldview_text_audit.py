from research.llm_benchmarks.gold_light_v2_3_assessment import strings,word_count

def test_source_ids_excluded_but_return_numbers_retained():
    assert word_count('647925 reports 3% up', [647925])==3

def test_basis_and_source_metadata_not_narrative():
    assert strings({'summary':'Brief evidence','strong_basis':'observed','evidence_ids':[647925]})==['Brief evidence']
