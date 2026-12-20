import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading

import pytest

from llm_backend.execution_v6 import execute, ExecutionConfig, ExecutionFailure
from llm_backend.files import now
from tests.test_relay_workflow_v1 import FakeScheduler
from tests.test_unattended_judge_v3 import judgment
from tests.test_weekly_wind_export import AT, CUTOFF, SavedSources
from tests.test_weekly_wind_preparation import PROJECT, START, bound_request, copy_workflows
from twits_mcp import weekly_wind_preparation as weekly
from twits_mcp.weekly_wind_export import prepare, read_packet, seal_packet
from twits_mcp.weekly_wind_sources import clock, digest
from worldview_judge import judge_execution_v1 as execution, sonnet_1301_v1 as backup
from worldview_judge.unattended_state_v2 import State
from worldview_judge.weekly_context_v1 import prefix_path


POLICY = dict(version=backup.VERSION, effective_settings=dict(backend='claude_cli',
    model=backup.MODEL, reasoning='low', provider_slug='claude-cli',
    provider_response_name='Anthropic Claude subscription'), relay_backend={'backend': 'claude_cli'})
NATIVE = PROJECT/'research/windgate_weekly_preparation/v1/f30070c4fb8a6f1285efd468589d6384e71b2189b75c0879eaacfb4f64a59163/judge/run'


def native_fixture(root):
    protocol = backup.read(NATIVE/'protocol.json')
    for relative in (*protocol['frozen_files'], 'protocol.json', 'protocol.sha256'):
        target = root/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(NATIVE/relative, target)
    state = State(root)
    state.initialize(backup.rows(root/'inputs/sources.jsonl'))
    state.close()


def forward_fixture(root, project, monkeypatch):
    from llm_backend import python_runtime
    from worldview_judge.weekly_wind_forward_v1 import prepare as stage

    config = copy_workflows(project, 'oil')
    world, raw = SavedSources().worldview({}, clock(CUTOFF))
    world['construction_version'] = 'fixture'
    work = config['instruments']['oil']['workflows']['worldview_judging']
    pin = digest(dict(workflow=work, resources={k: config['resources'][k] for k in work['resources']}))
    rows = [dict(source_id=i, text=f'Original headline {i}', metadata=dict(origin_source_id=i, channel='marketfeed',
        judge_week='weekly', publication_time='2026-12-10T00:00:00Z')) for i in range(1, 23)]
    child = dict(rows=rows, week=dict(worldview_id=world['worldview_id'], worldview_sha256=world['worldview_sha256'],
        worldview_cutoff_exclusive_utc=world['evidence_end_exclusive_utc']), prefix='Frozen prompt', topics=['Test'],
        start_utc=START, end_exclusive_utc=CUTOFF, worldview=world, workflow_sha256=pin,
        configuration_version='fixture', source_proofs=[], context_proofs=[], windows={'marketfeed': [(START, CUTOFF)]})
    monkeypatch.setattr(python_runtime, 'select', lambda *args, **kwargs: None)
    stage(root, 'oil', child, project=project)
    return dict(judge=child, saved_rows=[], saved_proofs=[], frozen_at_utc=AT.isoformat(), worldview=[world, raw])


def simulated_receipt(config, messages, root, provenance, *, status, code, uncertain=False):
    def transmit(job):
        body, _, _, output, _, _, _ = job
        items = json.loads(body['messages'][1]['content'].split('\n\n')[-1])['sources']
        target = Path(output).with_suffix('')
        target.mkdir(parents=True)
        raw = {'results': [judgment(source, strength='high') for source in items]} if status == 200 else None
        (target/'response_text.txt').write_text(json.dumps(raw), encoding='utf-8')
        (target/'response_metadata.json').write_text(json.dumps({'stop_reason': 'end_turn' if raw else None}), encoding='utf-8')
        return dict(http_status=status, code=code, raw=raw, timed_out=uncertain,
                    delivery_status='unknown' if uncertain else 'http_response_received',
                    completion_confirmed=status == 200, fatal_backend=False, retryable=False,
                    available_at_utc=now(), relay={'release': 'isolated-fixture'},
                    inference_requests=1, connection_attempts=1)
    try:
        execute(config, messages, root=root, provenance=provenance, transport=transmit,
                rate_controller_directory=root/'simulated-relay')
    except ExecutionFailure:
        pass


