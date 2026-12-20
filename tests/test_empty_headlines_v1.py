"""Verified empty selections with real shared-reader flags; delivery disabled."""
import copy
from datetime import datetime,timezone
import json
from pathlib import Path
import shutil
import socket
import subprocess
from types import SimpleNamespace

import pytest
from test_message_filter_pipeline import baseline,upgrade,CHANNEL
from twits_mcp import external_jobs as jobs, workflow_settings as settings, message_loader
from twits_mcp import external_empty_headlines_v1 as empty
from twits_mcp import external_headline_recovery_v1 as durable
from twits_mcp.models import ChannelMessage
from worldview_judge import empty_preparation_v1 as verifier

START='2026-12-02T03:00:00Z';END='2026-12-02T04:00:00Z';CUTOFF='2026-06-20T00:00:00Z'


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*args,**kwargs):raise AssertionError('Network/model/process delivery disabled')
    monkeypatch.setattr(socket.socket,'connect',forbidden);monkeypatch.setattr(subprocess,'run',forbidden)
    monkeypatch.setattr(settings,'mark_run_used',forbidden)
    for name in ('execution','execution_v5'):
        module=__import__('llm_backend.'+name,fromlist=['execute']);monkeypatch.setattr(module,'execute',forbidden)


def raw_jsonl(values):return b''.join((json.dumps(r,ensure_ascii=False)+'\n').encode() for r in values)


