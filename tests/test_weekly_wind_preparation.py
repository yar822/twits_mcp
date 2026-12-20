import json
from pathlib import Path
import sqlite3
import subprocess
import sys
from types import SimpleNamespace

import pytest

from tests.test_weekly_wind_export import AT, CUTOFF, SavedSources, request
from twits_mcp import weekly_wind_inputs as inputs
from twits_mcp import weekly_wind_preparation as weekly
from twits_mcp.weekly_wind_sources import EvidencePending, clock, digest


START = '2026-12-06T21:00:00Z'
PROJECT = Path(__file__).resolve().parents[1]


def bound_request(series):
    value = request(series)
    binding = weekly.jobs.read(PROJECT / weekly.POLICY)[series]
    return dict(value, policy=binding['policy'], source_policy_sha256=digest(binding['policy']),
                recipe_sha256=binding['recipe_sha256'])


def copy_workflows(project, asset):
    config = weekly.workflow_settings.load_active(project=PROJECT)
    item = config['instruments'][asset]
    wanted = {name for workflow in item['workflows'].values() for name in workflow['resources']}
    config.update(instruments={asset: item}, resources={k: config['resources'][k] for k in wanted})
    (project / 'config').mkdir(parents=True, exist_ok=True)
    weekly.jobs.write(project / weekly.workflow_settings.ACTIVE, config)
    for resource in config['resources'].values():
        path = project / resource['path']
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_bytes((PROJECT / resource['path']).read_bytes())
    return config


@pytest.fixture
def isolated(tmp_path):
    binding = tmp_path / weekly.POLICY
    binding.parent.mkdir()
    binding.write_bytes((PROJECT / weekly.POLICY).read_bytes())
    db = tmp_path / 'cache.sqlite3'
    with sqlite3.connect(db) as connection:
        connection.execute('CREATE TABLE sync_coverage_ranges(channel_id INTEGER, covered_from TEXT, covered_to TEXT)')
    settings = SimpleNamespace(project_root=tmp_path)
    settings.for_channel = lambda name: SimpleNamespace(database_path=db, channel_id=1 if name == 'marketfeed' else 2)
    return settings


def test_cutoff_idempotency_and_independent_assets(isolated):
    now = [clock('2026-12-13T20:59:59Z')]
    sources = SavedSources()
    service = weekly.WeeklyPreparation(isolated, sources=sources, now=lambda: now[0])
    gold = bound_request('gold-v23')
    first = service.advance(gold)
    assert first['state'] == 'waiting_evidence' and not sources.calls
    assert service.advance(dict(gold, cutoff_utc='2026-12-13T21:00:00+00:00'))['job_id'] == first['job_id']
    now[0] = AT
    with sqlite3.connect(isolated.for_channel('marketfeed').database_path) as connection:
        connection.execute('INSERT INTO sync_coverage_ranges VALUES(1,?,?)', ('2026-09-10T00:00:00Z', CUTOFF))
    class NoBtc(SavedSources):
        def recent_judged(self, policy, *args):
            if policy['asset'] == 'btc':
                raise EvidencePending('Saved lineage does not cover the week')
            return super().recent_judged(policy, *args)

    service = weekly.WeeklyPreparation(isolated, sources=NoBtc(), now=lambda: now[0])
    btc = service.advance(bound_request('btc-v8'))
    assert btc['state'] == 'version_decision_required'
    ready = service.advance(gold)
    assert ready['state'] == 'ready' and ready['job_id'] == first['job_id']
    output = service.report(ready['job_id'], outputs=True)
    assert output['evidence']['sha256'] == ready['packet_sha256']
    assert output['evidence']['packet']['cutoff_utc'] == CUTOFF
    assert output['evidence']['packet']['prepared_at_utc'] == AT.isoformat()
    assert service.advance(gold) == ready
    assert service.report(btc['job_id']) == btc


