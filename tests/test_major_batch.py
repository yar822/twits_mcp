import asyncio
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from twits_mcp.major_batch import (AssetBatchJudge, batch_schema, classify, payload_for,
    prepare, protected_text, restore_verbatim_span, numeric_facts, validate_batch)
from twits_mcp.major_profiles import COMMON_PROMPT, ITEM_SCHEMA, PROFILES, apply_asset_policy, profile_for
from twits_mcp.oil_major import JudgeConfig, SCHEMA, SYSTEM_PROMPT
from twits_mcp.storage import parse_utc


def message(i,text=None):
    return {"id":f"-1001263412188:{i}","ts":f"2026-10-12T10:{i:02}:00Z",
        "text":text or f"CPI CORE MONTHLY PRINT {i} VS EXPECTED 0.2%", "channel":"marketfeed"}


def updates(n=20):
    return prepare([message(i) for i in range(n)],parse_utc("2026-10-12T00:00:00Z"),
        parse_utc("2026-10-13T00:00:00Z"),"NQ1!")


def answer(payload,**changes):
    pool={p["id"]:p["text"] for p in payload["message_pool"]}
    return {"results":[{"id":t["id"],"update_type":"economic_release","consequence":"material",
        "specificity":"specific","novelty":"new","channel":"inflation","credibility":"official_statement",
        "claim_status":"claimed","new_information":"New inflation print","reason":"Meaningful stated consensus surprise",
        "prior_refs":t['allowed_prior_keys'][-1:] if changes.get('novelty') in ('meaningful_update','repeat') else [],
        "comparison":"Same prior print" if changes.get('novelty') in ('meaningful_update','repeat') else "No matching prior supplied",
        "evidence":pool[t["id"]],**changes} for t in payload["targets"]]}


def test_profiles_are_split_and_oil_schema_prompt_remain_unchanged():
    assert PROFILES["NQ1!"].system.startswith(COMMON_PROMPT)
    assert "economic_release" in ITEM_SCHEMA["properties"]["update_type"]["enum"]
    assert "economic_release" not in SCHEMA["properties"]["update_type"]["enum"]
    assert SYSTEM_PROMPT.startswith("You judge NEW INFORMATION in one oil-news update for Brent")
    with pytest.raises(ValueError,match="do not recalculate"):
        profile_for("BRN1!")
    with pytest.raises(ValueError,match="draft"):
        profile_for("SI1!")


def test_nq_price_only_guard_preserves_model_and_never_discards_stated_catalyst():
    profile=profile_for('NQ1!')
    raw={'major':True,'novelty':'new','reason':'credit narrative'}
    guarded=apply_asset_policy(profile,raw,'COREWEAVE SHARES FALL 12% TO BRING WEEKLY SELLOFF TO 25%')
    assert guarded['major'] is False and guarded['policy_override']['original_judgment']==raw
    assert raw['major'] is True
    news='COREWEAVE SHARES FALL 12% AFTER CREDIT FACILITY WITHDRAWN'
    assert apply_asset_policy(profile,raw,news)==raw
    assert apply_asset_policy(profile,raw,'COREWEAVE SHARES FALL 12% AS CEO RESIGNS')==raw


def test_context_is_prior_only_and_exact_repeat_preserves_prints():
    source=[message(0),message(1),message(2,message(0)["text"])]
    prepared=prepare(source,parse_utc(source[0]["ts"]),parse_utc(source[-1]["ts"]),"NQ1!")
    assert prepared[2]["repeat_of"]==source[0]["id"]
    assert prepared[1]["repeat_of"] is None
    payload=payload_for(prepared,"NQ1!")
    assert payload["instrument"]=="NQ1!"
    assert payload["targets"][0]["allowed_prior_ids"]==[]
    assert source[2]["id"] not in payload["targets"][1]["allowed_prior_ids"]
    assert batch_schema(3)["properties"]["results"]["maxItems"]==3


