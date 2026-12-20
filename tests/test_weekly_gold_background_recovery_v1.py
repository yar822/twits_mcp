import json
from pathlib import Path
import shutil

import pytest

from llm_backend import relay_backend_v5, relay_stage_transport_v7 as transport
from llm_backend.adapters.python_api_relay_v1 import PythonAPI
from llm_backend.execution import ExecutionConfig, execute
from llm_backend.files import digest
from tests.test_python_api_relay_v1 import Connection, Response
from tests.test_weekly_wind_preparation import PROJECT, isolated
from twits_mcp import weekly_gold_background_recovery_v1 as recovery, weekly_wind_preparation as weekly
from twits_mcp.weekly_wind_sources import clock
from worldview_create.background_recovery_v1 import process_rounds, recover_completed


JOB = '28ee385a44a1038c325e9c4c8ec4ac1fb77962235159a759f1763c5b5982719c'
DONORS = ('7254e37eaafab5afad13efc2305e0082c29ea8d428c2e633bc56b0888c291d62',
          '9b2db0802f29ffddba98d7b531f5989ff8eae3910f571c891e0517603a4f47ed')
CUTOFF = '2026-12-13T21:00:00Z'


@pytest.mark.parametrize('donors', ['matched', 'missing', 'changed_response'])
def test_scheduled_gold_recovers_exact_cohort_and_seals(isolated, monkeypatch, donors):
    production = PROJECT / weekly.REGISTRY
    original = production / JOB
    if not (original / 'background-00/run/summary.json').is_file():
        pytest.skip('Original scheduled Gold receipts are available only in the owner checkout')

    def forbidden(*args, **kwargs):
        pytest.fail('A local recovery must never call a model or collect news')

    registry = isolated.project_root / weekly.REGISTRY
    entry = registry / JOB
    shutil.copytree(original, entry, ignore=shutil.ignore_patterns(
        'accepted_background.json', '__pycache__', 'gold-background-exact-response-recovery-v1', recovery.VERSION))
    run = entry / 'background-00/run'
    original_rows = recovery.read_rows(run / 'decisions.jsonl')
    original_pending = (run / 'pending.jsonl').read_bytes()
    assert len(original_rows) == 15 and len(original_pending.splitlines()) == 40
    protocol = weekly.jobs.read(run / 'protocol.json')
    resolved = weekly.jobs.read(run / 'settings/resolved_settings.json')
    for resource in resolved['resources'].values():
        if resource['snapshot'] == 'reference':
            path = Path(resource['path'])
            (isolated.project_root / path.parent).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT / path, isolated.project_root / path)
    if donors != 'missing':
        for donor in DONORS:
            relative = Path(donor) / 'background-00/run/execution/requests/requests'
            shutil.copytree(production / relative, registry / relative)
    if donors == 'changed_response':
        relative = Path(DONORS[0]) / 'background-00/run/execution/requests/requests'
        folders = list((registry / relative).glob('84651*/attempt/response_text.txt'))
        assert len(folders) == 1
        folders[0].write_text('{"results":[]}', encoding='utf-8')

    class FrozenEligibility:
        def verify_gold_background(self, rows, start, cutoff):
            assert cutoff == clock(CUTOFF)
            assert all(start <= clock(row['ts']) < cutoff for row in rows)
            return dict(checked_originals=len(rows))

    profile = weekly.jobs.read(run / 'processing/asset_profile.json')
    isolated.for_channel = lambda name: type('Channel', (), {'channel_id': profile['channel_id']})()
    service = weekly.WeeklyPreparation(isolated, sources=FrozenEligibility(), fetch=forbidden, invoke=forbidden,
                                       now=lambda: clock('2026-12-20T17:00:00Z'))
    monkeypatch.setattr(service, 'run_background', forbidden)
    request = weekly.sealed_read(entry / 'request.json')['request']
    result = service.advance(request)
    assert result['job_id'] == JOB
    assert (run / 'pending.jsonl').read_bytes() == original_pending
    assert recovery.read_rows(run / 'decisions.jsonl') == original_rows
    assert weekly.jobs.read(run / 'protocol.json') == protocol
    audit = result['children'][0]['background_recovery']
    assert audit['original_accepted'] == 15
    recovered_count = {'matched': 40, 'missing': 0, 'changed_response': 20}[donors]
    assert audit['saved_recovered'] == recovered_count
    assert audit['pending'] == 40 - recovered_count
    assert result['state'] == ('ready' if donors == 'matched' else 'held')
    if donors != 'matched':
        held = [batch for batch in audit['batches'] if batch.get('recovery') == 'held']
        assert sum(batch['source_count'] for batch in held) == 40 - recovered_count
        assert all(batch['transport_phase'] == 'unknown'
            and batch['held_reason'] == 'No matching complete validated saved response' for batch in held)
        assert not service.report(JOB, outputs=True)['evidence']
        return
    finished = run.parent / recovery.VERSION
    merged = {row['source_id']: row for row in recovery.read_rows(finished / 'decisions.jsonl')}
    assert len(merged) == 55 and all(merged[row['source_id']] == row for row in original_rows)
    packet = service.report(JOB, outputs=True)['evidence']['packet']
    assert packet['cutoff_utc'] == CUTOFF
    assert packet['prepared_at_utc'] == '2026-12-20T17:00:00+00:00'
    assert service.advance(request)['packet_sha256'] == result['packet_sha256']