@pytest.mark.parametrize('path,scenario', [
    ('forward', 'success'), ('forward', 'rejected'), ('forward', 'uncertain'),
    ('forward', 'other-primary'), ('forward', 'protected'), ('native', 'success'),
])
def test_shared_relay_backup(tmp_path, monkeypatch, path, scenario):
    run = tmp_path/'run'
    if path == 'native':
        native_fixture(run)
    else:
        plan = forward_fixture(run, tmp_path/'project', monkeypatch)
    protocol = execution.adopt(run, project=PROJECT, policy=POLICY)
    assert protocol['execution_protocol_version'] == execution.VERSION
    check = subprocess.run([sys.executable, '-I', '-c',
        'import sys; sys.path.insert(0, sys.argv[1]); '
        'from worldview_judge import judge_execution_v1, relay_engine_sonnet_1301_v1; '
        'from llm_backend.relay_transport_v8 import make_executor', str(run/'runtime')],
        capture_output=True, text=True, check=False)
    assert check.returncode == 0, check.stderr
    class BackupScheduler(FakeScheduler):
        def call(self, operation, *args):
            if scenario == 'protected' and operation == 'admit':
                return {'status': 'protected_stop'}
            return super().call(operation, *args)

    primary, alternate = FakeScheduler(), BackupScheduler()
    primary_calls, backup_calls = [], []
    lock = threading.Lock()

    def send_primary(run, frozen, token, phase, sources, key, lease):
        with lock:
            first = not primary_calls
            if not first and scenario != 'other-primary':
                assert list((run/backup.ROOT/'batches').glob('*/plan.json'))
            primary_calls.append([row['source_id'] for row in sources])
        config = frozen['effective_settings']
        settings = ExecutionConfig(backend=config['backend'], model=config['model'],
            provider_slug=config['provider_slug'], provider_response_name=config['provider_response_name'],
            reasoning_effort=config['reasoning'])
        system = prefix_path(run, frozen, [row['source_id'] for row in sources]).read_text(encoding='utf-8')
        messages = [dict(role='system', content=system), dict(role='user', content=json.dumps({'sources': sources}))]
        try:
            simulated_receipt(settings, messages, run/'requests'/token/'execution', dict(
                protocol_sha256=backup.sha(run/'protocol.json'), request_token=token, phase=phase),
                status=400 if first else 200, code=('1302' if scenario == 'other-primary' else '1301') if first else None)
        finally:
            primary.call('release', lease['id'], {})

    def send_alternate(run, folder, protocol, policy, plan, scheduler, lease, provenance):
        original = backup.verified_record(run/plan['primary_receipt'])
        batch = original['request']['body']['messages']
        backup_calls.append((plan['source_ids'], digest(batch), provenance))
        settings = ExecutionConfig(
            backend='claude_cli', model=backup.MODEL, provider_slug='claude-cli',
            provider_response_name='Anthropic Claude subscription', reasoning_effort='low')
        try:
            simulated_receipt(settings, batch, folder/'execution', provenance,
                              status=400 if scenario == 'rejected' else (None if scenario == 'uncertain' else 200),
                              code='claude_request_rejected' if scenario == 'rejected' else None,
                              uncertain=scenario == 'uncertain')
        finally:
            scheduler.call('release', lease['id'], {})

    result = execution.run_engine(run, send=send_primary, scheduler=primary, backup_scheduler=alternate,
                                  backup_transmit=send_alternate)
    root, policy = backup.location(run)
    status = backup.state_view(root, policy)
    assert all(len(batch) <= 20 for batch in primary_calls)
    assert len(primary_calls[0]) == 20
    assert len({sid for batch in primary_calls for sid in batch}) == sum(map(len, primary_calls))
    assert len(primary_calls) > 1
    assert len(backup_calls) == (scenario not in ('other-primary', 'protected'))
    assert result['pending'] == (0 if scenario == 'success' else 20)
    assert status['affected_headlines'] == (0 if scenario == 'other-primary' else 20)
    assert status['recovered_headlines'] == (20 if scenario == 'success' else 0)
    if scenario == 'protected':
        assert status['batches'] == {'protected_stop': 1}
        assert not weekly.WeeklyPreparation.terminal_holds(run, 'judge')
        assert not weekly.WeeklyPreparation.partial_judge_ready(run)
    if path == 'forward' and scenario in ('rejected', 'uncertain', 'other-primary'):
        assert weekly.WeeklyPreparation.partial_judge_ready(run)
        engine = object.__new__(weekly.WeeklyPreparation)
        rows, proof, _ = engine.accept_judge('a'*64, bound_request('brent-sol-v1'), plan, run, partial=True)
        assert proof['complete'] is False
        coverage = proof['headline_coverage']
        assert (coverage['accepted'], coverage['expected'], coverage['unresolved']) == (2, 22, 20)
        assert {row['source_id'] for row in rows}.isdisjoint(
            item['source_id'] for item in coverage['unresolved_sources'])
    assert weekly.WeeklyPreparation.child_complete(run, 'judge') is (scenario == 'success')
    if scenario == 'success':
        folder, = (root/'batches').iterdir()
        (folder/'outcome.json').unlink()  # Simulate the worker dying after durable delivery.
        backup.finish_batch(run, folder, protocol, policy, scheduler=alternate, transmit=send_alternate)
        assert len(backup_calls) == 1
        assert backup.read(folder/'outcome.json')['state'] == 'accepted'
        assert execution.run_engine(run, send=send_primary, scheduler=primary, backup_scheduler=alternate,
                                    backup_transmit=send_alternate)['pending'] == 0
        assert len(backup_calls) == 1
        if path == 'forward':
            engine = object.__new__(weekly.WeeklyPreparation)
            request = bound_request('brent-sol-v1')
            recent = engine.accept_judge('a'*64, request, plan, run)
            background = SavedSources().background('BRN1!', 'marketfeed', 'v1', clock(START), clock(CUTOFF), AT)
            at = max(AT, clock(recent[1]['available_at_utc']))
            packet = prepare(request, weekly.FrozenSources(plan, background=background, recent=recent), at=at)
            packet_file = tmp_path/'packet.json'
            seal_packet(packet_file, packet)
            assert read_packet(packet_file, request)['packet']['proofs']['recent']['provenance']['sonnet_backup']['recovered_headlines'] == 20
    else:
        assert not weekly.WeeklyPreparation.child_complete(run, 'judge')


