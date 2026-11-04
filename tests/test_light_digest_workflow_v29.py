from copy import deepcopy
import hashlib
import json
from pathlib import Path

import pytest

from research.llm_benchmarks.worldview_inflections_v1 import compiled
from worldview_judge import light_contract_v29 as contract
from worldview_judge import light_digest_pipeline_v1 as pipeline
from worldview_judge.light_contract_v27 import partition as previous_partition

PROJECT=Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def historical_v1_policy(monkeypatch):
    """This file preserves the original v2.9/v1 experiment's expectations."""
    from worldview_create.digest_filter_v1 import digest_exclusion_reason
    monkeypatch.setattr(pipeline, 'digest_exclusion_reason', digest_exclusion_reason)
    monkeypatch.setattr(contract, 'digest_exclusion_reason', digest_exclusion_reason)


def source(ident=123,text='Original event\nFull text.'):
    return {'source_id':f'marketfeed:{ident}','text':text}


def judgment(**updates):
    value={'source_id':123,'text':source()['text'],'topics':['Monetary'],
        'reason':'Reported fact and applicable mechanism.','direction':'positive',
        'kind':'driver_information','strength':'medium'}
    value.update(updates)
    return value


def check(row,sources=None):
    return contract.partition({'results':[row]},sources or [source()],{'Monetary'})


def test_excluded_is_a_complete_seven_field_result_not_pending():
    value=judgment(topics=[],direction='unclear',kind='excluded',strength=None)
    good,errors,extras=check(value)
    assert not errors and not extras
    assert list(good[0]['judgment'])==contract.FIELDS
    assert previous_partition({'results':[value]},[source()],{'Monetary'})[1]


@pytest.mark.parametrize('updates',[{'topics':['Monetary']},{'direction':'positive'},
    {'strength':'low'},{'strength':'high'},{'strength':'pending'},{'reason':''}])
def test_excluded_has_no_grade_topics_or_direction(updates):
    value=judgment(topics=[],direction='unclear',kind='excluded',strength=None)
    value.update(updates)
    assert check(value)[1]


@pytest.mark.parametrize('kind,strength,topics,direction',[
    ('driver_information','high',['Monetary'],'mixed'),
    ('driver_information','medium',['Monetary'],'positive'),
    ('driver_information','low',['Monetary'],'unclear'),
    ('price_only',None,[],'unclear'),('unrelated',None,[],'unclear'),
    ('uncertain','pending',[],'unclear')])
def test_existing_kind_semantics_unchanged(kind,strength,topics,direction):
    value=judgment(kind=kind,strength=strength,topics=topics,direction=direction)
    new=check(value)
    old=previous_partition({'results':[value]},[source()],{'Monetary'})
    assert new[0] and new[0]==old[0]


def test_known_digest_cannot_be_accepted_as_driver_if_gate_bypassed():
    text='Market News Digest\nGold rises after CPI.'
    assert check(judgment(text=text),[source(text=text)])[1]
    assert check(judgment(text=text,kind='excluded',topics=[],direction='unclear',strength=None),[source(text=text)])[0]


def test_gate_precedes_all_lanes_and_control_sampling(monkeypatch):
    ident=next(i for i in range(10000) if int(hashlib.sha256(str(i).encode()).hexdigest(),16)%100==0)
    def never_match(*args):
        raise AssertionError('Digest must be excluded before matching')
    monkeypatch.setattr(pipeline,'hits',never_match)
    raw=[(ident,'2025-10-20T12:00:00Z','Market News Digest\nNo asset mention'),
         (ident+10000,'2025-10-20T12:00:00Z','Market News Digest\nGold rallies')]
    result=pipeline.select_sources(raw,[],{},'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z')
    assert not result['selected'] and not result['new']
    assert len(result['excluded_sources'])==2
    assert all(r['lane']=='excluded_digest' for r in result['audit'])


def test_event_without_gold_or_observed_move_still_passes_worldview_lane():
    rules=compiled([{'id':'rates','keyword_rules':[[['Fed'],['cuts']]]}])
    raw=[(1,'2025-10-20T12:00:00Z','Fed cuts the policy rate by25basis points.')]
    result=pipeline.select_sources(raw,rules,{},'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z')
    assert len(result['new'])==1 and result['new'][0]['lane']=='worldview_rules'


def test_reuse_and_direct_batch_paths_cannot_reintroduce_digest():
    digest=source(1,'Market News Digest\nGold rises after CPI.')
    standalone=source(2,'Gold slips as markets digest the Fed decision.')
    accepted={1:{'source_id':1,'text':digest['text'],'original_judge_version':'v2.8'},
              2:{'source_id':2,'text':standalone['text'],'original_judge_version':'v2.8'}}
    before=deepcopy(accepted)
    result=pipeline.select_sources([],[],accepted,'2025-10-20T00:00:00Z','2025-10-21T00:00:00Z')
    assert result['reused']=={2:accepted[2]} and len(result['excluded_reuse'])==1
    batches,excluded=pipeline.batch_sources([digest,standalone])
    assert batches==[{'sources':[{'source_id':2,'text':standalone['text']}]}]
    assert len(excluded)==1 and accepted==before


