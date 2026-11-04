import json

from twits_mcp import nq_fp8_worldview as flow
from twits_mcp import nq_worldview_backfill as backfill


def record(i, at, text):
    return {'id':f'-1001263412188:{i}','publication_time':at,'text':text}


def test_weekly_exact_lineage_and_fixed_worldview_are_independent():
    opening={'state_as_of_utc':'2026-10-12T00:00:00Z'}
    records=[record(1,'2026-08-02T12:00:00Z','Shipping disrupted'),
             record(2,'2026-08-03T12:00:00Z','SHIPPING  disrupted'),
             record(3,'2026-08-04T12:00:00Z','Shipping disrupted'),
             record(4,'2026-08-10T00:00:00Z','New event')]
    inputs=backfill.window_inputs(records,'2026-08-03T00:00:00Z','2026-08-10T00:00:00Z',opening)
    assert len(inputs['raw'])==2 and len(inputs['selection_targets'])==1
    assert inputs['exact_earlier']=={records[1]['id']:records[0]['id'],records[2]['id']:records[0]['id']}
    assert inputs['weekly_representative'][records[2]['id']]==records[1]['id']
    assert inputs['opening'] is opening and inputs['worldview_application']=='retrospective_fixed'


def test_august_repeat_representative_uses_window_not_worldview_date():
    earlier=record(1,'2026-08-03T12:00:00Z','AI revenue outlook cut')
    target=record(2,'2026-08-04T12:00:00Z','Reported AI revenue outlook cut')
    inputs={'opening':{'state_as_of_utc':'2026-10-12T00:00:00Z'},
        'start_utc':'2026-08-03T00:00:00Z','history':[earlier,target],
        'selected':[target],'exact_earlier':{}}
    response={0:{'result':{'novelty':'R','candidate_alias':0,'reason':'Same fact','proof':[]},
        'validation_available_at_utc':'2026-10-21T00:00:00Z','context_cutoff_utc':target['publication_time'],
        'available_at_utc':'2026-10-21T00:00:00Z'}}
    rows,kept,preperiod=flow.dedup_export(inputs,response,{0:{0:earlier['id']}})
    assert rows[0]['suppressed'] and kept[0]['id']==earlier['id'] and not preperiod
    assert rows[0]['worldview_as_of_utc']=='2026-10-12T00:00:00Z'


def test_partial_final_window_emits_only_covered_hours(tmp_path,monkeypatch):
    monkeypatch.setattr(flow,'load',lambda _: {})
    inputs={'selected':[],'opening':{'topics':[]},'upstream_pending':[],
        'start_utc':'2026-10-19T00:00:00Z','end_exclusive_utc':'2026-10-20T11:41:38Z'}
    flow.export(tmp_path,inputs,[],[],[],[],0,0,0)
    hours=json.loads((tmp_path/'hours.json').read_text())
    assert len(hours)==36
    assert hours[0]['hour_start_utc']=='2026-10-19T00:00:00Z'
    assert hours[-1]['hour_start_utc']=='2026-10-20T11:00:00Z'
    assert json.loads((tmp_path/'closing_state.json').read_text())['state_as_of_utc']==inputs['end_exclusive_utc']


def test_incomplete_backfill_cannot_publish_coverage(tmp_path):
    import pytest
    with pytest.raises(ValueError,match='incomplete'):
        backfill.aggregate(tmp_path,{'windows':[{'input_file':'weeks/2026-08-03/source_inputs.json'}]})


def test_audit_checks_nested_request_prompts_and_four_process_overlap(tmp_path,monkeypatch):
    import pytest
    from twits_mcp import nq_reconciled_pipeline as replay
    from twits_mcp.topic_router_benchmark import digest,save
    from twits_mcp import nq_qwen_pipeline as rules
    opening={'topics':[{'id':'ai_returns'}]}
    pilot=tmp_path/'pilot';pilot.mkdir()
    monkeypatch.setattr(backfill,'PILOT',pilot)
    save(pilot/'prior_files_hashes.json',{})
    save(pilot/'source_inputs.json',{'opening':opening})
    manifest={'opening':opening,'windows':[],
        'selection_prompt_hash':digest(replay.SELECT_PROMPT),
        'dedup_prompt_hash':digest(rules.DEDUP_PROMPT),
        'judge_prompt_hash':digest(replay.config(opening)['prompt'])}
    save(tmp_path/'backfill.json',manifest)
    paths=[]
    for i,(stage,prompt) in enumerate((('selection',replay.SELECT_PROMPT),
          ('worldview/dedup',rules.DEDUP_PROMPT),('worldview/judge',replay.config(opening)['prompt']),
          ('processing_review',replay.config(opening)['prompt']+backfill.review.REPAIR_ADDENDUM))):
        path=tmp_path/f'weeks/2026-08-03/{stage}/batches/0000/requests/test.json'
        path.parent.mkdir(parents=True,exist_ok=True)
        save(path,{'body':{'messages':[{'content':prompt}]},'model':backfill.api.MODEL,
            'requested_provider':backfill.api.PROVIDER,'actual_provider':'InferenceNet',
            'worker_pid':i,'usage':{'cost':.01,'cost_basis':'reported'},
            'started_at_utc':'2026-10-21T00:00:00Z','available_at_utc':'2026-10-21T00:00:02Z'})
        paths.append(path)
    result=backfill.audit(tmp_path)
    assert result['peak_concurrent_requests']==4 and result['worker_process_count']==4
    assert not result['request_prompt_mismatches'] and result['reported_new_cost_usd']==.04
    req=json.loads(paths[0].read_text());req['body']['messages'][0]['content']='Changed'
    save(paths[0],req)
    with pytest.raises(ValueError,match='prompt differs'):
        backfill.audit(tmp_path)