def test_validation_keeps_release_components_and_pending_distinct():
    payload=payload_for(updates(2),"NQ1!")
    good,errors=validate_batch(answer(payload),payload)
    assert len(good)==2 and not errors
    assert all(d["major"] is True for d in good.values())
    pending,_=validate_batch(answer(payload,consequence='unclear'),payload)
    assert all(d["major"] is None for d in pending.values())
    repeat_payload=payload_for(updates(3)[1:],'NQ1!')
    repeated,_=validate_batch(answer(repeat_payload,novelty="repeat"),repeat_payload)
    assert all(d["major"] is False for d in repeated.values())
    raw=answer(payload); raw["results"][1]["id"]=raw["results"][0]["id"]
    good,errors=validate_batch(raw,payload)
    assert not good and len(errors)==2


def test_foreign_id_is_not_repaired_or_allowed_to_erase_valid_siblings():
    payload=payload_for(updates(2),"NQ1!")
    raw=answer(payload)
    raw["results"][0]["id"]=":0"
    good,errors=validate_batch(raw,payload)
    assert len(good)==1 and len(errors)==1
    assert payload["targets"][1]["id"] in good
    assert payload["targets"][0]["id"] in errors
    good,errors=validate_batch(answer(payload,evidence="invented quote"),payload)
    assert not good and len(errors)==2


def test_short_response_keys_are_explicit_and_map_to_original_headline_ids():
    payload=payload_for(updates(2),"NQ1!")
    raw=answer(payload)
    for target,row in zip(payload['targets'],raw['results']):
        row['id']=target['result_key']
    good,errors=validate_batch(raw,payload)
    assert not errors and set(good)=={t['id'] for t in payload['targets']}
    assert batch_schema(2)['properties']['results']['items']['properties']['id']['enum']==['T01','T02']


def test_updates_need_allowed_references_and_cannot_reference_future_pool_rows():
    payload=payload_for(updates(3),'NQ1!')
    raw=answer(payload)
    raw['results'][0].update(novelty='repeat',prior_refs=[payload['message_pool'][-1]['pool_key']])
    good,errors=validate_batch(raw,payload)
    assert len(good)==2 and 'allowed earlier' in errors[payload['targets'][0]['id']]
    raw=answer(payload)
    raw['results'][1].update(novelty='meaningful_update',prior_refs=[])
    good,errors=validate_batch(raw,payload)
    assert len(good)==2 and 'lacks' in errors[payload['targets'][1]['id']]


def test_current_side_of_comparison_never_counts_as_prior_and_raw_refs_are_preserved():
    payload=payload_for(updates(2),'NQ1!')
    raw=answer(payload)
    current=next(p['pool_key'] for p in payload['message_pool'] if p['id']==payload['targets'][1]['id'])
    refs=payload['targets'][1]['allowed_prior_keys'][-1:]+[current]
    raw['results'][1].update(novelty='meaningful_update',prior_refs=refs)
    saved=deepcopy(raw)
    good,errors=validate_batch(raw,payload)
    row=good[payload['targets'][1]['id']]
    assert not errors and row['self_reference_removed']
    assert row['raw_prior_refs']==refs and current not in row['prior_refs']
    assert raw==saved
    raw['results'][1]['prior_refs']=[current]
    assert 'lacks' in validate_batch(raw,payload)[1][payload['targets'][1]['id']]


def test_numeric_grounding_does_not_borrow_later_forecasts():
    payload=payload_for(updates(2),'NQ1!')
    raw=answer(payload,new_information='CPI 9.9% vs 0.2% expected')
    good,errors=validate_batch(raw,payload)
    assert not good and all('quantity absent' in value for value in errors.values())
    assert validate_batch(answer(payload,new_information='Core print vs expected 0.2%'),payload)[1]=={}


def test_incomplete_source_stays_pending_even_if_model_calls_it_not_material():
    payload=payload_for(updates(1),'NQ1!')
    good,errors=validate_batch(answer(payload,specificity='incomplete',consequence='not_material',update_type='unclear'),payload)
    assert not errors
    row=good[payload['targets'][0]['id']]
    assert row['major'] is None and row['consequence'] is None
    assert row['decision_resolution_override']['original_judgment']['major'] is False