def test_rejects_source_policy_and_istanbul_mismatches(isolated):
    service = weekly.WeeklyPreparation(isolated, sources=SavedSources(), now=lambda: AT)
    value = bound_request('gold-v23')
    policy = dict(value['policy'], worldview_family='different')
    with pytest.raises(inputs.VersionDecision, match='owner binding'):
        service.advance(dict(value, policy=policy, source_policy_sha256=digest(policy)))
    with pytest.raises(inputs.VersionDecision, match='recipe hash'):
        service.advance(dict(value, recipe_sha256='a'*64))
    with pytest.raises(ValueError, match='Asset, Monday week'):
        service.advance(dict(value, local_cutoff='2026-12-14T00:00:00+02:00'))


def test_preview_seals_friday_evidence_before_the_monday_forecast(isolated):
    evidence = '2026-12-11T14:36:00Z'
    now = clock('2026-12-11T15:00:00Z')

    class PreviewSources(SavedSources):
        def worldview(self, policy, cutoff, bound=None):
            assert cutoff == clock(evidence)
            return super().worldview(policy, cutoff, bound)

        def background(self, instrument, channel, version, start, end, at):
            assert end == clock(evidence)
            rows, proof = super().background(instrument, channel, version, start, end, at)
            rows = [dict(row, ts='2026-12-11T14:35:59Z') if row['id'] == '100:9' else row for row in rows]
            return rows, dict(proof, available_at_utc=now.isoformat())

        def gold_originals(self, start, cutoff, at, worldview):
            assert start == clock(START) and cutoff == clock(evidence)
            return [], dict(complete=True, sha256='c' * 64, available_at_utc=at.isoformat())

    with sqlite3.connect(isolated.for_channel('marketfeed').database_path) as connection:
        connection.execute('INSERT INTO sync_coverage_ranges VALUES(1,?,?)',
                           ('2026-09-10T00:00:00Z', evidence))
    sources = PreviewSources()
    service = weekly.WeeklyPreparation(isolated, sources=sources, now=lambda: now)
    official = bound_request('gold-v23')
    production = service.advance(official)
    assert production['state'] == 'waiting_evidence' and not sources.calls
    preview = dict(official, evidence_cutoff_utc=evidence)
    ready = service.advance(preview)
    assert ready['state'] == 'ready' and ready['job_id'] != production['job_id']
    packet = service.report(ready['job_id'], outputs=True)['evidence']['packet']
    assert packet['cutoff_utc'] == CUTOFF and packet['evidence_cutoff_utc'] == evidence
    assert packet['recent'][0]['published_at_utc'] == '2026-12-11T14:35:59+00:00'
    assert packet['wire_metadata']['clocks']['provisional']
    assert 'previews' in Path(ready['packet_path']).parts
    assert service.advance(preview) == ready and service.report(production['job_id']) == production


