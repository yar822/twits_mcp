"""Isolated boundary fixtures. Subprocess and network delivery are disabled."""
import copy
import json
from pathlib import Path
import socket
import sqlite3
import shutil

import jsonschema
import pytest

from twits_mcp import external_jobs as jobs, workflow_settings as settings
from test_message_filter_pipeline import baseline, upgrade

FIXTURES = Path(__file__).parent / 'fixtures/external_jobs_v1'


@pytest.fixture(autouse=True)
def no_delivery(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError('Model/message/process delivery disabled in boundary tests')
    monkeypatch.setattr(jobs.subprocess, 'run', forbidden)
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(settings, 'mark_run_used', forbidden)


@pytest.fixture
def project(tmp_path):
    root = tmp_path / 'project'
    (root / 'config').mkdir(parents=True)
    (root / 'config/fixture.json').write_text('{"fixture":true}')
    resources = {'fixture': dict(path='config/fixture.json', snapshot='copy', sha256=jobs.sha(root / 'config/fixture.json'))}
    workflows = {name: dict(version='fixture-v1', validation_status='offline_only', resources=['fixture'],
        defaults=dict(backend='disabled', model='fixture', reasoning='none', max_correction_rounds=3),
        asset_settings={}) for name in settings.WORKFLOWS}
    workflows['worldview_judging']['asset_settings'] = dict(
        prepared_prefix_cutoff_exclusive_utc='2026-01-01T00:00:00Z', prepared_prefix_worldview_sha256='1' * 64)
    active = dict(schema_version=settings.SCHEMA, revision=1, last_updated_at_utc='2026-12-01T00:00:00Z',
        last_used_at_utc=None, last_use=None, resources=resources,
        instruments={'demo': dict(revision=1, last_updated_at_utc='2026-12-01T00:00:00Z',
                                 last_used_at_utc=None, last_use=None, workflows=workflows)})
    jobs.write(root / settings.ACTIVE, active)
    return root


def request(project, name='fixture-1', workflow='worldview_judging'):
    active = settings.load_active(project=project)
    result = dict(schema_version=jobs.VERSION, request_id=name, workflow=workflow, instrument='demo',
        start_utc='2026-01-01T00:00:00Z', end_exclusive_utc='2026-01-02T00:00:00Z',
        evidence_cutoff_exclusive_utc='2026-01-01T00:00:00Z' if workflow == 'worldview_judging' else '2026-01-02T00:00:00Z',
        expected_configuration_sha256=settings.configuration_digest(active),
        input_bindings=dict(resources={'fixture': active['resources']['fixture']['sha256']}))
    if workflow == 'worldview_judging':
        path = project / 'sources.jsonl'
        path.write_bytes((FIXTURES / 'sources.jsonl').read_bytes())
        result['input_bindings']['sources'] = dict(path=str(path), sha256=jobs.sha(path))
    return result


def seal(run, manifest, seal=None, files=None):
    jobs.write(run / manifest, dict(files=files or {}))
    if seal:
        (run / seal).write_text(jobs.sha(run / manifest))


def fixture_launcher(module, args, entry, label, *, project):
    """Finite fixture for a supported launcher's disk contract; never runs a model."""
    args = list(map(str, args))
    assert args[0] == 'prepare'
    run = Path(args[args.index('--run') + 1])
    req = jobs.read(entry / 'request.json')
    scope = dict(start_utc=req['start_utc'], end_exclusive_utc=req['end_exclusive_utc'])
    if req['workflow'] == 'worldview_judging':
        assert module == 'worldview_judge.job'
        source = Path(args[args.index('--sources') + 1])
        scope.update(input_manifest_path=str(source), input_manifest_sha256=jobs.sha(source))
    else:
        assert module == 'worldview_create.job'
        scope['cutoff_exclusive_utc'] = req['evidence_cutoff_exclusive_utc']
    resolved = settings.snapshot_run(run, req['workflow'], req['instrument'], scope=scope, project=project)
    (run / 'runtime').mkdir()
    (run / 'runtime/bootstrap.py').write_text('raise RuntimeError("delivery disabled fixture")')
    protocol = dict(version='fixture-runner-v1', asset='demo', sources=1, total_sources=1,
        project=str(project), cutoff_exclusive_utc=req['evidence_cutoff_exclusive_utc'],
        workflow_version='fixture-v1', worldview_sha256='1' * 64, validator_version='fixture-contract-v1',
        sonnet_backup={'effective_settings': dict(backend='claude_cli', model='claude-sonnet-5-5', reasoning='low')},
        effective_settings=resolved['effective_settings'],
        frozen_files={'runtime/bootstrap.py': jobs.sha(run / 'runtime/bootstrap.py')})
    jobs.write(run / 'protocol.json', protocol)
    if req['workflow'] == 'worldview_judging':
        (run / 'protocol.sha256').write_text(jobs.sha(run / 'protocol.json'))
        with sqlite3.connect(run / 'checkpoint.sqlite3') as db:
            db.executescript('''CREATE TABLE sources(id INTEGER,ordinal INTEGER,text TEXT,status TEXT,
                scope TEXT,error TEXT,corrections INTEGER,judgment TEXT,metadata TEXT,provenance TEXT);
                CREATE TABLE requests(token TEXT,request_id TEXT,status TEXT,created TEXT);''')
            db.execute('INSERT INTO sources VALUES(1,0,?,\'untouched\',NULL,NULL,0,NULL,\'{}\',\'{}\')',
                       ('Gold rose after the reported policy announcement.',))
        (run / 'inputs').mkdir()
        (run / 'inputs/sources.jsonl').write_text(json.dumps(dict(source_id=1,
            text='Gold rose after the reported policy announcement.', metadata={})) + '\n')
    else:
        seal(run, 'preparation_manifest.json', 'preparation_manifest.sha256',
             {'protocol.json': jobs.sha(run / 'protocol.json'), **protocol['frozen_files']})
        (run / 'outputs').mkdir()
    return 0


def prepared(project, monkeypatch, workflow='worldview_judging'):
    monkeypatch.setattr(jobs, 'invoke', fixture_launcher)
    registry = project / 'registry'
    req = request(project, workflow=workflow)
    response = jobs.prepare(req, registry=registry, project=project)
    assert response['result']['state'] == 'prepared'
    return req, registry, Path(response['result']['run'])


def complete_judge(run):
    judgment = json.loads((FIXTURES / 'judgments.jsonl').read_text())
    with sqlite3.connect(run / 'checkpoint.sqlite3') as db:
        db.execute("UPDATE sources SET status='accepted',judgment=?", (json.dumps(judgment),))
    for name in ('judgments.jsonl', 'judgment_provenance.jsonl', 'summary.json', 'FINAL_AUDIT.json'):
        (run / name).write_bytes((FIXTURES / name).read_bytes())


def action(req, response, name='a1', act='execute'):
    return dict(schema_version=jobs.VERSION, action_id=name, action=act,
        request_sha256=response['result']['request_sha256'],
        authorization=dict(inference=act != 'finalize', authorized_by='fixture-only-no-delivery',
                           authorized_at_utc='2026-12-01T00:00:00Z'))


def check_schema(value, definition):
    schema = jobs.read(jobs.SCHEMA)
    jsonschema.Draft202012Validator.check_schema(schema)
    jsonschema.validate(value, {'$ref': '#/$defs/' + definition, '$defs': schema['$defs']},
                        format_checker=jsonschema.FormatChecker())


def test_prepare_status_outputs_and_read_only_resume(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    before = (project / settings.ACTIVE).read_bytes()
    check_schema(req, 'request')
    response = jobs.inspect_job(req['request_id'], registry=registry, project=project)
    check_schema(response, 'response')
    assert response['result']['counts'] == {'untouched': 1}
    assert response['result']['execution_plan']['backup']['model'] == 'claude-sonnet-5-5'
    assert not response['result']['computation_complete']
    complete_judge(run)
    response = jobs.inspect_job(req['request_id'], registry=registry, project=project, operation='outputs')
    check_schema(response, 'response')
    assert response['result']['computation_complete']
    assert response['result']['outputs'][0]['sha256'] == jobs.sha(FIXTURES / 'judgments.jsonl')
    assert response['result']['outputs'][0]['available_at_utc'] == '2026-12-01T00:01:00Z'
    assert response['result']['publication']['registry_checked'] is False
    # Frozen reads are independent of active choices, even an invalid current registry.
    (project / settings.ACTIVE).write_text('{}')
    assert jobs.prepare(req, registry=registry, project=project) ['result']['computation_complete']
    (project / settings.ACTIVE).write_bytes(before)
    assert (project / settings.ACTIVE).read_bytes() == before


@pytest.mark.parametrize('change', ['config', 'resource', 'sources', 'cutoff', 'instrument', 'unknown_field'])
def test_mismatches_fail_before_launcher(project, change):
    req = request(project)
    if change == 'config': req['expected_configuration_sha256'] = '0' * 64
    if change == 'resource': req['input_bindings']['resources']['fixture'] = '0' * 64
    if change == 'sources': req['input_bindings']['sources']['sha256'] = '0' * 64
    if change == 'cutoff': req['evidence_cutoff_exclusive_utc'] = '2026-01-02T00:00:00Z'
    if change == 'instrument': req['instrument'] = 'unknown'
    if change == 'unknown_field': req['inference'] = True
    if change == 'unknown_field':
        with pytest.raises(ValueError): jobs.prepare(req, registry=project / 'registry', project=project)
    else:
        response = jobs.prepare(req, registry=project / 'registry', project=project)
        assert response['result']['state'] == 'preparation_failed'


def test_idempotent_claim_and_conflict(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    monkeypatch.setattr(jobs, 'invoke', lambda *a, **k: pytest.fail('duplicate preparation'))
    assert jobs.prepare(req, registry=registry, project=project)['result']['state'] == 'prepared'
    altered = copy.deepcopy(req); altered['end_exclusive_utc'] = '2026-01-03T00:00:00Z'
    with pytest.raises(ValueError, match='identity conflict'):
        jobs.prepare(altered, registry=registry, project=project)
    assert run.is_dir()


def test_interrupted_claim_is_not_replayed(project):
    req = request(project)
    entry = jobs.folder(req['request_id'], project / 'registry'); entry.mkdir(parents=True)
    with pytest.raises(ValueError, match='claim incomplete'):
        jobs.prepare(req, registry=project / 'registry', project=project)


def test_authorization_and_action_idempotency(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    response = jobs.inspect_job(req['request_id'], registry=registry, project=project)
    act = action(req, response); check_schema(act, 'action')
    with pytest.raises(ValueError, match='authorize-inference'):
        jobs.act(req['request_id'], act, registry=registry, project=project)
    assert not list(run.parent.glob('action-*'))
    calls = []
    def finish(module, args, entry, label, **kw):
        calls.append((module, args)); complete_judge(run); return 0
    monkeypatch.setattr(jobs, 'invoke', finish)
    result = jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)
    check_schema(result, 'response')
    assert calls == [('worldview_judge.job', ['resume', '--run', run])]
    assert jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project) == result
    assert len(calls) == 1
    act['authorization']['authorized_by'] = 'different'
    with pytest.raises(ValueError, match='identity conflict'):
        jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)


def test_lost_action_response_requires_resume(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    act = action(req, jobs.inspect_job(req['request_id'], registry=registry, project=project))
    def crash(*args, **kw): raise OSError('fixture lost worker response')
    monkeypatch.setattr(jobs, 'invoke', crash)
    with pytest.raises(OSError): jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)
    with pytest.raises(ValueError, match='delivery unknown'):
        jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)
    fresh = copy.deepcopy(act); fresh['action_id'] = 'a2'
    with pytest.raises(ValueError, match='explicit resume'):
        jobs.act(req['request_id'], fresh, authorize_inference=True, registry=registry, project=project)
    view = jobs.inspect_job(req['request_id'], registry=registry, project=project)['result']
    assert view['actions'][0]['state'] == 'in_flight_or_unknown'
    fresh['action'] = 'resume'
    monkeypatch.setattr(jobs, 'invoke', lambda *a, **kw: 4)
    result = jobs.act(req['request_id'], fresh, authorize_inference=True, registry=registry, project=project)
    assert result['result']['returncode'] == 4