@pytest.fixture
def parent(tmp_path,baseline,request):
    count=getattr(request,'param',13)
    db,storage,_=upgrade(baseline)
    records=[dict(source_id=1000+n,text=' '.join(jobs.identity((n,k))[:24] for k in range(5)),publication_time=f'2026-12-02T03:{n+1:02}:00Z') for n in range(count)]
    storage.upsert_messages([ChannelMessage(CHANNEL,r['source_id'],datetime.fromisoformat(r['publication_time'].replace('Z','+00:00')),r['text'],1,()) for r in records])
    storage.process_duplicate_pending(CHANNEL)
    filtered=message_loader.load_messages(db,channel_id=CHANNEL,source_name='marketfeed',start=START,end_exclusive=END,selected=records)
    assert len(filtered['messages'])==count
    project=tmp_path/'project';registry=project/'registry';entry=jobs.folder('empty-headlines',registry);run=entry/'run';(run/'inputs').mkdir(parents=True)
    source=project/'input.jsonl';source.write_bytes(raw_jsonl(records));(entry/'sources.jsonl').write_bytes(source.read_bytes());(run/'inputs/original_sources.jsonl').write_bytes(source.read_bytes())
    jobs.write(run/'inputs/message_filter.json',filtered['provenance']);jobs.write(run/'inputs/filter_exclusions.json',filtered['excluded'])
    resources={}
    def add(name,path,content=None):
        dest=run/'settings/files'/path;dest.parent.mkdir(parents=True,exist_ok=True)
        if content is None:shutil.copyfile(jobs.PROJECT/path,dest)
        else:dest.write_bytes(content if isinstance(content,bytes) else settings.encoded(content))
        resources[name]=dict(path=path,sha256=jobs.sha(dest),snapshot='copy',run_path=dest.relative_to(run).as_posix())
        return dest
    add('windgate_judge_runner','worldview_judge/unattended_v29.py');resources['windgate_judge_runner']['version']='light-unattended-runner-v2.18-reference-background'
    add('message_loader','src/twits_mcp/message_loader.py')
    add('judge_dependency_worldview_retrieval_v2','research/llm_benchmarks/worldview_retrieval_v2.py')
    add('judge_dependency_worldview_inflections_v1','research/llm_benchmarks/worldview_inflections_v1.py')
    add('judge_validator','worldview_judge/light_contract_v291.py')
    world=dict(asset='Gold',instrument='GC1!',cutoff_exclusive_utc=CUTOFF,available_at_utc='2026-11-18T11:36:15Z',result=dict(topics=[dict(id='gold',name='Gold',keyword_rules=[[['gold']]])]))
    world_path=add('external_bound_worldview','fixture/world.json',world)
    reference=dict(topics=[dict(name='Gold',subtopics=[])])
    ref=add('external_bound_reference','fixture/reference.json',reference)
    add('external_bound_prefix','fixture/prefix.txt',b'Frozen Gold prompt.\nFROZEN MECHANISM REFERENCE:\n'+json.dumps(reference).encode())
    add('prompt','fixture/prompt.txt',b'Frozen Gold prompt.')
    add('source','fixture/source.json',dict(source='marketfeed',channel_id=CHANNEL))
    add('direct','fixture/direct.json',dict(direct_asset_retrieval=dict(asset='gold',version='fixture-direct-gold',keyword_rules=[[['gold']]])))
    workflow='light-worldview-judge-v2.9.16-draft';contract='light-seven-field-contract-v2.9.1-digest-v3'
    add('bundle','fixture/bundle.json',dict(version=workflow,pending_worldview=dict(selected_reference_sha256=jobs.sha(ref)),validator=dict(sha256=resources['judge_validator']['sha256'],version=contract)))
    asset=dict(source='marketfeed',instrument='GC1!',message_source_resource='source',unattended_bindings=dict(worldview='external_bound_worldview',reference='external_bound_reference',prefix='external_bound_prefix'),
        judge_bundle_resource='bundle',judge_prompt_resource='prompt',direct_gold_resource='direct',prepared_prefix_worldview_sha256=jobs.sha(world_path),prepared_prefix_cutoff_exclusive_utc=CUTOFF,sonnet_backup_enabled=False)
    defaults=dict(backend='zcode_cli',model='GLM-5.3',reasoning='low',output_layout=contract,max_correction_rounds=3)
    config=dict(schema_version=settings.SCHEMA,resources={k:{x:y for x,y in v.items() if x!='run_path'} for k,v in resources.items()},instruments=dict(gold=dict(workflows=dict(worldview_judging=dict(version=workflow,resources=list(resources),defaults=defaults,asset_settings=asset)))))
    digest=settings.configuration_digest(config)
    (project/'config/workflow_configurations').mkdir(parents=True)
    jobs.write(project/'config/workflow_configurations/windgate_gold_glm_v1.json',config)
    resolved=dict(schema_version=settings.SNAPSHOT,workflow='worldview_judging',asset='gold',workflow_version=workflow,configuration_sha256=digest,resources=resources,effective_settings=defaults,asset_settings=asset,
        scope=dict(start_utc=START,end_exclusive_utc=END,input_manifest_path=str(entry/'sources.jsonl'),input_manifest_sha256=jobs.sha(source)))
    jobs.write(run/'settings/active_workflows.json',config);jobs.write(run/'settings/resolved_settings.json',resolved)
    reseal(run)
    routing=dict(matcher='worldview-retrieval-v2-scoped-exclusions',worldview_sha256=jobs.sha(world_path),eligible=count,matched=0,direct_gold_policy='fixture-direct-gold',fallback_only=0,unmatched=count,decisions=[dict(source_id=r['source_id'],topic_ids=[],direct_gold_match=False) for r in records])
    if count:jobs.write(run/'inputs/keyword_retrieval.json',routing)
    jobs.write(run/'preparation_failure.json',dict(error_type='ValueError',message=verifier.EMPTY_FAILURES[0 if count else 1],at_utc='2026-12-02T07:03:12Z'))
    req=dict(schema_version=jobs.VERSION,configuration_id='windgate-gold-glm-v1',request_id='empty-headlines',workflow='worldview_judging',instrument='gold',start_utc=START,end_exclusive_utc=END,evidence_cutoff_exclusive_utc=CUTOFF,
        expected_configuration_sha256=digest,input_bindings=dict(resources={k:v['sha256'] for k,v in resources.items()},sources=dict(path=str(source),sha256=jobs.sha(source)),worldview=dict(worldview_id='gold/fixture',worldview_sha256=jobs.sha(world_path)),background=dict(request_id='background',request_sha256='1'*64,outputs=dict(accepted_background='2'*64))))
    jobs.write(entry/'request.json',req);jobs.write(entry/'effective_request.json',req);jobs.write(entry/'selected_configuration.json',config)
    jobs.write(entry/'receipt.json',dict(state='preparation_failed',request_sha256=jobs.identity(req),error_type='ValueError',error='Selected preparation failed; inspect prepare logs'))
    return SimpleNamespace(project=project,registry=registry,entry=entry,run=run,request=req,count=count,db=db)


def reseal(run):
    folder=run/'settings';jobs.write(folder/'manifest.json',dict(schema_version=settings.SNAPSHOT,files={p.relative_to(folder).as_posix():jobs.sha(p) for p in folder.rglob('*') if p.is_file() and p.name!='manifest.json'}))


def plan(p):return empty.plan(p.request['request_id'],registry=p.registry,project=p.project)['result']