class Relay:
    def call(self, operation, *args):
        if operation == 'admit':
            return dict(status='admitted', lease={'id': 'test-lease'})
        return dict(status='started', relay={'contract': 'relay-rpc-v1'})


def sse(answer):
    return '\n'.join('data: ' + json.dumps(event) for event in [
        dict(type='content_block_delta', delta=dict(type='text_delta', text=answer)),
        dict(type='message_delta', delta=dict(stop_reason='end_turn')),
    ]) + '\n'


@pytest.mark.parametrize('method', ['local_json', 'correction', 'pre_send', 'pre_send_exhausted', 'unknown'])
def test_frozen_gold_transport_and_corrections(tmp_path, monkeypatch, method):
    config = ExecutionConfig('zcode_cli', 'GLM-5.3', 'zcode-cli', 'Z.ai via ZCode CLI')
    rows = [dict(source_id='marketfeed:1', text='Frozen original')]
    valid = '{"results":[{"id":1,"reason":"Observed fact","decision":"include"}]}'
    responses = {
        'local_json': [Connection(Response(text=sse(valid.replace('"id":1', '"id":1"'))))],
        'correction': [Connection(Response(text=sse('{not JSON'))), Connection(Response(text=sse(valid)))],
        'pre_send': [Connection(connect_error=ConnectionRefusedError()), Connection(Response(text=sse(valid)))],
        'pre_send_exhausted': [Connection(connect_error=ConnectionRefusedError()) for _ in range(3)],
        'unknown': [Connection(send_error=ConnectionResetError('credential-like arbitrary exception text'))],
    }[method]
    relay = Relay()
    iterator = iter(responses)
    monkeypatch.setattr(relay_backend_v5, 'scheduler', lambda *args, **kwargs: relay)
    monkeypatch.setattr(transport, 'make_executor', lambda **kw: PythonAPI(kw['scheduler_lease'], {}, scheduler=relay,
        connection_factory=lambda *args, **kwargs: next(iterator)))
    key = tmp_path / 'key'
    key.write_text('fake-test-key-not-a-real-secret-123456')
    attempts = []

    def attempt(phase, number, index, sources):
        spec = recovery.request_spec(config, 'Frozen system', sources, dict(phase=phase, round=number, batch=index))
        stage = transport.ZCodeCLI(binding={'backend': 'zcode_cli'}, runtime=str(tmp_path),
            scheduler_policy={'connectTimeoutMs': 100, 'networkRetryDelaysMs': [0, 0]},
            job_id='test', transport='python_api', max_connect_attempts=3)
        from llm_backend.execution import ExecutionFailure
        try:
            record = execute(config, spec['body']['messages'], root=tmp_path, provenance=spec['provenance'],
                             key_file=key, transport=stage).record
        except ExecutionFailure as exc:
            record = exc.record
        folder = tmp_path / 'requests' / digest(spec)
        status = recovery.transport_status(folder, recovery.verified_request(folder, spec))
        attempts.append((phase, status))
        response = recovery.saved_response(folder, spec, sources, tmp_path)
        if response:
            text = (folder / 'attempt/response_text.txt').read_text(encoding='utf-8')
            assert response[0]['pending'] == recover_completed(text, sources)['pending']
            if method == 'pre_send':
                (folder / 'result.json').unlink()
                (folder / 'attempt.json').unlink()
                assert recovery.saved_response(folder, spec, sources, tmp_path)[0] == response[0]
            return dict(response[0], held=[], correction_submitted=True)
        return dict(valid=[], pending=[], held=sources)

    accepted, pending, held, budgets = process_rounds(rows, 20, 3, 10, attempt)
    assert not pending
    assert len(accepted) == (0 if method in ('unknown', 'pre_send_exhausted') else 1)
    assert len(held) == (0 if accepted else 1)
    assert len(attempts) == (2 if method == 'correction' else 1)
    assert sum(len(conn.requests) for conn in responses) == (2 if method == 'correction' else 0 if method == 'pre_send_exhausted' else 1)
    if method.startswith('pre_send'):
        assert attempts[0][1]['transport_phase'] == 'connect'
        assert attempts[0][1]['connection_attempts'] == len(responses)
        assert attempts[0][1]['pre_send_failures'] == (3 if method == 'pre_send_exhausted' else 1)
    if method == 'unknown':
        assert attempts[0][1]['transport_phase'] == 'send'
        assert attempts[0][1]['classification'] == 'unknown_delivery'
        assert 'credential-like' not in json.dumps(attempts)
    if method == 'correction':
        assert attempts[1][0] == 'seed_correction'
        assert budgets == {'marketfeed:1': 1}
