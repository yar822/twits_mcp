"""Finite real preparation graph on temporary SQL; all delivery is disabled."""
import copy
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from test_message_filter_pipeline import baseline, upgrade, CHANNEL
from twits_mcp import external_jobs as jobs, workflow_settings as settings, workflow_selection as selection
from twits_mcp.models import ChannelMessage
from worldview_create import background_job as background, construction_v16 as constructor
from worldview_judge import unattended_v28 as judge


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*args, **kwargs):raise AssertionError('Model/message/process delivery disabled')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(jobs.subprocess, 'run', forbidden)
    monkeypatch.setattr(settings, 'mark_run_used', forbidden)


@pytest.fixture
def project(tmp_path, baseline, monkeypatch):
    db, storage, _ = upgrade(baseline)
    storage.upsert_messages([ChannelMessage(CHANNEL, 4, datetime(2026,1,2,12,tzinfo=timezone.utc),
                                           'Gold climbed after a new policy announcement.', 1, ())])
    assert storage.process_duplicate_pending(CHANNEL)['status'] in ('current', 'idle', 'processed')
    root = tmp_path / 'project'; root.mkdir()
    # Copy only source dependencies and asserted resources, with pruning of
    # runtime, saved jobs, releases, keys, node_modules and historical versions.
    selection.freeze_runtime(root / 'code', jobs.PROJECT, research=True)
    for path in (root / 'code/runtime').rglob('*'):
        if path.is_file():
            target = root / path.relative_to(root / 'code/runtime')
            target.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(path, target)
    # This historical Terra fixture must not depend on today's mutable public map.
    # Validate its exact frozen resources after copying them into the test project.
    config = jobs.read(jobs.PROJECT / selection.CONFIGURATIONS['windgate-gold-v1'])
    for entry in config['resources'].values():
        path = root / entry['path']; path.parent.mkdir(parents=True, exist_ok=True)
        source = jobs.PROJECT / entry['path']
        if entry['path']=='config/worldview_publication.json':
            source=jobs.PROJECT/'config/workflow_configurations/resources'/entry['sha256']/'worldview_publication.json'
        assert jobs.sha(source)==entry['sha256']
        shutil.copyfile(source, path)
    settings.validate(config, project=root)
    (root / 'config/workflow_configurations').mkdir(exist_ok=True)
    jobs.write(root / 'config/workflow_configurations/windgate_gold_v1.json', config)
    jobs.write(root / settings.ACTIVE, settings.load_active())
    (root / 'data').mkdir(exist_ok=True)
    with sqlite3.connect(db) as source, sqlite3.connect(root / 'data/market_twits.sqlite3') as target:
        source.backup(target)
    # The binding freeze hashes an executable; it never invokes login/model CLI.
    profile = root / 'fixture_codex_profile.json'
    jobs.write(profile, dict(backend='codex_cli', reasoning='low', cli_executable=sys.executable))
    from llm_backend import relay_backend_v6, relay_backend_v7
    monkeypatch.setattr(relay_backend_v6, 'PROFILE', profile)
    monkeypatch.setattr(relay_backend_v7, 'PROFILE', profile)
    return root


def request(project, name, workflow, start, end, cutoff=None, bindings=None):
    config = selection.selected('windgate-gold-v1', project=project)
    workflow_config = config['instruments']['gold']['workflows'][workflow]
    return dict(schema_version=jobs.VERSION, configuration_id='windgate-gold-v1', request_id=name,
        workflow=workflow, instrument='gold', start_utc=start, end_exclusive_utc=end,
        evidence_cutoff_exclusive_utc=cutoff or end, expected_configuration_sha256=settings.configuration_digest(config),
        input_bindings=dict(resources={n: config['resources'][n]['sha256'] for n in workflow_config['resources']}, **(bindings or {})))