def action(p,name='local-empty-1'):
    value=plan(p)
    return dict(schema_version=jobs.VERSION,recovery_version=empty.VERSION,action_id=name,request_sha256=value['request_sha256'],plan_sha256=value['plan_sha256'],authorization=dict(inference=False,authorized_by='offline fixture only',authorized_at_utc='2026-12-02T07:30:00Z'))


def apply(p,a,after=None):return empty.apply(p.request['request_id'],a,registry=p.registry,project=p.project,after=after)


@pytest.mark.parametrize('parent',[0,13],indirect=True)
def test_verified_empty_inputs_complete_without_model_calls(parent):
    originals={p:p.read_bytes() for p in parent.entry.rglob('*') if p.is_file()}
    p=plan(parent);assert p['raw_input_count']==parent.count and p['eligible']==0
    a=action(parent);response=apply(parent,a);receipt=response['result']
    assert apply(parent,a)==response and all(p.read_bytes()==raw for p,raw in originals.items())
    for output in receipt['outputs']:assert Path(output['path']).read_bytes()==b'' and Path(output['path']).is_relative_to(parent.run)
    view=jobs.inspect_job(parent.request['request_id'],registry=parent.registry,project=parent.project)['result']
    assert view['state']=='completed' and view['computation_complete'] and view['coverage']['complete']
    assert view['preparation_error'] is None
    assert view['counts']==dict(raw_input_count=parent.count,filter_eligible=parent.count,eligible=0,accepted=0,unresolved=0,new_model_calls=0)
    assert view['empty_completion']['forensic']['state']=='preparation_failed'
    assert view['coverage']['completeness']=='local_inputs_only_not_telegram_collection' and not (parent.run/'protocol.json').exists()


@pytest.mark.parametrize('point',['intent','outputs','receipt'])
def test_interrupted_apply_reuses_same_action_and_final_commit_clock(parent,point,monkeypatch):
    a=action(parent);monkeypatch.setattr(settings,'now',lambda:'2026-12-02T08:00:00Z')
    def crash(stage):
        if stage==point:raise RuntimeError('simulated crash')
    with pytest.raises(RuntimeError):apply(parent,a,crash)
    assert bool(empty.effective(parent.run))==(point=='receipt')
    monkeypatch.setattr(settings,'now',lambda:'2026-12-03T08:00:00Z')
    receipt=apply(parent,a)['result'];assert receipt['available_at_utc']==('2026-12-02T08:00:00Z' if point=='receipt' else '2026-12-03T08:00:00Z')


@pytest.mark.parametrize('kind',['missing_input','unready','routing','unknown_flag','wrong_worldview','dispatch','failure'])
def test_gaps_and_other_failures_never_become_empty(parent,kind):
    if kind=='missing_input':(parent.run/'inputs/original_sources.jsonl').unlink()
    elif kind=='unready':(parent.run/'inputs/message_filter.json').unlink()
    elif kind=='routing':
        p=jobs.read(parent.run/'inputs/keyword_retrieval.json');p['decisions'][0]['direct_gold_match']=True;jobs.write(parent.run/'inputs/keyword_retrieval.json',p)
    elif kind=='unknown_flag':
        p=jobs.read(parent.run/'inputs/message_filter.json');p['messages'][0].pop('skip_processing');p['inventory_sha256']=jobs.hashlib.sha256(json.dumps(p['messages'],sort_keys=True,separators=(',',':')).encode()).hexdigest();jobs.write(parent.run/'inputs/message_filter.json',p)
    elif kind=='wrong_worldview':(parent.run/'settings/files/fixture/world.json').write_text('{}')
    elif kind=='dispatch':(parent.run/'requests').mkdir()
    else:jobs.write(parent.run/'preparation_failure.json',dict(error_type='ValueError',message='Filtering absent/stale'))
    with pytest.raises((ValueError,FileNotFoundError)):plan(parent)
    assert not (parent.run/empty.VERSION).exists()


def test_matching_input_is_not_empty(parent):
    records=[json.loads(line) for line in (parent.run/'inputs/original_sources.jsonl').read_bytes().splitlines()]
    # Change routing resources, keeping their snapshot seals internally valid:
    # the existing raw text now genuinely matches, so it must never be accepted empty.
    token=records[0]['text'].split()[0]
    path=parent.run/'settings/files/fixture/world.json';w=jobs.read(path);w['result']['topics'][0]['keyword_rules']=[[[token]]];jobs.write(path,w)
    resolved=jobs.read(parent.run/'settings/resolved_settings.json');resolved['resources']['external_bound_worldview']['sha256']=jobs.sha(path);resolved['asset_settings']['prepared_prefix_worldview_sha256']=jobs.sha(path)
    jobs.write(parent.run/'settings/resolved_settings.json',resolved);reseal(parent.run)
    with pytest.raises(ValueError,match='not empty'):verifier.verify(parent.run,project=parent.project)