def test_evidence_restoration_preserves_words_signs_and_quantities():
    current="MICROSOFT’S CLOUD: COST CUTS OF 20% REPORTED"
    span=restore_verbatim_span("Microsoft's cloud, cost cuts of 20%",current)
    assert span in current and '20%' in span
    assert restore_verbatim_span('CPI +0.3%', 'CPI -0.3%') is None
    assert restore_verbatim_span('CPI 0.4%', 'CPI 0.3%') is None
    assert restore_verbatim_span('CPI lower than expected', 'CPI higher than expected') is None
    assert numeric_facts('0.55-0.62%')==numeric_facts('0.55–0.62%')


def test_compilations_retrieve_all_release_families_and_payload_does_not_mutate_priors():
    source=[message(0,'US PPI MOM ACTUAL 1.3% VS EXPECTED 0.6%'),
        message(1,'US RETAIL SALES ACTUAL 0.8% VS EXPECTED 0.3%'),
        message(2,'US JOBLESS CLAIMS 199K VS EXPECTED 200K'),
        message(3,'US DATA: PPI 1.3%; RETAIL SALES 0.8%; JOBLESS CLAIMS 199K')]
    prepared=prepare(source,parse_utc(source[0]['ts']),parse_utc(source[-1]['ts']),'NQ1!')
    assert {p['id'] for p in prepared[-1]['prior']}=={m['id'] for m in source[:-1]}
    saved=deepcopy(prepared)
    assert payload_for(prepared,'NQ1!')==payload_for(prepared,'NQ1!')
    assert prepared==saved


async def test_valid_model_reference_links_updates_but_keeps_distinct_prints(tmp_path):
    def transport(payload,max_tokens):
        raw=answer(payload)
        raw['results'][1].update(novelty='meaningful_update',prior_refs=payload['targets'][1]['allowed_prior_keys'][-1:])
        return raw,{'cost':.001}
    judge=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig(),transport)
    rows=await classify(updates(2),judge)
    assert len(rows)==2 and all(r['major'] is True for r in rows)
    assert rows[0]['event_id']==rows[1]['event_id']
    assert rows[1]['event_linked_to']==rows[0]['id']
    assert rows[1]['related_prior_ids']==[rows[0]['id']]


async def test_batch20_reuse_metadata_and_no_oil_side_effects(tmp_path):
    calls=[]
    def transport(payload,max_tokens):
        calls.append(payload)
        return answer(payload),{"cost":.002,"prompt_tokens":100,"completion_tokens":100}
    config=JudgeConfig(max_cost=1,max_calls=10,concurrency=1)
    judge=AssetBatchJudge(profile_for("NQ1!"),tmp_path,config,transport)
    result=await classify(updates(21),judge)
    assert sorted(len(p["targets"]) for p in calls)==[1,20]
    assert len(result)==21 and all(d["major"] for d in result)
    assert all(d["direction"]=="not_assessed" and d["channel"]=="marketfeed" for d in result)
    assert all(d["impact_channel"]=="inflation" and d["classification_available_at"] for d in result)
    again=AssetBatchJudge(profile_for("NQ1!"),tmp_path,config,lambda *_:pytest.fail("cache miss"))
    cached=await classify(updates(21),again)
    assert again.new_calls==0 and again.cache_hits==2
    assert cached==result
    assert again.budget.cost==pytest.approx(.004)


async def test_retry_only_failed_rows_then_explicit_pending(tmp_path):
    calls=[]
    def transport(payload,max_tokens):
        calls.append(payload)
        result=answer(payload)
        result["results"][0]["evidence"]="invalid quote"
        return result,{"cost":.001}
    judge=AssetBatchJudge(profile_for("NQ1!"),tmp_path,JudgeConfig(),transport)
    rows=await classify(updates(3),judge)
    assert [len(p["targets"]) for p in calls]==[3,1]
    assert sum(r["pending"] for r in rows)==1
    row=next(r for r in rows if r["pending"])
    assert row["major"] is None and row["classification_status"]=="pending"
    assert len(row["batch_request_keys"])==2 and row["pending_reason"]


