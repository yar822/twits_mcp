import json
from pathlib import Path
from research.llm_benchmarks import worldview_checks_v1 as checks
from research.llm_benchmarks import gold_light_worldview_v2_5_2_20251020 as runner


def sample():
    w=runner.load(runner.BASE/'accepted.json')
    w['topics']=w['topics'][:1]
    t=w['topics'][0]
    t.update(subtopics=[],evidence_limits='Conditional source attribution.')
    t['keyword_rules']=[[['Fed','FOMC'],['cut','cuts'],['rates']]]
    return w,set(t['evidence_ids'])


def suite():
    return {'panels':{
        'refinement':[{'case_id':'a','event_class':'action','text':'Fed unexpectedly cuts rates','expected_match':True},
                      {'case_id':'b','event_class':'unrelated','text':'Federation cuts sports budget','expected_match':False}],
        'confirmation':[{'case_id':'secret','event_class':'action','text':'FOMC cuts benchmark rates','expected_match':True}]}}


def test_context_action_groups_allow_intervening_words():
    w,ids=sample();r=checks.evaluate(w,ids,suite(),runner.validate)
    assert r['schema_valid']
    assert r['panels']['refinement']['passed']==2
    assert 'confirmation' not in r['panels']


def test_confirmation_scored_but_never_in_feedback():
    w,ids=sample();r=checks.evaluate(w,ids,suite(),runner.validate,include_confirmation=True)
    assert r['panels']['confirmation']['passed']==1
    feedback=json.dumps(checks.refinement_feedback(r))
    assert 'FOMC cuts benchmark rates' not in feedback
    assert 'secret' not in feedback


def test_bad_keyword_nesting_is_not_guessed():
    w,ids=sample();w['topics'][0]['keyword_rules']=[['Fed','rate cut']]
    before=json.dumps(w)
    r=checks.evaluate(w,ids,suite(),runner.validate)
    assert not r['schema_valid']
    assert r['panels']['refinement']['not_run']==2
    assert r['panels']['refinement']['passed']==0
    assert json.dumps(w)==before
    f=checks.refinement_feedback(r)
    assert f['structure_errors'] and len(f['lexical_issues'])==2


def test_passed_cases_not_sent_as_failure_feedback():
    w,ids=sample();r=checks.evaluate(w,ids,suite(),runner.validate)
    assert checks.refinement_feedback(r)['lexical_issues']==[]


def test_failed_action_and_wrong_match_are_reported():
    w,ids=sample();w['topics'][0]['keyword_rules']=[[['Federation']]]
    r=checks.evaluate(w,ids,suite(),runner.validate)
    assert r['panels']['refinement']['failed']==2
    f=checks.refinement_feedback(r)
    assert {c['expected_match'] for c in f['lexical_issues']}=={True,False}


def test_budget_is_diagnostic_not_semantic_rejection():
    w,ids=sample();w['topics'][0]['mechanism']='Conditional causal detail '*100
    r=checks.evaluate(w,ids,suite(),runner.validate)
    assert r['schema_valid'] and r['word_budgets'][0]['over180']


def test_real_suite_has_two_frozen_distinct_panels():
    s=json.loads(Path('config/worldview_construction/gold_lexical_diagnostics_v1.json').read_text(encoding='utf-8'))
    a=s['panels']['refinement'];b=s['panels']['confirmation']
    assert len(a)==24 and len(b)==8
    assert not {c['text'] for c in a}&{c['text'] for c in b}
    assert all(type(c['expected_match']) is bool for c in a+b)