def launcher(module, args, entry, label, *, project):
    assert module == 'twits_mcp.workflow_selection'
    args = list(map(str, args))
    def value(key):return args[args.index(key)+1]
    config = settings.read(value('--configuration'))
    assert settings.configuration_digest(config) == value('--configuration-sha256')
    run = Path(value('--run')); workflow = value('--workflow')
    if workflow == 'asset_background':
        background.prepare(run, 'gold', value('--start-utc'), value('--end-exclusive-utc'), configuration=config, project=project)
    elif workflow == 'worldview_creation':
        constructor.prepare(run, 'gold', value('--end-exclusive-utc'), start=value('--start-utc'), configuration=config, project=project)
    else:
        judge.prepare(run, 'gold', Path(value('--sources')), value('--start-utc'), value('--end-exclusive-utc'), configuration=config, project=project)
    return 0


def mock_background_execute(config, messages, *, root, provenance, **kwargs):
    assert (config.backend, config.model, config.reasoning_effort) == ('zcode_cli','GLM-5.3','low')
    sources = json.loads(messages[1]['content'])
    if isinstance(sources, dict):sources = sources['sources']
    # Model input stays the existing numeric-ID/full-text allowlist.
    assert all(set(row) == {'id', 'text'} or set(row) == {'source_id', 'text'} for row in sources)
    request_id = 'fixture-' + str(provenance['round']) + '-' + str(provenance['batch'])
    path = root / 'requests' / request_id / 'attempt/response_text.txt'; path.parent.mkdir(parents=True)
    path.write_text(json.dumps({'results':[dict(id=row.get('id',row.get('source_id')), reason='Reported response.', decision='include') for row in sources]}))
    return SimpleNamespace(record=dict(request_id=request_id, available_at_utc='2026-12-01T00:00:00Z',
        attempt=dict(http_status=200, delivery_status='http_response_received')))


def background_output(project, monkeypatch):
    monkeypatch.setattr(jobs, 'invoke', launcher)
    req = request(project, 'background', 'asset_background', '2025-07-02T00:00:00Z','2026-01-03T00:00:00Z')
    view = jobs.prepare(req, registry=project / 'registry', project=project)['result']
    assert view['state'] == 'prepared', view.get('preparation_error')
    run = Path(view['run'])
    result = background.process(run, execute_fn=mock_background_execute)
    assert result['status'] == 'completed'
    return req, jobs.inspect_job(req['request_id'], registry=project / 'registry', project=project)['result']


def pin(view, kinds):
    return dict(request_id=view['request_id'], request_sha256=view['request_sha256'],
                outputs={o['kind']: o['sha256'] for o in view['outputs'] if o['kind'] in kinds})


def fixture_world():
    return dict(summary='Synthetic Gold mechanism.', topics=[dict(id='policy',name='Gold policy',scope='Gold',
        subtopics=['Policy'],mechanism='Reported conditional demand transmission.',
        positive_change=dict(scenario='Demand rises',effect='Possible upward pressure',basis='inferred'),
        negative_change=dict(scenario='Demand falls',effect='Possible downward pressure',basis='inferred'),
        business_as_usual='Conditions continue.',ambiguity='Offsets can dominate.',evidence_limits='Fixture only.',
        observed_strength=[],keyword_rules=[[['gold']]],evidence_ids=[2])],coverage_gaps=['Fixture only.'])


def accepted_worldview(run):
    world = fixture_world()
    out = run / 'outputs'; out.mkdir(exist_ok=True)
    jobs.write(out / 'refined.json', world)
    jobs.write(out / 'refined_checks.json', dict(schema_valid=True,worldview_sha256=jobs.sha(out / 'refined.json')))
    jobs.write(out / 'final_review.json',dict(decision='accept',blocking_issues=[],live_use_approved=False,
        accepted_sha256=jobs.sha(out / 'refined.json'), diagnostics_sha256=jobs.sha(out / 'refined_checks.json')))
    constructor.finalize(run)


