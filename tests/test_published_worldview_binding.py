"""Published-input preparation checks. All delivery/publication is disabled."""
import copy
import json
from pathlib import Path
import shutil
import socket
import sqlite3

import jsonschema
import pytest

from twits_mcp import external_jobs as jobs, workflow_settings as settings, worldview_store as store
from twits_mcp import published_worldview_binding_v1 as published
from worldview_create.light_contract_v1 import reference_payload
from worldview_create.construction_v15 import payload
from test_message_filter_pipeline import baseline, HEADLINE

TARGET_ID = 'gold/gold-light-worldview-v2.5.13-source-reviewed-v2_cutoff_2026-06-20_4afc61f3edbe'
TARGET_SHA = '4afc61f3edbee4966e3f2aa011e7fe4acee5201f145763c3407bfc42949d7530'
FIXTURES = Path(__file__).parent / 'fixtures/external_jobs_v1'


@pytest.fixture(autouse=True)
def delivery_disabled(monkeypatch):
    def forbidden(*a, **kw):raise AssertionError('Model/message/process/publication delivery disabled')
    monkeypatch.setattr(socket.socket, 'connect', forbidden)
    monkeypatch.setattr(jobs.subprocess, 'run', forbidden)
    monkeypatch.setattr(settings, 'mark_run_used', forbidden)
    monkeypatch.setattr(store, 'import_worldview', forbidden)
    from twits_mcp import worldview_promotion
    monkeypatch.setattr(worldview_promotion, 'register_accepted', forbidden)
    monkeypatch.setattr(worldview_promotion, 'promote_default', forbidden)


