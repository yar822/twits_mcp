import json
from pathlib import Path

from worldview_judge.mx_unattended_pilot_v1 import batch_ids
from worldview_judge.mx_preparation_v1 import load_inputs
from twits_mcp import message_reader, message_matching_v2, search_normalization


def test_two_channels_can_share_an_original_numeric_id(tmp_path, monkeypatch):
    profile = tmp_path / 'sources.json'
    profile.write_text(json.dumps({'sources': [
        dict(source=name, channel_id=-100-i, wire_channel_id=i, archive_path='unused')
        for i, name in enumerate(('markettwits', 'marketfeed'))]}))
    identity = search_normalization.manifest()['normalizer_id']
    resolved = {'asset_settings': dict(normalizer_id=identity, message_source_resource='profile')}
    paths = dict(profile=profile, mx_judge_reader=Path(message_reader.__file__),
                 mx_judge_matcher=Path(message_matching_v2.__file__))
    def fake_reader(path, **kw):
        return dict(messages=[dict(r, source_id=kw['source_name']+':42') for r in kw['selected']],
                    excluded=[], provenance={'source_name': kw['source_name']})
    monkeypatch.setattr(message_reader, 'load_messages', fake_reader)
    rows = [dict(source_id=i+1, text=name, metadata=dict(source=name, origin_source_id=42,
            channel_id=i, publication_time='2025-10-20T01:00:00Z'))
            for i, name in enumerate(('markettwits', 'marketfeed'))]
    _, loaded, kept = load_inputs(tmp_path, resolved, lambda run, r, k: paths[k], rows,
                                 '2025-10-20T00:00:00Z', '2025-10-27T00:00:00Z', tmp_path)
    assert {r['source_id'] for r in kept} == {1, 2}
    assert {(r['source'], r['origin_source_id']) for r in loaded['messages']} == {
        ('markettwits', 42), ('marketfeed', 42)}


def test_batch_byte_limit_includes_channel_metadata():
    sources = {i: dict(text='original', metadata=json.dumps(dict(judge_week='2025-10-27', channel_id=i % 2)))
               for i in (1, 2)}
    payload = {'sources': [dict(source_id=i, text='original', channel_id=i % 2) for i in (1, 2)]}
    size = len(json.dumps(payload, ensure_ascii=False).encode())
    assert batch_ids([1, 2], sources, 20, size) == [[1, 2]]
    assert batch_ids([1, 2], sources, 20, size-1) == [[1], [2]]


def test_mx_prompt_has_no_inherited_commodity_examples():
    text = Path('config/worldview_judging/mx_judge_v1_1_pilot.txt').read_text('utf-8')
    for unsupported in ('bullion', 'tonnes', 'linked token', 'haven buying', 'Bitcoin', 'Gold'):
        assert unsupported not in text
    assert 'CBR' in text and 'DR/private-share' in text and 'ex-dividend' in text
    bundle = json.loads(Path('config/worldview_judging/mx_judge_v1_1_pilot.json').read_bytes())
    assert bundle['ordered_fields'] == ['source_id', 'text', 'topics', 'reason', 'direction', 'kind', 'strength']


def test_full_runner_keeps_headlines_isolated():
    from worldview_judge.mx_unattended_v1 import batch_ids
    from worldview_judge.unattended_config_v8 import validate
    import pytest
    sources = {i: dict(text='original', metadata=json.dumps(dict(judge_week='2025-10-27', channel_id=i % 2)))
               for i in (1, 2, 3)}
    assert batch_ids([1, 2, 3], sources, 1, 50000) == [[1], [2], [3]]
    cap = json.loads(Path('config/worldview_judging/mx_unattended_v1_2.json').read_bytes())
    assert cap['parameters']['batch_size']['maximum'] == 1
    from twits_mcp.workflow_settings import load_active
    config = load_active()['instruments']['mx']['workflows']['worldview_judging']['defaults'].copy()
    config['batch_size'] = 2
    with pytest.raises(ValueError, match='Unsupported batch_size'):
        validate(config, cap, config['output_layout'])


def test_mx_retrospective_scope_cannot_be_rebased():
    from worldview_judge.mx_warmup_v1 import validate
    import pytest
    value = dict(asset='mx', start_utc='2025-07-20T00:00:00Z', end_exclusive_utc='2026-01-12T00:00:00Z',
                 worldview_sha256='a'*64, risk_accepted=True, purpose='mx_retrospective_warmup',
                 authorized_at_utc='2026-12-05T00:00:00Z')
    assert validate(value, 'mx', value['start_utc'], value['end_exclusive_utc'], 'a'*64,
                    '2025-10-20T00:00:00Z') == value
    with pytest.raises(ValueError):
        validate(value, 'mx', '2025-07-19T00:00:00Z', value['end_exclusive_utc'], 'a'*64,
                 '2025-10-20T00:00:00Z')