async def test_cached_retry_rows_survive_changed_failure_subsets_with_zero_calls(tmp_path):
    def transport(payload,max_tokens):
        raw=answer(payload)
        if payload['request_phase']=='primary':
            raw['results'][1]['evidence']='invalid quote'
        return raw,{'cost':.001}
    prepared=updates(3)
    judge=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig(),transport)
    await judge.call(prepared,'primary')
    await judge.call(prepared[1:],'retry')
    replay=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig(max_calls=0),lambda *_:pytest.fail('replay called network'))
    rows=await classify(prepared,replay)
    assert all(row['major'] is True for row in rows) and replay.new_calls==0
    assert rows[1]['recovered_from_saved_row']
    assert rows[1]['classification_available_at']


async def test_opt_in_repair_only_retries_failed_rows_with_feedback(tmp_path):
    phases=[]
    def transport(payload,max_tokens):
        phases.append((payload['request_phase'],len(payload['targets'])))
        raw=answer(payload)
        if payload['request_phase']!='repair':
            raw['results'][0]['evidence']='invented quote'
        else:
            assert payload['validation_feedback'] and payload['repair_instruction']
        return raw,{'cost':.001}
    judge=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig(),transport)
    judge.repair_errors=True
    rows=await classify(updates(2),judge)
    assert phases==[('primary',2),('retry',1),('repair',1)]
    assert all(r['major'] is True for r in rows) and judge.new_calls==3


async def test_semantic_pending_names_unresolved_fields_without_promoting_to_major(tmp_path):
    def transport(payload,max_tokens):
        return answer(payload,specificity='incomplete'),{'cost':.001}
    judge=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig(),transport)
    row=(await classify(updates(1),judge))[0]
    assert row['major'] is None and row['pending_fields']==['specificity']
    assert row['pending_reason'].startswith('Unresolved judge fields: specificity.')
    assert row['reason']=='Meaningful stated consensus surprise'


async def test_budget_and_failed_charges_remain_reserved_on_resume(tmp_path):
    def failing(*_):
        raise RuntimeError("network error")
    config=JudgeConfig(max_cost=.05,max_calls=1,concurrency=1)
    judge=AssetBatchJudge(profile_for("NQ1!"),tmp_path,config,failing)
    rows=await classify(updates(1),judge)
    assert rows[0]["pending"] and judge.new_calls==1
    assert judge.budget.reserved>0
    resumed=AssetBatchJudge(profile_for("NQ1!"),tmp_path,config,lambda *_:pytest.fail("cap bypassed"))
    rows=await classify(updates(1),resumed)
    assert rows[0]["pending"] and resumed.new_calls==0


def test_price_redaction_retains_cause_and_financial_numbers():
    assert protected_text("NASDAQ FELL 2% AFTER FED ANNOUNCED RATE CUT") == "FED ANNOUNCED RATE CUT"
    assert protected_text("NASDAQ FELL 2%") == ""
    assert protected_text("CORE CPI 0.3% VS EXPECTED 0.2%") == "CORE CPI 0.3% VS EXPECTED 0.2%"
    assert protected_text("TRADERS ADD TO BETS ON OCTOBER FED INTEREST-RATE HIKE") == ""
    assert protected_text("US TREASURY 2-YEAR YIELD RISES 10 BASIS POINTS ON DAY TO 4.89%") == ""
    assert protected_text("COREWEAVE CDS HIT 1194 BASIS POINTS AMID DEBT RISKS") == "COREWEAVE CDS HIT 1194 BASIS POINTS AMID DEBT RISKS"