def test_real_prepare_graph_models_bindings_and_no_promotion(project, monkeypatch):
    before = (project / settings.ACTIVE).read_bytes()
    _, bg = background_output(project, monkeypatch)
    bg_pin = pin(bg, ['accepted_background'])
    create = request(project,'construction','worldview_creation','2025-07-02T00:00:00Z','2026-01-02T00:00:00Z',
                     bindings=dict(background=bg_pin))
    view = jobs.prepare(create,registry=project/'registry',project=project)['result']
    assert view['state'] == 'prepared', view.get('preparation_error')
    assert view['execution_plan']['primary'] == dict(backend='codex_cli',model='gpt-6.1-sol',reasoning='medium')
    run = Path(view['run'])
    with monkeypatch.context() as local:
        local.setattr(constructor,'__file__',str(run/'runtime/worldview_create/construction_v16.py'))
        def fake_construct(config,messages,**kwargs):
            assert (config.model,config.reasoning_effort)==('gpt-6.1-sol','medium')
            assert kwargs['transport'].binding['model']=='gpt-6.1-sol'
            assert 'codex_cli' in kwargs['rate_controller_directory']
            return SimpleNamespace(request_id='disabled-fixture',record=dict(attempt=dict(raw=fixture_world())))
        assert constructor.process(run,'construct',None,execute_fn=fake_construct,record_use=False)['schema_valid']
    accepted_worldview(run)
    accepted = jobs.inspect_job(create['request_id'],registry=project/'registry',project=project)['result']
    assert accepted['computation_complete']
    sources = project / 'headlines.jsonl'
    sources.write_text(json.dumps(dict(source_id=4,text='Gold climbed after a new policy announcement.',publication_time='2026-01-02T12:00:00Z'))+'\n')
    judge_request = request(project,'judging','worldview_judging','2026-01-02T00:00:00Z','2026-01-03T00:00:00Z',
        cutoff='2026-01-02T00:00:00Z',bindings=dict(background=bg_pin,
            worldview=pin(accepted,['accepted_worldview','accepted_reference','accepted_reference_manifest']),
            sources=dict(path=str(sources),sha256=jobs.sha(sources))))
    result=jobs.prepare(judge_request,registry=project/'registry',project=project)['result']
    assert result['state']=='prepared',result.get('preparation_error')
    assert result['execution_plan']['primary']==dict(backend='codex_cli',model='gpt-6.1-terra',reasoning='low')
    assert result['execution_plan']['backup'] is None
    protocol = jobs.read(Path(result['run'])/'protocol.json')
    assert protocol['worldview_sha256']==jobs.sha(run/'outputs/worldview.json')
    assert protocol['worldview_available_at_utc']==jobs.read(run/'outputs/worldview.json')['available_at_utc']
    assert protocol['weekly_context']['background_published_at_utc'] is None
    assert protocol['weekly_context']['background_available_at_utc']==bg['outputs'][0]['available_at_utc']
    assert protocol['shared_rate_runtime']==str(project/'llm_backend/runtime')
    assert (project/settings.ACTIVE).read_bytes()==before
    # Frozen reads survive changes to the selectable file and active registry.
    (project/'config/workflow_configurations/windgate_gold_v1.json').write_text('{}')
    assert jobs.inspect_job('judging',registry=project/'registry',project=project)['result']['state']=='prepared'


def test_unknown_background_intent_is_held_without_resend(project, monkeypatch):
    monkeypatch.setattr(jobs,'invoke',launcher)
    req=request(project,'interrupted','asset_background','2025-07-02T00:00:00Z','2026-01-03T00:00:00Z')
    view=jobs.prepare(req,registry=project/'registry',project=project)['result']
    assert view['state']=='prepared',view.get('preparation_error')
    run=Path(view['run']); attempts=run/'execution/attempts'; attempts.mkdir(parents=True)
    sources=jobs.read(run/'selection/inputs.json')['sources']
    jobs.write(run/'execution/started.json',dict(original_started_at_utc='2026-12-01T00:00:00Z'))
    original_started=(run/'execution/started.json').read_bytes()
    jobs.write(attempts/'seed_0_00000.intent.json',dict(source_ids=[r['source_id']for r in sources]))
    def forbidden(*a,**kw):pytest.fail('unknown delivery must never be resent')
    result=background.process(run,resume=True,execute_fn=forbidden)
    assert result['status']=='completed_with_unresolved'
    held=jobs.inspect_job('interrupted',registry=project/'registry',project=project)['result']
    assert len(held['in_flight_or_unknown_deliveries'])==len(sources)
    assert background.process(run,resume=True,execute_fn=forbidden)==result
    assert (run/'execution/started.json').read_bytes()==original_started
    calls=[]
    monkeypatch.setattr(jobs,'invoke',lambda module,args,*a,**kw:calls.append((module,args)) or 2)
    act=dict(schema_version=jobs.VERSION,action_id='execute',action='execute',request_sha256=view['request_sha256'],
             authorization=dict(inference=True,authorized_by='fixture only',authorized_at_utc='2026-12-01T00:00:00Z'))
    with pytest.raises(ValueError,match='authorize-inference'):
        jobs.act(req['request_id'],act,registry=project/'registry',project=project)
    jobs.act(req['request_id'],act,registry=project/'registry',project=project,authorize_inference=True)
    assert calls[-1][0]=='worldview_create.background_job' and calls[-1][1][0]=='run'
    act.update(action_id='resume',action='resume')
    jobs.act(req['request_id'],act,registry=project/'registry',project=project,authorize_inference=True)
    assert calls[-1][1][0]=='resume'


