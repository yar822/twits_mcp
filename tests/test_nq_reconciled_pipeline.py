import pytest
import json

from twits_mcp import nq_reconciled_pipeline as replay
from twits_mcp import nq_fp8_worldview as flow
from twits_mcp import nq_deepseek_topic as api


def target():
    return {'id':'0','publication_time':'2026-10-14T14:14:54Z',
            'text':'CoreWeave and Nebius are steepest Nasdaq decliners','earlier':[]}


def reaction():
    return {'id':'0','topic':'ai_semis_demand_valuation','strength':'high',
            'direction':'negative','relation':'challenges','role':'attribution',
            'novelty':'new','claim_status':'claimed','reason':'Reported AI infrastructure index leadership',
            'evidence':target()['text'],'prior_ids':[],'impact_kind':'market_reaction'}


def test_driver_ids_and_material_reactions_are_supported_without_relaxing_old_gate():
    cfg={'topics':['ai_semis_demand_valuation']}
    good,errors=flow.validate_judge({'results':[reaction()]},[target()],config=cfg)
    assert not errors and good['0']['impact_kind']=='market_reaction'
    assert not flow.validate_judge({'results':[reaction()]},[target()])[0]
    row={**reaction(),'impact_kind':'context','role':'scenario'}
    assert not flow.validate_judge({'results':[row]},[target()],config=cfg)[0]


def test_fundamental_can_be_high_without_price_confirmation_and_cannot_cite_worldview_ids():
    cfg={'topics':['ai_semis_demand_valuation']}
    t={**target(),'text':'AI supplier raises revenue outlook materially above consensus'}
    row={**reaction(),'role':'fact','impact_kind':'fundamental','direction':'positive','evidence':t['text']}
    assert flow.validate_judge({'results':[row]},[t],config=cfg)[0]
    row.update(novelty='update',prior_ids=['1025632'])
    assert flow.validate_judge({'results':[row]},[t],config=cfg)[1]['0']=='Invalid prior reference'


def test_later_snapshot_is_rejected_and_routing_prompt_survives_worker(tmp_path,monkeypatch):
    with pytest.raises(ValueError,match='pre-October-12'):
        replay.opening_context({'state_as_of_exclusive_utc':'2026-10-20T11:41:38Z'})
    seen=[]
    def fake(folder,key,payload,phase,tokens,*,prompt):
        seen.append(prompt)
        return {'raw':{'r':[{'id':0,'topics':['ai_returns'],'action':'keep','reason':'Index leadership'}]},
                'available_at_utc':'2026-10-21T00:00:00Z'}
    monkeypatch.setattr(api,'call_retry',fake)
    job=(str(tmp_path),'unused-key',{'messages':[{**target(),'id':0}]},4000,replay.SELECT_PROMPT)
    assert api.job_run(job)['rows'][0]['result']['decision']=='K'
    assert seen==[replay.SELECT_PROMPT]


def test_market_reaction_stays_typed_in_rolling_evidence_and_excludes_future():
    early={**target(),**reaction(),'id':'-1:1'}
    later={**early,'id':'-1:2','publication_time':'2026-10-15T00:00:00Z'}
    state,aliases=flow.rolling_state([early,later],'2026-10-14T15:00:00Z',
                                   ['ai_semis_demand_valuation'],True)
    assert list(aliases.values())==['-1:1']
    assert state[0]['impact_kind']=='market_reaction'


def test_unresolved_dedup_prevents_false_empty_hour(tmp_path,monkeypatch):
    monkeypatch.setattr(flow,'load',lambda _: {})
    current={**target(),'id':'-1:1'}
    dedup={**current,'novelty':'uncertain','suppressed':False,
           'processing_source':'deepseek_fp8','dedup_review_required':True}
    judged={**current,'strength':'low','direction':'unclear','topic':'none','role':'fact',
            'novelty':'unknown','processing_status':'completed'}
    flow.export(tmp_path,{'selected':[current],'opening':{'topics':[]},'upstream_pending':[]},
                [dedup],[dedup],[],[judged],0,0,0)
    hours=json.loads((tmp_path/'hours.json').read_text())
    hour=next(h for h in hours if h['hour_start_utc']=='2026-10-14T14:00:00Z')
    assert hour['status']=='pending_review' and hour['dedup_pending_ids']==['-1:1']
    assert hours[0]['status']=='no_high_impact_detected'


def test_changed_recipe_cannot_overwrite_saved_inputs(tmp_path):
    (tmp_path/'recipe.json').write_text('{}')
    (tmp_path/'inputs.json').write_text('{"preserve":true}')
    with pytest.raises(ValueError,match='Frozen replay differs'):
        flow.run(tmp_path,'unused-key',inputs={'selected':[]})
    assert json.loads((tmp_path/'inputs.json').read_text())=={'preserve':True}