async def test_dry_run_and_cache_only_freeze_sources_without_network(tmp_path,monkeypatch):
    import twits_mcp.major_batch as workflow
    settings=SimpleNamespace(project_root=Path(__file__).resolve().parents[1])
    monkeypatch.setattr(workflow,'cached_messages',lambda *args,**kwargs:(settings,[message(0)]))
    args=SimpleNamespace(instrument='NQ1!',start='2026-10-12',end='2026-10-13',
        output=tmp_path,live=False,cache_only=False,key_file=None,max_cost=1,max_calls=10)
    dry=await workflow.run(args,lambda *_:pytest.fail('dry run contacted network'))
    assert dry['candidate_messages']==1
    assert not (tmp_path/'batch20.sqlite3').exists()
    monkeypatch.setattr(workflow,'cached_messages',lambda *_args,**_kwargs:pytest.fail('frozen source reloaded'))
    args.cache_only=True
    cached=await workflow.run(args,lambda *_:pytest.fail('cache-only contacted network'))
    assert cached['new_api_calls']==0 and cached['counts']=={'pending':1}
    args.end='2026-10-14'
    with pytest.raises(ValueError,match='Frozen recipe'):
        await workflow.run(args)


async def test_review_hold_preserves_minor_judgment_and_checks_source_binding(tmp_path,monkeypatch):
    import json
    import twits_mcp.major_batch as workflow
    settings=SimpleNamespace(project_root=Path(__file__).resolve().parents[1])
    monkeypatch.setattr(workflow,'cached_messages',lambda *args,**kwargs:(settings,[message(0)]))
    args=SimpleNamespace(instrument='NQ1!',start='2026-10-12',end='2026-10-13',output=tmp_path,
        live=True,cache_only=False,key_file=None,max_cost=1,max_calls=10)
    original=await workflow.run(args,lambda payload,_:(answer(payload,consequence='not_material'),{'cost':.001}))
    flags={'source_hash':original['source_hash'],'prompt_hash':original['prompt_hash'],'version':'review-v1',
        'created_at':'2026-10-21T10:00:00Z','flags':[{'id':message(0)['id'],'action':'hold','reason':'Specific report needs adjudication'}]}
    (tmp_path/'review_flags.json').write_text(json.dumps(flags),encoding='utf8')
    args.live=False;args.cache_only=True
    result=await workflow.run(args,lambda *_:pytest.fail('review replay called network'))
    row=json.loads((tmp_path/'decisions.jsonl').read_text())
    assert result['counts']=={'pending':1} and result['counts_before_review']=={'minor':1}
    assert result['new_api_calls']==0 and row['review_previous_judgment']['major'] is False
    assert row['pending_fields']==['review'] and row['decision_source']=='review_hold'
    assert row['classification_available_at']>='2026-10-21T10:00:00Z'
    flags['prompt_hash']='foreign'
    (tmp_path/'review_flags.json').write_text(json.dumps(flags),encoding='utf8')
    with pytest.raises(ValueError,match='Review flags do not match'):
        await workflow.run(args)


def test_validator_version_changes_do_not_invalidate_paid_request_cache(tmp_path,monkeypatch):
    import twits_mcp.major_batch as workflow
    a=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig())
    monkeypatch.setattr(workflow,'VALIDATION_VERSION','test-new-validator')
    b=AssetBatchJudge(profile_for('NQ1!'),tmp_path,JudgeConfig())
    assert a.prompt_hash==b.prompt_hash


async def test_backfill_requires_explicit_mode_and_resumes_frozen_sources(tmp_path,monkeypatch):
    import twits_mcp.major_batch as workflow
    settings=SimpleNamespace(project_root=Path(__file__).resolve().parents[1])
    monkeypatch.setattr(workflow,'cached_messages',lambda *a,**k:(settings,[message(0)]))
    args=SimpleNamespace(instrument='NQ1!',start='2026-08-03',end='2026-10-20',
        output=tmp_path,live=False,cache_only=False,key_file=None,max_cost=1,max_calls=10,
        backfill=False,concurrency=4)
    with pytest.raises(ValueError,match='Pilot'):
        await workflow.run(args)
    args.backfill=True
    plan=await workflow.run(args)
    assert plan['candidate_messages']==1
    monkeypatch.setattr(workflow,'cached_messages',lambda *a,**k:pytest.fail('source reloaded'))
    args.cache_only=True
    result=await workflow.run(args,lambda *_:pytest.fail('network call'))
    assert result['new_api_calls']==0 and result['counts']=={'pending':1}
    args.end='2027-10-20'
    with pytest.raises(ValueError,match='Backfill'):
        await workflow.run(args)