def install_published(project, *, source_id=1, text='Gold rose after the reported policy announcement.',
                      publication_time='2026-01-01T12:00:00Z'):
    """A historical accepted fixture, not an external construction job."""
    source = project / 'research/original/outputs/reviewed_v2'
    source.mkdir(parents=True)
    original = source.parents[1]
    (original / 'inputs').mkdir()
    rows = [dict(source_id='marketfeed:' + str(source_id), text=text,
        publication_time=publication_time, source_text_sha256=settings.digest(text.encode()), decision='include')]
    jobs.write(original / 'inputs/local_sources.json', rows)
    # Preserve bytes, including CRLF; do not reserialize evidence to establish its hash.
    raw_payload = settings.encoded(payload(rows)).replace(b'\n', b'\r\n')
    (original / 'inputs/evidence_payload.json').write_bytes(raw_payload)
    world = jobs.read(FIXTURES / 'accepted_worldview.json')
    world['result']['topics'][0]['evidence_ids'] = [source_id]
    world.update(backend='zcode_cli',model='GLM-5.3',reasoning_effort='max',schema_version='light-worldview-v2.5.4',
        harness='fixture-original-constructor',start_inclusive_utc='2025-07-02T00:00:00Z',
        source_payload_sha256=jobs.sha(original / 'inputs/evidence_payload.json'))
    jobs.write(source / 'worldview.json', world)
    jobs.write(source / 'reviewed.json', world['result'])
    jobs.write(source / 'checks.json', dict(schema_valid=True,worldview_sha256=jobs.sha(source / 'reviewed.json')))
    jobs.write(source / 'final_review.json', dict(decision='accept',blocking_issues=[],live_use_approved=False,
        accepted_sha256=jobs.sha(source / 'reviewed.json'),diagnostics_sha256=jobs.sha(source / 'checks.json')))
    jobs.write(source / 'reference_payload.json', reference_payload(world['result']))
    (source / 'judge_system_prompt.txt').write_text('Original fixture prompt\n\nFROZEN MECHANISM REFERENCE:\n' +
        json.dumps(reference_payload(world['result'])) + '\n',encoding='utf8')
    jobs.write(source / 'judge_reference_manifest.json',dict(worldview_sha256=jobs.sha(source / 'worldview.json'),
        reference_sha256=jobs.sha(source / 'reference_payload.json'),system_prompt_sha256=jobs.sha(source / 'judge_system_prompt.txt'),
        worldview_version=world['prompt_version'],judge_version='fixture-original-judge',
        worldview_available_at_utc=world['available_at_utc'],cutoff_exclusive_utc=world['cutoff_exclusive_utc'],published=False))
    jobs.write(original / 'protocol.json',dict(version=world['harness'],effective_settings=dict(backend='zcode_cli',model='GLM-5.3',reasoning='max'),
        cutoff_exclusive_utc=world['cutoff_exclusive_utc'],start_inclusive_utc=world['start_inclusive_utc'],
        workflow_version=world['prompt_version'],companion_judge='fixture-original-judge'))
    jobs.write(original / 'preparation_manifest.json',dict(files={p:jobs.sha(original / p) for p in
        ('protocol.json','inputs/local_sources.json','inputs/evidence_payload.json')}))
    (original / 'preparation_manifest.sha256').write_text(jobs.sha(original / 'preparation_manifest.json'))
    wid = 'gold/fixture-accepted-' + jobs.sha(source / 'worldview.json')[:12]
    saved = project / 'worldview_create/results' / wid; saved.mkdir(parents=True)
    for name in ('worldview.json','final_review.json','checks.json'):
        shutil.copyfile(source / name, saved / name)
    shutil.copyfile(original / 'inputs/local_sources.json',saved / 'local_sources.json')
    files = {p.name:jobs.sha(p) for p in saved.iterdir()}
    manifest = dict(worldview_id=wid,asset='gold',creation_version=world['version'],
        worldview_sha256=jobs.sha(source / 'worldview.json'),evidence_start_utc=world['start_inclusive_utc'],
        evidence_end_exclusive_utc=world['cutoff_exclusive_utc'],available_at_utc=world['available_at_utc'],
        status='saved_not_activated',source_path=str(source / 'worldview.json'),original_files=files,files=files,
        construction=dict(backend='zcode_cli',model='GLM-5.3',reasoning='max',prompt_version=world['prompt_version'],
            method='source_reviewed_accepted_artifact',review_sha256=jobs.sha(source / 'final_review.json'),
            evidence_sha256=jobs.sha(original / 'inputs/local_sources.json')))
    jobs.write(saved / 'manifest.json',manifest)
    publication=dict(version='worldview-publication-v3',default_construction_versions={'gold':'unrelated-default'},
        snapshot_preferences={'gold':{world['prompt_version']:{world['cutoff_exclusive_utc']:dict(worldview_id=wid,
            worldview_sha256=manifest['worldview_sha256'],status='reviewed_research_reference')}}})
    jobs.write(project / 'config/worldview_publication.json',publication)
    return dict(worldview_id=wid,worldview_sha256=manifest['worldview_sha256']), source, saved


@pytest.fixture
def project(tmp_path):
    project=tmp_path / 'project';(project / 'config').mkdir(parents=True)
    jobs.write(project / 'config/resource.json',{'fixture':True})
    resources={'fixture':dict(path='config/resource.json',snapshot='copy',sha256=jobs.sha(project / 'config/resource.json'))}
    workflows={name:dict(version='fixture',validation_status='offline_only',resources=['fixture'],defaults={},
                         asset_settings=dict(instrument='GC1!',source='marketfeed'))for name in settings.WORKFLOWS}
    active=dict(schema_version=settings.SCHEMA,revision=1,last_updated_at_utc='2026-12-01T00:00:00Z',
        last_used_at_utc=None,last_use=None,resources=resources,instruments={'gold':dict(revision=1,
            last_updated_at_utc='2026-12-01T00:00:00Z',last_used_at_utc=None,last_use=None,workflows=workflows)})
    jobs.write(project / settings.ACTIVE,active)
    return project


def test_original_acceptance_and_crlf_payload_are_verified_without_writes(project):
    pin,source,saved=install_published(project)
    paths=[p for p in project.rglob('*')if p.is_file()]
    before={str(p):jobs.sha(p)for p in paths}
    meta,files,seals=published.verify(pin,'gold','2026-01-02T00:00:00Z','2026-01-02T00:00:00Z',project=project)
    assert meta['source_model']==dict(backend='zcode_cli',model='GLM-5.3',reasoning='max')
    assert meta['available_at_utc']=='2026-12-01T00:02:00Z' and meta['evidence_sources']==1
    assert jobs.sha(files['evidence_payload'])==seals['evidence_payload']
    assert {str(p):jobs.sha(p)for p in paths}==before