@pytest.mark.parametrize('series', ('btc-worldv71-v1', 'mx-judge14-v1'))
def test_native_judge_follows_only_registered_compatible_background_extensions(tmp_path, series):
    from twits_mcp.background_promotion_btc_v1 import reference
    from worldview_create import background_publication as store

    value = bound_request(series)
    asset = value['policy']['asset']
    config = copy_workflows(tmp_path, asset)
    active = tmp_path / weekly.workflow_settings.ACTIVE
    binding = weekly.jobs.read(PROJECT / weekly.POLICY)[series]
    pin = binding['workflow_sha256']
    baseline = binding['native_background_baseline']
    work = config['instruments'][asset]['workflows']['worldview_judging']
    index = dict(v3=dict(active_revision=store.LEGACY_REVISION), asset_publications={})
    for key, original in baseline.items():
        assert config['resources'][key] == original
        parent = weekly.jobs.read(tmp_path / original['path'])
        summary = weekly.jobs.read(PROJECT / parent['summary']['path'])
        for field in ('summary', 'decisions'):
            path = tmp_path / parent[field]['path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((PROJECT / parent[field]['path']).read_bytes())
        scope = dict(parent['scope'], end_exclusive_utc=START, cutoff_exclusive_utc=START)
        folder = tmp_path / 'fixture-publication' / key
        folder.mkdir(parents=True)
        summary_path = folder / 'summary.json'
        weekly.jobs.write(summary_path, dict(summary, scope=scope))
        revision = 'v4-weekly-fixture-' + parent['channel']
        new = dict(parent, scope=scope, revision=revision, observed_through_exclusive_utc=START,
                   published_at_utc=CUTOFF, summary=reference(summary_path, tmp_path))
        descriptor = folder / 'publication.json'
        weekly.jobs.write(descriptor, new)
        ref = reference(descriptor, tmp_path)
        config['resources'][key] = dict(ref, snapshot='copy')
        instrument, channel, channel_id = (new[k] for k in ('instrument', 'channel', 'channel_id'))
        index['asset_publications'][f'{instrument}/{channel}'] = dict(
            instrument=instrument, channel=channel, channel_id=channel_id,
            default_version='v4', v4=dict(active_revision=revision, snapshot=ref))
    weekly.jobs.write(active, config)
    world = dict(worldview_sha256=work['asset_settings']['prepared_prefix_worldview_sha256'],
                 worldview_id=value['policy']['worldview_id'], construction_version=value['policy']['worldview_family'],
                 evidence_end_exclusive_utc='2025-10-20T00:00:00Z')

    def prepare():
        return inputs.native_judge_plan(SimpleNamespace(project=tmp_path), value, pin, world,
                                        clock(START), clock(CUTOFF), {}, AT, background_baseline=baseline)

    (tmp_path / store.INDEX).parent.mkdir(parents=True, exist_ok=True)
    weekly.jobs.write(tmp_path / store.INDEX, {**index, 'asset_publications': {}})
    with pytest.raises(EvidencePending, match='publication registry must agree'):
        prepare()
    weekly.jobs.write(tmp_path / store.INDEX, index)
    plan = prepare()
    assert plan['workflow_sha256'] != pin
    assert {proof['sha256'] for proof in plan['context_proofs']} == {
        config['resources'][key]['sha256'] for key in baseline}

    work['notes'] = 'Use a different native Judge workflow'
    weekly.jobs.write(active, config)
    with pytest.raises(inputs.VersionDecision, match='resource identity differs'):
        prepare()
    config = weekly.jobs.read(active)
    original_config = weekly.workflow_settings.load_active(project=PROJECT)
    config['instruments'][asset]['workflows']['worldview_judging'] = (
        original_config['instruments'][asset]['workflows']['worldview_judging'])
    key = next(iter(baseline))
    path = tmp_path / config['resources'][key]['path']
    descriptor = weekly.jobs.read(path)
    originals = tmp_path / descriptor['decisions']['path']
    rows = [json.loads(line) for line in originals.read_bytes().splitlines()]
    rows[0]['reason'] += ' Changed historical judgment.'
    decisions = path.parent / 'changed_decisions.jsonl'
    decisions.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')
    descriptor['decisions'] = reference(decisions, tmp_path)
    summary_path = tmp_path / descriptor['summary']['path']
    summary = weekly.jobs.read(summary_path)
    summary['files']['decisions.jsonl'] = descriptor['decisions']['sha256']
    weekly.jobs.write(summary_path, summary)
    descriptor['summary'] = reference(summary_path, tmp_path)
    weekly.jobs.write(path, descriptor)
    ref = reference(path, tmp_path)
    config['resources'][key] = dict(ref, snapshot='copy')
    index['asset_publications'][f"{descriptor['instrument']}/{descriptor['channel']}"]['v4']['snapshot'] = ref
    weekly.jobs.write(tmp_path / store.INDEX, index)
    weekly.jobs.write(active, config)
    with pytest.raises(inputs.VersionDecision, match='changed decisions or originals'):
        prepare()


def test_partial_mcp_coverage_waits_and_late_receipt_closes_only_gap(isolated):
    start, end = map(clock, (START, CUTOFF))
    frontier = clock('2026-12-10T00:00:00Z')
    db = isolated.for_channel('marketfeed').database_path
    with sqlite3.connect(db) as connection:
        connection.execute('INSERT INTO sync_coverage_ranges VALUES(1,?,?)',
                           (START, (frontier-weekly.TICK).isoformat()))
    requests = []

    def fetch(settings, channel, low, high):
        requests.append((channel, low, high))
        if len(requests) == 2:
            with sqlite3.connect(db) as connection:
                connection.execute('INSERT INTO sync_coverage_ranges VALUES(1,?,?)',
                                   (low.isoformat(), (high-weekly.TICK).isoformat()))
        return {'sync': {'requested_range_covered': True}}

    service = weekly.WeeklyPreparation(isolated, sources=SavedSources(), fetch=fetch, now=lambda: AT)
    entry = isolated.project_root
    with pytest.raises(EvidencePending, match='still has an unresolved'):
        service.ensure_coverage(entry, 'marketfeed', start, end, True)
    assert service.ensure_coverage(entry, 'marketfeed', start, end, True)['end_exclusive_utc'] == end.isoformat()
    service.ensure_coverage(entry, 'marketfeed', start, end, True)
    assert requests == [('marketfeed', frontier, end)] * 2


def test_si_saved_coverage_is_per_source(monkeypatch):
    end = clock(CUTOFF)
    marketfeed_end = '2026-12-09T08:29:48.577413Z'
    selected = dict(dataset_id='old', configuration_version='si-v1', is_preferred_dataset=True,
        eligible_segments=[dict(publication_start_utc=START, publication_end_exclusive_utc=marketfeed_end)],
        registered_at_utc=marketfeed_end, dataset=dict(published_at_utc=marketfeed_end))
    monkeypatch.setattr(inputs.judged_messages, 'list_datasets', lambda **kwargs: {'datasets': [selected]})
    sources = SimpleNamespace(project=PROJECT, read_judged=lambda *args: (
        [dict(channel='marketfeed', publication_time='2026-12-08T00:00:00Z')],
        dict(source_status_counts={'judged': 1}),
        dict(source_ends_exclusive_utc={'marketfeed': marketfeed_end, 'markettwits': '2026-12-02T11:59:59Z'})))
    rows, proofs, windows = inputs.saved_judge(sources, dict(asset='si', configuration_version='si-v1'),
                                               clock(START), end, AT)
    assert len(rows) == 1
    assert proofs[0]['source_ends_exclusive_utc'] == {'marketfeed': clock(marketfeed_end).isoformat()}
    assert list(inputs.gaps(windows['markettwits'], clock(START), end)) == [(clock(START), end)]


@pytest.mark.parametrize('series', ('brent-sol-v1', 'nasdaq-sol-v1', 'usdrub-sol-hm-v1'))
def test_real_frozen_judge_engine_with_simulated_native_delivery(tmp_path, monkeypatch, series):
    from llm_backend import python_runtime
    from llm_backend.execution_v6 import execute, ExecutionConfig, ExecutionFailure
    from llm_backend.relay_backend_v8 import execution_kwargs
    from tests.test_relay_workflow_v1 import FakeScheduler
    from tests.test_unattended_judge_v3 import FakeTransport, judgment
    from worldview_judge import weekly_wind_forward_v1 as driver

    # Snapshot only this Judge's production resource pins into an isolated fixture project.
    project = tmp_path / 'project'
    asset = bound_request(series)['policy']['asset']
    config = copy_workflows(project, asset)
    request_value = bound_request(series)
    historical = SavedSources()
    world, raw = historical.worldview(request_value['policy'], clock(CUTOFF))
    world['construction_version'] = request_value['policy']['worldview_family']
    work = config['instruments'][asset]['workflows']['worldview_judging']
    pin = digest(dict(workflow=work, resources={k: config['resources'][k] for k in work['resources']}))
    rows = [dict(source_id=i*2 if asset == 'si' else i, text=f'Original headline {i}', metadata=dict(
        origin_source_id=i, channel_id=0, channel='marketfeed', judge_week='weekly',
        publication_time='2026-12-10T00:00:00Z')) for i in range(1, 23)]
    child = dict(rows=rows, week=dict(worldview_id=world['worldview_id'], worldview_sha256=world['worldview_sha256'],
        worldview_cutoff_exclusive_utc=world['evidence_end_exclusive_utc']), prefix='Frozen prompt', topics=['Test'],
        start_utc=START, end_exclusive_utc=CUTOFF, worldview=world, workflow_sha256=pin,
        configuration_version=request_value['policy']['configuration_version'], source_proofs=[], context_proofs=[],
        windows={'marketfeed': [(START, CUTOFF)]})
    run = tmp_path / 'judge'
    monkeypatch.setattr(python_runtime, 'select', lambda *args, **kwargs: None)
    protocol = driver.prepare(run, asset, child, project=project)
    check = subprocess.run([sys.executable, '-I', '-c',
        'import sys; sys.path.insert(0, sys.argv[1]); '
        'from worldview_judge import weekly_wind_forward_v1 as driver; '
        'from pathlib import Path; driver.verify(Path(sys.argv[2])); '
        'driver.import_module("worldview_judge." + driver.DRIVERS[sys.argv[3]][0])',
        str(run/'runtime'), str(run), asset], capture_output=True, text=True, check=False)
    assert check.returncode == 0, check.stderr
    scheduler = FakeScheduler()
    transport = FakeTransport(lambda sources, phase, i: (
        {'text': '{"results": ['} if phase == 'initial' and len(sources) == 2
        else {'rows': [judgment(source, strength='high') for source in sources]}))

    def send(run, _, token, phase, sources, key, lease):
        if asset == 'si':
            sources = [dict(source, channel_id=0) for source in sources]
        c = protocol['effective_settings']
        settings = ExecutionConfig(backend=c['backend'], model=c['model'], provider_slug=c['provider_slug'],
            provider_response_name=c['provider_response_name'], reasoning_effort=c['reasoning'],
            **execution_kwargs(protocol['relay_backend']))
        user = ('The prior completed output was malformed.\n\n' if phase == 'correction' else '') + json.dumps(dict(sources=sources))
        try:
            return execute(settings, [dict(role='system', content='Frozen prompt'), dict(role='user', content=user)],
                root=run/'requests'/token/'execution', provenance=dict(protocol_sha256=weekly.jobs.sha(run/'protocol.json'),
                request_token=token, phase=phase), transport=transport)
        except ExecutionFailure as exc:
            return exc.record
        finally:
            scheduler.call('release', lease['id'], {})

    summary = driver.run_engine(run, send=send, scheduler=scheduler)
    assert summary['accepted'] == 22 and summary['pending'] == 0
    assert [(r['phase'], len(r['sources'])) for r in transport.calls] == [
        ('initial', 20), ('initial', 2), ('correction', 2)]
    assert driver.run_engine(run, send=send, scheduler=scheduler)['accepted'] == 22
    assert len(transport.calls) == 3
    engine = object.__new__(weekly.WeeklyPreparation)
    plan = dict(judge=child, saved_rows=[], saved_proofs=[], frozen_at_utc=AT.isoformat())
    saved, proof, _ = engine.accept_judge('a'*64, request_value, plan, run)
    assert [r['source_id'] for r in saved] == list(range(1, 23))
    assert proof['provenance']['final_audit_sha256'] == weekly.jobs.sha(run/'FINAL_AUDIT.json')
    assert all(r['text'] == rows[i]['text'] for i, r in enumerate(saved))

from tests.test_message_filter_pipeline import baseline  # pytest fixture


def test_gold_background_gap_uses_real_runner_and_unpublished_output(isolated, baseline, monkeypatch):
    from tests.test_message_filter_pipeline import CHANNEL, upgrade
    from twits_mcp.models import ChannelMessage
    from worldview_create import background_job_v21

    project = isolated.project_root
    cfg = copy_workflows(project, 'gold')
    db, storage, _ = upgrade(baseline)
    start, end = map(clock, ('2026-12-10T00:00:00Z', CUTOFF))
    body = 'Gold rose sharply as the US dollar weakened after the Federal Reserve announced an interest rate cut.'
    storage.upsert_messages([ChannelMessage(CHANNEL, 17, start, body, 1, ())])
    storage.process_duplicate_pending(CHANNEL)
    storage.extend_coverage(CHANNEL, clock('2026-09-10T00:00:00Z'), end)
    (project / 'data').mkdir(exist_ok=True)
    target = project / 'data/market_twits.sqlite3'
    with sqlite3.connect(db) as source, sqlite3.connect(target) as copy:
        source.backup(copy)
    isolated.for_channel = lambda name: SimpleNamespace(database_path=target, channel_id=CHANNEL)
    recent = dict(source_id='marketfeed:17', text=body, publication_time=start.isoformat())

    class Gap(SavedSources):
        def background(self, *args):
            raise EvidencePending('Archived Background is incomplete')

        def background_result(self, *args):
            return dict(messages=[], coverage=dict(complete=False, gaps=[dict(start=start.isoformat(),
                end=(end-weekly.TICK).isoformat())]), dataset=dict(prompt_version='generic_asset_v6_2_9_draft',
                filter_version='asset-evidence-preparation-v3.5-asset-reference', backend='zcode_cli',
                model='GLM-5.3', reasoning_effort='low', published_at_utc='2026-12-11T00:00:00Z'))

        def gold_originals(self, *args):
            return [recent], dict(complete=True, sha256=digest(recent), available_at_utc=AT.isoformat())

    calls = []
    def simulated_model(config, messages, *, root, provenance, **kwargs):
        payload = json.loads(messages[1]['content'])['sources']
        assert all(set(row) == {'source_id', 'text'} for row in payload)
        calls.extend(payload)
        path = root/'requests'/'simulated'/'attempt'/'response_text.txt'
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({'results': [dict(id=row['source_id'], reason='Reported response.',
            decision='include') for row in payload]}), encoding='utf-8')
        return SimpleNamespace(record=dict(request_id='simulated', available_at_utc=AT.isoformat(),
            attempt=dict(http_status=200, delivery_status='http_response_received')))

    monkeypatch.setattr(background_job_v21, 'now', lambda: AT.isoformat())
    def invoke(module, args, folder, label, *, project):
        assert module == 'twits_mcp.workflow_selection'
        background_job_v21.prepare(args[1], 'gold', start.isoformat(), end.isoformat(), configuration=cfg, project=project)
        return 0

    def fake_run(run, intent, *, resume):
        summary = background_job_v21.process(run, resume=resume, execute_fn=simulated_model)
        assert not summary['pending']
        return 0

    service = weekly.WeeklyPreparation(isolated, sources=Gap(), now=lambda: AT, invoke=invoke)
    monkeypatch.setattr(service, 'run_background', fake_run)
    value = bound_request('gold-v23')
    first = service.advance(value)
    assert first['state'] == 'awaiting_inference' and calls == []
    authorized = dict(inference=True, authorized_by='isolated simulation', authorized_at_utc=CUTOFF)
    second = service.advance(value, authorization=authorized)
    assert second['state'] == 'ready' and second['job_id'] == first['job_id']
    assert [row['text'] for row in calls] == [body]
    packet = service.report(second['job_id'], outputs=True)['evidence']['packet']
    assert [row['source_id'] for row in packet['recent']] == [17]
    assert packet['proofs']['background']['local_extensions'][0]['start_utc'] == start.isoformat()
    assert len(second['inference_actions']) == 1
    assert service.advance(value, authorization=authorized) == second
    assert len(calls) == 1
