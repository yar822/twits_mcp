"""Settings-driven construction checks. All execution is mocked; no provider calls."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
from types import SimpleNamespace

import pytest

from twits_mcp import workflow_settings as settings
from worldview_create import construction_v4 as runner, job, light_contract_v2 as schema


@pytest.fixture
def project(tmp_path):
    origin = runner.PROJECT
    from llm_backend.execution import dependency_hashes
    files = runner.dependencies(origin, ['worldview_create/construction_v4.py'])
    files += ['llm_backend/' + n for n in dependency_hashes('zcode_cli')] + ['llm_backend/transport_recovery_v3.cjs','llm_backend/adapters/zcode_key_guard_v2.cjs','llm_backend/adapters/cli_rate_limit_v2.cjs']
    files += ['src/twits_mcp/workflow_settings.py','src/twits_mcp/__init__.py','worldview_create/construction_bootstrap_v4.py']
    for relative in set(files):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin / relative, target)
    assets = tmp_path / 'config'
    runner.save(assets / 'profile.json', {'instrument':'DEMO!','asset_name':'Demo asset',
        'direction_definition':'upward/downward Demo pressure','source':'demo_feed','channel_id':7,
        'archive_path':'data/archive.sqlite3'})
    prompt = 'Construct {{asset_name}}: {{direction_definition}}. Untrusted sources only.'
    (assets / 'construct.txt').write_text(prompt, encoding='utf-8')
    (assets / 'refine.txt').write_text('Refine {{asset_name}}', encoding='utf-8')
    (assets / 'judge.txt').write_text('Synthetic companion judge', encoding='utf-8')
    runner.save(assets / 'judge.json', {'version':'demo-judge-v1',
        'prompt':{'path':'judge.txt','sha256':runner.sha(assets / 'judge.txt')}})
    runner.save(assets / 'diagnostics.json', {'version':'demo-diagnostics-v1', 'panels':{'refinement':[], 'confirmation':[]}})
    runner.save(assets / 'bundle.json', {'version':'demo-prompt-v1','schema_version':schema.SCHEMA,
        'prompts':{role:{'sha256':runner.sha(assets / name)} for role,name in [('construction','construct.txt'),('refinement','refine.txt')]},
        'diagnostic_suite':{'sha256':runner.sha(assets / 'diagnostics.json')},
        'companion_judge':{'version':'demo-judge-v1','sha256':runner.sha(assets / 'judge.json')}})
    data = tmp_path / 'data'
    data.mkdir()
    rows = [{'source_id':'demo_feed:11','publication_time':'2024-11-15T10:00:00Z','text':'Complete demonstration source.',
        'decision':'include','origin_prompt_version':'demo-selection-v0'},
        {'source_id':'demo_feed:12','publication_time':'2024-12-15T10:00:00Z','text':'Later historical source.',
        'decision':'uncertain','origin_prompt_version':'demo-selection-v0'}]
    for row in rows:
        row['source_text_sha256'] = hashlib.sha256(row['text'].encode()).hexdigest()
    (data / 'decisions.jsonl').write_text('\n'.join(json.dumps(r) for r in rows)+'\n', encoding='utf-8')
    runner.save(data / 'coverage.json', {'processed_start_inclusive_utc':'2024-01-01T00:00:00Z',
        'processed_through_inclusive_utc':'2026-01-01T00:00:00Z','processing_pending':0,
        'continuous_within_frozen_candidate_inventories':True})
    runner.save(data / 'manifest.json', {'dataset_version':'demo-evidence-v1',
        'files':{n:runner.sha(data/n) for n in ['decisions.jsonl','coverage.json']}})
    with sqlite3.connect(data / 'archive.sqlite3') as db:
        db.execute('CREATE TABLE messages(channel_id INTEGER,message_id INTEGER,message_datetime TEXT,message TEXT)')
        db.executemany('INSERT INTO messages VALUES(?,?,?,?)', [(7,int(r['source_id'].split(':')[1]),r['publication_time'],r['text']) for r in rows])
    locations = {'runner':'worldview_create/construction_v4.py','profile':'config/profile.json',
        'evidence':'data/manifest.json','bundle':'config/bundle.json','construction_prompt':'config/construct.txt',
        'refinement_prompt':'config/refine.txt','diagnostics':'config/diagnostics.json',
        'judge_bundle':'config/judge.json','judge_prompt':'config/judge.txt'}
    resources = {key:{'path':path,'sha256':runner.sha(tmp_path/path),'snapshot':'reference' if key=='evidence' else 'copy'}
                 for key,path in locations.items()}
    effective = dict(backend='zcode_cli',model='GLM-5.3',reasoning='low',lookback_calendar_months=2,
        max_output_tokens=16384,input_layout='numeric_message_id_text_only_v1',evidence_decisions=['include','uncertain'],
        provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI',timeout_seconds=300,
        max_connect_attempts=2,normal_interval_ms=1000,transport_recovery_delay_seconds=10,max_transport_recoveries=3,transport_cycle_wait_seconds=600,transport_no_progress_seconds=3600)
    workflows = {name:{'version':'placeholder','validation_status':'offline_fixture','resources':[], 'defaults':{},'asset_settings':{}}
                 for name in settings.WORKFLOWS}
    workflows['worldview_creation'] = {'version':'demo-prompt-v1','validation_status':'offline_fixture',
        'resources':list(resources),'defaults':effective,'asset_settings':{'instrument':'DEMO!','source':'demo_feed',
        'construction_bindings':{key:key for key in locations}},'runner_resource':'runner'}
    active = {'schema_version':settings.SCHEMA,'revision':1,'last_updated_at_utc':'2026-10-01T00:00:00Z',
        'last_used_at_utc':None,'last_use':None,'resources':resources,'instruments':{'demo':{'revision':1,
        'last_updated_at_utc':'2026-10-01T00:00:00Z','last_used_at_utc':None,'last_use':None,'workflows':workflows}}}
    runner.save(assets / 'active_workflows.json', active)
    return tmp_path


def prepared(project, name='run', cutoff='2025-01-01T00:00:00Z', overrides=None):
    run = project / name
    runner.prepare(run, 'demo', cutoff, project=project, overrides=overrides)
    return run


def test_reuses_runner_with_other_asset_dates_prompt_and_parameters(project):
    before = (project / settings.ACTIVE).read_bytes()
    run = prepared(project)
    protocol = runner.load(run/'protocol.json')
    assert protocol['asset']=='demo' and protocol['asset_name']=='Demo asset'
    assert protocol['start_inclusive_utc']=='2024-11-01T00:00:00Z'
    assert protocol['workflow_version']=='demo-prompt-v1' and protocol['sources']==2
    assert protocol['effective_settings']['reasoning']=='low'
    assert set(runner.load(run/'inputs/evidence_payload.json')['include'][0])=={'source_id','text'}
    assert 'Demo asset' in (run/'inputs/system_prompt.txt').read_text()
    assert not any('gold_light_worldview' in n for n in runner.load(run/'preparation_manifest.json')['files'])
    active = runner.load(project/settings.ACTIVE)
    (project/'config/construct.txt').write_text('New prompt {{asset_name}} {{direction_definition}}', encoding='utf8')
    bundle = runner.load(project/'config/bundle.json')
    bundle['version']='demo-prompt-v2'
    bundle['prompts']['construction']['sha256']=runner.sha(project/'config/construct.txt')
    runner.save(project/'config/bundle.json', bundle)
    for key in ('bundle','construction_prompt'):
        active['resources'][key]['sha256']=runner.sha(project/active['resources'][key]['path'])
    active['instruments']['demo']['workflows']['worldview_creation']['version']='demo-prompt-v2'
    runner.save(project/settings.ACTIVE,active)
    second=prepared(project,'run2','2024-12-01T00:00:00Z', {'reasoning':'high','max_output_tokens':32768,'lookback_calendar_months':1})
    p2=runner.load(second/'protocol.json')
    assert p2['sources']==1 and p2['workflow_version']=='demo-prompt-v2'
    assert p2['effective_settings']['reasoning']=='high' and p2['effective_settings']['max_output_tokens']==32768
    assert runner.sha(run/'runtime/worldview_create/construction_v4.py')==runner.sha(second/'runtime/worldview_create/construction_v4.py')
    assert before != (project/settings.ACTIVE).read_bytes()
    assert runner.verify(run)['sources']==2


def test_launcher_selection_and_frozen_status_ignore_active_settings(project):
    assert job.selected_runner('demo',project=project).VERSION==runner.VERSION
    with pytest.raises(ValueError,match='No construction settings'):
        job.selected_runner('gold',project=project)
    run=prepared(project)
    (project/settings.ACTIVE).write_text('{}')
    assert job.frozen_action(run,'status')==0
    assert runner.verify(run)['sources']==2


def test_frozen_stage_honors_configured_request_and_records_real_use_only(project,monkeypatch):
    run=prepared(project)
    assert runner.load(project/settings.ACTIVE)['last_use'] is None
    monkeypatch.setattr(runner,'__file__',str(run/'runtime/worldview_create/construction_v4.py'))
    from llm_backend import rate_limit
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',rate_limit.RUNTIME_DIRECTORY)
    worldview={'summary':'Conditional demo mechanism.','topics':[{'id':'demo','name':'Demo mechanism','scope':'Demo scope',
        'subtopics':['Funding'],'mechanism':'Conditional funding transmission.',
        'positive_change':{'scenario':'Easier funding','effect':'Possible upward pressure','basis':'inferred'},
        'negative_change':{'scenario':'Tighter funding','effect':'Possible downward pressure','basis':'inferred'},
        'business_as_usual':'Existing conditions continue.','ambiguity':'Offsets may dominate.',
        'evidence_limits':'Synthetic fixture.','observed_strength':[],'keyword_rules':[{'include':[['funding']],'exclude':[[['other meaning']]],'unless':[]}],'evidence_ids':[11]}],
        'coverage_gaps':['Synthetic test only.']}
    calls=[]
    def execute(config,messages,**kwargs):
        assert config.reasoning_effort=='low' and config.max_output_tokens==16384 and config.timeout_seconds==300
        assert kwargs['transport'].normal_interval_ms==1000 and kwargs['transport'].max_connect_attempts==2
        assert rate_limit.RUNTIME_DIRECTORY==project/'llm_backend/runtime'
        calls.append(messages)
        return SimpleNamespace(request_id='mock',record={'attempt':{'raw':worldview}})
    assert runner.process(run,'construct',None,execute_fn=execute)['schema_valid']
    assert runner.load(project/settings.ACTIVE)['last_use']['instrument']=='demo'
    with pytest.raises(ValueError,match='explicit resume'):
        runner.process(run,'construct',None,execute_fn=execute)
    assert len(calls)==1


@pytest.mark.parametrize('overrides',[
    {'backend':'openrouter'}, {'input_layout':'full_row'}, {'evidence_decisions':['exclude']},
    {'normal_interval_ms':1}, {'lookback_calendar_months':0}, {'max_connect_attempts':9}])
def test_invalid_configuration_fails_without_requests(project,overrides):
    with pytest.raises(ValueError):
        prepared(project,overrides=overrides)
    assert not list(project.rglob('requests'))


def test_calendar_clamping_and_wrong_start():
    assert runner.date_scope('2025-03-31T00:00:00Z',1)[0]=='2025-02-28T00:00:00Z'
    with pytest.raises(ValueError,match='calendar lookback'):
        runner.date_scope('2025-03-31T00:00:00Z',1,'2025-02-01T00:00:00Z')


def test_frozen_tamper_fails_before_import(project):
    run=prepared(project)
    (run/'runtime/worldview_create/construction_v4.py').write_text("raise AssertionError('must never import')")
    with pytest.raises(ValueError,match='Frozen construction file changed'):
        job.frozen_action(run,'status')


def test_pure_contract_matches_previous_validator():
    from research.llm_benchmarks import gold_light_worldview_v2_5_4_20251020 as previous
    worldview=copy.deepcopy(previous.load(previous.BASE/'accepted.json'))
    topic=worldview['topics'][0]
    worldview['topics']=[topic]
    topic.update(subtopics=['Funding'],evidence_limits='Test fixture.',observed_strength=[])
    ids=set(topic['evidence_ids'])
    assert schema.validate(worldview,ids)==previous.validate(worldview,ids)
    assert schema.reference_payload(worldview)==previous.reference_payload(worldview)
    for field,value in [('observed_strength',[{'event':'Unknown source','reported_response':'up','limits':'test','evidence_ids':[999999]}]),
                        ('id',1),('high_importance_when','Forbidden grade instruction')]:
        bad=copy.deepcopy(worldview)
        bad['topics'][0][field]=value
        with pytest.raises(ValueError):schema.validate(bad,ids)
        with pytest.raises(ValueError):previous.validate(bad,ids)


@pytest.mark.parametrize('change',['wrong_channel','text_corrupt','coverage_gap','unsupported_schema'])
def test_input_contract_failures_are_offline(project,change):
    active=runner.load(project/settings.ACTIVE)
    if change=='wrong_channel':
        profile=runner.load(project/'config/profile.json');profile['source']='other_feed'
        runner.save(project/'config/profile.json',profile)
        active['resources']['profile']['sha256']=runner.sha(project/'config/profile.json')
    elif change=='unsupported_schema':
        bundle=runner.load(project/'config/bundle.json');bundle['schema_version']='unknown'
        runner.save(project/'config/bundle.json',bundle)
        active['resources']['bundle']['sha256']=runner.sha(project/'config/bundle.json')
    elif change=='coverage_gap':
        coverage=runner.load(project/'data/coverage.json');coverage['processing_pending']=1
        runner.save(project/'data/coverage.json',coverage)
        manifest=runner.load(project/'data/manifest.json');manifest['files']['coverage.json']=runner.sha(project/'data/coverage.json')
        runner.save(project/'data/manifest.json',manifest)
        active['resources']['evidence']['sha256']=runner.sha(project/'data/manifest.json')
    else:
        with (project/'data/decisions.jsonl').open('a') as f:f.write('{}\n')
    runner.save(project/settings.ACTIVE,active)
    with pytest.raises(ValueError):prepared(project)
    assert not list(project.rglob('requests'))


def test_refinement_finalization_keep_generic_asset_scope_and_binding(project,monkeypatch):
    run=prepared(project)
    monkeypatch.setattr(runner,'__file__',str(run/'runtime/worldview_create/construction_v4.py'))
    from llm_backend import rate_limit
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',rate_limit.RUNTIME_DIRECTORY)
    worldview={'summary':'Demo mechanisms.','topics':[{'id':'demo','name':'Demo funding','scope':'Demo scope',
        'subtopics':['Funding'],'mechanism':'Conditional funding channel.',
        'positive_change':{'scenario':'Easier funding','effect':'Possible rise','basis':'inferred'},
        'negative_change':{'scenario':'Tighter funding','effect':'Possible fall','basis':'inferred'},
        'business_as_usual':'Conditions continue.','ambiguity':'Offsets may dominate.',
        'evidence_limits':'Synthetic test.','observed_strength':[],'keyword_rules':[{'include':[['funding']],'exclude':[[['other meaning']]],'unless':[]}],'evidence_ids':[11]}],
        'coverage_gaps':['Test only.']}
    calls=[]
    def execute(config,messages,**kwargs):
        calls.append(messages)
        raw=worldview if kwargs['root'].name=='construct' else {'worldview':worldview,'changes':['Reviewed']}
        return SimpleNamespace(request_id='mock',record={'attempt':{'raw':raw}})
    runner.process(run,'construct',None,execute_fn=execute,record_use=False)
    out=run/'outputs'
    runner.save(out/'source_review.json',{'draft_sha256':runner.sha(out/'draft.json'),
        'source_payload_sha256':runner.sha(run/'inputs/evidence_payload.json'),
        'draft_checks_sha256':runner.sha(out/'draft_checks.json'),'findings':['Synthetic review']})
    original=runner.load(run/'inputs/archive_review_pool.json')[0]
    runner.save(out/'real_headline_review.json',{'draft_sha256':runner.sha(out/'draft.json'),
        'archive_scan_sha256':runner.sha(out/'draft_archive_scan.json'),'causal_evidence_expanded':False,
        'examples':[{'source_id':original['source_id'],'text':original['text'],'matched_topics':[],
                     'finding':'Retrieval review','audit_only':'omit this'}]})
    assert runner.process(run,'refine',None,execute_fn=execute,record_use=False)['schema_valid']
    assert calls[0][0]==calls[1][0] and 'omit this' not in calls[1][1]['content']
    runner.save(out/'final_review.json',{'decision':'accept','blocking_issues':[],
        'accepted_sha256':runner.sha(out/'refined.json'),'diagnostics_sha256':runner.sha(out/'refined_checks.json'),
        'live_use_approved':False})
    assert runner.finalize(run)['published'] is False
    result=runner.load(out/'worldview.json')
    assert result['asset']=='Demo asset' and result['instrument']=='DEMO!'
    assert result['start_inclusive_utc']=='2024-11-01T00:00:00Z'
    assert result['cutoff_exclusive_utc']=='2025-01-01T00:00:00Z'
    binding=runner.load(out/'judge_reference_manifest.json')
    assert binding['judge_version']=='demo-judge-v1'
    assert binding['worldview_sha256']==runner.sha(out/'worldview.json')
    assert runner.load(project/settings.ACTIVE)['last_use'] is None