@pytest.mark.parametrize('bad',['hash','instrument','cutoff','future','acceptance','content','diagnostics',
    'evidence','payload','model','reference','reference_manifest','prefix','availability','unpublished'])
def test_invalid_published_inputs_fail_closed(project,bad):
    pin,source,saved=install_published(project)
    instrument='gold';cutoff='2026-01-02T00:00:00Z';start=cutoff
    if bad=='hash':pin['worldview_sha256']='0'*64
    elif bad=='instrument':instrument='oil'
    elif bad=='cutoff':cutoff='2026-01-03T00:00:00Z'
    elif bad=='future':start='2026-01-01T00:00:00Z'
    elif bad in ('model','availability'):
        manifest=jobs.read(saved/'manifest.json')
        if bad=='model':manifest['construction']['model']='gpt-6.1-sol'
        else:manifest['available_at_utc']='2026-01-02T00:00:00Z'
        jobs.write(saved/'manifest.json',manifest)
    elif bad=='unpublished':
        pub=jobs.read(project/'config/worldview_publication.json');pub['snapshot_preferences']={}
        jobs.write(project/'config/worldview_publication.json',pub)
    else:
        target={'acceptance':source/'final_review.json','content':source/'reviewed.json','diagnostics':source/'checks.json',
            'evidence':saved/'local_sources.json','payload':source.parents[1]/'inputs/evidence_payload.json',
            'reference':source/'reference_payload.json','reference_manifest':source/'judge_reference_manifest.json',
            'prefix':source/'judge_system_prompt.txt'}[bad]
        target.write_text('{}')
    with pytest.raises((ValueError,KeyError)):
        published.verify(pin,instrument,cutoff,start,project=project)


def test_exact_requested_gold_snapshot_read_only():
    pin=dict(worldview_id=TARGET_ID,worldview_sha256=TARGET_SHA)
    metadata,files,seals=published.verify(pin,'gold','2026-06-20T00:00:00Z','2026-06-20T00:00:00Z')
    assert metadata['available_at_utc']=='2026-11-18T11:36:15.640837Z'
    assert metadata['source_model']==dict(backend='zcode_cli',model='GLM-5.3',reasoning='max')
    assert metadata['evidence_sources']==202
    assert metadata['reference_sha256']=='a0e401cd35439ead8ebeb17169c7cb993785507bfe2c5a2478872d07e278bf34'
    assert metadata==jobs.read(FIXTURES/'published_worldview_pin.json')['expected_worldview_source']
    assert jobs.read(files['review'])['live_use_approved'] is False
    assert all(jobs.sha(path)==seals[name]for name,path in files.items())


def test_published_pin_schema_and_old_pin_are_mutually_exclusive():
    req=jobs.read(FIXTURES/'windgate_chain.json')['requests'][2]
    schema=jobs.read(jobs.SCHEMA)
    def check(value):jsonschema.validate(value,{'$ref':'#/$defs/request','$defs':schema['$defs']})
    check(req);jobs.validate_request(req)
    req['input_bindings']['worldview']=dict(worldview_id=TARGET_ID,worldview_sha256=TARGET_SHA)
    check(req);jobs.validate_request(req)
    req['input_bindings']['worldview']['request_id']='fabricated'
    with pytest.raises(jsonschema.ValidationError):check(req)
    with pytest.raises(ValueError):jobs.validate_request(req)


@pytest.fixture
def pipeline_project(tmp_path,baseline,monkeypatch):
    import test_external_job_pipeline as pipeline
    return pipeline.project.__wrapped__(tmp_path,baseline,monkeypatch)


