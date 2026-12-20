import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from worldview_create import evidence_candidates_v3_5 as candidates
from worldview_create import background_reuse_v1 as reuse


def source(mid, text='Gold report'):
    return dict(source_id=f'marketfeed:{mid}', text=text,
                source_text_sha256=hashlib.sha256(text.encode()).hexdigest(),
                publication_time='2023-02-01T10:00:00Z', permalink=f'https://t.me/marketfeed/{mid}')


def decision(row, value='include'):
    return {**row, 'decision':value, 'reason':'Reported fact', 'execution_request_id':'original-request',
            'selection_available_at_utc':'2026-11-11T00:00:00Z'}


def test_reference_gate_keeps_actions_and_leaves_economics_to_model():
    profile={'asset_pattern':r'\bgold\b'}
    for text in ['Russia sold 3.63t of Gold', 'Gold holdings 67.27m oz vs 66.76m oz',
                 'Turkey enforces Gold import quota', 'Gold card visa program', 'Gold 2400 +1%']:
        assert candidates.candidate_reason(text,profile)=='asset_reference_candidate'
    assert candidates.candidate_reason('Oil imports',profile)=='no_asset_mention'
    assert candidates.candidate_reason('Oil imports',{'asset_pattern':r'\boil\b'})=='asset_reference_candidate'


def test_preparation_does_not_readmit_shared_duplicate(tmp_path):
    good=source(1,'Gold import quota'); noise=source(2,'Gold card visa'); other=source(3,'Oil flow')
    skipped=source(4,'Gold import quota copy')
    loaded={'messages':[good,noise,other], 'excluded':[{'source':skipped,'filter':{'duplicate_decision':'skip','duplicate_of_message_id':1}}],
            'provenance':{'counts':{'input':4,'eligible':3,'excluded':1},'policy':{'threshold':.8},'messages':[]}}
    loader=SimpleNamespace(__file__=__file__,load_messages=lambda *a,**kw:loaded)
    profile=tmp_path/'profile.json';profile.write_text(json.dumps(dict(asset_pattern=r'\bgold\b',channel_id=-1001263412188,
        channel='marketfeed',version='test',asset='gold',instrument='GC1!')))
    result=candidates.prepare_candidates(tmp_path/'unused.sqlite','2023-01-01','2024-01-01',tmp_path/'output',profile,_loader=loader)
    rows=[json.loads(line) for line in (tmp_path/'output/candidates.jsonl').read_text().splitlines()]
    assert [r['source_id'] for r in rows]==['marketfeed:1','marketfeed:2']
    assert result['duplicate_count']==1


def test_reuse_preserves_original_judgment_and_availability():
    row=decision(source(1));match=reuse.match_rows([source(1),source(2)],[row],{'run':'old'})
    assert len(match)==1 and match[0]['execution_request_id']=='original-request'
    assert match[0]['selection_available_at_utc']==row['selection_available_at_utc']
    assert match[0]['reused_from']=={'run':'old'}
    with pytest.raises(ValueError,match='differs'):
        reuse.match_rows([source(1,'Changed Gold fact')],[row],{})
    with pytest.raises(ValueError,match='Duplicate'):
        reuse.match_rows([source(1)],[row,row],{})
    with pytest.raises(ValueError,match='incomplete'):
        reuse.match_rows([source(1)],[source(1)],{})


def parent_fixture(tmp_path,monkeypatch,model='GLM-5.3'):
    parent=tmp_path/'old';parent.mkdir();row=decision(source(1))
    (parent/'decisions.jsonl').write_text(json.dumps(row)+'\n')
    summary={'pending':0,'prompt':'generic_asset_v6_2_9_draft','backend':'zcode_cli','model':model,'reasoning':'low',
             'files':{'decisions.jsonl':reuse.selection.sha(parent/'decisions.jsonl')}}
    (parent/'summary.json').write_text(json.dumps(summary))
    manifest=tmp_path/'parents.json';manifest.write_text(json.dumps({'schema':reuse.VERSION,'parents':[
        {'run':'old','summary':'summary.json','summary_sha256':reuse.selection.sha(parent/'summary.json')}]}))
    config=SimpleNamespace(backend='zcode_cli',model='GLM-5.3',reasoning_effort='low')
    run=tmp_path/'new';run.mkdir()
    def verified(path):
        rows=[source(1)] if Path(path).parent==parent else [source(1),source(2)]
        return path,{'scope':{'prompt_sha256':'same-prompt'}},{'sources':rows},config
    monkeypatch.setattr(reuse.selection,'verified',verified)
    return run,manifest,parent