def test_stale_action_owner_conflicts_and_duplicate_identity(parent):
    a=action(parent);bad=dict(a,plan_sha256='f'*64)
    with pytest.raises(ValueError,match='CAS'):apply(parent,bad)
    lock=parent.run/'.runner.lock';lock.write_bytes(b'0')
    with durable.lock_file(lock,False):
        with pytest.raises(ValueError,match='owner'):plan(parent)
    apply(parent,a)
    with pytest.raises(ValueError,match='identity'):apply(parent,dict(a,request_sha256='f'*64))
    with pytest.raises(ValueError,match='already committed'):apply(parent,dict(a,action_id='different'))


def test_committed_empty_revision_rejects_artifact_or_input_changes(parent):
    receipt=apply(parent,action(parent))['result'];path=Path(receipt['outputs'][0]['path']);path.write_bytes(b'{}\n')
    with pytest.raises(ValueError,match='hash mismatch'):empty.effective(parent.run)
    path.write_bytes(b'');(parent.entry/'sources.jsonl').write_bytes(b'')
    with pytest.raises(ValueError,match='evidence changed'):empty.effective(parent.run)


@pytest.mark.parametrize('crash_at',[None,'intent','outputs','receipt'])
def test_new_opt_in_request_automatically_completes_and_deduplicates(parent,monkeypatch,crash_at):
    from twits_mcp import published_worldview_binding_v2 as binding
    req=copy.deepcopy(parent.request);req['preparation']=dict(version=verifier.VERSION,sha256=jobs.sha(verifier.__file__))
    backup=parent.project/'template';shutil.copytree(parent.entry,backup)
    assert parent.entry.resolve().is_relative_to(parent.project.resolve());shutil.rmtree(parent.entry)
    def resolve(request,entry,registry,*,project):
        jobs.write(entry/'effective_request.json',request);jobs.write(entry/'selected_configuration.json',jobs.read(backup/'selected_configuration.json'))
        return entry/'selected_configuration.json',request
    calls=[]
    def invoke(module,args,entry,label,*,project):
        calls.append(module);shutil.copytree(backup/'run',entry/'run');return 1
    monkeypatch.setattr(binding,'resolve',resolve);monkeypatch.setattr(jobs,'invoke',invoke)
    if crash_at:
        original_apply=empty.apply
        def crash(stage):
            if stage==crash_at:raise RuntimeError('interrupted new empty preparation')
        with monkeypatch.context() as context:
            context.setattr(empty,'apply',lambda *args,**kwargs:original_apply(*args,**kwargs,after=crash))
            with pytest.raises(RuntimeError):jobs.prepare(req,registry=parent.registry,project=parent.project)
        assert jobs.read(parent.entry/'receipt.json')['state']=='prepared_empty'
    result=jobs.prepare(req,registry=parent.registry,project=parent.project)['result']
    assert result['computation_complete'] and result['counts']['raw_input_count']==13
    assert jobs.prepare(req,registry=parent.registry,project=parent.project)['result']['outputs']==result['outputs']
    assert calls==['twits_mcp.workflow_selection']


def test_schema_and_discovery(parent):
    from jsonschema import Draft202012Validator
    v=Draft202012Validator(jobs.read(jobs.SCHEMA));v.check_schema(v.schema)
    v.validate(empty.plan(parent.request['request_id'],registry=parent.registry,project=parent.project))
    a=action(parent);v.validate(a);v.validate(apply(parent,a));v.validate(jobs.inspect_job(parent.request['request_id'],registry=parent.registry,project=parent.project))
    v.validate(jobs.discover(configuration_id='windgate-gold-glm-v1'))
    fixture=jobs.read(Path(__file__).parent/'fixtures/external_jobs_v1/empty_headlines_v1.json')
    v.validate(fixture['plan']);v.validate(fixture['action'])


def test_explicit_relocation_configuration_witness_completes_empty(parent):
    base=parent.project/'config/workflow_configurations/windgate_gold_glm_v1.json'
    relocated=base.with_name('windgate_gold_glm_v1_publication_pin_v2.json')
    base.rename(relocated)
    p=empty.plan(parent.request['request_id'],registry=parent.registry,project=parent.project)['result']
    assert str(relocated.resolve()) in p['evidence_sha256']
    result=apply(parent,action(parent))['result']
    assert result['computation_complete'] and result['eligible']==0 and result['new_model_calls']==0