def test_real_terra_prepare_freezes_published_input_without_construction_job(pipeline_project,monkeypatch):
    import test_external_job_pipeline as pipeline
    from twits_mcp import external_job_bindings
    project=pipeline_project;registry=project/'registry'
    _,bg=pipeline.background_output(project,monkeypatch)
    pin,source,saved=install_published(project,source_id=2,text=HEADLINE,publication_time='2026-01-01T00:01:00Z')
    # Update publication pins only in this isolated fixture's two settings files.
    for path in (project/settings.ACTIVE,project/'config/workflow_configurations/windgate_gold_v1.json'):
        config=jobs.read(path)
        for resource in config['resources'].values():
            if resource['path']=='config/worldview_publication.json':
                resource['sha256']=jobs.sha(project/'config/worldview_publication.json')
        jobs.write(path,config)
    protected=[project/settings.ACTIVE,project/'config/worldview_publication.json',*source.iterdir(),*saved.iterdir()]
    before={str(p):jobs.sha(p)for p in protected if p.is_file()}
    def forbidden(*a,**kw):pytest.fail('published binding must not fabricate or rebuild a construction job')
    monkeypatch.setattr(pipeline.constructor,'prepare',forbidden)
    monkeypatch.setattr(pipeline.constructor,'process',forbidden)
    monkeypatch.setattr(external_job_bindings,'resolve',forbidden)
    sources=project/'headlines.jsonl'
    sources.write_text(json.dumps(dict(source_id=4,text='Gold climbed after a new policy announcement.',
                                      publication_time='2026-01-02T12:00:00Z'))+'\n')
    request=pipeline.request(project,'published-judge','worldview_judging','2026-01-02T00:00:00Z','2026-01-03T00:00:00Z',
        cutoff='2026-01-02T00:00:00Z',bindings=dict(background=pipeline.pin(bg,['accepted_background']),worldview=pin,
            sources=dict(path=str(sources),sha256=jobs.sha(sources))))
    view=jobs.prepare(request,registry=registry,project=project)['result']
    assert view['state']=='prepared',view.get('preparation_error')
    schema=jobs.read(jobs.SCHEMA)
    jsonschema.validate(jobs.envelope('prepare',view),{'$ref':'#/$defs/response','$defs':schema['$defs']})
    assert view['execution_plan']['primary']==dict(backend='codex_cli',model='gpt-6.1-terra',reasoning='low')
    assert view['execution_plan']['backup'] is None
    origin=view['execution_plan']['worldview_source']
    assert origin['source_model']==dict(backend='zcode_cli',model='GLM-5.3',reasoning='max')
    assert origin['worldview_id']==pin['worldview_id'] and origin['available_at_utc']=='2026-12-01T00:02:00Z'
    run=Path(view['run']);protocol=jobs.read(run/'protocol.json')
    assert protocol['worldview_sha256']==pin['worldview_sha256']
    assert protocol['cutoff_exclusive_utc']=='2026-01-02T00:00:00Z'
    assert protocol['worldview_available_at_utc']==origin['available_at_utc']
    resolved=settings.verify_snapshot(run,project=project)
    proof_path=run/resolved['resources']['external_published_acceptance']['run_path']
    assert jobs.read(proof_path)['files']['reference_manifest']['sha256']==jobs.sha(source/'judge_reference_manifest.json')
    assert all(jobs.read(p)['workflow']!='worldview_creation' for p in registry.glob('*/request.json'))
    assert {str(p):jobs.sha(p)for p in protected if p.is_file()}==before
    # Old approvals/registry/source changes cannot rebase or block frozen reads.
    (project/'config/worldview_publication.json').write_text('{}')
    (source/'worldview.json').write_text('{}')
    with sqlite3.connect(run/'checkpoint.sqlite3')as db:
        db.execute("UPDATE sources SET status='held',scope='uncertain_delivery',error='held without replay',corrections=3")
    db_hash=jobs.sha(run/'checkpoint.sqlite3')
    monkeypatch.setattr(jobs,'invoke',forbidden)
    current=jobs.prepare(request,registry=registry,project=project)['result']
    assert current['counts']=={'held':1} and current['failures'][0]['corrections']==3
    assert current['in_flight_or_unknown_deliveries'][0]['status']=='held_uncertain_delivery'
    assert jobs.sha(run/'checkpoint.sqlite3')==db_hash
    (run/resolved['resources']['external_published_review']['run_path']).write_text('{}')
    with pytest.raises(ValueError,match='snapshot changed'):
        jobs.inspect_job(request['request_id'],registry=registry,project=project)