def test_freeze_and_read_reuse_only_compatible_sealed_inputs(tmp_path,monkeypatch):
    run,manifest,parent=parent_fixture(tmp_path,monkeypatch)
    result=reuse.freeze_reuse(run,manifest,project=tmp_path)
    assert (result['reused'],result['new_sources'])==(1,1)
    cached=reuse.read_reuse(run,[source(1),source(2)])
    assert set(cached)=={'marketfeed:1'}
    with (run/'reuse/decisions.jsonl').open('a') as f:f.write(' ')
    with pytest.raises(ValueError,match='artifact changed'):
        reuse.read_reuse(run,[source(1),source(2)])


def test_reuse_rejects_changed_parent_or_model(tmp_path,monkeypatch):
    run,manifest,parent=parent_fixture(tmp_path,monkeypatch,model='GLM-5.3-Flash')
    with pytest.raises(ValueError,match='model contract'):
        reuse.freeze_reuse(run,manifest,project=tmp_path)


@pytest.mark.parametrize('has_new',[False,True])
def test_runner_never_submits_cached_sources(tmp_path,monkeypatch,has_new):
    from worldview_create import background_job_v21 as job
    from llm_backend import relay_backend_v5, relay_stage_transport_v7
    run=tmp_path/'run';run.mkdir()
    for folder in ['settings','selection','processing','reuse']:(run/folder).mkdir()
    scope={'start_utc':'2023-01-01T00:00:00Z','end_exclusive_utc':'2024-01-01T00:00:00Z'}
    (run/'settings/resolved_settings.json').write_text(json.dumps({'scope':scope,'instrument_revision':1}))
    (run/'selection/selection_prompt.txt').write_text('Judge sources')
    (run/'processing/asset_profile.json').write_text(json.dumps({'instrument':'GC1!','channel':'marketfeed','channel_id':-1001263412188}))
    (run/'processing/filter_provenance.json').write_text('{}')
    old=decision(source(1));reuse.selection.write_rows(run/'reuse/decisions.jsonl',[old])
    (run/'reuse/manifest.json').write_text(json.dumps({'version':reuse.VERSION,'reused':1,
        'decisions_sha256':reuse.selection.sha(run/'reuse/decisions.jsonl')}))
    sources=[source(1)]+([source(2)] if has_new else [])
    config=SimpleNamespace(backend='zcode_cli',model='GLM-5.3',reasoning_effort='low')
    protocol={'project':str(tmp_path),'version':job.VERSION,'relay_backend':{},'scheduler_policy':{},'api_transport':'python_api',
              'effective_settings':{'max_connect_attempts':3},'max_corrections':3,'worker_ceiling':10,
              'workflow_version':'generic_asset_v6_2_9_draft','start_utc':scope['start_utc'],'end_exclusive_utc':scope['end_exclusive_utc']}
    (run/'protocol.json').write_text(json.dumps(protocol))
    monkeypatch.setattr(job,'verify',lambda r:protocol)
    monkeypatch.setattr(job.settings,'mark_run_used',lambda *a,**kw:None)
    monkeypatch.setattr(job.selection,'verified',lambda p:(p,{'batch_size':20},{'sources':sources},config))
    monkeypatch.setattr(relay_backend_v5,'key_path',lambda *a:tmp_path/'unused')
    monkeypatch.setattr(relay_stage_transport_v7,'ZCodeCLI',lambda **kw:object())
    submitted=[]
    def execute(config,messages,*,root,**kwargs):
        payload=json.loads(messages[1]['content']);submitted.extend(x['source_id'] for x in payload['sources'])
        assert submitted==[2]
        folder=root/'requests/newrequest/attempt';folder.mkdir(parents=True)
        (folder/'response_text.txt').write_text(json.dumps({'results':[{'id':2,'reason':'mechanism_evidence: Reported Gold purchase','decision':'include'}]}))
        return SimpleNamespace(record={'request_id':'newrequest','available_at_utc':'2026-12-02T00:00:00Z',
            'attempt':{'http_status':200,'delivery_status':'http_response_received'}})
    result=job.process(run,execute_fn=execute)
    assert result['pending']==0 and result['reused_count']==1
    assert result['newly_judged_count']==int(has_new)
    assert submitted==([2] if has_new else [])
    rows=reuse.selection.rows(run/'decisions.jsonl')
    assert rows[0]['execution_request_id']=='original-request'
    assert rows[0]['selection_available_at_utc']==old['selection_available_at_utc']