def test_id_and_text_guards_preserved_in_local_recovery_and_corrections():
    value=judgment(kind='excluded',topics=[],direction='unclear',strength=None,text='Wrong echo')
    raw=json.dumps({'results':[value]})
    result=pipeline.recover(raw,[source()],{'Monetary'})
    assert result['valid'][0]['judgment']['kind']=='excluded' and result['valid'][0]['text_echo_recovery']
    assert pipeline.recover(raw,[source()],{'Monetary'},require_echo_match=True)['errors']
    assert pipeline.recover(json.dumps({'results':[judgment(source_id=124)]}),[source()],{'Monetary'})['errors']
    assert pipeline.recover(json.dumps({'results':[judgment(),judgment()]}),[source()],{'Monetary'})['errors']


def test_round_barrier_and_excluded_accepted_semantic_held_never_retry():
    sources=[source(i,'Market News Digest\nGold rose.' if i==1 else f'Original event{i}') for i in range(1,6)]
    errors={i:'technical issue' for i in range(1,6)}
    accepted={2:{'kind':'excluded'},3:{'kind':'uncertain'}}
    with pytest.raises(ValueError,match='Finish every planned batch'):
        pipeline.eligible_corrections(sources,accepted,errors,{4:{}},[0,1],[0])
    pending,excluded=pipeline.eligible_corrections(sources,accepted,errors,{4:{}},[0,1],[0,1])
    assert pending=={5:'technical issue'} and len(excluded)==1


def test_new_prompt_keeps_grade_blocks_and_source_only_layout():
    root=PROJECT/'config/worldview_judging'
    old=(root/'light_worldview_judge_v2_8_draft.txt').read_text(encoding='utf8')
    new=(root/'light_worldview_judge_v2_9_draft.txt').read_text(encoding='utf8')
    for left,right in [('High:','Medium:'),('Medium:','Low:'),('Low:','Preserve meaningful Medium information')]:
        assert old.split(left,1)[1].split(right,1)[0]==new.split(left,1)[1].split(right,1)[0]
    assert 'Exclude multi-story news digests and broad market roundups' in new
    assert 'including multiline/digest passages' not in new
    assert 'including multiline asset-focused reports' in new
    assert 'kind: driver_information / price_only / unrelated / uncertain / excluded.' in new
    assert contract.FIELDS==['source_id','text','topics','reason','direction','kind','strength']


def test_prepared_pair_and_dependency_pins_reference_unchanged_worldview():
    root=PROJECT/'config/worldview_judging'
    bundle=json.loads((root/'light_worldview_judge_v2_9_draft.json').read_text())
    old=PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_5_4_reviewed_20251020_v1'
    prior=(root/'light_worldview_judge_v2_8_draft.txt').read_text(encoding='utf8').rstrip()
    current=(root/'light_worldview_judge_v2_9_draft.txt').read_text(encoding='utf8').rstrip()
    paired=(root/bundle['prepared_pair']['system_prompt_path']).read_text(encoding='utf8')
    assert paired.startswith(current)
    assert paired[len(current):]==(old/'judge_system_prompt.txt').read_text(encoding='utf8')[len(prior):]
    assert bundle['prepared_pair']['worldview_sha256']==hashlib.sha256((old/'worldview.json').read_bytes()).hexdigest()
    assert bundle['validator']['sha256']==hashlib.sha256((PROJECT/bundle['validator']['path']).read_bytes()).hexdigest()
    assert bundle['status']=='draft_prepared_not_model_tested'
    workflow=json.loads((root/'light_digest_workflow_v1.json').read_text())
    assert workflow['pipeline_sha256']==hashlib.sha256((PROJECT/workflow['pipeline_path']).read_bytes()).hexdigest()
    assert workflow['new_llm_calls']==0 and workflow['saved_runs_modified'] is False


def test_frozen_current_selection_replay_drops_only_12_digest_ids():
    root=PROJECT/'worldview_judge/results/gold/gold_light_judge28_world254reviewed_20251020_20260220_low_20261028_v3'
    read=lambda name:[json.loads(s) for s in (root/name).read_text(encoding='utf8').splitlines()]
    # These are immutable source/input files,never runtime checkpoints.
    names=['retrieval_audit.jsonl','retrieval_rules.json','selected_sources.jsonl','reused_600_judgments.jsonl']
    hashes={name:hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}
    audit=read('retrieval_audit.jsonl')
    raw=[(int(r['source_id'].split(':')[-1]),r['publication_time'],r['text']) for r in audit]
    rules=compiled(json.loads((root/'retrieval_rules.json').read_text())['topics'])
    accepted={r['source_id']:r for r in read('reused_600_judgments.jsonl')}
    result=pipeline.select_sources(raw,rules,accepted,'2025-10-20T00:00:00Z','2026-02-21T00:00:00Z')
    previous={r['source_id'] for r in read('selected_sources.jsonl')}
    current={r['source_id'] for r in result['selected']}
    assert len(previous)==9735 and len(current)==9723
    excluded_ids={r['source_id'] for r in result['excluded_sources']}
    assert previous-current==excluded_ids & previous
    assert len(excluded_ids & previous)==12 and len(result['excluded_reuse'])==3
    assert len(result['reused'])==597 and len(result['new'])==9274
    assert all(result['reused'][sid]==accepted[sid] for sid in result['reused'])
    assert all(hashlib.sha256((root/name).read_bytes()).hexdigest()==value for name,value in hashes.items())
