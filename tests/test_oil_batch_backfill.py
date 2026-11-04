from datetime import datetime, timedelta, timezone
import json

from twits_mcp.oil_batch_backfill import (ReadThroughStore, attach_availability,
    finalize, previous_failure_reserve)
from twits_mcp.oil_batch_benchmark import ExperimentStore


def test_readthrough_reuses_request_without_charging_or_writing_reference(tmp_path):
    reference = ExperimentStore(tmp_path / "reference.sqlite3")
    reference.save("same", {"experiment_phase":"primary"}, {"results":[]}, {"cost":.02})
    before = reference.path.read_bytes()
    own = ReadThroughStore(tmp_path / "private.sqlite3", reference.path)
    assert own.get("same")[1]["cost"] == .02
    assert own.fallback_hits == 1
    assert own.ledger() == []
    assert reference.path.read_bytes() == before
    own.save("new", {}, {}, {"cost":.01})
    assert reference.get("new") is None
    assert own.get("new")[1]["cost"] == .01


def test_signal_availability_never_precedes_any_original_batch_headline():
    at = datetime(2026,8,3,tzinfo=timezone.utc)
    updates=[]
    for i in range(21):
        msg={"id":str(i),"ts":(at+timedelta(hours=i)).isoformat(),"text":"Oil"}
        updates.append({"message":msg,"payload":{"current_update":msg,"prior_updates":[],
            "as_of":msg["ts"],"context_truncated":False}})
    decisions=[{**u["message"],"major":True} for u in updates]
    decisions.append({"id":"duplicate","ts":at.isoformat(),"major":False})
    attach_availability(decisions,updates)
    assert decisions[0]["evaluation_available_at"] == updates[19]["message"]["ts"]
    assert decisions[0]["availability_delay_seconds"] == 19*3600
    assert decisions[19]["availability_delay_seconds"] == 0
    assert decisions[20]["evaluation_available_at"] == updates[20]["message"]["ts"]
    assert decisions[0]["research_batch_id"] != decisions[20]["research_batch_id"]
    assert decisions[21]["availability_delay_seconds"] == 0


def test_unknown_failed_call_charge_remains_reserved_on_resume(tmp_path):
    store=ExperimentStore(tmp_path/'attempts.sqlite3')
    store.save('failed',{'targets':[{'id':'a'}]},None,{},'OpenRouter network timeout/error')
    reserve=previous_failure_reserve(store)
    assert reserve>0
    # Previously successful charges belong to spend, never to the failure reserve.
    store.save('paid',{'targets':[{'id':'b'}]},{'results':[]},{'cost':.02})
    assert previous_failure_reserve(store)==reserve


def test_offline_finalization_reconciles_billing_and_preserves_pending(tmp_path):
    week={'start':'2026-08-03T00:00:00Z','raw':2,'cache_hits':0}
    summary={'all_windows_attempted':True,'dry_run':False,'weekly':[week],
        'max_spend_usd':3,'metered_cost_usd':.03}
    decisions=[{'id':'a','ts':'2026-08-03T08:00:00Z','major':True,
        'evaluation_available_at':'2026-08-03T09:00:00Z','availability_delay_seconds':3600,'research_batch_id':'g'},
        {'id':'b','ts':'2026-08-03T09:00:00Z','major':None,
        'evaluation_available_at':'2026-08-03T09:00:00Z','availability_delay_seconds':0,'research_batch_id':'g'}]
    (tmp_path/'summary.json').write_text(json.dumps(summary))
    (tmp_path/'week_2026-08-03.json').write_text(json.dumps({'decisions':decisions,'major_summary':{}}))
    store=ExperimentStore(tmp_path/'oil_batch_20.sqlite3')
    store.save('primary',{'targets':[{'id':'a'},{'id':'b'}]},None,{'cost':.02})
    store.save('focus',{'current_update':{'id':'a'}},None,{'cost':.01})
    result=finalize(tmp_path)
    assert result['counts']=={'major':1,'minor':0,'pending':1}
    assert result['weekly'][0]['new_api_calls']==2
    assert result['weekly'][0]['metered_cost_usd']==.03
    assert result['availability_delay_seconds']['median']==1800
    assert len((tmp_path/'decisions.jsonl').read_text().splitlines())==2
    assert json.loads((tmp_path/'pending.jsonl').read_text())['id']=='b'
    assert json.loads((tmp_path/'major.jsonl').read_text())['id']=='a'