@pytest.mark.parametrize('alter_cached',[False,True])
def test_combined_publication_validation_is_read_only_and_preserves_cache(tmp_path,monkeypatch,alter_cached):
    from twits_mcp import background_promotion_v2 as publisher
    from worldview_create import background_job_v21 as job
    from llm_backend.files import digest
    run=tmp_path/'run';run.mkdir()
    for folder in ['consolidated','processing','selection','reuse']:(run/folder).mkdir()
    original=decision(source(1));original['reused_from']={'run':'old'}
    reuse.selection.write_rows(run/'reuse/decisions.jsonl',[original])
    (run/'reuse/manifest.json').write_text(json.dumps({'version':reuse.VERSION,'reused':1,'parents':[],
        'decisions_sha256':reuse.selection.sha(run/'reuse/decisions.jsonl')}))
    row=dict(original)
    if alter_cached:row['selection_available_at_utc']='2026-12-02T00:00:00Z'
    reuse.selection.write_rows(run/'consolidated/decisions.jsonl',[row])
    (run/'consolidated/pending.jsonl').write_text('')
    reuse.selection.write_rows(run/'processing/candidates.jsonl',[source(1)])
    filters={'loader_version':'test','counts':{'input':1},'policy_hash':'p','build_id':'b',
        'policy':{'digest_filter':'test','threshold':.8,'window_minutes':120}}
    prepared={'files':{'candidates.jsonl':reuse.selection.sha(run/'processing/candidates.jsonl')},'message_filter':filters}
    (run/'processing/manifest.json').write_text(json.dumps(prepared))
    inputs={'sources':[source(1)]};(run/'selection/inputs.json').write_text(json.dumps(inputs))
    (run/'selection/manifest.json').write_text(json.dumps({'input_hash':digest(inputs),
        'prepared_manifest_sha256':reuse.selection.sha(run/'processing/manifest.json')}))
    scope={'start_utc':'2023-01-01T00:00:00Z','end_exclusive_utc':'2024-01-01T00:00:00Z'}
    frozen={'asset':'gold','workflow':'asset_background','workflow_version':'generic_asset_v6_2_9_draft',
        'scope':scope,'instrument_revision':1,'effective_settings':{'backend':'zcode_cli','model':'GLM-5.3','reasoning':'low'}}
    summary={'prompt':frozen['workflow_version'],'scope':scope,'settings_revision':1,'pending':0,
        'backend':'zcode_cli','model':'GLM-5.3','reasoning':'low','reused_count':1,'newly_judged_count':0,
        'pipeline_version':job.VERSION,'files':{name:reuse.selection.sha(run/'consolidated'/name) for name in ['decisions.jsonl','pending.jsonl']}}
    (run/'consolidated/summary.json').write_text(json.dumps(summary))
    monkeypatch.setattr(job,'verify',lambda path:None)
    monkeypatch.setattr(publisher.settings,'verify_snapshot',lambda *a,**kw:frozen)
    if alter_cached:
        with pytest.raises(ValueError,match='Reused judgment was changed'):
            publisher.publish(run,'v4-test',reason='offline',project=tmp_path,dry_run=True)
    else:
        result=publisher.publish(run,'v4-test',reason='offline',project=tmp_path,dry_run=True)
        assert result['status']=='validated_not_published'
        assert result['descriptor']['pipeline_version']==job.VERSION
        assert result['descriptor']['lineage']['newly_judged_count']==0
    assert not (tmp_path/publisher.store.INDEX).exists()
