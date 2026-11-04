import copy
import re
import pytest
from tests.test_gold_light_worldview_v2_5_4 import sample
from research.llm_benchmarks import gold_light_worldview_v2_5_4_20251020 as run


def test_judge_projection_keeps_strength_and_removes_nested_audit_ids():
    w,ids=sample();before=copy.deepcopy(w)
    ref=run.reference_payload(w)
    row=ref['topics'][0]['observed_strength'][0]
    assert set(row)=={'event','reported_response','limits'}
    assert 'over3%' in row['reported_response']
    assert w==before and 'evidence_ids' in w['topics'][0]['observed_strength'][0]
    assert '**Observed strength:**' in run.render_report(w)


@pytest.mark.parametrize('change',['missing','unknown_id','bool_id','missing_limits','not_list','extra_field'])
def test_bad_strength_schema_or_identity_rejected(change):
    w,ids=sample();topic=w['topics'][0];row=topic['observed_strength'][0]
    if change=='missing':del topic['observed_strength']
    elif change=='unknown_id':row['evidence_ids']=[99999999]
    elif change=='bool_id':row['evidence_ids']=[True]
    elif change=='missing_limits':del row['limits']
    elif change=='not_list':topic['observed_strength']='unsupported summary'
    else:row['grade']='high'
    with pytest.raises(ValueError):run.validate(w,ids)


def test_empty_evidence_is_not_fabricated_and_observations_count_separately():
    w,ids=sample();topic=w['topics'][0]
    suite={'panels':{'refinement':[]}}
    baseline=run.checks.evaluate(w,ids,suite,run.validate)
    topic['observed_strength'][0]['reported_response']='Reported response context '*100
    more=run.checks.evaluate(w,ids,suite,run.validate)
    assert more['word_budgets'][0]['narrative_words']==baseline['word_budgets'][0]['narrative_words']
    assert more['word_budgets'][0]['observed_strength_words']>baseline['word_budgets'][0]['observed_strength_words']
    topic['observed_strength']=[]
    assert run.validate(w,ids)


def test_judge_grade_definitions_and_output_tail_unchanged():
    directory=run.PROJECT/'config/worldview_judging'
    old=(directory/'light_worldview_judge_v2_7_draft.txt').read_text()
    new=(directory/'light_worldview_judge_v2_8_draft.txt').read_text()
    assert old[old.index('High:'):old.index('Relevance gate')]==new[new.index('High:'):new.index('Relevance gate')]
    assert old[old.index('Return JSON only,'):]==new[new.index('Return JSON only,'):]
    assert 'Historical response sizes are context' in new