def test_brent_preview_recovery_preserves_original_checkpoint(tmp_path, monkeypatch):
    from worldview_judge import brent_preview_sonnet_recovery_v1 as recovery

    origin = PROJECT/'research/windgate_weekly_preparation/v1'/recovery.JOB_ID
    entry = tmp_path/recovery.JOB_ID
    entry.mkdir()
    for name in ('request.json', 'evidence_plan.json'):
        shutil.copyfile(origin/name, entry/name)
    run = entry/'judge/run'
    shutil.copytree(origin/'judge/run', run)
    for name in ('child.json', 'plan.json', 'preparation.intent.json'):
        shutil.copyfile(origin/'judge'/name, entry/'judge'/name)
    primary_path = run/'judgments.jsonl'
    primary_hash = backup.sha(primary_path)
    monkeypatch.setattr(backup, 'binding', lambda: POLICY)
    plan_path = recovery.prepare(entry)
    plan = backup.read(plan_path)
    assert plan['evidence_cutoff_utc'] == '2026-12-18T21:47:00Z'
    assert plan['accepted_primary_count'] == 114 and plan['backup_count'] == 20
    assert backup.state_view(plan_path.parent, POLICY)['batches'] == {'awaiting_execution_approval': 1}
    calls = []

    from types import SimpleNamespace

    def forbid_inference(*args, **kwargs):
        pytest.fail('A saved Judge may be exported without inference')

    settings = SimpleNamespace(project_root=PROJECT)
    service = weekly.WeeklyPreparation(settings, registry=tmp_path, export_root=tmp_path/'exports',
                                       sources=SavedSources(), invoke=forbid_inference)
    request = weekly.sealed_read(entry/'request.json')['request']
    first = service.advance(request, allow_partial=True)
    assert first['state'] == 'partial_ready' and first['job_id'] == recovery.JOB_ID
    coverage = first['headline_coverage']
    assert (coverage['accepted'], coverage['expected'], coverage['unresolved']) == (114, 134, 20)
    assert service.advance(request, allow_partial=True)['packet_sha256'] == first['packet_sha256']
    assert service.report(first['job_id'], outputs=True)['evidence'] is None
    partial = service.report(first['job_id'], outputs=True, allow_partial=True)['evidence']
    assert partial['packet']['evidence_cutoff_utc'] == recovery.EVIDENCE_END
    assert partial['packet']['proofs']['recent']['complete'] is False

    def transmit(run, folder, protocol, policy, selected, scheduler, lease, provenance):
        receipt = backup.verified_record(run/selected['primary_receipt'])
        calls.append(selected['source_ids'])
        config = ExecutionConfig(backend='claude_cli', model=backup.MODEL, provider_slug='claude-cli',
                                 provider_response_name='Anthropic Claude subscription', reasoning_effort='low')
        try:
            simulated_receipt(config, receipt['request']['body']['messages'], folder/'execution', provenance,
                              status=200, code=None)
        finally:
            scheduler.call('release', lease['id'], {})

    def simulate(run, folder, protocol, policy):
        return backup.finish_batch(run, folder, protocol, policy, scheduler=FakeScheduler(), transmit=transmit)

    result = recovery.execute(entry, authorization='isolated simulation only', submit=simulate)
    assert result['pending'] == 0 and result['accepted'] == 134
    assert calls == [plan['primary_rejection']['source_ids']]
    assert backup.sha(primary_path) == primary_hash and weekly.WeeklyPreparation.child_complete(run, 'judge')
    complete = service.advance(request, allow_partial=True)
    assert complete['state'] == 'ready' and complete['job_id'] == first['job_id']
    assert complete['packet_sha256'] != first['packet_sha256']
    assert read_packet(Path(first['packet_path']), request) == partial
