import copy

import pytest

from twits_mcp import gold_group_week as week
from twits_mcp import gold_group_week_report as report
from twits_mcp import worldview_harness as h
from twits_mcp import worldview_story_grouped as protocol


def test_week_cutoff_is_inclusive_start_exclusive_end_and_no_future_context():
    target = {'i': 0, 'source_id': 'marketfeed:1', 'at': week.START, 'text': 'Source'}
    week.validate({'payload': {'targets': [target]}})
    invalid = copy.deepcopy(target); invalid['at'] = week.END
    with pytest.raises(ValueError, match='Outside'):
        week.validate({'payload': {'targets': [invalid]}})
    invalid = copy.deepcopy(target); invalid['earlier'] = [{'at': week.START, 'text': 'Not earlier'}]
    with pytest.raises(ValueError, match='Later'):
        week.validate({'payload': {'targets': [invalid]}})


def test_week_does_not_allow_duplicate_units():
    target = {'i': 0, 'source_id': 'marketfeed:1', 'at': week.START, 'text': 'Source'}
    with pytest.raises(ValueError, match='Duplicate'):
        week.validate({'payload': {'targets': [target, target]}})


def test_grouped_task_plan_keeps_context_ids_and_input_unchanged():
    inputs={'payload':{'worldview':{'frozen':'full-v2'},'targets':[
        {'i':1,'source_id':'marketfeed:2','at':'2026-08-04T00:00:00Z','text':'Later'},
        {'i':0,'source_id':'marketfeed:1','at':'2026-08-03T00:00:00Z','text':'Earlier'}]},
        'source_ids':{'0':'marketfeed:1','1':'marketfeed:2'},'prior_ids':{'0':{},'1':{'5':'marketfeed:1'}}}
    before=copy.deepcopy(inputs)
    first=week.grouped_tasks(inputs);second=week.grouped_tasks(inputs)
    assert [t['i'] for t in first[0].payload['targets']]==[0,1]
    assert first[0].prior_ids[1]=={5:'marketfeed:1'}
    assert first[0].identity==second[0].identity and inputs==before


def test_claude_grouped_run_rejects_changed_recipe_before_launch(tmp_path,monkeypatch):
    monkeypatch.setattr(week,'guards',lambda root:None)
    monkeypatch.setattr(week,'validate',lambda *a,**k:None)
    monkeypatch.setattr(week.protocol,'prompt',lambda *a:'Frozen prompt')
    inputs={'data':{'criteria':{'judge':'Frozen criteria'}}}
    h.save(tmp_path/'inputs.json',inputs)
    h.save(tmp_path/'manifest.json',{'input_hash':h.digest(inputs),'start_utc':'2026-08-03',
        'end_exclusive_utc':'2026-10-20','prompt_hash':h.digest('Frozen prompt')})
    (tmp_path/'judge_prompt.txt').write_text('Frozen prompt',encoding='utf8')
    h.save(tmp_path/'recipe.json',{'policy':h.policy_json(h.zcode_policy())})
    monkeypatch.setattr(week,'ProcessPoolExecutor',lambda *a,**k:pytest.fail('Must not start workers'))
    with pytest.raises(ValueError,match='Frozen backend/policy differs'):
        week.run(tmp_path,None,policy=h.claude_policy('claude-sonnet-5-5'))


@pytest.mark.parametrize('title', ['US 6-MONTH BILL AUCTION', 'US 4-WEEK BILL AUCTION'])
def test_short_bill_auctions_get_same_source_scope_guard(title):
    assert protocol.is_treasury_auction(title + '\nHIGH YIELD 4.0%\nBID-TO-COVER 2.5')


def test_display_repair_changes_no_decision_and_preserves_availability(tmp_path):
    from test_gold_story_judge import simple_fixture
    _, payload, row = simple_fixture()
    row.update(er='D', sc='fed_policy', why='Material unexpected policy change supports the Gold yield channel. ' * 3)
    raw = {'r': [row]}; full = copy.deepcopy(raw)
    h.save(tmp_path / 'inputs.json', {'prior_ids': {'0': {}}})
    outcome = {'task_hash': 'task', 'available_at_utc': '2026-10-22T00:00:00Z',
               'task': {'source_ids': {'0': 'marketfeed:7'}, 'payload': payload}}
    h.save(tmp_path / 'run/batches/task/review.json', outcome)
    h.save(tmp_path / 'run/requests/task/attempt.json', {'available_at_utc': outcome['available_at_utc'], 'raw': raw})
    failed = [{'id': 'marketfeed:7', 'processing_status': 'processing_failed', 'strength': 'pending',
               'processing_error': 'Short justification required', 'freshness_pending': False}]
    first = report.repair_long_reason(tmp_path, copy.deepcopy(failed))[0]
    second = report.repair_long_reason(tmp_path, copy.deepcopy(failed))[0]
    assert first['strength'] == 'high' and first['evidence_role'] == 'driver_change'
    assert first['classification_available_at_utc'] == second['classification_available_at_utc']
    assert first['model_full_reason'] == row['why'] and len(first['reason']) <= 120
    assert h.load(tmp_path / 'run/requests/task/attempt.json')['raw'] == full