def test_relocation_witness_does_not_allow_arbitrary_or_changed_configuration(parent):
    base=parent.project/'config/workflow_configurations/windgate_gold_glm_v1.json'
    relocated=base.with_name('windgate_gold_glm_v1_publication_pin_v2.json')
    original=base.read_bytes();base.unlink();relocated.write_bytes(original+b' ')
    # Whitespace is not configuration content; a semantic change must reject.
    cfg=jobs.read(relocated);cfg['resources']['unexpected']=dict(path='nope',sha256='0'*64,snapshot='copy');jobs.write(relocated,cfg)
    with pytest.raises(ValueError,match='configuration witness'):
        empty.plan(parent.request['request_id'],registry=parent.registry,project=parent.project)


def test_exact_production_plan_is_read_only():
    rid='gold-jun20-reuse-online-v1-headlines-e8cd928a8392ec40c67f'
    if not jobs.folder(rid,jobs.REGISTRY).exists():pytest.skip('local production evidence unavailable')
    p=empty.plan(rid)['result'];assert p['raw_input_count']==p['filter_eligible']==13 and p['eligible']==0
    assert p['original_state']=='preparation_failed' and p['new_model_calls']==0


def test_exact_production_apply_only_in_isolated_clone(tmp_path,monkeypatch):
    rid='gold-jun20-reuse-online-v1-headlines-e8cd928a8392ec40c67f';source=jobs.folder(rid,jobs.REGISTRY)
    if not source.exists():pytest.skip('local production evidence unavailable')
    project=tmp_path/'clone';registry=project/'registry';entry=jobs.folder(rid,registry)
    # Replay the forensic preparation in isolation. A committed production
    # revision embeds production output paths and must not be relocated/resealed.
    # Its original live receipt remains covered by the read-only plan test above.
    shutil.copytree(source,entry,ignore=lambda directory,names:
        {empty.VERSION} if Path(directory)==source/'run' else set())
    (project/'config/workflow_configurations').mkdir(parents=True)
    shutil.copyfile(jobs.PROJECT/'config/workflow_configurations/windgate_gold_glm_v1.json',project/'config/workflow_configurations/windgate_gold_glm_v1.json')
    real=settings.verify_snapshot
    monkeypatch.setattr(settings,'verify_snapshot',lambda run,**kwargs:real(run,project=jobs.PROJECT))
    p=empty.plan(rid,registry=registry,project=project)['result']
    a=dict(schema_version=jobs.VERSION,recovery_version=empty.VERSION,action_id='exact-empty-clone',request_sha256=p['request_sha256'],plan_sha256=p['plan_sha256'],authorization=dict(inference=False,authorized_by='isolated fixture only',authorized_at_utc='2026-12-02T08:00:00Z'))
    result=empty.apply(rid,a,registry=registry,project=project)['result'];assert result['raw_input_count']==13
    assert all(Path(o['path']).stat().st_size==0 for o in result['outputs'])
    view=jobs.inspect_job(rid,registry=registry,project=project)['result'];assert view['computation_complete'] and view['state']=='completed'
    assert jobs.read(entry/'receipt.json')==jobs.read(source/'receipt.json')
    # Read the unchanged downstream verifier, if available, without constructing
    # its service/client or writing in the other project.
    downstream=Path('D:/PY/202607_algo_llm/agent-windgate/src')
    if downstream.exists():
        monkeypatch.syspath_prepend(str(downstream))
        from wind_gate.twits_adapter_v2 import TwitsPipelineAdapter
        adapter=object.__new__(TwitsPipelineAdapter);adapter.project=project;adapter.registry=registry;adapter.records=tmp_path/'adapter-cache'
        adapter.config=dict(max_output_bytes=65536)
        request=jobs.read(entry/'request.json')
        binding=dict(upstream_project=str(project),upstream_registry=str(registry),
            recipe=dict(workflows=dict(worldview_judging=dict(workflow_version=view['workflow_version'],model='GLM-5.3',reasoning='low'))),
            published_worldview_source=view['execution_plan']['worldview_source'])
        adapter._binding=lambda request_id:(request,binding)
        adapter._call=lambda *args,**kwargs:jobs.envelope('outputs',view)
        verified=adapter.read_outputs(rid)
        assert verified['verification']['usable'] and verified['data']==dict(accepted_judgments=[],judgment_provenance=[])