def test_export_preserves_original_channel_identity_and_warmup(tmp_path, monkeypatch):
    from worldview_judge import mx_dataset_v1 as exporter
    run = tmp_path / 'run'
    pool = run / 'processed_pool'
    pool.mkdir(parents=True)
    protocol = dict(asset='mx', sonnet_backup=None, cutoff_exclusive_utc='2025-10-20T00:00:00Z',
                    effective_settings=dict(backend='zcode_cli', model='GLM-5.3', reasoning='low'),
                    workflow_version='mx-v1.2', version='mx-runner', worldview_version='mx-world',
                    worldview_sha256='a'*64, worldview_available_at_utc='2026-12-05T00:00:00Z',
                    normalizer_id='v3', start_utc='2025-07-20T00:00:00Z', end_exclusive_utc='2026-01-12T00:00:00Z',
                    retrospective_authorization={'risk_accepted': True})
    (run/'protocol.json').write_text(json.dumps(protocol))
    (run/'summary.json').write_text('{"status":"completed"}')
    inputs = [dict(source_id=i+1, text=name, metadata=dict(source=name, origin_source_id=42,
              channel_id=i, publication_time=at, judge_week='2025-10-27'))
              for i, (name, at) in enumerate([('markettwits', '2025-10-19T23:59:59Z'),
                                              ('marketfeed', '2025-10-20T00:00:00Z')])]
    judgments = [dict(source_id=r['source_id'], text=r['text'], topics=[], reason='source',
                      direction='unclear', kind='driver_information', strength='medium') for r in inputs]
    data = {'judgments.jsonl': judgments, 'pending.jsonl': [],
            'judgment_provenance.jsonl': [dict(source_id=i, origin='primary') for i in (1, 2)]}
    for name, records in data.items():
        (pool/name).write_text(''.join(json.dumps(r)+'\n' for r in records))
    (pool/'SUMMARY.json').write_text(json.dumps(dict(status='completed', error=None,
        primary_protocol_sha256=exporter.sha(run/'protocol.json'), backup_protocol_sha256=None,
        files={name: exporter.sha(pool/name) for name in data})))
    checkpoint = [dict(id=r['source_id'], status='accepted', judgment=json.dumps(r)) for r in judgments]
    monkeypatch.setattr(exporter, 'frozen_protocol', lambda run: protocol)
    monkeypatch.setattr(exporter, 'audited', lambda *args: ({}, inputs, checkpoint))
    output = tmp_path/'mx_dataset'
    manifest = exporter.build(run, output)
    origins = exporter.rows(output/'provenance.jsonl')
    assert {(r['source'], r['origin_source_id']) for r in origins} == {('markettwits', 42), ('marketfeed', 42)}
    assert manifest['temporal_segments'] == dict(retrospective_warmup=1, cutoff_compliant=1)
    assert exporter.rows(output/'judgments.jsonl') == judgments


def test_restored_batch20_respects_week_boundaries_and_partial_tail():
    from worldview_judge.mx_unattended_v1_3 import batch_ids
    sources = {i: dict(text='original', metadata=json.dumps(dict(
        judge_week='2025-10-27' if i <= 21 else '2025-11-03', channel_id=i % 2)))
        for i in range(1, 43)}
    batches = batch_ids(list(sources), sources, 20, 50000)
    assert [len(batch) for batch in batches] == [20, 1, 20, 1]
    assert [i for batch in batches for i in batch] == list(sources)
    assert all(len({json.loads(sources[i]['metadata'])['judge_week'] for i in batch}) == 1 for batch in batches)


def test_restored_prompt_keeps_per_id_boundary_and_seven_fields():
    import hashlib
    bundle = json.loads(Path('config/worldview_judging/mx_judge_v1_3.json').read_bytes())
    text = Path(bundle['prompt']['path']).read_text('utf-8')
    assert 'Each request contains exactly one headline' not in text
    assert 'that exact source_id' in text and 'per-source' not in bundle['ordered_fields']
    assert 'never evidence for this output' in text
    prefix = Path(bundle['prepared_pair']['system_prompt_path']).read_text('utf-8')
    assert prefix.startswith(text.rstrip())
    assert hashlib.sha256(Path(bundle['prompt']['path']).read_bytes()).hexdigest() == bundle['prompt']['sha256']
    assert bundle['ordered_fields'] == ['source_id', 'text', 'topics', 'reason', 'direction', 'kind', 'strength']
    cap = json.loads(Path('config/worldview_judging/mx_unattended_v1_3.json').read_bytes())
    assert cap['parameters']['batch_size']['maximum'] == 20