def test_wrong_upstream_hash_fails_before_preparing(project, monkeypatch):
    _, bg=background_output(project,monkeypatch)
    binding=pin(bg,['accepted_background']);binding['outputs']['accepted_background']='0'*64
    req=request(project,'wrong','worldview_creation','2025-07-02T00:00:00Z','2026-01-02T00:00:00Z',bindings=dict(background=binding))
    monkeypatch.setattr(jobs,'invoke',lambda *a,**kw:pytest.fail('must fail before launcher'))
    assert jobs.prepare(req,registry=project/'registry',project=project)['result']['state']=='preparation_failed'


def test_rejected_seed_continues_untouched_and_unknown_correction_keeps_budget(project,monkeypatch):
    config=selection.selected('windgate-gold-v1',project=project)
    config['instruments']['gold']['workflows']['asset_background']['defaults']['batch_size']=1
    jobs.write(project/'config/workflow_configurations/windgate_gold_v1.json',config)
    monkeypatch.setattr(jobs,'invoke',launcher)
    req=request(project,'seed-scope','asset_background','2025-07-02T00:00:00Z','2026-01-03T00:00:00Z')
    view=jobs.prepare(req,registry=project/'registry',project=project)['result']
    assert view['state']=='prepared',view.get('preparation_error')
    run=Path(view['run']);attempts=run/'execution/attempts';attempts.mkdir(parents=True)
    jobs.write(attempts/'group_1_seed_correction_1_00000.intent.json',dict(source_ids=['marketfeed:4']))
    called=[]
    def rejected_then_missing(config,messages,*,root,provenance,**kw):
        sid=json.loads(messages[1]['content'])['sources'][0]['source_id'];called.append(sid)
        if sid==2:
            return SimpleNamespace(record=dict(request_id='rejected',attempt=dict(http_status=400,code='1301',fatal_backend=True,delivery_status='http_response_received')))
        path=root/'requests/missing/attempt/response_text.txt';path.parent.mkdir(parents=True);path.write_text('{"results":[]}')
        return SimpleNamespace(record=dict(request_id='missing',attempt=dict(http_status=200,delivery_status='http_response_received')))
    result=background.process(run,execute_fn=rejected_then_missing)
    assert result['status']=='completed_with_unresolved' and called==[2,4]
    pending={r['source_id']:r for r in [json.loads(line)for line in (run/'pending.jsonl').read_bytes().splitlines()]}
    assert pending['marketfeed:2']['processing_status']=='request_rejected'
    assert pending['marketfeed:4']['processing_status']=='unknown_delivery'
    assert pending['marketfeed:4']['correction_attempts']==1
    assert background.process(run,resume=True,execute_fn=lambda *a,**kw:pytest.fail('must retain holds'))==result

    protected=request(project,'protected-seed','asset_background','2025-07-02T00:00:00Z','2026-01-03T00:00:00Z')
    protected_view=jobs.prepare(protected,registry=project/'registry',project=project)['result']
    called=[]
    def auth_stop(*args,**kw):
        called.append(True)
        return SimpleNamespace(record=dict(request_id='auth',attempt=dict(http_status=401,delivery_status='http_response_received')))
    stop=background.process(Path(protected_view['run']),execute_fn=auth_stop)
    assert stop['status']=='completed_with_unresolved' and len(called)==1
    assert background.process(Path(protected_view['run']),resume=True,execute_fn=lambda *a,**kw:pytest.fail('protected stop must survive'))==stop