def test_holds_budgets_and_unknown_delivery_are_read_only(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    with sqlite3.connect(run / 'checkpoint.sqlite3') as db:
        db.execute("UPDATE sources SET status='held',scope='uncertain_delivery',error='held without replay',corrections=3")
        db.execute("INSERT INTO requests VALUES('token',NULL,'running','2026-12-01T00:00:00Z')")
    before = jobs.sha(run / 'checkpoint.sqlite3')
    view = jobs.inspect_job(req['request_id'], registry=registry, project=project)['result']
    assert view['state'] == 'in_flight_or_unknown'
    assert len(view['in_flight_or_unknown_deliveries']) == 2
    assert view['failures'][0]['corrections'] == 3
    assert jobs.sha(run / 'checkpoint.sqlite3') == before


def test_tampered_frozen_and_completed_files_rejected(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    complete_judge(run)
    (run / 'judgments.jsonl').write_text('{}\n')
    with pytest.raises(ValueError, match='audit mismatch'):
        jobs.inspect_job(req['request_id'], registry=registry, project=project)
    (run / 'runtime/bootstrap.py').write_text('changed')
    with pytest.raises(ValueError, match='hash mismatch'):
        jobs.inspect_job(req['request_id'], registry=registry, project=project)


def test_construction_stage_delegation_and_finalize_requires_no_inference(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch, 'worldview_creation')
    response = jobs.inspect_job(req['request_id'], registry=registry, project=project)
    act = action(req, response, act='construct')
    calls = []
    def stage(module, args, entry, label, **kw):
        calls.append((module, args)); jobs.write(run / 'outputs/construct_intent.json', {}); return 3
    monkeypatch.setattr(jobs, 'invoke', stage)
    jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)
    assert calls[0] == ('worldview_create.job', ['construct', '--run', run])
    assert jobs.inspect_job(req['request_id'], registry=registry, project=project)['result']['state'] == 'in_flight_or_unknown'
    act = action(req, response, name='resume1', act='resume_construct')
    jobs.act(req['request_id'], act, authorize_inference=True, registry=registry, project=project)
    assert calls[-1][1] == ['resume', '--stage', 'construct', '--run', run]
    act = action(req, response, name='finalize1', act='finalize')
    jobs.act(req['request_id'], act, registry=registry, project=project)
    assert calls[-1][1] == ['finalize', '--run', run]


def test_schema_and_cli_error(capsys, project):
    assert jobs.main(['schema']) == 0
    schema = json.loads(capsys.readouterr().out)
    jsonschema.Draft202012Validator.check_schema(schema)
    assert jobs.main(['--registry', str(project / 'absent'), 'status', '--request-id', 'missing']) == 3
    check_schema(json.loads(capsys.readouterr().out), 'response')


def test_discovery_does_not_authorize_or_write(project):
    before = (project / settings.ACTIVE).read_bytes()
    result = jobs.discover(project=project)
    check_schema(result, 'response')
    assert not result['result']['instruments']['demo']['asset_background']['capabilities']['execute']
    assert (project / settings.ACTIVE).read_bytes() == before


def test_background_preparation_uses_real_shared_loader(project, monkeypatch, baseline):
    from worldview_create import evidence_candidates_v3_4 as candidates
    from twits_mcp import message_loader
    db, _, _ = upgrade(baseline)
    (project / 'data').mkdir()
    with sqlite3.connect(db) as source, sqlite3.connect(project / 'data/archive.sqlite3') as target:
        source.backup(target)
    active = settings.load_active(project=project)
    additions = {
        'background_candidate_harness': Path(candidates.__file__),
        'message_loader': Path(message_loader.__file__),
        'candidate_profile': candidates.DEFAULT_PROFILE,
    }
    for name, origin in additions.items():
        relative = origin.resolve().relative_to(jobs.PROJECT).as_posix()
        destination = project / relative; destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(origin, destination)
        active['resources'][name] = dict(path=relative, sha256=jobs.sha(destination), snapshot='copy')
    jobs.write(project / 'config/source.json', dict(source='marketfeed', channel_id=-1001263412188, archive_path='data/archive.sqlite3'))
    active['resources']['source'] = dict(path='config/source.json', sha256=jobs.sha(project / 'config/source.json'), snapshot='copy')
    workflow = active['instruments']['demo']['workflows']['asset_background']
    workflow.update(resources=list(active['resources']), defaults=dict(batch_size=20), asset_settings=dict(
        candidate_profile_resource='candidate_profile', message_source_resource='source'))
    jobs.write(project / settings.ACTIVE, active)
    req = request(project, workflow='asset_background')
    req['input_bindings']['resources'] = {n: v['sha256'] for n, v in active['resources'].items()}
    def candidate_cli(module, args, entry, label, **kw):
        assert module == 'worldview_create.evidence_candidates_v3_4'
        assert args[0] == '--settings-run'
        assert candidates.prepare_from_snapshot(args[1], project=project)['candidate_count'] == 1
        return 0
    monkeypatch.setattr(jobs, 'invoke', candidate_cli)
    response = jobs.prepare(req, registry=project / 'registry', project=project)
    check_schema(response, 'response')
    assert response['result']['state'] == 'prepared_candidates_only'
    run = Path(response['result']['run'])
    assert jobs.read(run / 'processing/filter_provenance.json')['counts'] == {'input': 3, 'eligible': 1, 'excluded': 2}
    assert not response['result']['outputs']
    with pytest.raises(ValueError, match='Background execution unsupported'):
        jobs.act(req['request_id'], action(req, response), authorize_inference=True, registry=project / 'registry', project=project)


def test_completed_pool_uses_existing_publication_verifier(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    complete_judge(run)
    from worldview_judge import sonnet_backup_v1 as backup
    protocol = jobs.read(run / 'protocol.json')
    # Real existing collector and read-only verifier, without an alternate call.
    summary = jobs.read(run / 'summary.json'); summary['error'] = None; jobs.write(run / 'summary.json', summary)
    backup.collect(run, protocol)
    response = jobs.inspect_job(req['request_id'], registry=registry, project=project)
    assert response['result']['computation_complete']
    assert 'processed_pool' in response['result']['outputs'][0]['path']
    assert response['result']['coverage']['model_bindings']['primary']['model'] == 'fixture'
    (run / 'processed_pool/judgments.jsonl').write_text('{}\n')
    with pytest.raises(ValueError, match='Processed pool hash mismatch'):
        jobs.inspect_job(req['request_id'], registry=registry, project=project)


def test_owner_lock_excludes_duplicate_launch(project):
    with jobs.owner(project / 'owner.lock'):
        with pytest.raises(ValueError, match='live owner'):
            with jobs.owner(project / 'owner.lock'):
                pytest.fail('must not own twice')


def test_merged_output_preserves_primary_unknown_hold_and_budget(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch)
    complete_judge(run)
    child = run / 'sonnet_backup'
    shutil.copytree(run, child)
    primary = jobs.read(run / 'protocol.json')
    alternate = jobs.read(child / 'protocol.json')
    alternate.update(backup_parent_sha256=jobs.sha(run / 'protocol.json'),
                     effective_settings={**primary['sonnet_backup']['effective_settings'], 'max_correction_rounds': 3})
    jobs.write(child / 'protocol.json', alternate)
    (child / 'protocol.sha256').write_text(jobs.sha(child / 'protocol.json'))
    with sqlite3.connect(run / 'checkpoint.sqlite3') as db:
        db.execute("UPDATE sources SET status='held',scope='uncertain_delivery',error='retained hold',corrections=3,judgment=NULL")
    pool = run / 'processed_pool'; pool.mkdir()
    shutil.copyfile(FIXTURES / 'judgments.jsonl', pool / 'judgments.jsonl')
    provenance = dict(source_id=1, origin='sonnet_backup', **alternate['effective_settings'])
    (pool / 'judgment_provenance.jsonl').write_text(json.dumps(provenance) + '\n')
    jobs.write(pool / 'SUMMARY.json', dict(status='completed', accepted=1, pending=0,
        primary_protocol_sha256=jobs.sha(run / 'protocol.json'),
        backup_protocol_sha256=jobs.sha(child / 'protocol.json'),
        files={n: jobs.sha(pool / n) for n in ('judgments.jsonl', 'judgment_provenance.jsonl')}))
    before = jobs.sha(run / 'checkpoint.sqlite3')
    view = jobs.inspect_job(req['request_id'], registry=registry, project=project)['result']
    assert view['computation_complete'] and view['coverage']['accepted'] == 1
    assert view['counts'] == {'held': 1} and view['failures'][0]['corrections'] == 3
    assert view['coverage']['model_bindings']['sonnet_backup']['model'] == 'claude-sonnet-5-5'
    assert jobs.sha(run / 'checkpoint.sqlite3') == before


def test_construction_accepted_output_identity_and_availability(project, monkeypatch):
    req, registry, run = prepared(project, monkeypatch, 'worldview_creation')
    out = run / 'outputs'
    jobs.write(out / 'refined.json', {'topics': []})
    jobs.write(out / 'refined_checks.json', dict(schema_valid=True, worldview_sha256=jobs.sha(out / 'refined.json')))
    jobs.write(out / 'final_review.json', dict(decision='accept', blocking_issues=[], live_use_approved=False,
        accepted_sha256=jobs.sha(out / 'refined.json'), diagnostics_sha256=jobs.sha(out / 'refined_checks.json')))
    jobs.write(out / 'worldview.json', dict(result={'topics': []}, available_at_utc='2026-12-01T00:02:00Z',
        cutoff_exclusive_utc=req['evidence_cutoff_exclusive_utc']))
    jobs.write(out / 'reference_payload.json', {'topics': []})
    (out / 'judge_system_prompt.txt').write_text('fixture only')
    jobs.write(out / 'judge_reference_manifest.json', dict(worldview_sha256=jobs.sha(out / 'worldview.json'),
        worldview_available_at_utc='2026-12-01T00:02:00Z', reference_sha256=jobs.sha(out / 'reference_payload.json'),
        system_prompt_sha256=jobs.sha(out / 'judge_system_prompt.txt')))
    view = jobs.inspect_job(req['request_id'], registry=registry, project=project)
    check_schema(view, 'response')
    assert view['result']['computation_complete']
    assert view['result']['outputs'][0]['available_at_utc'] == '2026-12-01T00:02:00Z'


def test_checked_in_wire_fixture():
    wire = jobs.read(FIXTURES / 'wire.json')
    check_schema(wire['request'], 'request')
    for name in ('prepare', 'status', 'outputs'):
        check_schema(wire[name], 'response')
        assert wire[name]['result']['request_sha256'] == jobs.identity(wire['request'])
    assert wire['outputs']['result']['outputs'][0]['sha256'] == jobs.sha(FIXTURES / 'judgments.jsonl')


def test_checked_in_windgate_chain_fixture():
    wire = jobs.read(FIXTURES / 'windgate_chain.json')
    for request in wire['requests']:
        check_schema(request, 'request')
        jobs.validate_request(request)
    background, construction, judge = wire['requests']
    assert construction['input_bindings']['background']['request_sha256'] == jobs.identity(background)
    assert judge['input_bindings']['worldview']['request_sha256'] == jobs.identity(construction)
    for reference in wire['artifacts'].values():
        assert jobs.sha(jobs.PROJECT / reference['path']) == reference['sha256']
    from worldview_create.background_inputs import read_snapshot
    _, summary, rows = read_snapshot(wire['artifacts']['accepted_background'])
    assert summary['pending'] == 0 and len(rows) == 1
    assert not wire['backup_enabled'] and not wire['publication_requested']


def test_background_launcher_uses_frozen_seals_without_mutable_selection(project,monkeypatch):
    req,registry,run=prepared(project,monkeypatch)
    from worldview_create import background_job
    monkeypatch.setattr(background_job,'VERSION','fixture-runner-v1')
    monkeypatch.setattr(background_job.selection,'verified',lambda *a,**kw:pytest.fail('do not use mutable selection code'))
    (project/settings.ACTIVE).write_text('{}')
    calls=[]
    from types import SimpleNamespace
    monkeypatch.setattr(background_job.subprocess,'run',lambda argv,**kw:calls.append(argv) or SimpleNamespace(returncode=2))
    assert background_job.main(['resume','--run',str(run)])==2
    assert calls[0][1:] == ['-I',str(run/'runtime/bootstrap.py'),str(run),'resume']


def test_active_selected_background_never_falls_back_to_candidate_only(project,monkeypatch):
    active=settings.load_active(project=project)
    active['instruments']['demo']['workflows']['asset_background']['runner_resource']='fixture'
    jobs.write(project/settings.ACTIVE,active)
    req=request(project,workflow='asset_background')
    calls=[]
    monkeypatch.setattr(jobs,'invoke',lambda module,args,*a,**kw:calls.append(module) or 3)
    result=jobs.prepare(req,registry=project/'registry',project=project)['result']
    assert result['state']=='preparation_failed'
    assert calls==['twits_mcp.workflow_selection']