def test_exact_gold_snapshot_prepares_in_isolation(pipeline_project,monkeypatch):
    import test_external_job_pipeline as pipeline
    from twits_mcp.models import ChannelMessage
    from twits_mcp.storage import MessageStorage
    from datetime import datetime,timezone
    project=pipeline_project;registry=project/'registry'
    pin=dict(worldview_id=TARGET_ID,worldview_sha256=TARGET_SHA)
    metadata,originals,hashes=published.verify(pin,'gold','2026-06-20T00:00:00Z','2026-06-20T00:00:00Z')
    # Copy the real accepted bytes to a temporary checkout. Only the copied
    # registry's source_path is relocated; no approval/content/hash is changed.
    for path in originals.values():
        target=project/path.relative_to(settings.PROJECT)
        target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(path,target)
    saved=project/'worldview_create/results'/TARGET_ID
    original_manifest=jobs.read(originals['registry_manifest'])
    for name in original_manifest['files']:
        source=originals['registry_manifest'].parent/name
        shutil.copyfile(source,saved/name)
    copied_manifest=copy.deepcopy(original_manifest)
    copied_manifest['source_path']=str(project/originals['worldview'].relative_to(settings.PROJECT))
    jobs.write(saved/'manifest.json',copied_manifest)
    for path in (project/settings.ACTIVE,project/'config/workflow_configurations/windgate_gold_v1.json'):
        config=jobs.read(path)
        for resource in config['resources'].values():
            if resource['path']=='config/worldview_publication.json':resource['sha256']=jobs.sha(project/'config/worldview_publication.json')
        jobs.write(path,config)
    storage=MessageStorage(project/'data/market_twits.sqlite3')
    text='Gold climbed after a new policy announcement.'
    storage.upsert_messages([ChannelMessage(-1001263412188,5,datetime(2026,6,21,12,tzinfo=timezone.utc),text,1,())])
    storage.process_duplicate_pending(-1001263412188)
    monkeypatch.setattr(jobs,'invoke',pipeline.launcher)
    bg_request=pipeline.request(project,'exact-bg','asset_background','2025-07-02T00:00:00Z','2026-06-22T00:00:00Z')
    bg=jobs.prepare(bg_request,registry=registry,project=project)['result']
    assert bg['state']=='prepared',bg.get('preparation_error')
    background_run=Path(bg['run'])
    pipeline.background.process(background_run,execute_fn=pipeline.mock_background_execute)
    bg=jobs.inspect_job('exact-bg',registry=registry,project=project)['result']
    sources=project/'exact_headline.jsonl'
    sources.write_text(json.dumps(dict(source_id=5,text=text,publication_time='2026-06-21T12:00:00Z'))+'\n')
    request=pipeline.request(project,'exact-published-judge','worldview_judging','2026-06-20T00:00:00Z','2026-06-22T00:00:00Z',
        cutoff='2026-06-20T00:00:00Z',bindings=dict(background=pipeline.pin(bg,['accepted_background']),worldview=pin,
            sources=dict(path=str(sources),sha256=jobs.sha(sources))))
    result=jobs.prepare(request,registry=registry,project=project)['result']
    assert result['state']=='prepared',result.get('preparation_error')
    run=Path(result['run']);protocol=jobs.read(run/'protocol.json')
    resolved=settings.verify_snapshot(run,project=project)
    assert protocol['worldview_sha256']==TARGET_SHA
    assert result['execution_plan']['worldview_source']==metadata
    assert result['execution_plan']['primary']==dict(backend='codex_cli',model='gpt-6.1-terra',reasoning='low')
    assert result['execution_plan']['backup'] is None
    assert jobs.sha(run/resolved['resources']['external_published_worldview']['run_path'])==TARGET_SHA
    assert all(jobs.sha(path)==hashes[name]for name,path in originals.items())
    assert all(jobs.read(p)['workflow']!='worldview_creation'for p in registry.glob('*/request.json'))
